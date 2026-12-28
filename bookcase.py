#!/usr/bin/env python3
"""Generate 3D-printable clamshell cases for 1..N paperbacks of a given size.

Each case is a box with a hinge on one long side and latches on the others.
The books lie flat inside. The case splits at half its height, and each half
prints on its back (outer face on the bed), with supports touching the
build plate only.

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
  Both: ribs tie each knuckle to the floor or top panel (--rib-t).

Closures:
  default  three snap tabs: the middle of the front and of each end. Light,
           quick, not sealed.
  --sealed splash-proof: a silicone cord (or printed soft TPU) gasket in a groove
           round the rim and a tongue on the lid that presses into it. Latch
           straps, hinged on the lid's top edge and printed with it (lying
           flat, folded out), pull the lid down onto the gasket. Swing a
           strap down: its hook slides under the base rim, a ramp pulls the
           lid down, and a ridge clicks into a groove so it can't shake open.
           No screws, in either mode.
           --straps 4  two on the front, one on each end: the surest seal.
           --straps 3  three on the front: the lid prints shorter by the two
                       end straps (each as long as the case half is deep),
                       but the middle of each end is held only by the lid's
                       stiffness, so water-test it.
           --straps auto (default) four, or three if only that fits --bed.
           --twist     twist-on straps instead: four short straps that print on
                       their own, on their sides, and hang from a bar on the
                       lid just above the rim, so the lid stays the size of
                       the base however deep the case. The bar has flats and
                       the strap's end is a hook with a slot: hold the strap
                       straight out, drop the slot over the bar, swing it
                       down. It can't come off until it is straight out
                       again. Nothing flexes.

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


def lift_limit(hole, pin, sign):
    """How far `pin` can move along z (sign +1 up, -1 down) and stay inside
    `hole`, both (x, z) cross-sections that start concentric."""
    lo, hi = 0.0, 5.0
    for _ in range(40):
        mid = (lo + hi) / 2
        if (pin.translate((0, sign * mid)) - hole).area() < 1e-4:
            lo = mid
        else:
            hi = mid
    return lo


def union(parts):
    parts = [p for p in parts if p is not None]
    return Manifold.batch_boolean(parts, OpType.Add) if parts else None


# ---------------------------------------------------------------- design
class Case:
    def __init__(self, a, n, mode="pinned", straps=4, rim=None):
        self.a, self.n, self.mode = a, n, mode
        self.twist = a.sealed and a.twist                # twist-on straps, printed on their own
        self.n_straps = straps if a.sealed else 0      # sealed: latch straps, 4, 3 or 6
        w, f = a.wall, a.floor
        # interior: x across the book's width, y along its height, z = stack
        self.Wi = a.book_w + 2 * a.clear_xy
        self.Li = a.book_h + 2 * a.clear_xy
        self.Di = n * (a.book_t + a.per_book) + a.clear_z
        # outer half height (base and lid are the same height)
        self.Hh = max(self.Di / 2 + f, 13.0)
        self.sealed = a.sealed
        # rim flange, sealed only; rim: the whole rim (wall + flange), narrowed
        # by make_case when that is what gets the case onto --bed
        self.Fw = ((rim - w) if rim is not None else a.flange) if a.sealed else 0.0
        self.back = w + self.Fw                          # interior face to outer face at the rim
        self.ax = -self.back - (a.knuckle_r + a.knuckle_gap)   # hinge axis x (z = 0)
        self.ri = max(a.corner_r - w, 0.5)               # inside corner radius
        self.neck_r = a.pin_d / 2 - 0.8                  # printed rod: groove for the clip
        self.inset = a.hinge_inset
        # --carry: two strap loops on the hinge side, toward the middle, each
        # in a gap in the hinge between two base knuckles
        self.knuckles, self.windows = self.hinge_layout()
        if a.carry:
            self.carry_len = a.carry_w + 2 * a.carry_post
            self.carry_ys = [wa - a.carry_post for wa, _ in self.windows]
        # unsealed: the lid wall beside the lip's notch keeps at least 0.95 mm
        # (what a 2.4 mm wall leaves); thinner walls get a band outside the lid
        # at the seam to make it up
        self.band = 0.0 if a.sealed else max(0.0, round(0.95 - (w / 2 - a.lip_clear), 3))
        if a.sealed:
            d = a.cord_d
            self.zc = self.hinge_rise()                  # lid rides this high when latched
            self.Gw = a.groove_w_factor * d
            self.Gd = (a.tongue_h - self.zc) + d * (1 - a.compress)
            self.g_mid = self.back / 2                   # groove centre line, offset from interior
            self.strap_setup()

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
        if self.band > 0:
            bt, zb = self.band, a.lip_h + c
            band = slab(self.off(w + bt), 0, zb) + Manifold.batch_hull(
                [slab(self.off(w + bt), zb - 0.01, zb), slab(self.off(w), zb + bt, zb + bt + 0.01)])
            band = (band - slab(self.off(w - 0.01), -1, Hh)) ^ box(0, -w - bt - 1, 0, self.Wi + w + bt + 1, Li + w + bt + 1, Hh)
            lid = lid + band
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
    def knuckle_profile(self, owner, rib=False):
        """(x, z) section of one knuckle plus the web joining it to its wall.
        Base webs sit below the seam, lid webs above it, so neither crosses
        the other half's path when the lid swings. rib=True: the web runs
        all the way to the floor (base) or the top panel (lid), so a twist on
        the knuckle goes into the panel, not the thin wall; its sloping edge
        is steeper than 45 degrees whenever the half is deeper than the web."""
        a = self.a
        R, ax, Hh = a.knuckle_r, self.ax, self.Hh
        wall_x = -a.wall / 2                      # web runs into the middle of the wall
        h = (wall_x - ax) + R * math.sqrt(2)      # 45-degree tangent meets the wall here
        if rib:
            h = max(h, Hh)
        circle = CrossSection.circle(R, quality=SEG).translate((ax, 0))
        s = -1 if owner == "base" else 1
        seg = CrossSection.hull_points([(wall_x, 0), (wall_x + 0.01, 0),
                                        (wall_x, s * h), (wall_x + 0.01, s * h)])
        web = CrossSection.batch_hull([circle, seg])
        half = CrossSection.square((80, Hh)).translate((ax - 30, -Hh if owner == "base" else 0))
        return circle + (web ^ half)

    def hinge_layout(self):
        """Knuckles along the hinge, [(y from, y to, owner)], and the gaps
        left for the strap loops, [(y from, y to)]. Plain: 5 knuckles (3 on
        a short book), base and lid in turn. --carry: three groups of base,
        lid, base knuckles (one group of base each side of a lone base knuckle
        on a short book) with a gap for a loop between the groups, so each
        loop sits between two base knuckles, toward the middle."""
        a = self.a
        y0, y1 = self.inset, self.Li - self.inset
        g, L = a.knuckle_gap, y1 - y0

        def run(y, owners, s):
            out = []
            for o in owners:
                out.append((y, y + s, o))
                y += s + g
            return out, y - g
        if not a.carry:
            k = 5 if L > 100 else 3
            s = (L - (k - 1) * g) / k
            return run(y0, ["base", "lid"] * 2 + ["base"] if k == 5 else ["base", "lid", "base"], s)[0], []
        W, need = a.carry_w, a.carry_post + 2.0
        for end, mid in ((["base", "lid", "base"], ["base", "lid", "base"]),
                         (["lid", "base"], ["base"])):
            n = 2 * len(end) + len(mid)
            s = (L - 2 * W - (n - 3) * g) / n
            if s >= need:
                break
        else:
            raise SystemExit(f"--carry: the book is too short for strap loops and a hinge; it needs a height "
                             f"of at least {math.ceil(2 * W + 2 * g + 5 * need + 2 * self.inset - 2 * a.clear_xy)} mm "
                             f"(or a smaller --carry-w)")
        k1, ya = run(y0, end, s)
        k2, yb = run(ya + W, mid, s)
        k3, _ = run(yb + W, end[::-1], s)
        return k1 + k2 + k3, [(ya, ya + W), (yb, yb + W)]

    def rib_spots(self, ya, yb):
        """Start of each hinge rib along a knuckle from ya to yb: one flush
        with each end, more between so they're at most --rib-spacing apart."""
        t, L = self.a.rib_t, yb - ya
        if L <= 2 * t:
            return [ya]
        n = max(2, math.ceil((L - t) / self.a.rib_spacing) + 1)
        return [ya + i * (L - t) / (n - 1) for i in range(n)]

    def hinge(self, mode):
        a = self.a
        Li, ax = self.Li, self.ax
        y0, y1 = self.inset, Li - self.inset
        self.hinge_len = y1 - y0
        prof = {o: self.knuckle_profile(o) for o in ("base", "lid")}
        base_k = union([along_y(prof["base"], ya, yb) for ya, yb, o in self.knuckles if o == "base"])
        lid_k = union([along_y(prof["lid"], ya, yb) for ya, yb, o in self.knuckles if o == "lid"])
        if a.rib_t > 0:
            rib = {o: self.knuckle_profile(o, rib=True) for o in ("base", "lid")}
            ribs = {"base": [], "lid": []}
            for ya, yb, o in self.knuckles:
                ribs[o] += [along_y(rib[o], y, y + a.rib_t) for y in self.rib_spots(ya, yb)]
            base_k = union([base_k] + ribs["base"])
            lid_k = union([lid_k] + ribs["lid"])
        if a.carry:
            # each loop's solid ends are braces: the knuckle beside the gap,
            # out over the loop's bar just under it, and a 45 degree web down
            # the wall, so a strap's pull goes straight into the hinge
            br, p = self.carry_brace(), a.carry_post
            base_k = union([base_k] + [along_y(br, y, y + p) for wa, wb in self.windows for y in (wa - p, wb)])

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
    def snap_sites(self):
        """(x, y, outward normal angle, finger-pull size) of each snap tab, on
        the wall's outer face: the middle of the front and of each end. The
        end tabs' pull is smaller because it adds to the case's length. A book
        too narrow for a tab between the end wall's rounded corners gets the
        front tab only."""
        a, w, Wi, Li = self.a, self.a.wall, self.Wi, self.Li
        sites = [(Wi + w, Li / 2, 0, 1.5)]
        if Wi - 2 * self.ri >= a.tab_w:
            sites += [(Wi / 2, Li + w, 90, a.end_tab_pull), (Wi / 2, -w, -90, a.end_tab_pull)]
        return sites

    def snap_local(self, pull):
        """One snap latch in a local frame: the wall's outer face is x = 0,
        the tab is centred on y = 0. Lid: a springy tab hanging over the wall
        with a window in it, and a finger pull on its tip. Base: a wedge bump
        that snaps into the window."""
        a, Hh = self.a, self.Hh
        tg, tt, tw, ww = a.tab_gap + self.band, a.tab_t, a.tab_w, a.tab_window_w   # tab clears the seam band
        c0, wh, bh = 2.0, 3.6, 4.0                      # solid, window, bar heights
        z_bot = -(c0 + wh + bh)
        z_top = min(Hh, a.tab_flex + c0 + wh)           # tab root (top of the tab)
        x0, x1 = tg, tg + tt

        tab = box(x0, -tw / 2, z_bot, x1, tw / 2, z_top)
        tab = tab - box(x0 - 1, -ww / 2, -c0 - wh, x1 + 1, ww / 2, -c0)
        if pull > 0:
            lip = CrossSection.hull_points([(x1 - 0.01, z_bot), (x1 + pull, z_bot), (x1 - 0.01, z_bot + pull)])
            tab = tab + along_y(lip, -tw / 2, tw / 2)
        root = box(-0.6, -tw / 2, z_top - 3, x1, tw / 2, z_top)
        gus = CrossSection.hull_points([(-0.6, z_top), (x1, z_top), (-0.6, z_top + (x1 + 0.6))])
        root = root + along_y(gus, -tw / 2, tw / 2)
        root = root ^ box(-1, -tw, -Hh, x1 + 1, tw, Hh)
        lid_latch = tab + root

        bp, bw = tg + a.engage, ww - 1.0
        zb = -c0 - wh + 0.3
        bump = CrossSection.hull_points([(-0.6, zb), (bp, zb), (bp, zb + 0.4),
                                         (-0.6, zb + 0.4 + (bp + 0.6) * 2.0)])
        base_latch = along_y(bump, -bw / 2, bw / 2)
        return base_latch, lid_latch

    def snap_latch(self):
        """Snap latches on the front and both ends: (base bumps, lid tabs)."""
        bumps, tabs = [], []
        for x, y, ang, pull in self.snap_sites():
            b, t = self.snap_local(pull)
            bumps.append(self.place(b, (x, y, ang)))
            tabs.append(self.place(t, (x, y, ang)))
        return union(bumps), union(tabs)

    # ---- latch sites (sealed)
    def latch_sites(self):
        """(x, y, outward normal angle in degrees) of each latch strap, on the
        wall's outer face (not the flange face): four (two on the front, one
        on each end), three (all on the front, so the lid prints shorter) or
        six (two on the front and two on each end, each end's pair spaced
        like the front's, a quarter of the way in from each corner, so the
        corners by the hinge are held too)."""
        w, Wi, Li = self.a.wall, self.Wi, self.Li
        if self.n_straps == 3:
            e = strap3_end(self.a)
            return [(Wi + w, e, 0), (Wi + w, Li / 2, 0), (Wi + w, Li - e, 0)]
        front = [(Wi + w, Li * 0.25, 0), (Wi + w, Li * 0.75, 0)]
        if self.n_straps == 6:
            return front + [(Wi * f, y, ang) for y, ang in ((Li + w, 90), (-w, -90)) for f in (0.25, 0.75)]
        return front + [(Wi / 2, Li + w, 90), (Wi / 2, -w, -90)]

    def place(self, m, site):
        x, y, ang = site
        return m.rotate((0, 0, ang)).translate((x, y, 0))

    def hinge_rise(self):
        """How far the gasket can push the lid up at the hinge: the play
        between pin and holes, taken from their actual (pointed) shapes. The
        groove depth and the latches are set so the gasket is squeezed by
        --compress with the lid that high."""
        a, r = self.a, self.a.pin_d / 2
        if self.mode == "inplace":
            rh = r + a.pin_tip + a.pin_clear
            return lift_limit(teardrop(rh, -1, cap=rh + a.roof), teardrop(r, -1, cap=r + a.pin_tip), -1)
        rod = CrossSection.circle(r, quality=SEG)
        rb, rl = a.pin_r_base, a.pin_r_lid
        return (lift_limit(teardrop(rb, +1, cap=rb + a.roof), rod, +1)        # rod up in the base hole
                + lift_limit(teardrop(rl, -1, cap=rl + a.roof), rod, -1))     # lid up round the rod

    # ---- latch straps (sealed, both modes: they print with the lid)
    # Local frame: u outward from the wall's outer face, t along the wall,
    # z as in the lid's frame (closed, before the zc lift).
    # The strap hangs from a hinge at the lid's top edge, axis along t.
    def strap_setup(self):
        a, Fw = self.a, self.Fw
        kr, st = a.strap_kr, a.strap_t
        # hinge axis: the knuckle clears the lid wall by --strap-wall-gap and
        # the strap plate clears both flanges by at least 0.4 mm; the knuckle's
        # top is flush with the lid's top
        self.uH = max(kr + a.strap_wall_gap, Fw + 0.4 + st - kr)
        # built in: the knuckle's top flush with the lid's top, so a strap
        # folded out lies on the bed with it. Twist-on: just above the lid
        # flange, so the strap is short whatever the depth.
        self.zH = self.Hh - kr if not self.twist else min(self.Hh - kr, a.flange_h_lid + kr + 1.0)
        self.u_plate = self.uH + kr - st                  # strap plate's inner face
        self.z_ceil = -a.flange_h                         # underside of the base flange (world z)
        # the strap hangs (and pulls) at the bottom of its pin's play, so the
        # hook is raised by that much: with the lid zc up, the hook's flat top
        # touches the flange underside when latched
        self.s_play = self.strap_play()
        self.z_top = self.z_ceil - self.zc + self.s_play
        self.s_ramp = a.compress * a.cord_d + 0.2         # ramp at the hook's tip
        u_tip = 0.5
        self.u_tip = u_tip
        self.u_f0 = u_tip + self.s_ramp / math.tan(math.radians(a.strap_ramp_deg))
        # click ridge on the hook's top: 45-degree sides, a 0.4 mm flat top
        self.r_half = a.strap_detent + 0.2                # ridge half-width at its root
        self.u_rc = self.u_f0 + 0.4 + self.r_half         # ridge centre
        self.c_half = self.r_half + 0.3                   # the catch's V-notch: half-width at its mouth
        self.hook_room = self.u_rc + self.c_half + 0.3     # flange the hook needs under it
        if self.hook_room > Fw:
            raise SystemExit("latch strap: hook doesn't fit under the flange; raise --flange or --strap-ramp-deg")
        self.z_hb = self.z_top - self.s_ramp - 2.0        # hook's underside at the tip; it slopes down
        self.z_root = self.z_top - 4.0                    # to here at the strap, so the root is thick
        self.z_bot = self.z_root - a.strap_tab            # pull tab below the hook

    def strap_stub_cs(self):
        """(u, z) section of a strap's stub pin, closed pose, centred on its
        axis: its 45-degree point faces outward, which is down when the strap
        is folded out for printing."""
        a = self.a
        rp = a.strap_pin_d / 2
        return teardrop(rp, +1, cap=rp + a.pin_tip).rotate(-90)

    # twist-on straps: (u, z) sections centred on the strap's axis
    def twist_bar_cs(self):
        """The lid's bar: --twist-bar-d round, pointed toward the lid's top
        (down as the lid prints, so it bridges between the lugs without
        sagging), with vertical flats --twist-flat from its axis."""
        a = self.a
        rb, f = a.twist_bar_d / 2, a.twist_flat
        return (teardrop(rb, +1, cap=rb + a.pin_tip)
                ^ CrossSection.square((2 * f, 4 * rb + 4)).translate((-f, -2 * rb - 2)))

    def twist_hole_cs(self):
        """The strap's hole round the bar, round so the bar turns in it."""
        a = self.a
        return CrossSection.circle(a.twist_bar_d / 2 + a.pin_tip + a.twist_clear, quality=SEG)

    def twist_mouth_cs(self):
        """The slot from the strap's hole out through its knuckle, toward the
        lid wall when closed (-u): straight out, it faces down, and the bar's
        flats pass it only then."""
        a = self.a
        hw = a.twist_flat + a.twist_clear
        return CrossSection.square((3 * a.strap_kr, 2 * hw)).translate((-3 * a.strap_kr, -hw))

    def strap_hole_cs(self):
        """(u, z) section of the hole in a lid knuckle that a stub turns in:
        round, big enough for the stub's point at any angle. No pointed roof:
        the knuckle is only --strap-lk long, so the hole's top bridges a few
        mm, and a roof would face the way the strap pulls, adding play."""
        a = self.a
        return CrossSection.circle(a.strap_pin_d / 2 + a.pin_tip + a.strap_pin_clear, quality=SEG)

    def strap_play(self):
        """How far a strap drops on its stubs, from centred to resting in the
        lid knuckles' holes: the gasket lifts the lid this much more before a
        latched strap takes the load."""
        if self.twist:      # the strap's hole drops round the lid's bar
            return lift_limit(self.twist_hole_cs(), self.twist_bar_cs(), +1)
        return lift_limit(self.strap_hole_cs(), self.strap_stub_cs(), -1)

    def strap_local(self):
        """One strap, closed, centred on its stubs. A stub pin sticks out of
        each side of its knuckle into a hole in the lid knuckle beside it: a
        short stub held at one end barely sags as it prints, where a pin
        bridging the strap's whole width would droop onto its hole. The stubs'
        points and the knuckle's flat face point the way they must when the
        strap is folded out 90 degrees for printing (point down, flat on the
        bed)."""
        a = self.a
        if self.twist:
            return self.twist_strap_local()
        kr, sw, uH, zH = a.strap_kr, a.strap_w / 2, self.uH, self.zH
        g, lk = a.strap_gap, a.strap_lk
        knuckle = (teardrop(kr, +1).rotate(-90) ^ CrossSection.square((2 * kr, 4 * kr)).translate((-kr, -2 * kr)))
        strap = along_y(knuckle.translate((uH, zH)), -sw, sw)
        strap = strap + box(self.u_plate, -sw, self.z_bot, uH + kr, sw, zH)
        d, zt, s = a.strap_detent, self.z_top, self.s_ramp
        r0, r1 = self.u_rc - self.r_half, self.u_rc + self.r_half
        hook = CrossSection([[(self.u_tip, self.z_hb), (self.u_plate + 0.01, self.z_root), (self.u_plate + 0.01, zt),
                              (r1, zt), (r1 - d, zt + d), (r0 + d, zt + d), (r0, zt), (self.u_f0, zt),
                              (self.u_tip, zt - s)]])
        strap = strap + along_y(hook, -sw, sw)
        strap = strap + along_y(self.strap_stub_cs().translate((uH, zH)), -sw - g - lk, sw + g + lk)
        # 45-degree bevel on the long edges of the face that lies on the bed,
        # so the first layer (squashed wider than the rest) can't weld the
        # strap to the lid knuckles beside it
        c, uo = a.bed_chamfer, uH + kr
        if c > 0:
            for sg in (1, -1):
                tri = CrossSection.hull_points([(uo - c - 1, sg * (sw + 1)), (uo + 1, sg * (sw + 1)),
                                                (uo + 1, sg * (sw - c - 1))])
                strap = strap - slab(tri, self.z_bot - 1, self.Hh + 1)
        return strap

    def strap_profile(self, knuckle):
        """(u, z) outline of a strap, closed: the knuckle, the plate down to
        the pull tab, the hook with its ramp and click ridge."""
        a = self.a
        kr, uH, zH = a.strap_kr, self.uH, self.zH
        d, zt, s = a.strap_detent, self.z_top, self.s_ramp
        r0, r1 = self.u_rc - self.r_half, self.u_rc + self.r_half
        hook = CrossSection([[(self.u_tip, self.z_hb), (self.u_plate + 0.01, self.z_root), (self.u_plate + 0.01, zt),
                              (r1, zt), (r1 - d, zt + d), (r0 + d, zt + d), (r0, zt), (self.u_f0, zt),
                              (self.u_tip, zt - s)]])
        plate = CrossSection.square((uH + kr - self.u_plate, zH - self.z_bot)).translate((self.u_plate, self.z_bot))
        return knuckle.translate((uH, zH)) + plate + hook

    def twist_strap_local(self):
        """A twist-on strap, closed, centred on the lid's bar: the strap's
        outline, its knuckle a round hook (hole and slot) over the bar. It
        prints on its side, so the outline is drawn exactly by each layer."""
        a = self.a
        prof = self.strap_profile(CrossSection.circle(a.strap_kr, quality=SEG))
        cut = (self.twist_hole_cs() + self.twist_mouth_cs()).translate((self.uH, self.zH))
        return along_y(prof - cut, -a.strap_w / 2, a.strap_w / 2)

    def strap_knuckles_local(self):
        """Lid knuckles either side of the strap, with the holes the strap's
        stubs turn in. Each knuckle's web runs down the lid wall to the
        flange, to spread a twist on it into the wall; its edges on the bed
        are bevelled beside the strap."""
        a, w = self.a, self.a.wall
        kr, sw, g, lk, uH, zH, Hh = a.strap_kr, a.strap_w / 2, a.strap_gap, a.strap_lk, self.uH, self.zH, self.Hh
        td = teardrop(kr, +1).translate((uH, zH))
        z0 = min(zH - kr, a.flange_h_lid)
        if self.twist:
            # low lug, printed upside down with the lid: its web runs up the
            # wall far enough that its underside is 45 degrees or steeper
            zt = min(Hh, zH + kr * math.sqrt(2) + uH + w / 2 + 1.0)
            seg = CrossSection.square((0.01, zt - z0)).translate((-w / 2, z0))
            prof = CrossSection.batch_hull([td, seg]) ^ CrossSection.square((40, Hh + 40)).translate((-20, -40))
        else:
            seg = CrossSection.square((0.01, Hh - z0)).translate((-w / 2, z0))
            prof = CrossSection.batch_hull([td, seg]) ^ CrossSection.square((40, 40)).translate((-20, Hh - 40))
        ks = union([along_y(prof, sw + g, sw + g + lk), along_y(prof, -sw - g - lk, -sw - g)])
        c = a.bed_chamfer
        if c > 0:
            for sg in (1, -1):
                tri = CrossSection.hull_points([(sg * (sw + g - 1), Hh - c - 1), (sg * (sw + g - 1), Hh + 1),
                                                (sg * (sw + g + c + 1), Hh + 1)])
                ks = ks - along_x(tri, 0, uH + kr + 1)
        if self.twist:
            # lugs either side, joined by the bar the strap hooks over
            return ks + along_y(self.twist_bar_cs().translate((uH, zH)), -sw - g - lk / 2, sw + g + lk / 2)
        return ks - along_y(self.strap_hole_cs().translate((uH, zH)), -sw - g - lk - 1, sw + g + lk + 1)

    def strap_lid_cut_local(self):
        """Room in the lid's flange chamfer for the strap's knuckle to turn,
        centred or resting down on its stubs, and the stubs' holes through
        whatever of the lid they pass (the flange, where it reaches that
        high)."""
        a = self.a
        kr, sw, g, lk = a.strap_kr, a.strap_w / 2, a.strap_gap, a.strap_lk
        c0 = CrossSection.circle(kr + g, quality=SEG).translate((self.uH, self.zH))
        room = along_y(CrossSection.batch_hull([c0, c0.translate((0, -self.s_play))]), -sw - g, sw + g)
        room = room ^ box(0, -sw - 2, -1, self.uH + kr + 2, sw + 2, self.Hh + 2)
        if self.twist:
            return room
        return room + along_y(self.strap_hole_cs().translate((self.uH, self.zH)), -sw - g - lk - 1, sw + g + lk + 1)

    def strap_base_cut_local(self):
        """Under the base flange at a strap: the chamfer is cut away so the
        hook fits under a flat ledge (it prints as a bridge between the
        chamfer either side), with the catch in it: a 45-degree V-notch
        (--strap-catch deep) that the hook's ridge drops into. A V has no
        flat top to bridge, so it prints as cut instead of sagging shut."""
        a, Fw = self.a, self.Fw
        hw = a.strap_w / 2 + 0.8
        zc_ = self.z_ceil
        room = box(0, -hw, zc_ - Fw - 1.5, Fw + 1, hw, zc_)
        m = self.c_half
        dd = min(a.strap_catch, m - 0.05)
        groove = CrossSection([[(self.u_rc - m, zc_ - 0.01), (self.u_rc + m, zc_ - 0.01),
                                (self.u_rc + m - dd, zc_ + dd), (self.u_rc - m + dd, zc_ + dd)]])
        return room + along_y(groove, -hw, hw)

    def strap_pose(self, m, deg):
        """Swing a local strap open by `deg` (0 closed, 90 folded out flat)."""
        return m.translate((-self.uH, 0, -self.zH)).rotate((0, -deg, 0)).translate((self.uH, 0, self.zH))

    def straps(self, deg):
        return [self.place(self.strap_pose(self.strap_local(), deg), s) for s in self.latch_sites()]

    def strap_latch(self):
        sites = self.latch_sites()
        return (union([self.place(self.strap_base_cut_local(), s) for s in sites]),
                union([self.place(self.strap_lid_cut_local(), s) for s in sites]),
                union([self.place(self.strap_knuckles_local(), s) for s in sites]))

    # ---- printed hinge rod (pinned mode)
    def pin_local(self):
        """Printed hinge rod on the y axis (x = z = 0), head at the -y end, a
        groove for the snap clip at the +y end. Flat underside so it prints
        lying down, which puts its layers along its length."""
        a = self.a
        r, y0, y1, e = a.pin_d / 2, self.inset, self.Li - self.inset, a.end_gap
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
        clip = along_y(self.clip_local(), self.Li - self.inset + a.end_gap + 0.15,
                       self.Li - self.inset + a.end_gap + 0.15 + a.clip_t)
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

    def gasket_tpu(self):
        """Printed TPU gasket for the groove: a flat strip on the groove's
        floor and, standing on it, a thin lip leaning outward that the
        tongue bends over as the lid shuts. TPU is several times stiffer than
        soft silicone, so a solid or hollow ring squashed as far as the cord
        needs far more force than the straps give; a leaning lip bends
        instead, and pushes back about as hard as the cord.
        --tpu-base (strip), --tpu-lip (lip width, two 0.45 mm lines),
        --tpu-lean (how far the lip's top sits outward of its foot)."""
        a = self.a
        d, gm = a.cord_d, self.g_mid
        hw = (self.Gw - 0.4) / 2
        zb, t, run = a.tpu_base, a.tpu_lip / 2, a.tpu_lean
        base = slab(self.off(gm + hw) - self.off(gm - hw), 0, zb)
        u0 = -run / 2                         # lip centre at z = zb, outward of g_mid
        s = run / (d - zb)                    # outward per mm up

        def lean(o, z0, z1):                  # off(gm + u(z) + o) from z0 to z1, hulled
            return Manifold.batch_hull([slab(self.off(gm + u0 + s * (z - zb) + o), z, z + 0.01)
                                        for z in (z0, z1 - 0.01)])
        lip = lean(t, zb - 0.2, d) - lean(-t, zb - 0.7, d + 0.5)
        return base + lip

    def cord_length(self):
        gm, r = self.g_mid, self.ri + self.g_mid
        return 2 * (self.Wi + self.Li + 4 * gm) - (8 - 2 * math.pi) * r

    # ---- strap loops (--carry)
    def carry_t(self):
        """Loop thickness: --carry-t, kept 1 mm above the floor."""
        return min(self.a.carry_t, self.Hh - self.a.knuckle_r - 1.0)

    def carry_z(self):
        """(bottom, top) of a loop's bar: its top level with the bottom of
        the hinge knuckles, so the strap hangs the case from the hinge line
        and passes over the bar under the hinge rod."""
        top = -self.a.knuckle_r
        return top - self.carry_t(), top

    def carry_brace(self):
        """(x, z) section of a loop's brace: the knuckle, the loop's bar
        just under it, and a web down the wall whose underside slopes at 45
        degrees, so it prints without support; all one solid."""
        a, R, ax, Hh = self.a, self.a.knuckle_r, self.ax, self.Hh
        wall_x, x_out = -a.wall / 2, -self.back - a.carry_slot - a.carry_bar
        z0, z1 = self.carry_z()
        circle = CrossSection.circle(R, quality=SEG).translate((ax, 0))
        pts = CrossSection.hull_points([(wall_x, 0), (x_out, z1), (x_out, z0), (wall_x, z0 - (wall_x - x_out))])
        web = CrossSection.batch_hull([circle, pts])
        return circle + (web ^ CrossSection.square((80, Hh)).translate((ax - 30, -Hh)))

    def carry_slot_box(self, y0):
        """The slot of the loop that starts at y0 (base frame): beside the
        rim, --carry-w along the hinge, --carry-slot across."""
        a, B = self.a, self.back
        ys = y0 + a.carry_post
        r = min(1.5, a.carry_slot / 2 - 0.01)
        z0, z1 = self.carry_z()
        return slab(rrect(-B - a.carry_slot, ys, -B, ys + a.carry_w, r), z0 - 1, z1 + 1)

    def carry_lugs(self):
        """Two strap loops on the hinge side of the base, toward the middle,
        each in a gap in the hinge: a flat bar standing out from the hinge
        wall just under the knuckles, with a slot beside the rim. Its solid
        ends are braced into the base knuckles either side (carry_brace), so
        a strap's pull goes straight into the hinge; printed, the bar bridges
        from one brace to the other. 25 mm webbing threads through the slot
        and round the bar, under the hinge rod, or a bag strap's snap hook
        clips round the bar. Worn, the case hangs hinge up, so the lid hangs
        closed. The loop stays inside the knuckles' reach (no bigger bed),
        and nearer the hinge axis than the lid's back wall ever comes, so the
        lid swings clear of it."""
        a, B = self.a, self.back
        x_out = -B - a.carry_slot - a.carry_bar
        L = self.carry_len
        z0, z1 = self.carry_z()
        return union([slab(rrect(x_out, y0, -a.wall / 2, y0 + L, 2.0), z0, z1)
                      - self.carry_slot_box(y0) for y0 in self.carry_ys])

    # ---- assembly
    def front_rib_spots(self):
        """y of each front rib's middle: opposite each place two hinge
        knuckles meet, skipping any near a latch strap or snap tab and any
        on the rounded corners."""
        a, t = self.a, self.a.rib_t
        if a.front_rib_d <= 0:
            return []
        if self.sealed:
            sites, half = self.latch_sites(), a.strap_w / 2 + a.strap_gap + a.strap_lk + 2.0
        else:
            sites, half = self.snap_sites(), a.tab_w / 2 + 2.0
        latches = [y for x, y, ang, *_ in sites if ang == 0]
        ys = [(k1[1] + k2[0]) / 2 for k1, k2 in zip(self.knuckles, self.knuckles[1:])]
        return [y for y in ys
                if self.ri + t <= y <= self.Li - self.ri - t and all(abs(y - yl) > half + t / 2 for yl in latches)]

    def front_ribs(self):
        """Ribs on the front wall's outer face, base and lid, opposite where
        the hinge knuckles meet: the hinge's own ribs stiffen the back wall,
        these the front. Plain: --front-rib-d deep, each half's full height,
        so each prints standing on the bed. Sealed: they fill the space under
        the rim flange, flush with it, so the case gets no bigger."""
        a, w, Hh, x0, t = self.a, self.a.wall, self.Hh, self.Wi + self.a.wall / 2, self.a.rib_t
        ys = self.front_rib_spots()
        if not ys:
            return None, None
        if self.sealed:
            x1 = self.Wi + self.back
            zb, zl = (-Hh, -a.flange_h), (a.flange_h_lid, Hh)
        else:
            x1 = self.Wi + w + a.front_rib_d
            zb, zl = (-Hh, 0.0), (0.0, Hh)
        return (union([box(x0, y - t / 2, zb[0], x1, y + t / 2, zb[1]) for y in ys]),
                union([box(x0, y - t / 2, zl[0], x1, y + t / 2, zl[1]) for y in ys]))

    def build(self, mode):
        base, lid = self.shells()
        bk, lk = self.hinge(mode)
        if self.a.carry:
            base = base + self.carry_lugs()
        fb, fl = self.front_ribs()
        if fb is not None:
            base, lid = base + fb, lid + fl
        if self.sealed:
            bcut, lcut, sk = self.strap_latch()
            return (base + bk) - self.groove_cut - bcut, (lid - lcut) + lk + sk
        bl, ll = self.snap_latch()
        return base + bk + bl, lid + lk + ll

    def lid_print(self, lid):
        """The lid as it prints: sealed, with its straps folded out flat."""
        return lid + union(self.straps(90)) if self.sealed and not self.twist else lid

    def straps_print(self):
        """Twist-on straps laid out for the bed, each on its side (its width
        upright), so every layer draws the hook, slot and click ridge
        exactly and the strap's pull runs along its layers."""
        parts, x = [], 0.0
        for _ in self.latch_sites():
            m = self.strap_local().rotate((90, 0, 0))
            lo = m.bounding_box()
            m = m.translate((x - lo[0], -lo[1], -lo[2]))
            x += lo[3] - lo[0] + 4.0
            parts.append(m)
        return union(parts)

    def strap_sag(self, deg):
        """How far a strap, opened deg, hangs below centred on its pivot."""
        if self.twist:
            return lift_limit(self.twist_hole_cs().rotate(deg), self.twist_bar_cs(), +1)
        return self.s_play

    def open_lid(self, lid, deg):
        """Rotate the lid open by `deg` about the hinge axis (180 = flat)."""
        return lid.translate((-self.ax, 0, 0)).rotate((0, -deg, 0)).translate((self.ax, 0, 0))

    def books(self):
        a = self.a
        return box(a.clear_xy, a.clear_xy, -self.Di / 2 + a.clear_z / 2,
                   a.clear_xy + a.book_w, a.clear_xy + a.book_h,
                   -self.Di / 2 + a.clear_z / 2 + self.n * (a.book_t + a.per_book) - 0.001)


