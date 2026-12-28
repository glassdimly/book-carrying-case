// parity.mjs: run the same parameter sets through bookcase.py (via
// parity_ref.py) and bookcase.mjs, and compare every output file.
//
//   node parity.mjs                 # all sets
//   node parity.mjs coupon odd      # only sets whose id contains one of these words
//   PYTHON=/path/to/python node parity.mjs
//
// Fails (exit 1) on: any relative volume difference above 1e-4, or any
// difference in file names, file metadata (size, bed, weight, part...),
// problems from the checks, or beds. Also compares surface area, bounding box,
// vertex and triangle counts and the full log, and checks the STL bytes.
// This is a Node-only test script; bookcase.mjs itself is not.

import {spawn} from 'node:child_process';
import {writeFileSync, mkdirSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {dirname, join} from 'node:path';
import {tmpdir} from 'node:os';
import Module from 'manifold-3d';
import {defaults, validate, generate} from './bookcase.mjs';

const HERE = dirname(fileURLToPath(import.meta.url));
const PYTHON = process.env.PYTHON || 'python3';  // one with manifold3d 4.0.0 and trimesh, e.g. PYTHON=~/.venvs/cad/bin/python
const TMP = join(tmpdir(), 'bookcase-parity');
const VOL_TOL = 1e-4;

const THIN = ['--width', '133.35', '--height', '203.2', '--thickness', '24.64', '--name', 'thinspace'];
const COUPON = ['--width', '40', '--height', '60', '--thickness', '20', '--counts', '1', '--name', 'test-piece'];
const STYLES = {
  plain: [],
  light: ['--light'],
  sealed: ['--sealed', '--gasket', 'tpu'],
  'sealed-light': ['--sealed', '--light', '--gasket', 'tpu'],
};
const SETS = [];
for (const [st, extra] of Object.entries(STYLES)) {
  SETS.push({id: `thinspace-${st}`, args: [...THIN, '--counts', '1,5', '--mode', 'both', ...extra]});
}
for (const [st, extra] of Object.entries(STYLES)) {
  SETS.push({id: `coupon-${st}`, args: [...COUPON, '--mode', 'both', ...extra]});
}
SETS.push({id: 'odd-110x178x12-n3-pla', args: ['--width', '110', '--height', '178', '--thickness', '12', '--counts', '3',
  '--mode', 'both', '--material', 'pla', '--name', 'odd-a']});
SETS.push({id: 'odd-216x279x30-n2-sealed-cord-bed220', args: ['--width', '216', '--height', '279', '--thickness', '30',
  '--counts', '2', '--mode', 'both', '--sealed', '--bed', '220x220', '--name', 'odd-b']});
// latch straps: auto on a 250 x 210 bed (the two-piece lid falls back to
// three, the one-piece print fits neither way so keeps four), and three forced
SETS.push({id: 'thinspace-sealed-light-auto-bed250x210', args: [...THIN, '--counts', '1', '--mode', 'both', '--sealed', '--light',
  '--bed', '250x210']});
SETS.push({id: 'short-sealed-3straps', args: ['--width', '60', '--height', '100', '--thickness', '15', '--counts', '1',
  '--mode', 'both', '--sealed', '--straps', '3', '--name', 'short-3']});
// twist-on straps: Thinspace 1 and 5 books (low knuckles on a deep lid),
// and a small odd book with light walls and strap loops
SETS.push({id: 'thinspace-sealed-twist', args: [...THIN, '--counts', '1,5', '--mode', 'both', '--sealed', '--twist']});
// a 220 bed: three straps on the front and a narrowed rim (built in for 1
// book; twist-on for 1 and 5, with the TPU gasket at that rim)
SETS.push({id: 'thinspace-sealed-light-ender', args: [...THIN, '--counts', '1', '--mode', 'pinned', '--sealed', '--light',
  '--bed', '220x220']});
SETS.push({id: 'thinspace-sealed-twist-light-ender', args: [...THIN, '--counts', '1,5', '--mode', 'pinned', '--sealed', '--twist',
  '--light', '--gasket', 'tpu', '--bed', '220x220']});
// a printer too short for the tall case: build height rules out the 8-book halves
SETS.push({id: 'thinspace-plain-short-printer', args: [...THIN, '--counts', '2,8', '--mode', 'pinned', '--light',
  '--bed', '300x300x100']});
// six straps: two on each end as well, built in (in place and two piece) and twist-on
SETS.push({id: 'thinspace-sealed-light-carry-6straps', args: [...THIN, '--counts', '1', '--mode', 'both', '--sealed', '--light',
  '--carry', '--gasket', 'tpu', '--straps', '6']});
SETS.push({id: 'thinspace-sealed-twist-6straps', args: [...THIN, '--counts', '5', '--mode', 'pinned', '--sealed', '--twist',
  '--straps', '6']});
SETS.push({id: 'odd-sealed-twist-light-carry', args: ['--width', '90', '--height', '140', '--thickness', '18', '--counts', '2',
  '--mode', 'both', '--sealed', '--twist', '--light', '--carry', '--name', 'odd-t']});
// strap loops: Thinspace plain and sealed, both modes
SETS.push({id: 'thinspace-carry', args: [...THIN, '--counts', '1,3', '--mode', 'both', '--carry']});
SETS.push({id: 'thinspace-sealed-light-carry', args: [...THIN, '--counts', '2', '--mode', 'both', '--carry', '--sealed',
  '--light', '--gasket', 'tpu']});
// hinge ribs and strap bevels off, strap gaps changed
SETS.push({id: 'odd-sealed-noribs-gaps', args: [...COUPON, '--mode', 'inplace', '--sealed', '--rib-t', '0',
  '--bed-chamfer', '0', '--strap-gap', '0.6', '--strap-wall-gap', '0.5', '--strap-pin-clear', '0.5']});
// too narrow for end tabs: the plain case gets the front tab only
SETS.push({id: 'odd-20x60x8-narrow', args: ['--width', '20', '--height', '60', '--thickness', '8', '--counts', '1',
  '--mode', 'both', '--name', 'odd-c']});
// in range for validate(), and (all but the first) bad enough that the checks
// report problems, so the problem messages themselves are compared
const PROBLEMS = {
  'thick-wall-small-knuckle': ['--wall', '6', '--knuckle-r', '4.85', '--knuckle-gap', '0.2'],
  'no-clearance': ['--clear-xy', '0', '--per-book', '0', '--clear-z', '0'],
  'tall-flanges': ['--sealed', '--flange-h', '15', '--flange-h-lid', '15', '--tongue-h', '4'],
  'big-strap-knuckle': ['--sealed', '--strap-tab', '15', '--strap-w', '6', '--strap-lk', '2', '--strap-kr', '8', '--strap-t', '2'],
  'thin-wall-tall-lip': ['--tab-flex', '40', '--tab-t', '4', '--engage', '3', '--lip-h', '6', '--wall', '1.0', '--lip-clear', '0.05'],
};
for (const [id, extra] of Object.entries(PROBLEMS)) {
  SETS.push({id: `problems-${id}`, args: [...COUPON, '--mode', 'both', ...extra]});
}
SETS.push({id: 'thinspace-inches-plain-inplace', args: ['--width', '5.25', '--height', '8', '--thickness', '0.97',
  '--units', 'in', '--counts', '1', '--name', 'thin-in']});

/** bookcase.py CLI args -> defaults() input (the same names as argparse dests). */
function argsToParams(args) {
  const p = {};
  const flags = new Set(['--sealed', '--light', '--carry', '--twist']);
  for (let i = 0; i < args.length; i++) {
    const k = args[i];
    if (flags.has(k)) { p[k.slice(2)] = true; continue; }
    const v = args[++i];
    const key = k.slice(2).replace(/-/g, '_');
    if (key === 'counts') p.counts = v;
    else if (key === 'bed') p.bed = v.toLowerCase().split('x').map(Number);
    else if (['mode', 'gasket', 'name', 'material', 'units', 'straps'].includes(key)) p[key] = v;
    else p[key] = Number(v);
  }
  return p;
}

function runPython(sets) {
  return new Promise((resolve, reject) => {
    const py = spawn(PYTHON, [join(HERE, 'parity_ref.py')], {stdio: ['pipe', 'pipe', 'inherit']});
    let out = '';
    py.stdout.on('data', d => { out += d; });
    py.on('error', reject);
    py.on('close', code => (code === 0 ? resolve(JSON.parse(out)) : reject(new Error(`parity_ref.py exited ${code}`))));
    py.stdin.end(JSON.stringify(sets));
  });
}

function rel(a, b) {
  return Math.abs(a - b) / Math.max(Math.abs(a), Math.abs(b), 1e-12);
}

/** Read a binary STL back: triangle count, volume, extents. */
function parseStl(bytes) {
  const dv = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const n = dv.getUint32(80, true);
  if (bytes.byteLength !== 84 + 50 * n) throw new Error('STL length does not match its triangle count');
  let v6 = 0;
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  for (let t = 0; t < n; t++) {
    const o = 84 + 50 * t + 12;
    const p = [];
    for (let j = 0; j < 9; j++) p.push(dv.getFloat32(o + 4 * j, true));
    for (let k = 0; k < 3; k++) for (let j = 0; j < 3; j++) {
      lo[j] = Math.min(lo[j], p[3 * k + j]); hi[j] = Math.max(hi[j], p[3 * k + j]);
    }
    const [ax, ay, az, bx, by, bz, cx, cy, cz] = p;
    v6 += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx);
  }
  return {numTri: n, volume: v6 / 6, extents: [0, 1, 2].map(j => hi[j] - lo[j])};
}

