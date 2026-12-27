#!/usr/bin/env python3
"""Reference side of the parity test: run ../bookcase.py's generate() on the
parameter sets parity.mjs gives it and print, as JSON, every file it would
write (with mesh statistics), the checks' problems and the log.

Nothing is written to the STL folders: bookcase.save is replaced by a
function that builds the same trimesh object without exporting it, and the
output folder is a throwaway directory in the system's temp folder.

  ~/.venvs/cad/bin/python parity_ref.py < sets.json > ref.json

sets.json is a list of {"id": ..., "args": [bookcase.py CLI args]}.
"""
import json
import os
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import bookcase  # noqa: E402

OUT = os.path.join(tempfile.gettempdir(), "bookcase-parity-py")


def main():
    sets = json.load(sys.stdin)
    stats = {}

    def save(m, path):
        import trimesh
        mesh = m.to_mesh()
        t = trimesh.Trimesh(mesh.vert_properties[:, :3], mesh.tri_verts, process=False)
        lo, hi = t.bounds
        stats[path] = dict(volume=float(t.volume), area=float(t.area),
                           bbox=[[float(v) for v in lo], [float(v) for v in hi]],
                           numVert=int(len(t.vertices)), numTri=int(len(t.faces)),
                           manifold_volume=float(m.volume()), manifold_area=float(m.surface_area()))
        return t

    bookcase.save = save
    results = []
    for s in sets:
        stats.clear()
        lines = []
        a = bookcase.parse_args(s["args"] + ["--out", OUT])
        t0 = time.time()
        records, failed = bookcase.generate(a, lambda mode: OUT, log=lines.append)
        dt = time.time() - t0
        files = []
        for r in records:
            st = stats[r["file"]]
            bed = r["bed"]
            files.append(dict(name=r["name"], mode=r["mode"], variant=r["variant"], books=r["books"],
                              part=r["part"], size=r["size"],
                              bed=bed and dict(w=bed[0], d=bed[1], h=bed[2], printer=bed[3]), need=r["need"],
                              material=r["material"], grams_solid=r["grams_solid"],
                              fits_your_bed=r["fits_your_bed"], stats=st))
        problems = [ln.split("PROBLEM: ", 1)[1] for ln in lines if "PROBLEM: " in ln]
        results.append(dict(id=s["id"], files=files, problems=problems, log=lines,
                            failed=bool(failed), seconds=dt))
        print(f"py {s['id']}: {len(files)} files, {dt:.1f} s", file=sys.stderr)
    json.dump(results, sys.stdout)


if __name__ == "__main__":
    main()