GAUGE_T = 1.2    # fit test pieces: 6 layers at 0.2 mm
BAND_WALL = 2.0  # the fit bands' wall


def fit_gauge(a):
    """Thin frame with the case's inside footprint: drop a book in to check
    its width and height."""
    Wi, Li = a.book_w + 2 * a.clear_xy, a.book_h + 2 * a.clear_xy
    outer = rrect(-3, -3, Wi + 3, Li + 3, 3)
    # the roundest inside corner of any case style (the thinnest wall, 1.2 mm):
    # a book that fits this gauge fits every style
    inner = rrect(0, 0, Wi, Li, max(a.corner_r - 1.2, 0.5))
    return slab(outer - inner, 0, GAUGE_T)


def fit_bands(a):
    """Two rings a book slides through, side by side: one the inside of a
    one-book case across its width (width x depth), one along its height
    (height x depth). Together they check the thickness too."""
    Wi, Li = a.book_w + 2 * a.clear_xy, a.book_h + 2 * a.clear_xy
    Di = a.book_t + a.per_book + a.clear_z
    w = BAND_WALL

    def ring(x, y0):
        return (rrect(-w, y0 - w, x + w, y0 + Di + w, 0.5 + w)
                - rrect(0, y0, x, y0 + Di, 0.5))
    return slab(ring(Li, 0) + ring(Wi, Di + 2 * w + 4), 0, GAUGE_T)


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


