#!/usr/bin/env python3
"""Build the whole, organized set of case files for one book.

Runs bookcase.py's generator for every style (plain or sealed, regular or
light) and both ways of printing, and lays the files out by printer size:

  <out>/
    START-HERE.md                   which file to print, and what each one needs
    manifest.json                   every file's size, smallest printer and weight (for the website)
    <name>-fit-gauge.stl            print first: drop a book in to check the fit
    <name>-fit-bands.stl            print first: slide a book through both rings
    two-piece-standard-bed/         base and lid print separately, plus a printed hinge pin
      plain/  plain-light/  sealed/  sealed-light/
      plain-carry/  plain-light-carry/  sealed-carry/  sealed-light-carry/
    print-in-place-big-bed/         one print, already hinged, printed open flat
      (the same eight)

The -carry folders are the same cases with two strap loops on the hinge
side (left out of the test pieces: the block is too short for them).

Files a case shares with every other count (hinge pin, TPU gasket)
are written once per folder. Use --zips DIR to also write one zip per folder.

  python catalog.py --name thinspace --width 133.35 --height 203.2 \\
      --thickness 24.64 --out thinspace
  python catalog.py --coupon --out test-pieces      # the small test case

Any bookcase.py option (e.g. --material pla, --clear-xy 1.0) is passed on.
"""
import argparse
import json
import os
import shutil
import sys
import zipfile

import bookcase

STYLES = [  # (folder, extra bookcase.py args, one-line description)
    ("plain", [], "three snap latches (front and both ends), not sealed"),
    ("plain-light", ["--light"], "plain, thinner walls and panels"),
    ("sealed", ["--sealed", "--gasket", "tpu"], "gasket and four latch straps that click shut, splash-proof"),
    ("sealed-light", ["--sealed", "--gasket", "tpu", "--light"], "sealed, thinner walls and panels"),
]
CARRY = ("two strap loops on the hinge side, right under the hinge, for a shoulder strap "
         "(25 mm webbing or snap hooks)")
STYLES += [(f"{folder}-carry", extra + ["--carry"], f"{desc}; {CARRY}") for folder, extra, desc in STYLES]
WAYS = {  # mode -> (folder, title)
    "pinned": ("two-piece-standard-bed", "Two pieces, for standard printers"),
    "inplace": ("print-in-place-big-bed", "One piece, printed in place, for big printers"),
}
PART_NOTES = {
    "inplace": "the whole case, printed open flat",
    "base": "bottom half, print on its back",
    "lid": "top half, print on its back (sealed: with its latch straps, folded out)",
    "hinge-pin": "printed hinge rod with a head, plus 2 snap clips (1 spare); same for every count",
    "gasket-tpu": "printed gasket: print in soft TPU (85A), strip down, lip up; or buy 2.62 mm silicone cord (see README)",
    "fit-gauge": "1.2 mm frame with the inside footprint: drop a book in to check its width and height",
    "fit-bands": "two 1.2 mm rings: slide a book through each to check its thickness too",
}


def bed_cell(bed, need=None):
    """A printer as width x depth x height, or the size a part needs when no
    listed printer fits it."""
    if bed is None:
        return f"{need[0]} x {need[1]} x {need[2]} (bigger than any listed)" if need else "bigger than any listed"
    bw, bd, bh, who = bed
    return f"{bw} x {bd} x {bh}" + (f" ({who})" if who else "")