const same = (x, y) => JSON.stringify(x) === JSON.stringify(y);

async function main() {
  const want = process.argv.slice(2);
  const sets = want.length ? SETS.filter(s => want.some(w => s.id.includes(w))) : SETS;
  mkdirSync(TMP, {recursive: true});
  writeFileSync(join(TMP, 'sets.json'), JSON.stringify(sets, null, 1));
  const pyPromise = runPython(sets);         // Python runs while the JS side does

  const wasm = await Module();
  wasm.setup();
  const jsResults = [];
  for (const s of sets) {
    const params = defaults(argsToParams(s.args));
    const errs = validate(params);
    if (errs.length) throw new Error(`${s.id}: validate() refused: ${errs.join('; ')}`);
    const t0 = performance.now();
    const r = generate(wasm, params);
    const dt = (performance.now() - t0) / 1000;
    console.error(`js ${s.id}: ${r.files.length} files, ${dt.toFixed(1)} s`);
    jsResults.push({id: s.id, seconds: dt, ...r});
  }
  const pyResults = await pyPromise;
  writeFileSync(join(TMP, 'ref.json'), JSON.stringify(pyResults));

  let failed = false;
  const rows = [];
  for (let i = 0; i < sets.length; i++) {
    const js = jsResults[i], py = pyResults[i];
    const fails = [], notes = [];
    const jn = js.files.map(f => f.name), pn = py.files.map(f => f.name);
    if (!same(jn, pn)) fails.push(`file names differ: js [${jn}] py [${pn}]`);
    let worstVol = 0, worstArea = 0, worstBox = 0, triDiff = 0, vertDiff = 0;
    for (const jf of js.files) {
      const pf = py.files.find(f => f.name === jf.name);
      if (!pf) continue;
      for (const k of ['mode', 'variant', 'books', 'part', 'size', 'material', 'grams_solid', 'fits_your_bed']) {
        if (!same(jf[k], pf[k])) fails.push(`${jf.name}: ${k} js ${JSON.stringify(jf[k])} py ${JSON.stringify(pf[k])}`);
      }
      if (!same(jf.bed, pf.bed)) fails.push(`${jf.name}: bed js ${JSON.stringify(jf.bed)} py ${JSON.stringify(pf.bed)}`);
      if (!same(jf.need, pf.need)) fails.push(`${jf.name}: need js ${JSON.stringify(jf.need)} py ${JSON.stringify(pf.need)}`);
      const a = jf.stats, b = pf.stats;
      worstVol = Math.max(worstVol, rel(a.volume, b.volume));
      worstArea = Math.max(worstArea, rel(a.area, b.area));
      for (let s = 0; s < 2; s++) for (let j = 0; j < 3; j++) worstBox = Math.max(worstBox, Math.abs(a.bbox[s][j] - b.bbox[s][j]));
      if (a.numTri !== b.numTri) { triDiff++; notes.push(`${jf.name}: triangles js ${a.numTri} py ${b.numTri}`); }
      if (a.numVert !== b.numVert) { vertDiff++; notes.push(`${jf.name}: vertices js ${a.numVert} py ${b.numVert}`); }
      const st = parseStl(jf.stl);
      if (st.numTri !== a.numTri || rel(st.volume, a.volume) > 1e-9) fails.push(`${jf.name}: STL bytes do not match the mesh`);
    }
    if (worstVol > VOL_TOL) fails.push(`worst relative volume difference ${worstVol.toExponential(2)} > ${VOL_TOL}`);
    if (!same(js.problems, py.problems)) fails.push(`problems differ: js ${JSON.stringify(js.problems)} py ${JSON.stringify(py.problems)}`);
    const logSame = same(js.log, py.log);
    if (!logSame) {
      const k = js.log.findIndex((l, j) => l !== py.log[j]);
      notes.push(`log differs at line ${k}: js ${JSON.stringify(js.log[k])} py ${JSON.stringify(py.log[k])}`);
    }
    failed ||= fails.length > 0;
    rows.push({id: sets[i].id, files: js.files.length, worstVol, worstArea, worstBox, triDiff, vertDiff,
               problems: js.problems.length, logSame, js: js.seconds, py: py.seconds, ok: fails.length === 0, fails, notes});
  }

  console.log('\nset                                    files  worst rel vol  worst rel area  bbox mm  tri/vert diff  problems  log  js s   py s   result');
  for (const r of rows) {
    console.log(`${r.id.padEnd(39)}${String(r.files).padStart(5)}  ${r.worstVol.toExponential(2).padStart(13)}  `
      + `${r.worstArea.toExponential(2).padStart(14)}  ${r.worstBox.toExponential(1).padStart(7)}  `
      + `${(r.triDiff + '/' + r.vertDiff).padStart(13)}  ${String(r.problems).padStart(8)}  ${r.logSame ? 'same' : 'DIFF'}  `
      + `${r.js.toFixed(1).padStart(5)}  ${r.py.toFixed(1).padStart(5)}  ${r.ok ? 'PASS' : 'FAIL'}`);
    for (const f of r.fails) console.log(`    FAIL: ${f}`);
    for (const n of r.notes) console.log(`    note: ${n}`);
  }
  const worst = Math.max(...rows.map(r => r.worstVol));
  console.log(`\n${failed ? 'FAIL' : 'PASS'}: ${rows.length} sets, ${rows.reduce((s, r) => s + r.files, 0)} files, `
    + `worst relative volume difference ${worst.toExponential(2)}`);
  process.exit(failed ? 1 : 0);
}

main().catch(e => { console.error(e); process.exit(2); });