# Common printers: usable bed width x depth and build height, mm. From the
# makers' spec sheets: Bambu A1 mini 180 x 180 x 180; Creality Ender-3
# 220 x 220 x 250; Prusa MK4S 250 x 210 x 220; Bambu A1, P1S and X1 256 x 256
# x 256; Elegoo Neptune 3 Max 420 x 420 x 500. The two unnamed sizes are
# generic, as tall as they are wide.
BEDS = [
    (180, 180, 180, "Bambu A1 mini"),
    (220, 220, 250, "Ender 3"),
    (250, 210, 220, "Prusa MK4S"),
    (256, 256, 256, "Bambu A1, P1S, X1"),
    (300, 300, 300, ""),
    (350, 350, 350, ""),
    (420, 420, 500, "Neptune 3 Max"),
]
BED_MARGIN = 2.0      # kept clear each side for the skirt and bed clips


def fits_bed(m, bw, bd, bh=None, margin=BED_MARGIN):
    """True if the part fits a bw x bd bed at some rotation about z (whole
    degrees), with `margin` clear on every side, and, given a build height
    bh, is no taller than that as it lies on the bed."""
    if bh is not None:
        bb = m.bounding_box()
        if bb[5] - bb[2] > bh:
            return False
    hull = m.project().hull()
    for deg in range(0, 180):
        x0, y0, x1, y1 = hull.rotate(deg).bounds()
        if x1 - x0 <= bw - 2 * margin and y1 - y0 <= bd - 2 * margin:
            return True
    return False


