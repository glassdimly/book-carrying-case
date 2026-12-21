#!/usr/bin/env python3
"""Generate 3D-printable clamshell cases for 1..N paperbacks of a given size.

Each case is a box with a hinge on one long side and a snap latch on the other.
The books lie flat inside. The case splits at half its height, so base and lid
are the same height and each half prints on its back (outer face on the bed)
with no supports.

Two hinge styles:
  inplace  one STL: base and lid side by side, already hinged, printed open.
           The hinge is a row of knuckles joined by 45-degree cones, so it
           prints with no supports and needs no assembly.
  pinned   two STLs (base, lid), each printed on its back, joined afterwards
           with a piece of 1.75 mm filament pushed through the knuckles as a
           hinge pin. Use this when the open case is too big for the bed.

Example (Thinspace by Jeremiah John, 5.25 x 8 in, 0.97 in thick):
  python bookcase.py --width 5.25 --height 8 --thickness 0.97 --units in \\
      --counts 1,2,3,4,5 --name thinspace --out stl

All dimensions inside the script are millimetres.
"""
import argparse
import math
import os
import sys

import numpy as np
from manifold3d import CrossSection, JoinType, Manifold, OpType

SEG = 96          # circle segments for hinge parts
CORNER_SEG = 24   # segments for rounded box corners


# ---------------------------------------------------------------- helpers
def rrect(x0, y0, x1, y1, r):
    """Rounded rectangle cross-section from (x0,y0) to (x1,y1)."""
    r = max(min(r, (x1 - x0) / 2 - 0.01, (y1 - y0) / 2 - 0.01), 0.0)
    sq = CrossSection.square((x1 - x0 - 2 * r, y1 - y0 - 2 * r)).translate((x0 + r, y0 + r))
    return sq.offset(r, JoinType.Round, quality=CORNER_SEG) if r > 0 else sq


def slab(cs, z0, z1):
    return Manifold.extrude(cs, z1 - z0).translate((0, 0, z0))


def box(x0, y0, z0, x1, y1, z1):
    return Manifold.cube((x1 - x0, y1 - y0, z1 - z0)).translate((x0, y0, z0))


def along_y(cs, y0, y1):
    """Extrude a cross-section drawn in (x, z) along +y from y0 to y1."""
    # extrude gives (u, v, t); Rx(90) maps it to (u, -t, v)
    return Manifold.extrude(cs, y1 - y0).rotate((90, 0, 0)).translate((0, y1, 0))


def cone_y(x, y, z, length, r0, r1, direction):
    """Truncated cone on an axis parallel to y, starting at y and running
    `length` in `direction` (+1 or -1), radius r0 at the start, r1 at the end."""
    c = Manifold.cylinder(length, r0, r1, quality=SEG)
    c = c.rotate((-90, 0, 0)) if direction > 0 else c.rotate((90, 0, 0))
    return c.translate((x, y, z))


def teardrop(r, up):
    """Circle with a 45-degree point, so a horizontal hole prints without
    support. up=+1 points toward +z, -1 toward -z (in the (x, z) section)."""
    circ = CrossSection.circle(r, quality=SEG)
    tip = CrossSection.hull_points([(-r * math.sqrt(0.5), up * r * math.sqrt(0.5)),
                                    (r * math.sqrt(0.5), up * r * math.sqrt(0.5)),
                                    (0, up * r * math.sqrt(2))])
    return circ + tip


