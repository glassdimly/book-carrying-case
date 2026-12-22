#!/usr/bin/env python3
"""Export the 1-book sealed Thinspace case as scene.json for the explainer
page: one mesh per part (base, lid, levers, rod, clip, gasket, screws, book),
the hinge axis and lever pivots for the animations, and 2D cross-sections
(as SVG paths) for the diagrams. Run from the book-case folder:
    python explainer/export_scene.py
"""
import base64, json, math, os, sys
import numpy as np
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bookcase as B

B.SEG, B.CORNER_SEG = 40, 12          # lighter meshes for the browser
from manifold3d import CrossSection, Manifold

a = B.parse_args(["--width", "5.25", "--height", "8", "--thickness", "0.97", "--units", "in", "--sealed"])
c = B.Case(a, 1)
base, lid = c.build("pinned")
lid_up = lid.translate((0, 0, c.zc))               # latched lid rides zc above the rim
d = a.cord_d
cord_h = d * (1 - a.compress)
gasket = B.slab(c.off(c.g_mid + d / 2) - c.off(c.g_mid - d / 2), -c.Gd, -c.Gd + cord_h)
pin = c.pin_local().translate((c.ax, 0, 0))
clip_y = c.Li - a.hinge_inset + a.end_gap + 0.15
clip = B.along_y(c.clip_local(), clip_y, clip_y + a.clip_t).translate((c.ax, 0, 0))
book = c.books()

pivots, screws = [], []
for s in c.latch_sites():
    x, y, ang = s
    Cu = c.Fw + 4.5
    px = x + Cu * math.cos(math.radians(ang))
    py = y + Cu * math.sin(math.radians(ang))
    pivots.append([round(px, 3), round(py, 3)])
    top = c.vP0 + a.lever_t
    screws.append(Manifold.cylinder(1.8, 2.75, quality=24).translate((px, py, top))
                  + Manifold.cylinder(10, 1.5, quality=16).translate((px, py, top - 10)))


def pack(m):
    mesh = m.to_mesh()
    v = np.asarray(mesh.vert_properties, dtype=np.float32)[:, :3]
    f = np.asarray(mesh.tri_verts, dtype=np.uint32)
    return {"pos": base64.b64encode(v.astype("<f4").tobytes()).decode(),
            "idx": base64.b64encode(f.astype("<u4").tobytes()).decode()}


parts = {"base": pack(base), "lid": pack(lid_up), "gasket": pack(gasket), "rod": pack(pin),
         "clip": pack(clip), "book": pack(book)}
for i, lv in enumerate(c.levers):
    parts[f"lever{i}"] = pack(lv)
    parts[f"screw{i}"] = pack(screws[i])


# ---- cross-sections, as SVG paths in (x, z) mm with z up (SVG flips it)
def sec(m, y):
    """Section of m in the plane at this y, polygons in (x, z)."""
    out = []
    for p in m.rotate((90, 0, 0)).slice(y).to_polygons():
        p = np.array(p)
        out.append([(round(float(px), 3), round(float(-pz), 3)) for px, pz in p])
    return out


def path(polys):
    return " ".join("M" + " L".join(f"{x:.2f},{-z:.2f}" for x, z in poly) + " Z" for poly in polys)


# seal: through the front wall, midway between the two front levers
ys = c.Li * 0.5
seal = {k: path(sec(m, ys)) for k, m in [("base", base), ("lid", lid_up), ("gasket", gasket)]}
# lever: through the first front lever's arm
yl = c.Li * 0.25
lev = {k: path(sec(m, yl)) for k, m in [("base", base), ("lid", lid_up), ("gasket", gasket),
                                         ("lever", c.levers[0]), ("screw", screws[0])]}