def start_here(name, book, records, coupon):
    W, H, T = book

    def biggest_bed(style):        # the bed every case-half of a style needs
        beds = [r["bed"] for r in records if r["mode"] == "pinned" and r["variant"] == style and r["books"]]
        if not beds or None in beds:
            return None
        return max(beds, key=lambda b: b[0] * b[1])
    plain_bed, sealed_bed = biggest_bed("plain"), biggest_bed("sealed")
    title = "Test pieces" if coupon else f"Case files for {name.replace('-', ' ').title()}"
    L = [f"# {title}", ""]
    if coupon:
        L += [f"Small cases for a {W:g} x {H:g} x {T:g} mm block, to test the hinge and latch on your",
              "printer (and in your filament) before you spend 150 to 400 g on a real case.",
              "Print the test piece for the style you plan to make. If its hinge comes out fused,",
              "or turns but rattles, see \"Printer tuning\" in the generator's README.", ""]
    else:
        L += [f"Cases for 1 to 5 copies of a {W:.1f} x {H:.1f} x {T:.2f} mm book. The books lie flat",
              "in a stack; the hinge runs along one long side.", ""]
    L += ["## Which file do I print?", "",
          "1. **How big is your printer?** (bed width x depth x build height, mm)",
          "   - Most printers: `two-piece-standard-bed/`. The base and lid print separately and a",
          "     printed pin joins them." + (f" Plain cases need a {bed_cell(plain_bed)} printer or bigger,"
          f" sealed ones {bed_cell(sealed_bed)} or bigger." if plain_bed and sealed_bed else ""),
          "   - About 300 x 300 mm or bigger: `print-in-place-big-bed/` is one print that comes off",
          "     the bed already hinged. Nothing to assemble.",
          "   - Each file's smallest printer is in the tables below. Bambu A1/P1S/X1 are 256 x 256 x 256.",
          "2. **Plain or sealed?** Plain has three snap latches, on the front and both ends: quick,",
          "   light, keeps dust out. Press each tab outward to open. Sealed has a",
          "   gasket and four latch straps, printed with the lid, that click shut and won't shake",
          "   open: splash-proof, heavier, no screws. Print the `-gasket-tpu` file in soft TPU (85A)",
          "   and press it into the groove, strip down and lip up; or use 2.62 mm silicone cord.",
          "3. **Regular or light?** Light has thinner walls and panels, same outside size, same",
          "   hinge and latches. The panels flex more when the case is empty.",
          "4. **How many books?** The number is in the file name (`1book` to `5book`).", ""]
    if not coupon:
        L += ["5. **Carrying it on a strap?** The `-carry` folders are the same cases with two loops",
              "   on the hinge side, right under the hinge, for 25 mm (1 in) webbing or a bag strap's",
              "   snap hooks. Worn, the case hangs hinge up, so the lid stays shut.", ""]
    if not coupon:
        L += [f"Print `{name}-fit-gauge.stl` and `{name}-fit-bands.stl` first (a few grams): if a book",
              "drops into the frame and slides through both rings, it fits every case here. Then print",
              "the matching test piece from `../test-pieces/`.", ""]
    L += ["Slicer settings: PETG, 0.2 mm layers, 100% infill, supports touching the build plate",
          "only. Print every part solid. Weights below are for the solid parts.", ""]
    for mode, (folder, wtitle) in WAYS.items():
        L += [f"## {wtitle} (`{folder}/`)", ""]
        for style, _, desc in STYLES:
            rs = sorted((r for r in records if r["mode"] == mode and r["variant"] == style),
                        key=lambda r: (r["books"] is None, r["books"] or 0))
            if not rs:
                continue
            L += [f"### `{folder}/{style}/`: {desc}", "",
                  "| File | What | Size (mm) | Smallest printer | Weight |",
                  "|---|---|---|---|---|"]
            for r in rs:
                what = PART_NOTES[r["part"]]
                if r["books"]:
                    what = f"{r['books']} book{'s' if r['books'] > 1 else ''}: {what}"
                sx, sy, sz = r["size"]
                L.append(f"| `{r['name']}` | {what} | {sx:.0f} x {sy:.0f} x {sz:.0f} | "
                         f"{bed_cell(r['bed'], r['need'])} | {r['grams_solid']} g {r['material']} |")
            L.append("")
    L += ["Made with `catalog.py` and `bookcase.py` (see the README beside them). Rebuild",
          "rather than edit: the files here are overwritten on every run.", ""]
    return "\n".join(L)


def zip_dir(src, dest):
    with zipfile.ZipFile(dest, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for root, _, files in os.walk(src):
            for f in sorted(files):
                p = os.path.join(root, f)
                z.write(p, os.path.relpath(p, os.path.dirname(src)))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--out", required=True, help="output folder (must be empty or not exist)")
    p.add_argument("--coupon", action="store_true", help="the small test case (40 x 60 x 20 mm block, 1 count)")
    p.add_argument("--zips", help="also write one zip per folder here")
    a, rest = p.parse_known_args()
    if os.path.exists(a.out) and os.listdir(a.out):
        p.error(f"{a.out} is not empty: build into a new folder, then swap it in")
    if a.coupon:
        rest = ["--width", "40", "--height", "60", "--thickness", "20", "--counts", "1",
                "--name", "test-piece"] + rest
    out = a.out
    records, failed = [], False
    for style, extra, _ in STYLES:
        if a.coupon and "--carry" in extra:
            continue                    # the test block is too short for strap loops
        args = bookcase.parse_args(rest + extra + ["--mode", "both", "--out", out])
        recs, bad = bookcase.generate(
            args, lambda mode, s=style: out if mode == "shared" else os.path.join(out, WAYS[mode][0], s))
        records += [r for r in recs if not (r["part"] in ("fit-gauge", "fit-bands") and any(q["part"] == r["part"] for q in records))]
        failed |= bad
    book = (args.book_w, args.book_h, args.book_t)
    with open(os.path.join(out, "START-HERE.md"), "w") as f:
        f.write(start_here(args.name, book, records, a.coupon))
    for r in records:
        r["file"] = os.path.relpath(r["file"], out)
        r["bed"] = r["bed"] and {"w": r["bed"][0], "d": r["bed"][1], "h": r["bed"][2], "printer": r["bed"][3]}
        r.pop("fits_your_bed", None)
    with open(os.path.join(out, "manifest.json"), "w") as f:
        json.dump({"name": args.name, "book_mm": [round(v, 2) for v in book],
                   "material": args.material, "files": records}, f, indent=1)
    if a.zips:
        os.makedirs(a.zips, exist_ok=True)
        for mode, (folder, _) in WAYS.items():
            for style, _, _ in STYLES:
                d = os.path.join(out, folder, style)
                if os.path.isdir(d):
                    # the fit gauge and guide go in every zip, so each download stands alone
                    for extra in (f"{args.name}-fit-gauge.stl", f"{args.name}-fit-bands.stl", "START-HERE.md"):
                        shutil.copy(os.path.join(out, extra), d)
                    zip_dir(d, os.path.join(a.zips, f"{args.name}-{folder}-{style}.zip"))
                    for extra in (f"{args.name}-fit-gauge.stl", f"{args.name}-fit-bands.stl", "START-HERE.md"):
                        os.remove(os.path.join(d, extra))
    print(f"wrote {len(records)} files to {out}" + (" (SOME CHECKS FAILED)" if failed else ""))
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