def smallest_bed(m):
    """The smallest printer in BEDS (by bed area) the part fits, or None."""
    for bw, bd, bh, who in sorted(BEDS, key=lambda b: b[0] * b[1]):
        if fits_bed(m, bw, bd, bh):
            return bw, bd, bh, who
    return None


def need_bed(m, margin=BED_MARGIN):
    """The smallest printer the part needs, (width, depth, height) in whole
    mm, width the longer: its smallest footprint at any rotation about z
    (whole degrees), plus `margin` each side, and its height."""
    hull = m.project().hull()
    best = None
    for deg in range(0, 180):
        x0, y0, x1, y1 = hull.rotate(deg).bounds()
        w, d = x1 - x0, y1 - y0
        if best is None or w * d < best[0] * best[1] - 1e-9:
            best = (w, d)
    bb = m.bounding_box()
    w, d = (math.ceil(v + 2 * margin - 1e-6) for v in best)
    return max(w, d), min(w, d), math.ceil(bb[5] - bb[2] - 1e-6)


def bed_text(bed, need):
    if bed is None:
        return f"needs a {need[0]} x {need[1]} x {need[2]} printer, bigger than any listed"
    bw, bd, bh, who = bed
    return f"fits a {bw} x {bd} x {bh} printer or bigger" + (f" ({who})" if who else "")