# ---------------------------------------------------------------- design
class Case:
    def __init__(self, a, n):
        self.a, self.n = a, n
        w, f = a.wall, a.floor
        # interior: x across the book's width, y along its height, z = stack
        self.Wi = a.book_w + 2 * a.clear_xy
        self.Li = a.book_h + 2 * a.clear_xy
        self.Di = n * (a.book_t + a.per_book) + a.clear_z
        # outer half height (base and lid are the same height)
        self.Hh = self.Di / 2 + f
        if self.Hh < 13.0:            # room for the latch and hinge web
            self.Hh = 13.0
        self.ax = -w - (a.knuckle_r + a.knuckle_gap)   # hinge axis x (z = 0)

    # ---- shells
    def shells(self):
        a, w = self.a, self.a.wall
        Wi, Li, Hh = self.Wi, self.Li, self.Hh
        Db = Hh - a.floor
        outer = rrect(-w, -w, Wi + w, Li + w, a.corner_r)
        inner = rrect(0, 0, Wi, Li, max(a.corner_r - w, 0.5))
        mid_in = rrect(-w / 2, -w / 2, Wi + w / 2, Li + w / 2, max(a.corner_r - w / 2, 0.5))
        c = a.lip_clear
        mid_out = rrect(-w / 2 - c, -w / 2 - c, Wi + w / 2 + c, Li + w / 2 + c,
                        max(a.corner_r - w / 2 + c, 0.5))

        base = slab(outer, -Hh, 0) - slab(inner, -Db, 1)
        # lip: inner half of front and side walls, standing above the seam.
        # None on the hinge wall (it would hit the lid as it swings).
        lip = slab(mid_in - inner, 0, a.lip_h) - box(-w - 1, -w - 1, -1, c, Li + w + 1, a.lip_h + 1)
        base = base + lip

        lid = slab(outer, 0, Hh) - slab(inner, -1, Hh - a.floor)
        notch = slab(mid_out - inner, -1, a.lip_h + c) - box(-w - 1, -w - 1, -2, 0, Li + w + 1, a.lip_h + 2)
        lid = lid - notch
        return base, lid

    # ---- hinge
    def knuckle_profile(self, owner):
        """(x, z) section of one knuckle plus the web joining it to its wall.
        Base webs sit below the seam, lid webs above it, so neither crosses
        the other half's path when the lid swings."""
        a = self.a
        R, ax, Hh = a.knuckle_r, self.ax, self.Hh
        wall_x = -a.wall / 2                      # web runs into the middle of the wall
        h = (wall_x - ax) + R * math.sqrt(2)      # 45-degree tangent meets the wall here
        circle = CrossSection.circle(R, quality=SEG).translate((ax, 0))
        s = -1 if owner == "base" else 1
        seg = CrossSection.hull_points([(wall_x, 0), (wall_x + 0.01, 0),
                                        (wall_x, s * h), (wall_x + 0.01, s * h)])
        web = CrossSection.batch_hull([circle, seg])
        half = CrossSection.square((50, Hh)).translate((ax - 20, -Hh if owner == "base" else 0))
        return circle + (web ^ half)

    def hinge(self, mode):
        a = self.a
        Li, ax = self.Li, self.ax
        y0, y1 = a.hinge_inset, Li - a.hinge_inset
        g = a.knuckle_gap
        k = 5 if (y1 - y0) > 100 else 3
        s = (y1 - y0 - (k - 1) * g) / k
        segs = [(y0 + i * (s + g), y0 + i * (s + g) + s) for i in range(k)]
        prof = {o: self.knuckle_profile(o) for o in ("base", "lid")}
        base_k = Manifold.batch_boolean([along_y(prof["base"], *segs[i]) for i in range(0, k, 2)], OpType.Add)
        lid_k = Manifold.batch_boolean([along_y(prof["lid"], *segs[i]) for i in range(1, k, 2)], OpType.Add)

        if mode == "inplace":
            rc, Lc, c = a.cone_r, a.cone_len, a.cone_clear
            males, sockets = [], []
            for i in range(k - 1):
                ye, ys = segs[i][1], segs[i + 1][0]
                if i % 2 == 0:   # base knuckle then lid knuckle: cone points +y
                    start, d = ye, 1
                else:            # lid knuckle then base knuckle: cone points -y
                    start, d = ys, -1
                males.append(cone_y(ax, start - d * 0.5, 0, Lc + 0.5, rc + 0.5, rc - Lc, d))
                sockets.append(cone_y(ax, start, 0, Lc + c,
                                      rc + c * math.sqrt(2), rc - Lc - c + c * math.sqrt(2), d))
            base_k = base_k + Manifold.batch_boolean(males, OpType.Add)
            lid_k = lid_k - Manifold.batch_boolean(sockets, OpType.Add)
        else:  # pinned: teardrop holes, pointing up in each half's print orientation
            length = Li + 2
            hb = along_y(teardrop(a.pin_r_base, +1), -1, length - 1).translate((ax, 0, 0))
            hl = along_y(teardrop(a.pin_r_lid, -1), -1, length - 1).translate((ax, 0, 0))
            base_k = base_k - hb
            lid_k = lid_k - hl
        return base_k, lid_k

    # ---- latch
    def latch(self):
        """Lid: a springy tab hanging over the front wall with a window in it.
        Base: a wedge bump that snaps into the window."""
        a = self.a
        Wi, Li, Hh, w = self.Wi, self.Li, self.Hh, a.wall
        face = Wi + w
        tg, tt, tw, ww = a.tab_gap, a.tab_t, a.tab_w, a.tab_window_w
        c0, wh, bh = 2.0, 3.6, 4.0                      # solid, window, bar heights
        z_bot = -(c0 + wh + bh)
        z_top = min(Hh, a.tab_flex + c0 + wh)           # tab root (top of the tab)
        yc = Li / 2
        x0, x1 = face + tg, face + tg + tt

        tab = box(x0, yc - tw / 2, z_bot, x1, yc + tw / 2, z_top)
        tab = tab - box(x0 - 1, yc - ww / 2, -c0 - wh, x1 + 1, yc + ww / 2, -c0)
        # finger lip at the bottom, 45 degrees so it prints without support
        lip = CrossSection.hull_points([(x1 - 0.01, z_bot), (x1 + 1.5, z_bot), (x1 - 0.01, z_bot + 1.5)])
        tab = tab + along_y(lip, yc - tw / 2, yc + tw / 2)
        # root block joining the tab to the lid wall, with a 45-degree gusset
        root = box(face - 0.6, yc - tw / 2, z_top - 3, x1, yc + tw / 2, z_top)
        gus = CrossSection.hull_points([(face - 0.6, z_top), (x1, z_top), (face - 0.6, z_top + (x1 - face + 0.6))])
        root = root + along_y(gus, yc - tw / 2, yc + tw / 2)
        root = root ^ box(face - 1, -1, -Hh, x1 + 1, Li + 1, Hh)
        lid_latch = tab + root

        # bump: flat underside catches the bar under the window
        bp, bw = tg + a.engage, ww - 1.0
        zb = -c0 - wh + 0.3
        bump = CrossSection.hull_points([(face - 0.6, zb), (face + bp, zb), (face + bp, zb + 0.4),
                                         (face - 0.6, zb + 0.4 + (bp + 0.6) * 2.0)])
        base_latch = along_y(bump, yc - bw / 2, yc + bw / 2)
        return base_latch, lid_latch

    def build(self, mode):
        base, lid = self.shells()
        bk, lk = self.hinge(mode)
        bl, ll = self.latch()
        return base + bk + bl, lid + lk + ll

    def open_lid(self, lid, deg):
        """Rotate the lid open by `deg` about the hinge axis (180 = flat)."""
        return lid.translate((-self.ax, 0, 0)).rotate((0, -deg, 0)).translate((self.ax, 0, 0))

    def books(self):
        a = self.a
        return box(a.clear_xy, a.clear_xy, -self.Di / 2 + a.clear_z / 2,
                   a.clear_xy + a.book_w, a.clear_xy + a.book_h,
                   -self.Di / 2 + a.clear_z / 2 + self.n * (a.book_t + a.per_book) - 0.001)


