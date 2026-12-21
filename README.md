# Book case generator

`bookcase.py` makes 3D-printable clamshell cases for 1 to N paperbacks of any
size. You give it one book's width, height and thickness, and it writes an STL
for each count you ask for.

- The books lie flat in a stack. The hinge runs along one long side and a snap
  latch sits in the middle of the other.
- The case splits at half its height, so base and lid are the same height.
  Each half prints on its back, outer face on the bed. **No supports are
  needed**: every overhang is 45 degrees or less.
- A lap lip at the seam (on the front and the two ends) lines the lid up and
  keeps dust out.

## Hinge styles

| `--mode` | Files | How it works |
|---|---|---|
| `inplace` (default) | `…-inplace.stl` | One print: base and lid lie side by side, open flat, already hinged. The knuckles are joined by 45-degree cones, so nothing needs assembling. Needs a bed about 2 × case width + 15 mm wide. |
| `pinned` | `…-base.stl`, `…-lid.stl` | Two prints, each on its back. Push a piece of 1.75 mm filament through the knuckles as the hinge pin, trim it, and melt or glue the ends. Use this when the open case doesn't fit the bed. |
| `both` | all of the above | |

## Usage

```sh
python3 -m venv ~/.venvs/cad && ~/.venvs/cad/bin/pip install manifold3d trimesh numpy
~/.venvs/cad/bin/python bookcase.py --width 5.25 --height 8 --thickness 0.97 --units in \
    --counts 1,2,3,4,5 --mode both --name thinspace --out thinspace
```

The run lists the inside and outside size of each case and the bed footprint.
It also checks each design: the lid swings from closed to flat open without
touching the base, the in-place print comes out as two separate bodies, and
the books fit. It exits with status 1 if any check fails.

### Measure your book first

The thickness that bookshops list is usually worked out from the page count
and leaves out the cover. Printed copies also vary from one print run to the
next. For a precise fit, measure your copy with calipers: width and height at
the cover, and the thickness of a stack of the books pressed lightly together,
divided by the number of books.

### Fit settings (mm)

| Option | Default | Meaning |
|---|---|---|
| `--clear-xy` | 0.8 | gap each side of the books, around width and height |
| `--per-book` | 0.6 | extra stack height per book (covers, bulge) |
| `--clear-z` | 1.0 | extra stack height per case |

### Printer tuning

| Problem | Fix |
|---|---|
| in-place hinge prints fused | raise `--cone-clear` (0.45) and/or `--knuckle-gap` (0.5) |
| latch too stiff, or the tab cracks | lower `--engage` (1.0) or `--tab-t` (1.8), or print in PETG |
| latch too loose | raise `--engage` |
| pinned: pin won't go in | raise `--pin-r-base` (1.0) / `--pin-r-lid` (1.15) |

Run `--help` for every option.

## Print first

1. `test-coupon/test-coupon-case-1book-inplace.stl`: a tiny case for a
   40 × 60 × 20 mm "book", about 37 g. It tests the hinge and latch on your
   printer before you spend 200 to 400 g on a real case.
2. `<name>-fit-gauge.stl`: a 3 mm frame with the case's inside footprint.
   Drop a book into it to check width and height.

Suggested slicer settings: 0.2 mm layers, 3 to 4 walls (the 2.4 mm walls then
print solid), 15% infill. PLA works. PETG is kinder to the latch tab.

## Thinspace set (`thinspace/`)

Book 5.25 × 8 × 0.97 in (133.35 × 203.2 × 24.64 mm, 386 pages; from Amazon's
listing and the cover file's spine width).

| Books | Inside (mm) | Closed outside (mm) | In-place footprint × height |
|---|---|---|---|
| 1 | 134.9 × 204.8 × 26.2 | 139.8 × 209.6 × 30.2 | 295 × 210 × 25 |
| 2 | 134.9 × 204.8 × 51.5 | 139.8 × 209.6 × 55.5 | 295 × 210 × 37 |
| 3 | 134.9 × 204.8 × 76.7 | 139.8 × 209.6 × 80.7 | 295 × 210 × 50 |
| 4 | 134.9 × 204.8 × 102.0 | 139.8 × 209.6 × 106.0 | 295 × 210 × 63 |
| 5 | 134.9 × 204.8 × 127.2 | 139.8 × 209.6 × 131.2 | 295 × 210 × 75 |

In-place cases fit a 300 mm+ bed (Neptune 3 Max). The pinned halves are about
153 × 210 mm, so they fit a 220 mm bed (Ender 3).
