#!/usr/bin/env python3
"""Draw explainer/inplace-sealed-guide.jpg: how the sealed print-in-place
case (latch straps) prints and closes. Run from the repo folder with the
same venv as bookcase.py (needs matplotlib)."""
import os
import sys

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.collections import PolyCollection

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import bookcase as B  # noqa: E402

B.SEG, B.CORNER_SEG = 48, 12
a = B.parse_args(["--width", "5.25", "--height", "8", "--thickness", "0.97", "--units", "in", "--sealed"])
c = B.Case(a, 1, "inplace")
base, lid = c.build("inplace")
zc, sq = c.zc, a.compress * a.cord_d

BLUE, ORANGE, GREEN, GREY = "#4a7fd4", "#e8913a", "#3fa35b", "#9aa3ad"


def project(m, view):
    """Orthographic projection with simple shading, painter-sorted. `view`
    is the direction from the model toward the viewer."""
    import trimesh
    mesh = m.to_mesh()
    # split big faces so sorting by centroid depth doesn't let far parts show through
    v, t = trimesh.remesh.subdivide_to_size(np.asarray(mesh.vert_properties)[:, :3],
                                            np.asarray(mesh.tri_verts), max_edge=5.0, max_iter=12)
    fwd = np.asarray(view, float); fwd /= np.linalg.norm(fwd)
    right = np.cross([0, 0, 1], fwd); right /= np.linalg.norm(right)
    up = np.cross(fwd, right)
    tri = v[t]
    n = np.cross(tri[:, 1] - tri[:, 0], tri[:, 2] - tri[:, 0])
    n /= np.linalg.norm(n, axis=1, keepdims=True) + 1e-12
    keep = n @ fwd > 0
    tri, n = tri[keep], n[keep]
    depth = (tri.mean(1) @ fwd)
    order = np.argsort(depth)
    tri, n = tri[order], n[order]
    light = np.array([0.4, -0.6, 0.7]); light /= np.linalg.norm(light)
    shade = 0.45 + 0.55 * np.clip(n @ light, 0, 1)
    xy = np.stack([tri @ right, tri @ up], axis=-1)
    return xy, shade, depth[order]


def draw3d(ax, parts, view, title):
    allxy, allsh, alld, allc = [], [], [], []
    for m, col in parts:
        xy, sh, d = project(m, view)
        allxy.append(xy); allsh.append(sh); alld.append(d)
        allc += [col] * len(sh)
    xy = np.concatenate(allxy); sh = np.concatenate(allsh); d = np.concatenate(alld)
    o = np.argsort(d)
    base_rgb = np.array([matplotlib.colors.to_rgb(cc) for cc in allc])[o]
    cols = np.clip(base_rgb * sh[o, None], 0, 1)
    ax.add_collection(PolyCollection(xy[o], facecolors=cols, edgecolors=cols, linewidths=0.2))
    ax.autoscale(); ax.set_aspect("equal"); ax.axis("off")
    ax.set_title(title, fontsize=13, loc="left", fontweight="bold")


def sec(m, y):
    return m.rotate((90, 0, 0)).slice(y)


def drawsec(ax, cs, col, x0, alpha=0.85):
    for p in cs.to_polygons():
        p = np.array(p); p = np.vstack([p, p[:1]]); p[:, 1] = -p[:, 1]
        ax.fill(p[:, 0] - x0, p[:, 1], color=col, alpha=alpha, lw=0.6, ec="#222")


site = c.latch_sites()[0]
x0, y0, _ = site
strap_local = c.strap_local()


def strap_at(deg):
    return c.place(c.strap_pose(strap_local, deg), site)


fig = plt.figure(figsize=(16, 21))
gs = fig.add_gridspec(4, 4, height_ratios=[1.25, 1.0, 0.8, 0.32], hspace=0.42, wspace=0.12)

# --- 1. print layout
straps90 = c.straps(90)
pl = [(c.open_lid(lid, 180), ORANGE), (base, BLUE)] + [(c.open_lid(s, 180), GREEN) for s in straps90]
ax = fig.add_subplot(gs[0, :2])
draw3d(ax, pl, (0.35, -0.75, 1.1), "1. How it prints: one piece, open flat")
ax.text(0.02, 0.0, "Lid (orange) and base (blue) lie side by side, joined by the main hinge.\n"
        "The four latch straps (green) are hinged to the lid and lie folded out flat on the bed,\n"
        "hooks pointing up. Supports from the build plate only, nothing to assemble, no screws.",
        transform=ax.transAxes, fontsize=10.5, va="top")

# --- 2. closed
closed = [(base, BLUE), (lid.translate((0, 0, zc)), ORANGE)] + [(s.translate((0, 0, zc)), GREEN) for s in c.straps(0)]
ax = fig.add_subplot(gs[0, 2:])
draw3d(ax, closed, (0.85, -0.6, 0.55), "2. Closed: straps swung down and clicked")
ax.text(0.02, 0.0, "Each strap hangs from a small hinge on the lid's top edge. Its hook goes under\n"
        "the base rim and pulls the lid down onto the silicone gasket. Two straps on the\n"
        "front, one on each end; the main hinge holds the back.",
        transform=ax.transAxes, fontsize=10.5, va="top")