# hinge: through a lid knuckle and a base knuckle
y0, y1 = a.hinge_inset, c.Li - a.hinge_inset
k, g = 5, a.knuckle_gap
s = (y1 - y0 - (k - 1) * g) / k
hin = {k2: path(sec(m, y0 + 1.5 * s + g)) for k2, m in [("base", base), ("lid", lid_up), ("rod", pin)]}
hin_b = {k2: path(sec(m, y0 + 0.5 * s)) for k2, m in [("base", base), ("lid", lid_up), ("rod", pin)]}


def plan(m, z):
    """Plan section at height z, in (x, y)."""
    return " ".join("M" + " L".join(f"{x:.2f},{y:.2f}" for x, y in np.array(p)) + " Z"
                    for p in m.slice(z).to_polygons())


# hinge plan: both ends of the hinge seen from above, cut through the rod,
# turned so the hinge runs left to right (display u = along the hinge, v = x)
win_len, win_gap = 62.0, 8.0
xa, xb = c.ax - 8, 3.0
wins = [(-5.0, -5.0 + win_len), (c.Li + 6 - win_len, c.Li + 6)]
hpaths = {}
for k2, m in [("base", base), ("lid", lid_up), ("rod", pin), ("clip", clip)]:
    cs = m.slice(-0.3)
    parts_d = []
    for i, (ya, yb) in enumerate(wins):
        off = i * (win_len + win_gap) - ya
        clipped = cs ^ CrossSection.square((xb - xa, yb - ya)).translate((xa, ya))
        for poly in clipped.to_polygons():
            q = np.array(poly)
            parts_d.append("M" + " L".join(f"{y + off:.2f},{x - xa:.2f}" for x, y in q) + " Z")
    hpaths[k2] = " ".join(parts_d)
o2 = (win_len + win_gap) - wins[1][0]
hy = lambda x: x - xa
hplan = {"w": 2 * win_len + win_gap, "h": xb - xa, "paths": hpaths, "labels": [
    ["Head", y0 - a.end_gap - a.head_t / 2 + 5, -1.2],
    ["Base knuckle", y0 + s / 2 + 5, -1.2],
    ["Lid knuckle", (y0 + s + g + win_len) / 2 + 5, -1.2],
    ["Base knuckle", o2 + y1 - 20, -1.2],
    ["Lid knuckle", o2 + (wins[1][0] + y1 - s - g) / 2, -1.2],
    ["Clip", o2 + clip_y + a.clip_t / 2, -1.2],
    ["Rod", 5 + y0 + 20, hy(c.ax) + 0.6],
    ["Back wall of the case", win_len / 2, (xb - xa) + 2.4]],
    "gap": [win_len, win_gap]}

W = c.Wi + 2 * c.back
out = {
    "parts": parts,
    "axis": {"x": round(c.ax, 3), "z": 0.0},
    "zc": round(c.zc, 3),
    "pivots": pivots,
    "size": {"W": round(W, 1), "L": round(c.Li + 2 * c.back, 1), "H": round(2 * c.Hh, 1),
             "Wi": round(c.Wi, 2), "Li": round(c.Li, 2), "back": round(c.back, 2), "wall": a.wall,
             "Fw": c.Fw, "vS": c.vS, "vP0": round(c.vP0, 3), "ramp": round(c.ramp, 3),
             "detent": a.detent, "Gd": round(c.Gd, 3), "Gw": round(c.Gw, 3), "cord": d,
             "compress": a.compress, "tongue": a.tongue_h, "pin": a.pin_d, "knuckle": 2 * a.knuckle_r,
             "head_r": a.head_r, "clip_t": a.clip_t, "hinge_len": round(y1 - y0, 1),
             "y0": y0, "y1": round(y1, 2), "Li_half": round(ys, 2)},
    "sections": {"seal": seal, "lever": lev, "hinge_lid": hin, "hinge_base": hin_b, "hinge_plan": hplan},
}
dst = os.path.join(os.path.dirname(__file__), "scene.json")
with open(dst, "w") as f:
    json.dump(out, f, separators=(",", ":"))
print(dst, os.path.getsize(dst) // 1024, "KB")