def fit_gauge(a):
    """Thin frame with the case's inside footprint: slide a book in to check fit."""
    Wi, Li = a.book_w + 2 * a.clear_xy, a.book_h + 2 * a.clear_xy
    outer = rrect(-3, -3, Wi + 3, Li + 3, 3)
    inner = rrect(0, 0, Wi, Li, max(a.corner_r - a.wall, 0.5))
    return slab(outer - inner, 0, 3)


# ---------------------------------------------------------------- output
def save(m, path):
    import trimesh
    mesh = m.to_mesh()
    t = trimesh.Trimesh(mesh.vert_properties[:, :3], mesh.tri_verts, process=False)
    t.export(path)
    return t


def to_bed(m):
    lo = m.bounding_box()
    return m.translate((-lo[0], -lo[1], -lo[2]))


def check(case, base, lid, mode, log):
    """Geometry checks: parts separate, lid swings 0..180 without hitting the
    base (latch bump excluded: it is meant to snap past the tab), books fit."""
    problems = []
    if mode == "inplace":
        parts = (base + case.open_lid(lid, 180)).decompose()
        if len(parts) != 2:
            problems.append(f"open print is {len(parts)} bodies, expected 2 (parts fused)")
    bl, _ = case.latch()
    base_nolatch = base - bl
    worst = 0.0
    for deg in range(0, 181, 5):
        v = (base_nolatch ^ case.open_lid(lid, deg)).volume()
        worst = max(worst, v)
    if worst > 0.5:
        problems.append(f"lid hits base while swinging (overlap {worst:.2f} mm3)")
    bk = case.books()
    if (bk ^ base).volume() > 0.01 or (bk ^ lid).volume() > 0.01:
        problems.append("books intersect the case")
    log(f"    check: lid swings 0-180 deg clear of base (worst overlap {worst:.3f} mm3), books fit")
    return problems


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--width", type=float, required=True, help="book width (spine to fore-edge)")
    p.add_argument("--height", type=float, required=True, help="book height (head to foot)")
    p.add_argument("--thickness", type=float, required=True, help="one book's thickness")
    p.add_argument("--units", choices=["mm", "in"], default="mm", help="units of the three book sizes")
    p.add_argument("--counts", default="1,2,3,4,5", help="comma list of book counts")
    p.add_argument("--mode", choices=["inplace", "pinned", "both"], default="inplace")
    p.add_argument("--name", default="book", help="file name prefix")
    p.add_argument("--out", default="stl", help="output folder")
    p.add_argument("--no-check", action="store_true", help="skip the (slow) swing/fit checks")
    g = p.add_argument_group("fit (mm)")
    g.add_argument("--clear-xy", dest="clear_xy", type=float, default=0.8, help="gap each side of the books, width and height (default 0.8)")
    g.add_argument("--per-book", dest="per_book", type=float, default=0.6, help="extra stack height per book for covers and bulge (default 0.6)")
    g.add_argument("--clear-z", dest="clear_z", type=float, default=1.0, help="extra stack height per case (default 1.0)")
    g = p.add_argument_group("shell (mm)")
    g.add_argument("--wall", type=float, default=2.4)
    g.add_argument("--floor", type=float, default=2.0, help="base floor and lid top thickness")
    g.add_argument("--corner-r", dest="corner_r", type=float, default=3.0)
    g.add_argument("--lip-h", dest="lip_h", type=float, default=2.0, help="height of the lap lip at the seam")
    g.add_argument("--lip-clear", dest="lip_clear", type=float, default=0.25)
    g = p.add_argument_group("hinge (mm)")
    g.add_argument("--knuckle-r", dest="knuckle_r", type=float, default=4.5)
    g.add_argument("--knuckle-gap", dest="knuckle_gap", type=float, default=0.5, help="gap between knuckles and to the other half's wall")
    g.add_argument("--hinge-inset", dest="hinge_inset", type=float, default=3.0)
    g.add_argument("--cone-r", dest="cone_r", type=float, default=3.0)
    g.add_argument("--cone-len", dest="cone_len", type=float, default=2.4)
    g.add_argument("--cone-clear", dest="cone_clear", type=float, default=0.45, help="print-in-place cone clearance: raise if the hinge fuses")
    g.add_argument("--pin-r-base", dest="pin_r_base", type=float, default=1.0, help="pinned: hole radius in base knuckles (snug on 1.75 filament)")
    g.add_argument("--pin-r-lid", dest="pin_r_lid", type=float, default=1.15, help="pinned: hole radius in lid knuckles (turns freely)")
    g = p.add_argument_group("latch (mm)")
    g.add_argument("--tab-t", dest="tab_t", type=float, default=1.8, help="tab thickness")
    g.add_argument("--tab-w", dest="tab_w", type=float, default=24.0)
    g.add_argument("--tab-window-w", dest="tab_window_w", type=float, default=16.0)
    g.add_argument("--tab-gap", dest="tab_gap", type=float, default=0.4, help="gap between tab and wall")
    g.add_argument("--tab-flex", dest="tab_flex", type=float, default=16.0, help="springy length of the tab above the seam (max)")
    g.add_argument("--engage", type=float, default=1.0, help="how far the bump reaches into the window")
    a = p.parse_args()

    k = 25.4 if a.units == "in" else 1.0
    a.book_w, a.book_h, a.book_t = a.width * k, a.height * k, a.thickness * k
    counts = [int(c) for c in a.counts.split(",") if c.strip()]
    modes = ["inplace", "pinned"] if a.mode == "both" else [a.mode]
    os.makedirs(a.out, exist_ok=True)
    log = print
    log(f"book {a.book_w:.2f} x {a.book_h:.2f} x {a.book_t:.2f} mm")

    gauge = save(fit_gauge(a), os.path.join(a.out, f"{a.name}-fit-gauge.stl"))
    log(f"  fit gauge -> {a.name}-fit-gauge.stl ({gauge.extents.round(1)})")

    failed = False
    for n in counts:
        case = Case(a, n)
        for mode in modes:
            base, lid = case.build(mode)
            tag = f"{a.name}-case-{n}book"
            log(f"  {n} book(s), {mode}: inside {case.Wi:.1f} x {case.Li:.1f} x {case.Di:.1f} mm, "
                f"closed outside {case.Wi + 2 * a.wall:.1f} x {case.Li + 2 * a.wall:.1f} x {2 * case.Hh:.1f} mm")
            if not a.no_check:
                probs = check(case, base, lid, mode, log)
                for pr in probs:
                    log(f"    PROBLEM: {pr}")
                failed |= bool(probs)
            if mode == "inplace":
                part = to_bed(base + case.open_lid(lid, 180))
                t = save(part, os.path.join(a.out, f"{tag}-inplace.stl"))
                log(f"    -> {tag}-inplace.stl  bed footprint {t.extents[0]:.0f} x {t.extents[1]:.0f} mm, "
                    f"height {t.extents[2]:.0f} mm, ~{t.volume / 1000 * 1.24:.0f} g PLA if solid")
            else:
                tb = save(to_bed(base), os.path.join(a.out, f"{tag}-base.stl"))
                tl = save(to_bed(lid.rotate((0, 180, 0))), os.path.join(a.out, f"{tag}-lid.stl"))
                log(f"    -> {tag}-base.stl {tb.extents.round(0)}  {tag}-lid.stl {tl.extents.round(0)}")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