# --- 3. strap sequence (sections through the middle of a front strap)
steps = [("A. As printed", 90, 0.0, "Folded out flat. The pin is part of\nthe lid; the strap's knuckle was\nprinted round it with a " + f"{a.pin_clear:.2f} mm gap ({a.material.upper()})."),
         ("B. Swing it down", 25, zc + sq, "Lid rests on the gasket, not yet\nsqueezed. The strap turns freely\non its pin."),
         ("C. Push the foot in", 9, zc + sq - 0.25, "The ramp on the hook's tip slides\nunder the base rim and pulls the lid\ndown, squeezing the gasket."),
         ("D. Click: latched", 0, zc, "A ridge on the hook drops into a\ngroove under the rim. To open, pull\nthe tab at the foot outward.")]
for i, (name, deg, zl, txt) in enumerate(steps):
    ax = fig.add_subplot(gs[1, i])
    drawsec(ax, sec(base, y0), BLUE, x0)
    drawsec(ax, sec(lid.translate((0, 0, zl)), y0), ORANGE, x0)
    drawsec(ax, sec(strap_at(deg).translate((0, 0, zl)), y0), GREEN, x0)
    ax.set_xlim(-8, 30 if deg == 90 else 18); ax.set_ylim(-18, c.Hh + 4)
    ax.set_aspect("equal"); ax.set_xticks([]); ax.set_yticks([])
    ax.set_title(name, fontsize=12, loc="left", fontweight="bold")
    ax.text(0.0, -0.03, txt, transform=ax.transAxes, fontsize=10, va="top")
    if i == 0:
        ax.annotate("strap hinge (pin\ninside knuckle)", (c.uH, c.zH), (9, 0), fontsize=9,
                    arrowprops=dict(arrowstyle="->", lw=0.8))
        ax.annotate("hook", (21, c.zH - 5), (22, -6), fontsize=9, arrowprops=dict(arrowstyle="->", lw=0.8))
        ax.annotate("gasket\ngroove", (1.0, -1.5), (6, -14), fontsize=9, arrowprops=dict(arrowstyle="->", lw=0.8))
    if i == 0:
        row3 = [ax]
    else:
        row3.append(ax)

# --- 4. hook close-ups
zooms = [("Ramp meets the rim", 10, zc + sq - 0.1), ("Ridge passing (lid pressed most)", 3, zc - 0.25),
         ("Latched: ridge in groove", 0, zc)]
for i, (name, deg, zl) in enumerate(zooms):
    ax = fig.add_subplot(gs[2, i])
    drawsec(ax, sec(base, y0), BLUE, x0)
    drawsec(ax, sec(lid.translate((0, 0, zl)), y0), ORANGE, x0)
    drawsec(ax, sec(strap_at(deg).translate((0, 0, zl)), y0), GREEN, x0)
    ax.set_xlim(-1.5, 9.5); ax.set_ylim(-10.5, -1.5); ax.set_aspect("equal")
    ax.set_xticks([]); ax.set_yticks([])
    ax.set_title(name, fontsize=12, loc="left", fontweight="bold")
ax = fig.add_subplot(gs[2, 3])
ax.axis("off")
ax.text(0, 0.95, "Close-up of the hook under the base rim", fontsize=12, fontweight="bold", va="top")
ax.text(0, 0.82,
        f"The ramp lifts the hook's flat top\n{c.s_ramp:.2f} mm, so pushing the foot in\n"
        f"pulls the lid down {sq:.2f} mm: a 20%\nsqueeze on the 2.62 mm cord.\n\n"
        f"Getting the ridge past the rim takes\n{a.detent:.1f} mm more. That is the click, and\n"
        "why a knock can't open it: the strap\ncan only come out by squeezing the\ngasket harder.\n\n"
        "The script checks this for every\ncase size and prints the numbers.",
        fontsize=10.5, va="top")
row4 = fig.axes[-4:-1]   # the three close-ups

# --- 5. hinge facts
ax = fig.add_subplot(gs[3, :])
ax.axis("off")
ax.text(0, 1.0, "Why it prints without supports", fontsize=13, fontweight="bold", va="top")
ax.text(0, 0.78,
        "• Every moving part touches the bed: the base on its floor, the lid on its top, each strap on its back.\n"
        "• Both hinges use a pin printed inside its knuckle with a gap round it. The pin's underside comes to a 45° point, so it bridges between\n"
        "   the knuckles either side, and the hole has a pointed roof, so nothing droops into the gap (the usual print-in-place trick).\n"
        "• The flat ledge under the base rim at each strap, and the notch in the lid rim where the strap hinge turns, print as short bridges.\n"
        f"• Main hinge: 5 mm pin in 11 mm knuckles. Strap hinges: 3 mm pin in 8 mm knuckles. If either prints fused, raise --pin-clear ({a.pin_clear:.2f} mm).",
        fontsize=10.5, va="top")

for axr, head in [(row3, "3. One strap, cut through the middle (base blue, lid orange, strap green)"),
                  (row4, "4. The click, up close")]:
    top = max(x.get_position().y1 for x in axr)
    fig.text(axr[0].get_position().x0, top + 0.022, head, fontsize=13, fontweight="bold")

out = os.path.join(HERE, "inplace-sealed-guide.jpg")
plt.savefig(out, dpi=95, bbox_inches="tight")
print(out)