def check(case, base, lid, mode, log):
    """Geometry checks: parts separate, lid swings 0..180 without hitting the
    base, books fit, latch straps clear and latching as designed."""
    problems = []
    straps = case.sealed
    if case.sealed and (case.back - case.Gw) / 2 < GROOVE_SIDE_MIN - 1e-6:
        problems.append(f"only {(case.back - case.Gw) / 2:.2f} mm of plastic each side of the gasket groove (want {GROOVE_SIDE_MIN})")
    lid_open = case.lid_print(lid)                    # straps folded out, as printed
    if straps and mode == "pinned" and not case.twist:
        k = len(lid_open.decompose())
        if k != 1 + len(case.latch_sites()):
            problems.append(f"lid print is {k} bodies, expected {1 + len(case.latch_sites())} (a strap fused)")
    if mode == "inplace":
        parts = (base + case.open_lid(lid_open, 180)).decompose()
        want = 2 + (len(case.latch_sites()) if straps and not case.twist else 0)
        if len(parts) != want:
            problems.append(f"open print is {len(parts)} bodies, expected {want} (parts fused)")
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
        worst = max(worst, (swing_base ^ case.open_lid(lid_open, deg)).volume())
    if worst > 0.5:
        problems.append(f"lid hits base while swinging (overlap {worst:.2f} mm3)")
    bk = case.books()
    if (bk ^ base).volume() > 0.01 or (bk ^ lid).volume() > 0.01:
        problems.append("books intersect the case")
    if case.a.carry:
        # the strap passes through the slot and folds round the bar: keep the
        # slot, and 2 mm above the loop over it, clear of everything
        z0, z1 = case.carry_z()
        room = union([case.carry_slot_box(y) for y in case.carry_ys])
        room = room ^ box(-500, -500, z0, 500, 500, z1 + 2.0)
        others = base + lid
        if mode == "pinned":
            others = others + case.pin_assembled()
        if (room ^ others).volume() > 0.01:
            problems.append(f"something blocks a strap loop's slot ({(room ^ others).volume():.2f} mm3)")
    msg = f"    check: lid swings 0-180 deg clear (worst overlap {worst:.3f} mm3), books fit"
    if straps:
        msg += "\n" + check_straps(case, base, lid, problems)
    if case.twist:
        msg += "\n" + check_twist(case, problems)
    log(msg)
    return problems


def check_twist(case, problems):
    """Twist-on straps: the bar passes the strap's slot only near straight
    out (90 degrees), never from latched to well past fully open; the
    straps print as separate bodies."""
    a = case.a
    bar, hw = case.twist_bar_cs(), a.twist_flat + a.twist_clear
    def width(deg):                     # the bar's width across the slot, strap opened deg
        b = bar.rotate(-deg).bounds()   # in the strap's frame the bar turns back by deg
        return b[3] - b[1]              # the slot runs along -u, so across it is z
    tight = min(width(d) for d in range(0, 61))
    if tight < 2 * hw + 0.3:
        problems.append(f"a twist-on strap can slip off its bar at up to 60 degrees open ({tight:.2f} mm bar, {2 * hw:.2f} mm slot)")
    if width(90) > 2 * hw - 0.2:
        problems.append(f"a twist-on strap's slot doesn't pass the bar when it is straight out ({width(90):.2f} mm, slot {2 * hw:.2f} mm)")
    k = len(case.straps_print().decompose())
    if k != len(case.latch_sites()):
        problems.append(f"the twist-on strap print is {k} bodies, expected {len(case.latch_sites())}")
    free_from = next((d for d in range(61, 91) if width(d) <= 2 * hw), None)
    return (f"           twist-on: bar {width(0):.2f} mm across the {2 * hw:.2f} mm slot latched, narrowest "
            f"{tight:.2f} mm up to 60 degrees; goes on from {free_from} degrees")


