#!/usr/bin/env python3
"""Generate 3D-printable clamshell cases for 1..N paperbacks of a given size.

Each case is a box with a hinge on one long side and latches on the others.
The books lie flat inside. The case splits at half its height, and each half
prints on its back (outer face on the bed) with no supports.

Hinge styles (--mode):
  inplace  one STL: base and lid side by side, already hinged, printed open.
           A solid 5 mm pin, printed as part of the base knuckles, runs the
           full length of the hinge through holes in the lid knuckles. Its
           underside comes to a 45-degree point and the holes have pointed
           roofs, so it prints with no supports and needs no assembly.
  pinned   three STLs (base, lid, pin), each printed lying down. The pin
           file holds a printed 5 mm hinge rod with a head on one end and
           two snap clips (one spare). Push the rod through the knuckles,
           then press a clip into the groove at the far end: the head and
           the clip stop it sliding out either way.

Closures:
  default  one snap tab in the middle of the front. Light, quick, not sealed.
  --sealed splash-proof: a silicone cord (or printed TPU) gasket in a groove
           round the rim, a tongue on the lid that presses into it, and four
           turn-lock levers (two front, one each end) that pull the lid down
           onto the gasket and click into a detent so they can't shake open.
           Sealed cases always use the pinned hinge.

Example (Thinspace by Jeremiah John, 5.25 x 8 in, 0.97 in thick):
  python bookcase.py --width 5.25 --height 8 --thickness 0.97 --units in \\
      --counts 1,2,3,4,5 --name thinspace --out stl

All dimensions inside the script are millimetres.
"""
import argparse
import math
import os
import sys

from manifold3d import CrossSection, JoinType, Manifold, OpType

SEG = 96          # circle segments for hinge and latch parts
CORNER_SEG = 32   # segments for rounded box corners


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
    return Manifold.extrude(cs, y1 - y0).rotate((90, 0, 0)).translate((0, y1, 0))


def along_x(cs, x0, x1):
    """Extrude a cross-section drawn in (y, z) along +x from x0 to x1."""
    return Manifold.extrude(cs, x1 - x0).transform([[0, 0, 1, x0], [1, 0, 0, 0], [0, 1, 0, 0]])


def teardrop(r, up, cap=None):
    """Circle with a 45-degree point, so a horizontal hole (or pin) prints
    without support. up=+1 points toward +z, -1 toward -z (in the (x, z)
    section). cap clips the point at that radius, leaving a short flat."""
    circ = CrossSection.circle(r, quality=SEG)
    k = r * math.sqrt(0.5)
    v = CrossSection.hull_points([(-k, up * k), (k, up * k), (0, up * r * math.sqrt(2))])
    if cap is not None:
        v = v ^ CrossSection.circle(cap, quality=SEG)
    return circ + v


def spin_z(m, cx, cy, deg):
    return m.translate((-cx, -cy, 0)).rotate((0, 0, deg)).translate((cx, cy, 0))


