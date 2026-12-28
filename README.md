# Book carrying case

3D-printable clamshell cases for 1 to 30 copies of any book, made to
measure: plain, or sealed with a gasket and latch straps; two pieces or one
piece printed in place. This repo holds the generators, not the STL files:
every file is made from your book's size and your printer's bed.

**Just want to print one?** Use the case lab in your browser:
[jeremiahjohn.org/book-carrying-case](https://jeremiahjohn.org/book-carrying-case).
It runs this generator (the JavaScript port in `js/`), shows each kind of
case in 3D, and downloads the files with a picture guide.

**Found a bug?** [Open an issue](https://github.com/glassdimly/book-carrying-case/issues/new?template=bug.yml),
or use the lab's **Report a bug** button, which fills in your choices.

**Making a set yourself:** `catalog.py` builds the whole organized set for
one book into `<name>/` and `test-pieces/`, each with a `START-HERE.md` that
says which file to print for your printer. Setup is under "Usage" below.

## What's here

| Path | What |
|---|---|
| `bookcase.py` | the generator: one book size in, cases out |
| `catalog.py` | builds the whole organized set for one book (every style, both ways of printing) |
| `thinspace/` | the set for *Thinspace*, laid out by printer size (below) |
| `test-pieces/` | the same set for a small 40 × 60 × 20 mm block, to test hinges and latches |
| `explainer/` | picture guides to the parts |
| `js/` | the same generator in JavaScript, for the website (below) |

Each set is laid out like this:

```
thinspace/
  START-HERE.md            which file to print
  thinspace-fit-gauge.stl  print first: a book that drops in fits every case
  thinspace-fit-bands.stl  print first: two rings the book slides through
  two-piece-standard-bed/  base and lid print separately, joined by a printed pin
    plain/  plain-light/  sealed/  sealed-light/
    plain-carry/  plain-light-carry/  sealed-carry/  sealed-light-carry/
  print-in-place-big-bed/  one print, already hinged (needs about 300 x 300 mm or more)
    (the same eight)
```

The `-carry` folders hold the same cases with two strap loops on the hinge
side. The test pieces have none: their block is too short for loops.

Files are named `<name>-<N>book-<style>-<part>.stl` (part: `inplace`, `base`
or `lid`; a sealed case with three latch straps adds `-3straps` before it,
and one with a narrowed rim `-rim5.6` or the like).
Parts that are the same for every count drop the count:
`<name>-<style>-hinge-pin.stl`, `-gasket-tpu.stl`. Generated
files (STLs, `START-HERE.md`, `manifest.json`) are not in git: rebuild them.

`bookcase.py` makes 3D-printable clamshell cases for 1 to N paperbacks of any
size. You give it one book's width, height and thickness, and it writes an STL
for each count you ask for.

- The books lie flat in a stack. The hinge runs along one long side. The
  default closure is three snap latches: one in the middle of the other long
  side and one in the middle of each end. Each is a springy tab on the lid
  with a window that clicks over a bump on the base; press the tabs outward
  to open. The end tabs' finger pull is 0.8 mm (`--end-tab-pull`), not the
  front's 1.5 mm, because it adds to the case's length: that keeps the
  Thinspace halves on a 220 mm bed. A book too narrow for a tab between the
  end wall's rounded corners gets the front tab only.
  `--sealed` swaps them for a gasket and four locking latches (see below).
- The case splits at half its height, so base and lid are the same height.
  Each half prints on its back, outer face on the bed. **Turn on supports,
  touching the build plate only** (no supports on the part itself).
- Unsealed cases have a lap lip at the seam (front and both ends) that lines
  the lid up and keeps dust out.

## Hinge styles

| `--mode` | Files | How it works |
|---|---|---|
| `inplace` (default) | `…-inplace.stl` | One print: base and lid lie side by side, open flat, already hinged. A solid 5 mm pin, printed as part of the base, runs through every knuckle, so nothing needs assembling. The pin's underside comes to a 45-degree point and the lid holes have pointed roofs, so it prints without supports. Needs a bed about 2 × case width + 15 mm wide. |
| `pinned` | `…-base.stl`, `…-lid.stl`, `…-hinge-pin.stl` | Base and lid each print on their back. The pin file is a printed 5 mm hinge rod, lying flat, with a head on one end, plus two snap clips (one spare). Push the rod through the knuckles from the head end, then press a clip sideways onto the groove at the far end. The head and the clip stop it sliding out either way; lever the clip off with a small screwdriver to take it apart. Use this when the open case doesn't fit the bed. |
| `both` | all of the above | |

The knuckles are 11 mm across (`--knuckle-r 5.5`) round a 5 mm pin
(`--pin-d 5`), so about 2.4 mm of plastic surrounds the hole. The case has
five knuckles, each about 38 mm long. The printed pin lies flat on the bed,
so its layers run along its length, which is its strong direction.

Each knuckle is braced by ribs on the outside of the hinge wall: 2.4 mm
plates (`--rib-t`, 0 for none), one flush with each end of the knuckle and
more between so they're at most 20 mm apart (`--rib-spacing`). A rib runs
from the knuckle all the way to the floor (base) or the top panel (lid), so
a twist on the knuckle goes into the panel instead of tearing the thin wall
where the knuckle's web used to stop (on the first sealed 2-book print, the
web reached 19 mm down a 27 mm wall, and the wall broke below it when the
fused hinge was forced free). The rib's sloping edge is steeper than 45
degrees, and the ribs stay inside the knuckle's own length, so they need no
supports and don't touch the other half as the lid swings.

The front wall gets ribs too, so it isn't the floppy side: 2.4 mm plates on
the outside of both halves, opposite each place two hinge knuckles meet, so
the base's and lid's ribs line up across the seam. On a plain case they stand
out 1.2 mm (`--front-rib-d`, 0 for none) and run each half's full height; on a
sealed case they fill the space under the rim flange, flush with it, so no
part gets bigger. Ribs that would land near a latch strap or snap tab are left
out. Each half prints standing on them, so they need no supports.

A picture guide to the sealed case's parts and how they work together is in
`explainer/`: `book-case-guide.jpg`, and an interactive 3D page
(`index.html`, served with `scene.json`; rebuild that with
`python explainer/export_scene.py`). Both show the pinned version with
the screw-on levers it had before 2026-12-26 (now latch straps, as below);
`explainer/export_scene.py` needs that older `bookcase.py` (commit 73512f2). `inplace-sealed-guide.jpg` shows the sealed print-in-place version:
how it lies on the bed and how a latch strap swings shut and clicks (rebuild
it with `python explainer/inplace_guide.py`).

## Sealed (splash-proof) cases: `--sealed`

- **Gasket.** A groove runs right round the base rim and a tongue on the lid
  presses into it. The rim has a 4.4 mm flange so the groove fits, with a
  45-degree chamfer under it for printing.
- **Latch straps, printed with the lid**, in both modes: no screws, nothing
  to assemble. In `inplace` the whole case is one print; in `pinned` the
  straps print hinged to the lid, so the lid file carries them.
  - `--straps 4`: two on the front, one on each end.
  - `--straps 6`: two on the front and two on each end, each end's pair
    spaced like the front's (a quarter of the way in from each corner). With
    four, the corners by the hinge are held only by the lid's stiffness
    between the end strap and the first lid knuckle, and a printed case
    leaked there; six hold those corners too. The surest seal, two more
    straps to work. Needs a book at least 62 mm wide (63 with `--light`).
  - `--straps 3`: all three on the front, the end ones as near the corners
    as they fit. The lid prints without the end straps folded out from it,
    so it is as long as the base (for Thinspace, 182 × 217 mm instead of
    182 × 265). But the middle of each end is held down only by the lid's
    stiffness, so water-test it. Needs a book at least 86 mm tall.
  - `--straps auto` (default): with `--bed`, the first of these that fits:
    four straps; four with a narrower rim; three; three with a narrower
    rim. Worked out from each case's real size, never a table.
  - **Narrower rim**: the rim (wall plus flange) is 6 mm. When a sealed case
    misses `--bed` by a little, it narrows in 0.1 mm steps, only as far as
    the bed needs, down to the narrowest that still leaves 1 mm of plastic
    each side of the gasket groove and room for the strap hook under the
    flange (5.5 mm with light walls; regular walls' 1.6 mm wall leaves the
    hook room only down to 5.8). Not when `--flange` is given.
  - `--twist`: **twist-on straps** instead, in a file of their own
    (`…-straps.stl`), four or three like the built-in ones. Built-in straps hang from the lid's top edge, so
    they are as long as the case half is deep, and folded out to print they
    make a deep lid huge (five Thinspace books: 233 × 366 mm). A twist-on
    strap hangs from a bar on the lid just above the rim, so it is about
    29 mm long whatever the depth, and the lid stays 162 × 225 mm from one
    book to five (a 250 × 210 bed).
    The bar is 4 mm round with vertical flats 2.8 mm apart (`--twist-bar-d`,
    `--twist-flat`), pointed toward the lid's top so it bridges between its
    lugs as the lid prints upside down. The strap's end is a round hook with
    a 3.4 mm slot that faces the lid wall when latched. To fit one, hold it
    straight out from the lid (the slot then faces down), drop the slot over
    the bar's narrow side, and swing it down. From latched to 60 degrees open
    the bar is at least 3.85 mm across the slot, so it can't come off; it
    passes only from 77 degrees to straight out. Nothing bends, so it doesn't
    wear. The strap prints on its side, so each layer draws the hook, slot
    and click ridge exactly and the strap's pull runs along its layers. It
    hangs with 0.3 mm of play (`--twist-clear`), against 0.75 mm for the
    built-in strap's stubs. The hook, ramp, click and catch are the same.

  Until 2026-12-26 the two-piece version used turn-lock levers on M3
  screws instead. Their screw bosses on the ends made the Thinspace base
  167 × 234 mm; with straps it is 158 × 217.
  - **How a strap works.** Each strap
    hangs from a small hinge on the lid's top edge: a 3 mm stub pin sticks
    out of each side of the strap's 8 mm knuckle into a round hole in the lid
    knuckle beside it. To close, swing the strap down: the
    hook at its foot slides under the base rim, a ramp on the hook pulls the
    lid down and squeezes the gasket by 20%, and a ridge on the hook clicks
    into a groove under the rim. To open, pull the tab at the foot of the
    strap outward. A strap printed folded out lies flat on the bed.
    It is as long as the case half is deep, so on a deep case (five books)
    the straps folded out make the lid print much bigger than the base.
    A strap and the lid knuckles beside it all touch the bed, and the first
    layer is squashed wider than the rest: on the first print, with 0.5 mm
    between them, the straps welded shut. Now the gap is 0.8 mm
    (`--strap-gap`), the edges on the bed either side of it have a 0.6 mm 45°
    bevel (`--bed-chamfer`), so the first layer has 2 mm, the strap knuckle
    clears the lid wall by 0.8 mm (`--strap-wall-gap`), and the lid knuckles'
    webs run down the wall to the flange, to brace them.
    The first print also had a 3 mm pin, part of the lid, bridging 15 mm
    across the strap with 0.45 mm under it: PETG sags more than that over
    a span that long. Now the pin is two stubs on the strap, each held at
    one end and sticking out 5.3 mm, with 0.5 mm round them
    (`--strap-pin-clear`, default `--pin-clear` + 0.05). Their holes are
    round, not pointed: a hole that short bridges fine, and a pointed roof
    would face the way the strap pulls. A latched strap rests at the bottom
    of that play (0.75 mm), so the gasket would lift the lid that much
    before the strap took hold, which on the first print left the gasket
    squeezed only about 0.07 mm of the 0.52 mm. The hook is now raised by
    the play, and the checks model the strap resting on its stubs.
    On the first print the catch under the base rim had no indentation you
    could see: its groove was 0.4 mm deep, cut into a ledge that prints as a
    bridge, so it sagged away. The catch is now a 45° V-notch 1 mm deep and
    2 mm wide (`--strap-catch`), which needs no bridge at its top, and the
    hook's ridge is 0.5 mm tall (`--strap-detent`). Latching now takes about 1 mm of press on the lid instead of
    0.75 mm; the notch leaves 1.2 mm of plastic under the gasket groove.
- **Hinge.** Either style. The gasket pushes the lid up until the hinge holes
  sit on the pin; the script works out how far that is from the holes' actual
  pointed shapes (0.99 mm in-place with the PETG gap, 0.85 mm with the PLA
  gap, 0.71 mm pinned) and deepens the groove to match, so the squeeze along
  the back is the same as at the latches.
- **Gasket choice:** `--gasket cord` (default) or `--gasket tpu`, which also
  writes a printed TPU gasket for the groove: a flat 0.6 mm strip on the
  groove floor with a thin lip standing on it, 0.9 mm wide (two 0.45 mm
  lines) and leaning outward about 30 degrees. TPU, even 85A, is several
  times stiffer than 50A silicone, so a solid or hollow ring squeezed as far
  as the cord needs far more force than the latch straps give (the first
  printed ring stopped them closing). The lip bends over instead, like a
  wiper blade, and pushes back about as hard as the cord; printed, it seals
  and the straps close over it. **Print it in soft TPU, 85A** (e.g. Siraya
  Tech Flex TPU 85A at 220 °C, 45 °C bed, 25 mm/s): harder 95A TPU makes the
  lip stiffer. Press it into the groove strip down, lip up and leaning
  outward. `--tpu-base`, `--tpu-lip` and `--tpu-lean` change the strip, the
  lip's width and its lean.

### What to buy (per case)

| Part | What | Notes |
|---|---|---|
| Gasket | Soft silicone cord, 50A, 0.103 in (2.62 mm). E.g. USA Sealing ZUSA-RC-575, 10 ft ([Amazon B07Y5N49TC](https://www.amazon.com/dp/B07Y5N49TC)), or the 25 ft ZUSA-RC-1536 ([B08ZLTG9F8](https://www.amazon.com/dp/B08ZLTG9F8)) | 700 mm per Thinspace case, so 10 ft makes 4 cases and the 25 ft roll makes 10. Soft (50A) needs about half the latch force of the usual 70A. |

Cut the cord 1 to 2 mm longer than printed, press it into the groove, and put
the butt joint in the middle of the back. A dab of RTV silicone sealant holds
the joint (ordinary superglue doesn't bond silicone without a primer).

Or print the gasket instead (`--gasket tpu`, in soft 85A TPU; see Gasket
choice above): one piece, no joint, nothing to buy but the filament.

If you use a different cord, pass its size with `--cord-d`. The groove,
tongue and strap hooks all follow from it.

### Testing a sealed case

Put a paper towel inside, latch it, and run it under a tap or leave it in the
rain for a while, then check the towel. To test the walls themselves, fill the
base with water and leave it overnight.

## Strap loops for carrying: `--carry`

`--carry` adds two strap loops on the hinge side of the base, toward the
middle, so the case can hang from a shoulder strap like a bag. Each loop is a
flat bar that stands out about 10 mm from the hinge wall, flush with the
floor, so it prints on the bed with no support. Its slot is 26 mm long and
5 mm wide: 25 mm (1 in) webbing threads up through it and round the bar,
under the hinge rod, or a bag strap's snap hook clips round the bar. Worn, the
case hangs hinge side up, so the lid hangs shut and the latches face down and
forward.

Each loop sits in a gap in the hinge, between two of the base's knuckles,
right under them: the top of its 6 mm bar is level with the bottom of the
knuckles, so the case hangs from the hinge line. Its solid ends are braces:
each runs into the base knuckle beside the gap and down the wall, with a 45°
underside that prints without support, so a strap's pull goes straight into
the hinge, not into the loop alone. Printed, the bar bridges the 26 mm from
one brace to the other. The hinge then has 9 knuckles in three groups
(5 on a short book). The loops stay within the hinge knuckles' reach, so no
file needs a bigger bed, and the design check confirms the slot stays clear of
the lid and the hinge rod. Books under about 93 mm tall are too short for
loops and a hinge; `--carry-w` makes the slot shorter for narrower straps.

File names get `-carry` (e.g. `thinspace-2book-plain-carry-base.stl`).
Options: `--carry-w` (slot length, 26), `--carry-slot` (slot width, 5),
`--carry-bar` (bar width, 5), `--carry-t` (bar thickness, 6, kept 1 mm above
the floor), `--carry-post` (solid length either end of the slot, 5).

Untested in print so far: hang a full case and give it a firm tug before you
trust it on your shoulder.

## Usage

```sh
python3 -m venv ~/.venvs/cad && ~/.venvs/cad/bin/pip install manifold3d trimesh numpy
# the whole organized set for one book (all styles, both ways of printing), into a new folder
~/.venvs/cad/bin/python catalog.py --name thinspace --width 133.35 --height 203.2 \
    --thickness 24.64 --out thinspace
~/.venvs/cad/bin/python catalog.py --coupon --out test-pieces      # the test pieces
# or one style at a time, all files in one folder
~/.venvs/cad/bin/python bookcase.py --width 5.25 --height 8 --thickness 0.97 --units in \
    --counts 1,2,3,4,5 --mode both --name thinspace --out stl
# sealed: --mode inplace gives one print with printed latch straps,
# --mode pinned gives base, lid (with its straps) and rod, --mode both gives both
~/.venvs/cad/bin/python bookcase.py --width 5.25 --height 8 --thickness 0.97 --units in \
    --counts 1 --mode both --sealed --light --bed 220x220 --name thinspace --out stl
```

`catalog.py` passes any other option on to `bookcase.py` (e.g.
`--material pla`), and `--zips DIR` also writes one zip per folder, each with
the fit gauge and guide inside.

The run lists the inside and outside size of each case, and for every file
its size, weight if printed solid, and the smallest common printer it fits:
the bed, with the part turned to any angle and 2 mm clear each side, and the
build height, for the part as it lies on the bed. When no listed printer is
big enough it says the width x depth x height the part needs.
`--bed 220x220x250` (bed width x depth x build height; the height is
optional) adds a note for any file that won't fit your printer. There is no
fixed cap on how tall a stack of books can be: your printer is the limit. It also checks each design: the lid
swings from closed to flat open without touching the base, the in-place
print comes out as separate bodies, and the books fit. It exits with status
1 if any check fails.

### JavaScript port and the website

`js/bookcase.mjs` is the generator ported to plain JavaScript on manifold's
WebAssembly build (`manifold-3d`, the same 4.0.0 version as the Python
package). It runs unchanged in Node and in a browser Web Worker, and powers
the case maker at jeremiahjohn.org/thinspace/case, where each visitor's own
browser builds their files. `js/parity.mjs` runs 16 parameter sets through
both versions and fails on any difference in files, sizes, beds, check
messages or triangle counts, or a volume more than 1e-4 apart (they agree to
about 1e-14). After changing `bookcase.py`, make the same change in
`bookcase.mjs`, then:

```sh
cd js && npm ci && PYTHON=~/.venvs/cad/bin/python node parity.mjs   # must print PASS
bash ~/www/glass11.jeremy/web/frontend/scripts/sync-book-case.sh   # copy it to the site
```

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
| in-place hinge prints fused | raise `--pin-clear` (0.45 PETG, 0.35 PLA) and/or `--knuckle-gap` (0.5) |
| latch too stiff, or the tab cracks | lower `--engage` (1.0) or `--tab-t` (1.8), or print in PETG if you used PLA |
| latch too loose | raise `--engage` |
| pinned: rod won't go in | raise `--pin-r-base` (2.65) / `--pin-r-lid` (2.85), or run a 5.5 mm drill through the knuckles |
| pinned: clip won't snap on, or falls off | lower or raise `--clip-snap` (0.25) |
| sealed: lid won't latch | lower `--compress` (0.20) |
| sealed: leaks | raise `--compress` (try 0.25) |
| sealed: strap too loose / too stiff to click | change `--strap-detent` (0.5); the notch it drops into is `--strap-catch` (1.0) |
| sealed, three straps: leaks at the ends | use `--straps 4` (the lid needs a bigger bed), or `--twist` |
| sealed: leaks at a corner by the hinge | use `--straps 6`: two straps on each end, one near that corner |
| twist-on strap won't go over the bar, or is loose on it | raise or lower `--twist-clear` (0.3) |
| sealed: strap prints fused | raise `--strap-gap` (0.8), `--bed-chamfer` (0.6) or `--strap-pin-clear` (0.5 PETG, 0.4 PLA) |
| hinge tears the wall when forced | keep the ribs (`--rib-t` 2.4); free a fused hinge with a little rocking, not one hard twist |
| hinge turns but rattles | lower `--pin-clear` by 0.05 at a time |
| case too floppy when empty | raise `--floor` (1.6) to 2.0 |
| want it lighter still | `--light` (1.2 mm walls and panels; the panels flex more than twice as much as at 1.6) |
| sealed in-place: strap hook too stiff to swing under the rim | lower `--strap-ramp-deg` (30) or `--compress` |

Run `--help` for every option.

## Print first

1. `test-pieces/`: tiny cases for a 40 × 60 × 20 mm block, in every style,
   laid out like the full set. They test the hinge and latch on your printer
   before you spend 150 to 400 g on a real case. Plain in-place is about
   38 g (26 g light), sealed in-place about 59 g, sealed two-piece about 52 g.
2. `<name>-fit-gauge.stl`: a 1.2 mm frame with the case's inside footprint
   (with the roundest inside corner of any style, so a book that drops in
   fits them all). Drop a book into it to check width and height.
   `<name>-fit-bands.stl`: two 1.2 mm rings with a one-book case's inside
   section, across its width and along its height. Slide the book through
   each: they check its thickness as well.

Slicer settings: 0.2 mm layers, 100% infill, supports touching the build
plate only. Print every part solid: the hinge knuckles, latches, straps and rim take the load, and sparse
infill under them is a weak point. Weights here are for PETG, the default
`--material`; `--material pla` uses PLA's density and a 0.35 mm hinge gap instead of 0.45. PETG is tougher
and kinder to the latches, and takes more heat (it softens near 80 °C, PLA
near 60 °C), though a dashboard in summer sun can still be too hot for it.
It is stringier and sticks to itself more, hence the wider hinge gap, so
print the test coupon first and print slowly over the hinges.

### Weight

Most of a case's weight is the two big flat panels, then the walls and the
sealed rim. The sealed defaults are 1.6 mm walls (the rim flange, 6 mm wide
with the wall, stiffens the opening and carries the latches) and 1.6 mm
panels. The hinge knuckles, pins, latch straps and flange are the same size
as before. A panel's stiffness goes with the cube of its thickness, so the
1.6 mm panels are about half as stiff as 2.0 mm ones. They flex if you press
an empty case; with books inside, the books hold them. Thinning the walls
and panels this way took the sealed in-place cases from about 309 to 258 g
(1 book) and 533 to 411 g (5 books) in PETG.

`--light` goes further with the same outside size, hinges and latches:
1.2 mm walls (3 lines of a 0.4 mm nozzle) and 1.2 mm panels, with the rim
flange widened to 4.8 mm so the rim stays 6 mm and the gasket groove keeps
1.3 mm walls each side. The panels are about 40% as stiff as the 1.6 mm ones,
and 3-line walls leave less margin for a leak, so test the sealed light case
under a tap before trusting it. Files get `-light` in their names, so both
versions sit side by side.

The weights given are for the parts printed solid, at 100% infill, which is
how they should be printed.

For the plain (unsealed) case, `--light` gives 1.6 mm walls and 1.2 mm
panels. The lap lip and the notch it fits into share the wall, so a thinner
wall would leave the lid only 0.55 mm thick beside the notch. A 0.4 mm band
round the outside of the lid at the seam (45° chamfer, no supports) keeps it
at 0.95 mm, as with 2.4 mm walls, and the snap tabs sit 0.4 mm further out
to clear it.

## Thinspace set (`thinspace/`)

Book 5.25 × 8 × 0.97 in (133.35 × 203.2 × 24.64 mm, 386 pages; from Amazon's
listing and the cover file's spine width).

| Books | Inside (mm) | Closed outside (mm) | In-place footprint × height |
|---|---|---|---|
| 1 | 134.9 × 204.8 × 26.2 | 139.8 × 209.6 × 29.4 | 297 × 216 × 24 |
| 2 | 134.9 × 204.8 × 51.5 | 139.8 × 209.6 × 54.7 | 297 × 216 × 37 |
| 3 | 134.9 × 204.8 × 76.7 | 139.8 × 209.6 × 79.9 | 297 × 216 × 50 |
| 4 | 134.9 × 204.8 × 102.0 | 139.8 × 209.6 × 105.2 | 297 × 216 × 62 |
| 5 | 134.9 × 204.8 × 127.2 | 139.8 × 209.6 × 130.4 | 297 × 216 × 75 |

Plain in-place cases are about 297 × 216 mm, so they need a bed over 300 mm
(the light ones, 294 mm, just fit a 300 × 300 bed). The two-piece halves are
about 155 × 216 mm with the end tabs and fit a 220 × 220 bed (Ender 3).

Sealed cases are 146.9 × 216.8 mm at the rim, and the two-piece base is
158 × 217 mm with the knuckles. That is 0.8 mm too long for a 220 × 220 bed
with the 2 mm margin kept for the skirt, so with `--bed 220x220` the rim
narrows to 5.6 mm (light walls): the base is 158 × 216 and fits the Ender 3,
with three straps on the front (built in, one book; twist-on, one to five).
The two-piece lid prints with its straps folded out:

| Books | Lid, 4 straps | Lid, 3 straps |
|---|---|---|
| 1 | 182 × 265 | 182 × 217 |
| 3 | 208 × 315 | 208 × 217 |
| 5 | 233 × 366 | 233 × 217 |

So on a 250 × 210 bed (Prusa MK4S) `--straps auto` gives the one-book
case three straps. The end straps matter for the seal: clamped only near
its corners, the 147 mm end of the lid may bow off the gasket.

The sealed in-place print lies open, with the straps folded out flat around
the lid. A strap is as long as the case half is deep, so the deeper cases
need more bed:

| Books | Sealed in-place footprint × height | PETG, solid |
|---|---|---|
| 1 | 331 × 268 × 20 | ~258 g |
| 2 | 344 × 293 × 33 | ~298 g |
| 3 | 357 × 318 × 45 | ~336 g |
| 4 | 369 × 344 × 58 | ~373 g |
| 5 | 382 × 369 × 71 | ~411 g |

All of them fit the Neptune 3 Max's 420 × 420 bed; none fit the Ender 3.