def check_straps(case, base, lid, problems):
    """Latch straps: clear of the case when latched; clear of their own lid
    through the whole swing; and the push-down needed while latching (how far
    the lid must be pressed below its resting height on the uncompressed
    gasket) rises to the squeeze, plus the click, and no more."""
    a = case.a
    zc, sq, sp = case.zc, a.compress * a.cord_d, case.s_play
    closed = case.straps(0)
    lid_up = lid.translate((0, 0, zc))
    # a latched strap rests sp down on its stubs
    ov = max(max((s.translate((0, 0, zc - sp)) ^ base).volume(), (s.translate((0, 0, zc - sp)) ^ lid_up).volume())
             for s in closed)
    if ov > 0.05:
        problems.append(f"a latch strap hits the case when latched (overlap {ov:.2f} mm3)")
    sw = 0.0
    for deg in range(0, 91, 5):     # centred (as printed) and resting on its stubs
        d = case.strap_sag(deg)
        sw = max(sw, max(max((s ^ lid).volume(), (s.translate((0, 0, -d)) ^ lid).volume())
                         for s in case.straps(deg)))
    if sw > 0.05:
        problems.append(f"a latch strap hits the lid while swinging (overlap {sw:.2f} mm3)")
    # push-down profile at the first (front) strap, on a crop of the base
    site = case.latch_sites()[0]
    x, y, _ = site
    crop = base ^ box(x - 2, y - 20, -case.Hh, x + 20, y + 20, case.Hh)
    local = case.strap_local()
    rest = zc + sq
    push, free = [], None
    for deg in range(0, 41):
        sm = case.place(case.strap_pose(local, deg), site)
        lo, hi = zc - 0.6, rest
        if (sm.translate((0, 0, hi - sp)) ^ crop).volume() < 0.005:
            p = 0.0
        else:
            for _ in range(16):
                mid = (lo + hi) / 2
                if (sm.translate((0, 0, mid - sp)) ^ crop).volume() < 0.005:
                    lo = mid
                else:
                    hi = mid
            p = rest - lo
        push.append(p)
        if p == 0.0 and free is None:
            free = deg
    peak = max(push)
    if abs(push[0] - sq) > 0.08:
        problems.append(f"latched strap squeezes the gasket {push[0]:.2f} mm, designed {sq:.2f} mm")
    if peak > sq + a.strap_detent + 0.15:
        problems.append(f"latching needs the lid pressed {peak:.2f} mm, more than squeeze + click")
    if free is None:
        problems.append("latch strap never clears the base rim within 40 degrees")
    return (f"           straps: play on the stubs {sp:.2f} mm; clear latched ({ov:.3f} mm3) and swinging ({sw:.3f} mm3); hook clears the rim "
            f"from {free} deg open; pressing needed {push[0]:.2f} mm latched, peak {peak:.2f} mm at the click")


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--width", type=float, required=True, help="book width (spine to fore-edge)")
    p.add_argument("--height", type=float, required=True, help="book height (head to foot)")
    p.add_argument("--thickness", type=float, required=True, help="one book's thickness")
    p.add_argument("--units", choices=["mm", "in"], default="mm", help="units of the three book sizes")
    p.add_argument("--counts", default="1,2,3,4,5", help="comma list of book counts")
    p.add_argument("--mode", choices=["inplace", "pinned", "both"], default="inplace")
    p.add_argument("--sealed", action="store_true", help="gasket, tongue and latch straps that print with the lid (no screws)")
    p.add_argument("--twist", action="store_true",
                   help="sealed: four twist-on latch straps that print on their own and hang just above the rim, "
                        "so the lid stays the size of the base (no screws)")
    p.add_argument("--straps", choices=["auto", "4", "3", "6"], default="auto",
                   help="sealed: 4 latch straps (front and ends), 3 (front only: the lid prints shorter, "
                        "the ends seal less surely), 6 (two on the front and two on each end: the corners by the "
                        "hinge are held too, the surest seal), or auto: 4, or 3 if only that fits --bed; either way "
                        "the rim narrows a little if that is what fits --bed")
    p.add_argument("--gasket", choices=["cord", "tpu"], default="cord", help="sealed: silicone cord (buy) or a printed gasket in soft TPU (85A): a thin lip that bends as the lid shuts")
    p.add_argument("--name", default="book", help="file name prefix")
    p.add_argument("--out", default="stl", help="output folder")
    p.add_argument("--no-check", action="store_true", help="skip the (slow) swing/fit checks")
    p.add_argument("--light", action="store_true",
                   help="thinner shell, same outside size and same hinges and latches: 1.2 mm panels, "
                        "1.2 mm sealed walls (1.6 unsealed); files get '-light' in their names")
    p.add_argument("--bed", type=lambda v: tuple(float(x) for x in v.lower().split("x")), default=None,
                   metavar="WxD[xH]", help="your printer's bed and, optionally, build height, e.g. 220x220x250: "
                                           "notes any file that won't fit it")
    p.add_argument("--carry", action="store_true",
                   help="add two strap loops on the hinge side, toward the middle, right under the hinge and braced into it, for a shoulder strap; "
                        "files get '-carry' in their names")
    p.add_argument("--material", choices=["petg", "pla"], default="petg",
                   help="sets the weight estimate and the default printed-hinge gap (PETG sticks to itself more)")
    g = p.add_argument_group("fit (mm)")
    g.add_argument("--clear-xy", dest="clear_xy", type=float, default=0.8, help="gap each side of the books, width and height (default 0.8)")
    g.add_argument("--per-book", dest="per_book", type=float, default=0.6, help="extra stack height per book for covers and bulge (default 0.6)")
    g.add_argument("--clear-z", dest="clear_z", type=float, default=1.0, help="extra stack height per case (default 1.0)")
    g = p.add_argument_group("shell (mm)")
    g.add_argument("--wall", type=float, default=None,
                   help="side wall thickness (default 1.6 sealed, where the rim flange stiffens the opening; "
                        "2.4 unsealed, where the lap lip is half the wall; --light: 1.2 / 1.6)")
    g.add_argument("--floor", type=float, default=None, help="base floor and lid top thickness (default 1.6, --light 1.2)")
    g.add_argument("--corner-r", dest="corner_r", type=float, default=3.0)
    g.add_argument("--lip-h", dest="lip_h", type=float, default=2.0, help="unsealed: height of the lap lip at the seam")
    g.add_argument("--lip-clear", dest="lip_clear", type=float, default=0.25)
    g = p.add_argument_group("hinge (mm)")
    g.add_argument("--knuckle-r", dest="knuckle_r", type=float, default=5.5, help="knuckle radius (11 mm across)")
    g.add_argument("--knuckle-gap", dest="knuckle_gap", type=float, default=0.5, help="gap between knuckles and to the other half's wall")
    g.add_argument("--hinge-inset", dest="hinge_inset", type=float, default=3.0)
    g.add_argument("--front-rib-d", dest="front_rib_d", type=float, default=1.2,
                   help="plain cases: how far the front wall's ribs stand out (sealed: flush with the rim; 0: no front ribs)")
    g.add_argument("--rib-t", dest="rib_t", type=float, default=2.4,
                   help="thickness of the ribs that tie each hinge knuckle to the floor or top panel (0: none)")
    g.add_argument("--rib-spacing", dest="rib_spacing", type=float, default=20.0,
                   help="most space between hinge ribs along a knuckle (one is flush with each end)")
    g.add_argument("--pin-d", dest="pin_d", type=float, default=5.0, help="hinge pin diameter (printed in both modes)")
    g.add_argument("--pin-tip", dest="pin_tip", type=float, default=0.25, help="inplace: how far the printed pin's point reaches past its circle")
    g.add_argument("--pin-clear", dest="pin_clear", type=float, default=None,
                   help="inplace: gap round a printed pin (default 0.45 PETG, 0.35 PLA): raise if a hinge fuses")
    g.add_argument("--roof", type=float, default=0.6, help="how far a hole's pointed roof reaches past its circle")
    g.add_argument("--pin-r-base", dest="pin_r_base", type=float, default=2.65, help="pinned: hole radius in base knuckles (snug on the rod)")
    g.add_argument("--pin-r-lid", dest="pin_r_lid", type=float, default=2.85, help="pinned: hole radius in lid knuckles (turns freely)")
    g.add_argument("--pin-flat", dest="pin_flat", type=float, default=0.4, help="pinned: flat on the printed rod's underside so it lies on the bed")
    g.add_argument("--head-r", dest="head_r", type=float, default=5.0, help="pinned: radius of the rod's head and of the clip")
    g.add_argument("--head-t", dest="head_t", type=float, default=2.0, help="pinned: thickness of the rod's head")
    g.add_argument("--clip-t", dest="clip_t", type=float, default=1.6, help="pinned: thickness of the snap clip")
    g.add_argument("--clip-snap", dest="clip_snap", type=float, default=0.25, help="pinned: how much narrower the clip's mouth is than the groove (each side)")
    g.add_argument("--end-gap", dest="end_gap", type=float, default=0.3, help="pinned: gap between the head or clip and the end knuckle")
    g = p.add_argument_group("strap loops, --carry (mm)")
    g.add_argument("--carry-w", dest="carry_w", type=float, default=26.0, help="slot length: the strap's width + 1 (25 mm webbing)")
    g.add_argument("--carry-slot", dest="carry_slot", type=float, default=5.0, help="slot width, for the strap or a snap hook")
    g.add_argument("--carry-bar", dest="carry_bar", type=float, default=5.0, help="width of the bar the strap wraps round")
    g.add_argument("--carry-t", dest="carry_t", type=float, default=6.0, help="loop bar thickness (kept 1 mm above the floor)")
    g.add_argument("--carry-post", dest="carry_post", type=float, default=5.0, help="solid length either end of the slot")
    g = p.add_argument_group("snap latch, unsealed (mm)")
    g.add_argument("--tab-t", dest="tab_t", type=float, default=1.8, help="tab thickness")
    g.add_argument("--tab-w", dest="tab_w", type=float, default=24.0)
    g.add_argument("--tab-window-w", dest="tab_window_w", type=float, default=16.0)
    g.add_argument("--tab-gap", dest="tab_gap", type=float, default=0.4, help="gap between tab and wall")
    g.add_argument("--tab-flex", dest="tab_flex", type=float, default=16.0, help="springy length of the tab above the seam (max)")
    g.add_argument("--engage", type=float, default=1.0, help="how far the bump reaches into the window")
    g.add_argument("--end-tab-pull", dest="end_tab_pull", type=float, default=0.8,
                   help="finger pull on the end tabs' tips (the front tab's is 1.5); "
                        "small because it adds to the case's length")
    g = p.add_argument_group("sealed (mm)")
    g.add_argument("--cord-d", dest="cord_d", type=float, default=2.62, help="gasket cord diameter (0.103 in = 2.62 mm)")
    g.add_argument("--compress", type=float, default=0.20, help="gasket squeeze when latched, fraction of cord diameter")
    g.add_argument("--tpu-base", dest="tpu_base", type=float, default=0.6, help="--gasket tpu: strip on the groove floor (3 layers of 0.2)")
    g.add_argument("--tpu-lip", dest="tpu_lip", type=float, default=0.9, help="--gasket tpu: lip width (two 0.45 mm lines)")
    g.add_argument("--tpu-lean", dest="tpu_lean", type=float, default=1.2, help="--gasket tpu: lip top this far outward of its foot (about 30 degrees)")
    g.add_argument("--groove-w-factor", dest="groove_w_factor", type=float, default=1.3, help="groove width / cord diameter")
    g.add_argument("--tongue-h", dest="tongue_h", type=float, default=1.5)
    g.add_argument("--tongue-clear", dest="tongue_clear", type=float, default=0.4, help="gap each side of the tongue in the groove")
    g.add_argument("--flange", type=float, default=None,
                   help="rim flange width beyond the wall (default: whatever makes the rim 6.0 mm with the wall, at least 4.4, "
                        "narrowed to fit --bed when needed; given, it is never narrowed)")
    g.add_argument("--flange-h", dest="flange_h", type=float, default=4.8, help="base flange height below the seam")
    g.add_argument("--flange-h-lid", dest="flange_h_lid", type=float, default=5.5, help="lid flange height above the seam")
    g = p.add_argument_group("sealed, latch straps (mm)")
    g.add_argument("--strap-w", dest="strap_w", type=float, default=14.0, help="strap width")
    g.add_argument("--strap-t", dest="strap_t", type=float, default=3.0, help="strap thickness")
    g.add_argument("--strap-kr", dest="strap_kr", type=float, default=4.0, help="strap hinge knuckle radius")
    g.add_argument("--strap-pin-d", dest="strap_pin_d", type=float, default=3.0, help="strap hinge pin diameter (printed with the lid)")
    g.add_argument("--strap-lk", dest="strap_lk", type=float, default=4.5, help="length of each lid knuckle beside a strap")
    g.add_argument("--strap-tab", dest="strap_tab", type=float, default=5.0, help="pull tab below the hook")
    g.add_argument("--strap-detent", dest="strap_detent", type=float, default=0.5, help="height of the click ridge on a strap's hook")
    g.add_argument("--strap-catch", dest="strap_catch", type=float, default=1.0, help="depth of the V-notch under the base rim that the ridge drops into")
    g.add_argument("--strap-ramp-deg", dest="strap_ramp_deg", type=float, default=30.0, help="slope of the ramp on the hook's tip")
    g.add_argument("--strap-gap", dest="strap_gap", type=float, default=0.8,
                   help="gap between a strap and the lid knuckles beside it (and round its knuckle)")
    g.add_argument("--strap-wall-gap", dest="strap_wall_gap", type=float, default=0.8,
                   help="gap between a strap's knuckle and the lid wall")
    g.add_argument("--strap-pin-clear", dest="strap_pin_clear", type=float, default=None,
                   help="gap round a strap's stub pins in their holes (default --pin-clear + 0.05)")
    g.add_argument("--twist-bar-d", dest="twist_bar_d", type=float, default=4.0,
                   help="twist-on straps: diameter of the lid's bar")
    g.add_argument("--twist-flat", dest="twist_flat", type=float, default=1.4,
                   help="twist-on straps: half the bar's thickness across its flats")
    g.add_argument("--twist-clear", dest="twist_clear", type=float, default=0.3,
                   help="twist-on straps: gap round the bar in the strap's hole, and each side of it in the slot")
    g.add_argument("--bed-chamfer", dest="bed_chamfer", type=float, default=0.6,
                   help="45-degree bevel on the bed-side edges either side of each strap gap, "
                        "so the squashed first layer can't weld a strap shut (0: none)")
    a = p.parse_args(argv)
    if a.bed is not None and len(a.bed) not in (2, 3):
        p.error("--bed takes width x depth, or width x depth x height, e.g. 220x220x250")
    k = 25.4 if a.units == "in" else 1.0
    a.book_w, a.book_h, a.book_t = a.width * k, a.height * k, a.thickness * k
    if a.wall is None:
        a.wall = (1.2 if a.sealed else 1.6) if a.light else (1.6 if a.sealed else 2.4)
    if a.floor is None:
        a.floor = 1.2 if a.light else 1.6
    a.flange_auto = a.flange is None                 # make_case may narrow it to fit --bed
    if a.flange is None:
        a.flange = max(4.4, 6.0 - a.wall)            # same rim, and outside size, whatever the wall
    if a.pin_clear is None:
        a.pin_clear = 0.45 if a.material == "petg" else 0.35
    if a.strap_pin_clear is None:
        a.strap_pin_clear = round(a.pin_clear + 0.05, 3)
    a.density = 1.27 if a.material == "petg" else 1.24      # g/cm3
    if a.twist and a.twist_flat + a.twist_clear >= a.twist_bar_d / 2 - 0.15:
        p.error("--twist-flat plus --twist-clear must leave the bar at least 0.15 mm wider than the slot each side")
    if a.sealed and a.straps == "3" and not strap3_fits(a):
        span = 2 * (a.strap_w / 2 + a.strap_gap + a.strap_lk + 1.0) + 1.0
        p.error(f"--straps 3: the book is too short for three latch straps on the front; it needs a height "
                f"of at least {math.ceil(2 * (strap3_end(a) + span) - 2 * a.clear_xy)} mm (or use --straps 4)")
    if a.sealed and a.straps == "6" and not strap6_fits(a):
        p.error(f"--straps 6: the book is too narrow for two latch straps on each end; it needs a width "
                f"of at least {math.ceil(strap6_min_w(a) - 2 * a.clear_xy)} mm (or use --straps 4)")
    return a