def union(parts):
    parts = [p for p in parts if p is not None]
    return Manifold.batch_boolean(parts, OpType.Add) if parts else None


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
        self.Hh = max(self.Di / 2 + f, 13.0)
        self.sealed = a.sealed
        self.Fw = a.flange if a.sealed else 0.0          # rim flange, sealed only
        self.back = w + self.Fw                          # interior face to outer face at the rim
        self.ax = -self.back - (a.knuckle_r + a.knuckle_gap)   # hinge axis x (z = 0)
        self.ri = max(a.corner_r - w, 0.5)               # inside corner radius
        self.neck_r = a.pin_d / 2 - 0.8                  # printed rod: groove for the clip
        if a.sealed:
            d = a.cord_d
            self.zc = max(a.pin_r_lid - a.pin_d / 2, 0.15)   # lid rides this high when latched
            self.Gw = a.groove_w_factor * d
            self.Gd = (a.tongue_h - self.zc) + d * (1 - a.compress)
            self.g_mid = self.back / 2                   # groove centre line, offset from interior
            self.ramp = a.compress * d + 0.2             # lever pull-down
            self.vS = 1.6                                # keeper ledge top, above the lid rim
            self.vP0 = self.vS + self.zc + self.ramp     # lever underside, world z

    def off(self, o):
        """Interior footprint grown by o (concentric rounded rectangle)."""
        return rrect(-o, -o, self.Wi + o, self.Li + o, self.ri + o)

    # ---- shells
    def shells(self):
        a, w = self.a, self.a.wall
        Hh = self.Hh
        if self.sealed:
            return self.sealed_shells()
        Li = self.Li
        Db = Hh - a.floor
        inner = self.off(0)
        c = a.lip_clear
        base = slab(self.off(w), -Hh, 0) - slab(inner, -Db, 1)
        # lip: inner half of front and side walls, standing above the seam.
        # None on the hinge wall (it would hit the lid as it swings).
        lip = slab(self.off(w / 2) - inner, 0, a.lip_h) - box(-w - 1, -w - 1, -1, c, Li + w + 1, a.lip_h + 1)
        base = base + lip
        lid = slab(self.off(w), 0, Hh) - slab(inner, -1, Hh - a.floor)
        notch = slab(self.off(w / 2 + c) - inner, -1, a.lip_h + c) - box(-w - 1, -w - 1, -2, 0, Li + w + 1, a.lip_h + 2)
        return base, lid - notch

    def sealed_shells(self):
        a, w, Fw, Hh = self.a, self.a.wall, self.Fw, self.Hh
        inner = self.off(0)
        B = self.back
        # base: wall, rim flange with a 45-degree chamfer under it, gasket groove
        base = slab(self.off(w), -Hh, 0)
        fl = slab(self.off(B), -a.flange_h, 0)
        ch = Manifold.batch_hull([slab(self.off(B), -a.flange_h - 0.01, -a.flange_h),
                                  slab(self.off(w), -a.flange_h - Fw, -a.flange_h - Fw + 0.01)])
        base = (base + fl + ch) ^ box(-B - 1, -B - 1, -Hh, self.Wi + B + 1, self.Li + B + 1, 0)
        base = base - slab(inner, -(Hh - a.floor), 1)
        g1, g2 = self.g_mid - self.Gw / 2, self.g_mid + self.Gw / 2
        # cut last (in build), after the hinge webs are added
        self.groove_cut = slab(self.off(g2) - self.off(g1), -self.Gd, 1)
        # lid: wall, flange (taller, to hold the latch slots), chamfer, tongue
        fh = a.flange_h_lid
        lid = slab(self.off(w), 0, Hh)
        fl = slab(self.off(B), 0, fh)
        ch = Manifold.batch_hull([slab(self.off(B), fh, fh + 0.01),
                                  slab(self.off(w), fh + Fw - 0.01, fh + Fw)])
        lid = (lid + fl + ch) ^ box(-B - 1, -B - 1, 0, self.Wi + B + 1, self.Li + B + 1, Hh)
        lid = lid - slab(inner, -1, Hh - a.floor)
        tc = a.tongue_clear
        lid = lid + slab(self.off(g2 - tc) - self.off(g1 + tc), -a.tongue_h, 0.01)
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
        half = CrossSection.square((80, Hh)).translate((ax - 30, -Hh if owner == "base" else 0))
        return circle + (web ^ half)

    def hinge(self, mode):
        a = self.a
        Li, ax = self.Li, self.ax
        y0, y1 = a.hinge_inset, Li - a.hinge_inset
        g = a.knuckle_gap
        k = 5 if (y1 - y0) > 100 else 3
        s = (y1 - y0 - (k - 1) * g) / k
        segs = [(y0 + i * (s + g), y0 + i * (s + g) + s) for i in range(k)]
        self.hinge_len = y1 - y0
        prof = {o: self.knuckle_profile(o) for o in ("base", "lid")}
        base_k = union([along_y(prof["base"], *segs[i]) for i in range(0, k, 2)])
        lid_k = union([along_y(prof["lid"], *segs[i]) for i in range(1, k, 2)])

        if mode == "inplace":
            # Solid pin, part of the base, through every knuckle. It prints with
            # the case open: base frame +z is up, so its point faces -z (down)
            # and bridges from one base knuckle to the next. The lid hole is
            # round, big enough for the pin's point at every angle, with a
            # pointed roof (lid frame -z is up when printed open).
            r, t, c = a.pin_d / 2, a.pin_tip, a.pin_clear
            pin = along_y(teardrop(r, -1, cap=r + t), y0, y1).translate((ax, 0, 0))
            rh = r + t + c
            hole = along_y(teardrop(rh, -1, cap=rh + a.roof), -1, Li + 1).translate((ax, 0, 0))
            base_k = base_k + pin
            lid_k = lid_k - hole
        else:  # pinned: teardrop holes, pointing up in each half's print orientation
            hb = along_y(teardrop(a.pin_r_base, +1, cap=a.pin_r_base + a.roof), -1, Li + 1).translate((ax, 0, 0))
            hl = along_y(teardrop(a.pin_r_lid, -1, cap=a.pin_r_lid + a.roof), -1, Li + 1).translate((ax, 0, 0))
            base_k = base_k - hb
            lid_k = lid_k - hl
        return base_k, lid_k

    # ---- snap latch (unsealed)
    def snap_latch(self):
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
        lip = CrossSection.hull_points([(x1 - 0.01, z_bot), (x1 + 1.5, z_bot), (x1 - 0.01, z_bot + 1.5)])
        tab = tab + along_y(lip, yc - tw / 2, yc + tw / 2)
        root = box(face - 0.6, yc - tw / 2, z_top - 3, x1, yc + tw / 2, z_top)
        gus = CrossSection.hull_points([(face - 0.6, z_top), (x1, z_top), (face - 0.6, z_top + (x1 - face + 0.6))])
        root = root + along_y(gus, yc - tw / 2, yc + tw / 2)
        root = root ^ box(face - 1, -1, -Hh, x1 + 1, Li + 1, Hh)
        lid_latch = tab + root

        bp, bw = tg + a.engage, ww - 1.0
        zb = -c0 - wh + 0.3
        bump = CrossSection.hull_points([(face - 0.6, zb), (face + bp, zb), (face + bp, zb + 0.4),
                                         (face - 0.6, zb + 0.4 + (bp + 0.6) * 2.0)])
        base_latch = along_y(bump, yc - bw / 2, yc + bw / 2)
        return base_latch, lid_latch

    # ---- turn-lock levers (sealed)
    def latch_sites(self):
        """(x, y, outward normal angle in degrees) of each lever, on the wall's
        outer face (not the flange face)."""
        w, Wi, Li = self.a.wall, self.Wi, self.Li
        return [(Wi + w, Li * 0.25, 0), (Wi + w, Li * 0.75, 0),
                (Wi / 2, Li + w, 90), (Wi / 2, -w, -90)]

    def place(self, m, site):
        x, y, ang = site
        return m.rotate((0, 0, ang)).translate((x, y, 0))

    def lever_local(self):
        """One lever in its closed pose, local frame: u (x) outward from the
        wall face, t (y) along the wall, z as in the case. It turns on a
        vertical M3 screw at C. Closed, its arm reaches into a slot in the lid
        flange and its ramped underside holds the lid down on the gasket; a
        ridge under the arm drops into a groove in the slot (the detent)."""
        a, Fw = self.a, self.Fw
        Cu = Fw + 4.5
        z0, t = self.vP0, a.lever_t
        plan = (CrossSection.circle(5.0, quality=SEG).translate((Cu, 0))
                + CrossSection.square((Cu - (Fw - 2.0), 6.0)).translate((Fw - 2.0, -3.0))
                + rrect(Cu - 3.0, 0, Cu + 3.0, a.lever_len, 3.0))
        lever = slab(plan, z0, z0 + t)
        # arm underside inside the slot: lead-in ramp, flat, ridge
        r, rd = self.ramp, a.detent
        prof = CrossSection([[(-3.0, z0), (-1.0, z0 - r), (0.8, z0 - r), (1.6, z0 - r - rd),
                              (2.4, z0 - r), (3.0, z0 - r), (3.0, z0 + 0.5), (-3.0, z0 + 0.5)]])
        lever = lever + along_x(prof, Fw - 2.0, Fw - 0.1)
        hole = Manifold.cylinder(t + 4, a.screw_clear_r, quality=SEG).translate((Cu, 0, z0 - 2))
        return lever - hole

    def boss_local(self):
        """Base boss the lever turns on: a column on the flange face, a
        45-degree gusset below it, a pilot hole for the M3 screw on top."""
        a, Fw, Hh = self.a, self.Fw, self.Hh
        Cu, br = Fw + 4.5, 4.2
        col = CrossSection.batch_hull([CrossSection.circle(br, quality=SEG).translate((Cu, 0)),
                                       CrossSection.square((1.0, 2 * br)).translate((Fw - 1.0, -br))])
        fh = a.flange_h
        boss = slab(col, -fh, 0.0) + slab(CrossSection.circle(br, quality=SEG).translate((Cu, 0)), -0.5, self.vP0)
        drop = Cu + br + 1.0
        gus = Manifold.batch_hull([slab(col, -fh - 0.01, -fh),
                                   slab(CrossSection.square((1.0, 2 * br)).translate((-1.0, -br)), -fh - drop, -fh - drop + 0.01)])
        boss = (boss + gus) ^ box(-1, -10, -Hh, Cu + 10, 10, self.vP0)
        pilot = Manifold.cylinder(11, a.screw_pilot_r, quality=SEG).translate((Cu, 0, self.vP0 - 10))
        return boss - pilot

    def slot_local(self):
        """Cut in the lid flange: the arm's swept path, plus the detent groove."""
        a, Fw = self.a, self.Fw
        Cu = Fw + 4.5
        arm = box(Fw - 2.3, -3.3, self.vS, Fw + 1.0, 3.3, self.vP0 + a.lever_t + 0.4)
        sweep = union([spin_z(arm, Cu, 0, -ang) for ang in range(0, 104, 4)])
        groove = along_x(CrossSection([[(0.6, self.vS + 0.01), (1.6, self.vS - a.detent - 0.05), (2.6, self.vS + 0.01)]]),
                         Fw - 2.6, Fw + 0.1)
        return sweep + groove

    def sealed_latch(self):
        sites = self.latch_sites()
        bosses = union([self.place(self.boss_local(), s) for s in sites])
        slots = union([self.place(self.slot_local(), s) for s in sites])
        levers = [self.place(self.lever_local(), s) for s in sites]
        return bosses, slots, levers

    # ---- printed hinge rod (pinned mode)
    def pin_local(self):
        """Printed hinge rod on the y axis (x = z = 0), head at the -y end, a
        groove for the snap clip at the +y end. Flat underside so it prints
        lying down, which puts its layers along its length."""
        a = self.a
        r, y0, y1, e = a.pin_d / 2, a.hinge_inset, self.Li - a.hinge_inset, a.end_gap
        floor = CrossSection.square((40, 40)).translate((-20, -(r - a.pin_flat)))
        g0, g1 = y1 + e, y1 + e + a.clip_t + 0.3          # groove
        rod = along_y(CrossSection.circle(r, quality=SEG) ^ floor, y0 - e, g1 + 1.0)
        head = along_y(CrossSection.circle(a.head_r, quality=SEG) ^ floor, y0 - e - a.head_t, y0 - e)
        neck = along_y(CrossSection.circle(r + 1, quality=SEG) - CrossSection.circle(self.neck_r, quality=SEG), g0, g1)
        return (rod + head) - neck

    def clip_local(self):
        """Snap clip, drawn in the (x, z) plane at y = 0, opening toward -z."""
        a = self.a
        ring = CrossSection.circle(a.head_r, quality=SEG) - CrossSection.circle(self.neck_r + 0.1, quality=SEG)
        mouth = self.neck_r - a.clip_snap                 # half-width of the opening
        ring = ring - CrossSection.square((2 * mouth, a.head_r + 1)).translate((-mouth, -a.head_r - 1))
        return ring

    def pin_assembled(self):
        """Rod and clip where they sit in the closed case (base frame)."""
        a = self.a
        clip = along_y(self.clip_local(), self.Li - a.hinge_inset + a.end_gap + 0.15,
                       self.Li - a.hinge_inset + a.end_gap + 0.15 + a.clip_t)
        return (self.pin_local() + clip).translate((self.ax, 0, 0))

    def pin_print(self):
        """Rod lying flat along x, plus two clips (one spare), ready for the bed."""
        rod = self.pin_local().transform([[0, 1, 0, 0], [-1, 0, 0, 0], [0, 0, 1, 0]])   # y -> x
        rod = rod.translate((0, 0, -rod.bounding_box()[2]))
        lo = rod.bounding_box()
        rod = rod.translate((-lo[0], -lo[1], 0))
        w = rod.bounding_box()[4] + 3
        clip = Manifold.extrude(self.clip_local(), self.a.clip_t)
        clip = clip.translate((-clip.bounding_box()[0], -clip.bounding_box()[1], 0))
        return union([rod, clip.translate((0, w, 0)), clip.translate((2 * self.a.head_r + 3, w, 0))])

    def levers_print(self):
        """All levers laid flat, upside down (ridge and ramp on top)."""
        parts = []
        for i in range(len(self.latch_sites())):
            m = self.lever_local().rotate((180, 0, 0))
            lo = m.bounding_box()
            parts.append(m.translate((-lo[0] + i * 18.0, -lo[1], -lo[2])))
        return union(parts)

    def gasket_tpu(self):
        """Printed TPU ring for the groove: hollow, so it squashes more easily."""
        d, gm = self.a.cord_d, self.g_mid
        hw = (self.Gw - 0.4) / 2
        ring = slab(self.off(gm + hw) - self.off(gm - hw), 0, d)
        chan = slab(self.off(gm + 0.6) - self.off(gm - 0.6), 0.8, d - 0.8)
        return ring - chan

    def cord_length(self):
        gm, r = self.g_mid, self.ri + self.g_mid
        return 2 * (self.Wi + self.Li + 4 * gm) - (8 - 2 * math.pi) * r

    # ---- assembly
    def build(self, mode):
        base, lid = self.shells()
        bk, lk = self.hinge(mode)
        if self.sealed:
            bosses, slots, self.levers = self.sealed_latch()
            return (base + bk + bosses) - self.groove_cut, (lid + lk) - slots
        bl, ll = self.snap_latch()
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
    base, books fit, levers clear of both halves when closed."""
    problems = []
    if mode == "inplace":
        parts = (base + case.open_lid(lid, 180)).decompose()
        if len(parts) != 2:
            problems.append(f"open print is {len(parts)} bodies, expected 2 (parts fused)")
    if case.sealed:
        swing_base = base
    else:
        bl, _ = case.snap_latch()          # the bump is meant to snap past the tab
        swing_base = base - bl
    if mode == "pinned":
        pin = case.pin_assembled()
        if (pin ^ base).volume() > 0.01:
            problems.append(f"hinge rod or clip hits the base ({(pin ^ base).volume():.2f} mm3)")
        swing_base = swing_base + pin
    worst = 0.0
    for deg in range(0, 181, 5):
        worst = max(worst, (swing_base ^ case.open_lid(lid, deg)).volume())
    if worst > 0.5:
        problems.append(f"lid hits base while swinging (overlap {worst:.2f} mm3)")
    bk = case.books()
    if (bk ^ base).volume() > 0.01 or (bk ^ lid).volume() > 0.01:
        problems.append("books intersect the case")
    msg = f"    check: lid swings 0-180 deg clear (worst overlap {worst:.3f} mm3), books fit"
    if case.sealed:
        # levers are posed for the latched lid, which rides zc above the rim
        lid_up = lid.translate((0, 0, case.zc))
        ov = max(max((lv ^ lid_up).volume(), (lv ^ base).volume()) for lv in case.levers)
        if ov > 0.05:
            problems.append(f"a lever hits the case when closed (overlap {ov:.2f} mm3)")
        msg += f", levers clear (worst {ov:.3f} mm3)"
    log(msg)
    return problems


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--width", type=float, required=True, help="book width (spine to fore-edge)")
    p.add_argument("--height", type=float, required=True, help="book height (head to foot)")
    p.add_argument("--thickness", type=float, required=True, help="one book's thickness")
    p.add_argument("--units", choices=["mm", "in"], default="mm", help="units of the three book sizes")
    p.add_argument("--counts", default="1,2,3,4,5", help="comma list of book counts")
    p.add_argument("--mode", choices=["inplace", "pinned", "both"], default="inplace")
    p.add_argument("--sealed", action="store_true", help="gasket, tongue and four turn-lock levers (forces pinned hinge)")
    p.add_argument("--gasket", choices=["cord", "tpu"], default="cord", help="sealed: silicone cord (buy) or a printed TPU ring")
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
    g.add_argument("--lip-h", dest="lip_h", type=float, default=2.0, help="unsealed: height of the lap lip at the seam")
    g.add_argument("--lip-clear", dest="lip_clear", type=float, default=0.25)
    g = p.add_argument_group("hinge (mm)")
    g.add_argument("--knuckle-r", dest="knuckle_r", type=float, default=5.5, help="knuckle radius (11 mm across)")
    g.add_argument("--knuckle-gap", dest="knuckle_gap", type=float, default=0.5, help="gap between knuckles and to the other half's wall")
    g.add_argument("--hinge-inset", dest="hinge_inset", type=float, default=3.0)
    g.add_argument("--pin-d", dest="pin_d", type=float, default=5.0, help="hinge pin diameter (printed in both modes)")
    g.add_argument("--pin-tip", dest="pin_tip", type=float, default=0.25, help="inplace: how far the printed pin's point reaches past its circle")
    g.add_argument("--pin-clear", dest="pin_clear", type=float, default=0.35, help="inplace: gap round the printed pin: raise if the hinge fuses")
    g.add_argument("--roof", type=float, default=0.6, help="how far a hole's pointed roof reaches past its circle")
    g.add_argument("--pin-r-base", dest="pin_r_base", type=float, default=2.65, help="pinned: hole radius in base knuckles (snug on the rod)")
    g.add_argument("--pin-r-lid", dest="pin_r_lid", type=float, default=2.85, help="pinned: hole radius in lid knuckles (turns freely)")
    g.add_argument("--pin-flat", dest="pin_flat", type=float, default=0.4, help="pinned: flat on the printed rod's underside so it lies on the bed")
    g.add_argument("--head-r", dest="head_r", type=float, default=5.0, help="pinned: radius of the rod's head and of the clip")
    g.add_argument("--head-t", dest="head_t", type=float, default=2.0, help="pinned: thickness of the rod's head")
    g.add_argument("--clip-t", dest="clip_t", type=float, default=1.6, help="pinned: thickness of the snap clip")
    g.add_argument("--clip-snap", dest="clip_snap", type=float, default=0.25, help="pinned: how much narrower the clip's mouth is than the groove (each side)")
    g.add_argument("--end-gap", dest="end_gap", type=float, default=0.3, help="pinned: gap between the head or clip and the end knuckle")
    g = p.add_argument_group("snap latch, unsealed (mm)")
    g.add_argument("--tab-t", dest="tab_t", type=float, default=1.8, help="tab thickness")
    g.add_argument("--tab-w", dest="tab_w", type=float, default=24.0)
    g.add_argument("--tab-window-w", dest="tab_window_w", type=float, default=16.0)
    g.add_argument("--tab-gap", dest="tab_gap", type=float, default=0.4, help="gap between tab and wall")
    g.add_argument("--tab-flex", dest="tab_flex", type=float, default=16.0, help="springy length of the tab above the seam (max)")
    g.add_argument("--engage", type=float, default=1.0, help="how far the bump reaches into the window")
    g = p.add_argument_group("sealed (mm)")
    g.add_argument("--cord-d", dest="cord_d", type=float, default=2.62, help="gasket cord diameter (0.103 in = 2.62 mm)")
    g.add_argument("--compress", type=float, default=0.20, help="gasket squeeze when latched, fraction of cord diameter")
    g.add_argument("--groove-w-factor", dest="groove_w_factor", type=float, default=1.3, help="groove width / cord diameter")
    g.add_argument("--tongue-h", dest="tongue_h", type=float, default=1.5)
    g.add_argument("--tongue-clear", dest="tongue_clear", type=float, default=0.4, help="gap each side of the tongue in the groove")
    g.add_argument("--flange", type=float, default=4.4, help="rim flange width beyond the wall")
    g.add_argument("--flange-h", dest="flange_h", type=float, default=4.8, help="base flange height below the seam")
    g.add_argument("--flange-h-lid", dest="flange_h_lid", type=float, default=5.5, help="lid flange height above the seam")
    g.add_argument("--lever-t", dest="lever_t", type=float, default=4.0, help="lever plate thickness")
    g.add_argument("--lever-len", dest="lever_len", type=float, default=20.0, help="lever handle length")
    g.add_argument("--detent", type=float, default=0.3, help="height of the click ridge under the lever arm")
    g.add_argument("--screw-pilot-r", dest="screw_pilot_r", type=float, default=1.3, help="M3 pilot hole radius in the boss")
    g.add_argument("--screw-clear-r", dest="screw_clear_r", type=float, default=1.7, help="M3 clearance hole radius in the lever")
    a = p.parse_args(argv)
    k = 25.4 if a.units == "in" else 1.0
    a.book_w, a.book_h, a.book_t = a.width * k, a.height * k, a.thickness * k
    return a


def main():
    a = parse_args()
    counts = [int(c) for c in a.counts.split(",") if c.strip()]
    modes = ["inplace", "pinned"] if a.mode == "both" else [a.mode]
    if a.sealed and modes != ["pinned"]:
        print("note: --sealed uses the pinned hinge (the print-in-place pin has too much play to hold a gasket)")
        modes = ["pinned"]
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
            tag = f"{a.name}-case-{n}book" + ("-sealed" if case.sealed else "")
            B = case.back
            log(f"  {n} book(s), {mode}{' sealed' if case.sealed else ''}: inside {case.Wi:.1f} x {case.Li:.1f} x {case.Di:.1f} mm, "
                f"closed outside {case.Wi + 2 * B:.1f} x {case.Li + 2 * B:.1f} x {2 * case.Hh:.1f} mm (rim)")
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
                log(f"    -> {tag}-base.stl {tb.extents.round(0)}  {tag}-lid.stl {tl.extents.round(0)}  "
                    f"~{(tb.volume + tl.volume) / 1000 * 1.24:.0f} g PLA if solid")
                tp = save(to_bed(case.pin_print()), os.path.join(a.out, f"{tag}-pin.stl"))
                log(f"    -> {tag}-pin.stl (printed {a.pin_d:g} mm hinge rod + 2 clips, {tp.extents.round(0)})")
            if case.sealed:
                tv = save(to_bed(case.levers_print()), os.path.join(a.out, f"{tag}-levers.stl"))
                log(f"    -> {tag}-levers.stl ({len(case.latch_sites())} levers, {tv.extents.round(0)}); "
                    f"{len(case.latch_sites())} x M3x10 pan-head screws")
                if a.gasket == "tpu":
                    tg = save(case.gasket_tpu(), os.path.join(a.out, f"{tag}-gasket-tpu.stl"))
                    log(f"    -> {tag}-gasket-tpu.stl ({tg.extents.round(0)})")
                else:
                    log(f"       gasket: {a.cord_d:g} mm silicone cord, {case.cord_length():.0f} mm "
                        f"({case.cord_length() / 304.8:.2f} ft) per case")
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