def strap3_end(a):
    """Three straps: how far the end ones sit from the inside ends, as near
    the corners as the lid knuckles and the straight wall allow (the nearer,
    the better the ends are held down)."""
    ri = max(a.corner_r - a.wall, 0.5)
    return ri + a.strap_w / 2 + a.strap_gap + a.strap_lk + 2.0


def strap3_fits(a):
    """Room on the front for three straps: each one's cut through the lid
    (strap, gaps and lid knuckles, +1 mm) clear of the next by 1 mm."""
    Li = a.book_h + 2 * a.clear_xy
    span = 2 * (a.strap_w / 2 + a.strap_gap + a.strap_lk + 1.0) + 1.0
    return Li / 2 - strap3_end(a) >= span


def strap6_min_w(a):
    """Six straps: the inside width that fits two on each end, a quarter of
    the way in from each corner: each as far from its corner as strap3_end()
    asks, and their cuts through the lid clear of each other by 1 mm."""
    span = 2 * (a.strap_w / 2 + a.strap_gap + a.strap_lk + 1.0) + 1.0
    return max(4 * strap3_end(a), 2 * span)


def strap6_fits(a):
    return a.book_w + 2 * a.clear_xy >= strap6_min_w(a)


GROOVE_SIDE_MIN = 1.0   # plastic each side of the gasket groove, at the narrowest rim


def rim_min(case):
    """The narrowest rim (wall + flange) a sealed case can have: the strap
    hook still fits under the flange and the gasket groove keeps
    GROOVE_SIDE_MIN of plastic each side. Rounded up to 0.1 mm."""
    need = max(case.Gw + 2 * GROOVE_SIDE_MIN, case.a.wall + case.hook_room)
    return math.ceil(need * 10 - 1e-6) / 10


def sized_parts(case, base, lid, mode):
    """The parts whose size grows with the rim: the one-piece print, or the
    base and the lid as printed."""
    return [print_part(case, base, lid, mode)] + ([base] if mode == "pinned" else [])


def case_fits(case, base, lid, mode, bed):
    """The case's rim-sized parts all fit the bed (the pin and the twist-on
    straps are far smaller)."""
    return all(fits_bed(m, *bed) for m in sized_parts(case, base, lid, mode))


def rim_cut_needed(case, base, lid, mode, bed):
    """How much narrower the rim must be, at least, for the parts to fit the
    bed: each part shrinks by 2 mm per mm of rim both ways, or more."""
    bw, bd = bed[0] - 2 * BED_MARGIN, bed[1] - 2 * BED_MARGIN
    need = 0.0
    for m in sized_parts(case, base, lid, mode):
        bb = m.bounding_box()
        sx, sy = bb[3] - bb[0], bb[4] - bb[1]
        need = max(need, min(max(0.0, (sx - bw) / 2, (sy - bd) / 2), max(0.0, (sy - bw) / 2, (sx - bd) / 2)))
    return need


def make_case(a, n, mode):
    """Build one case: (case, base, lid). Sealed with --straps auto and a
    --bed, the first that fits of: four latch straps; four with a narrower
    rim; three on the front (if the book is tall enough); three with a
    narrower rim. The rim narrows only as far as the bed needs, down to
    rim_min() and only when --flange is left to its default. Every size comes
    from this book and count, never a table."""
    case = Case(a, n, mode, straps=int(a.straps) if a.straps in ("3", "6") else 4)
    base, lid = case.build(mode)
    if not (case.sealed and a.bed) or case_fits(case, base, lid, mode, a.bed):
        return case, base, lid
    counts = [case.n_straps] + ([3] if a.straps == "auto" and strap3_fits(a) else [])
    for k in counts:
        if k == case.n_straps:
            c, b, l = case, base, lid
        else:
            c = Case(a, n, mode, straps=k)
            b, l = c.build(mode)
            if case_fits(c, b, l, mode, a.bed):
                return c, b, l
        if not a.flange_auto:
            continue
        # start at the narrowing that would just do, then 0.1 mm at a time
        need = rim_cut_needed(c, b, l, mode, a.bed)
        lo = rim_min(c)
        r = round(c.back - max(0.1, math.ceil(need * 10 - 1e-6) / 10), 1)
        while r >= lo - 1e-9:
            cn = Case(a, n, mode, straps=k, rim=r)
            bn, ln = cn.build(mode)
            if case_fits(cn, bn, ln, mode, a.bed):
                return cn, bn, ln
            r = round(r - 0.1, 1)
    return case, base, lid


def print_part(case, base, lid, mode):
    """The part whose size decides the bed: the one-piece print, or the
    two-piece lid with its straps folded out (it is never smaller than the
    base)."""
    if mode == "inplace":
        return base + case.open_lid(case.lid_print(lid), 180)
    return case.lid_print(lid).rotate((0, 180, 0))


def variant_name(a):
    return (("sealed" if a.sealed else "plain") + ("-twist" if a.sealed and a.twist else "")
            + ("-light" if a.light else "") + ("-carry" if a.carry else ""))


def generate(a, out_for, log=print):
    """Write every file for the counts and modes in `a`. out_for(mode) gives the
    folder for "inplace", "pinned" and "shared" (the fit gauge). Returns
    (records, failed): one record per file written, with its footprint, the
    smallest bed it fits and its weight if printed solid."""
    counts = [int(c) for c in a.counts.split(",") if c.strip()]
    modes = ["inplace", "pinned"] if a.mode == "both" else [a.mode]
    var = variant_name(a)
    records, written = [], set()

    def put(m, mode, fname, n, part, already_on_bed=False):
        d = out_for(mode)
        os.makedirs(d, exist_ok=True)
        path = os.path.join(d, fname)
        if path in written:                 # parts shared by every count go out once
            return None
        m = m if already_on_bed else to_bed(m)
        t = save(m, path)
        written.add(path)
        bed = smallest_bed(m)
        rec = dict(file=path, name=fname, variant=var, mode=mode, books=n, part=part,
                   size=[round(float(e), 1) for e in t.extents], bed=bed, need=list(need_bed(m)),
                   material="TPU" if part == "gasket-tpu" else a.material.upper(),
                   grams_solid=round(t.volume / 1000 * (1.21 if part == "gasket-tpu" else a.density)),
                   fits_your_bed=None if not a.bed else fits_bed(m, *a.bed))
        records.append(rec)
        return rec

    log(f"book {a.book_w:.2f} x {a.book_h:.2f} x {a.book_t:.2f} mm, {var}, {a.material.upper()}")
    gname = f"{a.name}-fit-gauge.stl"
    g = put(fit_gauge(a), "shared", gname, None, "fit-gauge")
    if g:
        log(f"  fit gauge -> {gname} ({g['size'][0]:.0f} x {g['size'][1]:.0f} mm)")
    bname = f"{a.name}-fit-bands.stl"
    fb = put(fit_bands(a), "shared", bname, None, "fit-bands")
    if fb:
        log(f"  fit bands -> {bname} ({fb['size'][0]:.0f} x {fb['size'][1]:.0f} mm)")

    failed = False
    for n in counts:
        for mode in modes:
            case, base, lid = make_case(a, n, mode)
            narrow = case.sealed and case.back < a.wall + a.flange - 1e-9
            tag = f"{a.name}-{n}book-{var}" + (f"-{case.n_straps}straps" if case.n_straps in (3, 6) else "") + (f"-rim{case.back:g}" if narrow else "")
            B = case.back
            log(f"  {n} book(s), {var}, {'one piece, print in place' if mode == 'inplace' else 'two piece'}: "
                f"inside {case.Wi:.1f} x {case.Li:.1f} x {case.Di:.1f} mm, "
                f"closed outside {case.Wi + 2 * B:.1f} x {case.Li + 2 * B:.1f} x {2 * case.Hh:.1f} mm (rim)")
            if not a.no_check:
                probs = check(case, base, lid, mode, log)
                for pr in probs:
                    log(f"    PROBLEM: {pr}")
                failed |= bool(probs)
            out = []
            if mode == "inplace":
                out.append(put(print_part(case, base, lid, mode), mode, f"{tag}-inplace.stl", n, "inplace"))
            else:
                out.append(put(base, mode, f"{tag}-base.stl", n, "base"))
                out.append(put(print_part(case, base, lid, mode), mode, f"{tag}-lid.stl", n, "lid"))
                out.append(put(case.pin_print(), mode, f"{a.name}-{var}-hinge-pin.stl", None, "hinge-pin"))
            if case.twist:
                out.append(put(case.straps_print(), mode, f"{tag}-{mode}-straps.stl", n, "straps"))
            if case.sealed and a.gasket == "tpu":
                out.append(put(case.gasket_tpu(), mode, f"{a.name}-{var}" + (f"-rim{case.back:g}" if narrow else "") + "-gasket-tpu.stl", None, "gasket-tpu",
                               already_on_bed=True))
            for r in filter(None, out):
                log(f"    -> {r['name']}  {r['size'][0]:.0f} x {r['size'][1]:.0f} x {r['size'][2]:.0f} mm, "
                    f"~{r['grams_solid']} g {r['material']}; {bed_text(r['bed'], r['need'])}")
                if r["fits_your_bed"] is False:
                    hint = " (use --mode pinned: base and lid print separately)" if mode == "inplace" else ""
                    log(f"    NOTE: {r['name']} does not fit your {' x '.join(f'{v:g}' for v in a.bed)} printer{hint}")
            if case.n_straps == 3:
                log("       3 latch straps, all on the front: water-test it, the ends are held by the lid's stiffness alone")
            if case.n_straps == 6:
                log("       6 latch straps: two on the front and two on each end, so the corners by the hinge are held too")
            if narrow:
                log(f"       rim narrowed to {case.back:g} mm (from {a.wall + a.flange:g}) so it fits your bed: "
                    f"{(case.back - case.Gw) / 2:.2f} mm beside the gasket groove")
            if case.sealed and a.gasket == "cord" and n == counts[0] and mode == modes[0]:
                log(f"       gasket: {a.cord_d:g} mm silicone cord, {case.cord_length():.0f} mm "
                    f"({case.cord_length() / 304.8:.2f} ft) per case")
    return records, failed


def main():
    a = parse_args()
    records, failed = generate(a, lambda mode: a.out)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
