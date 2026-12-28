// bookcase.mjs: a faithful JavaScript port of ../bookcase.py.
//
// Generates 3D-printable clamshell cases for 1..N paperbacks of a given size,
// with manifold-3d (the same Manifold kernel and version, 4.0.0, as the Python
// manifold3d package), so the output matches bookcase.py part by part.
//
// Runs unchanged in Node 22 and in a browser Web Worker: no Node-only APIs and
// no import of manifold-3d. The caller loads the WASM module and passes it in,
// so the website decides where manifold.wasm is served from:
//
//   import Module from 'manifold-3d';           // or a served copy of manifold.js
//   import {defaults, validate, generate} from './bookcase.mjs';
//   const wasm = await Module({locateFile: () => '/static/manifold.wasm'});
//   wasm.setup();
//   const params = defaults({book_w: 133.35, book_h: 203.2, book_t: 24.64,
//                            counts: [1], sealed: true, gasket: 'tpu'});
//   const errors = validate(params);            // [] when the input is sane
//   const {files, problems, log} = generate(wasm, params);
//   // files[i].stl is a Uint8Array of binary STL
//
// See ../bookcase.py for the design notes; the comments here follow it. All
// dimensions are millimetres.
//
// Memory: Manifold and CrossSection objects live in WASM memory and must be
// freed with .delete(). generate() installs a small tracker on the module (a
// wrapper round every method that returns a Manifold or CrossSection) and frees
// every object it made before it returns, including on error. Objects made
// outside generate() are not touched.

export const VERSION = '1.0.0';

export const SEG = 96;          // circle segments for hinge and latch parts
export const CORNER_SEG = 32;   // segments for rounded box corners

/** Inches to millimetres, the same factor bookcase.py uses for --units in. */
export function inchesToMm(x) {
  return x * 25.4;
}

// Common printers: usable bed width x depth and build height, mm, as in
// bookcase.py (which gives the sources).
export const BEDS = [
  [180, 180, 180, 'Bambu A1 mini'],
  [220, 220, 250, 'Ender 3'],
  [250, 210, 220, 'Prusa MK4S'],
  [256, 256, 256, 'Bambu A1, P1S, X1'],
  [300, 300, 300, ''],
  [350, 350, 350, ''],
  [420, 420, 500, 'Neptune 3 Max'],
];
export const BED_MARGIN = 2.0;      // kept clear each side for the skirt and bed clips

// ---------------------------------------------------------------- parameters

/** Every bookcase.py option, by its argparse dest name, with its default.
 *  null means "resolved by defaults()" (as None does in parse_args). */
const OPTION_DEFAULTS = Object.freeze({
  book_w: null, book_h: null, book_t: null,       // mm (bookcase.py: --width etc. times units)
  counts: [1, 2, 3, 4, 5],
  mode: 'inplace',                                // inplace | pinned | both
  sealed: false,
  straps: 'auto',                                 // sealed: auto | 4 | 3 | 6 latch straps
  twist: false,                                   // sealed: twist-on straps, printed on their own
  gasket: 'cord',                                 // cord | tpu
  name: 'book',
  light: false,
  carry: false,                                   // strap loops for a shoulder strap
  bed: null,                                      // your printer's bed [w, d], or null
  material: 'petg',                               // petg | pla
  // fit
  clear_xy: 0.8, per_book: 0.6, clear_z: 1.0,
  // shell
  wall: null, floor: null, corner_r: 3.0, lip_h: 2.0, lip_clear: 0.25,
  // hinge
  knuckle_r: 5.5, knuckle_gap: 0.5, hinge_inset: 3.0, rib_t: 2.4, rib_spacing: 20.0, front_rib_d: 1.2, pin_d: 5.0, pin_tip: 0.25,
  pin_clear: null, roof: 0.6, pin_r_base: 2.65, pin_r_lid: 2.85, pin_flat: 0.4,
  head_r: 5.0, head_t: 2.0, clip_t: 1.6, clip_snap: 0.25, end_gap: 0.3,
  // strap loops (carry)
  carry_w: 26.0, carry_slot: 5.0, carry_bar: 5.0, carry_t: 6.0, carry_post: 5.0,
  // snap latch, unsealed
  tab_t: 1.8, tab_w: 24.0, tab_window_w: 16.0, tab_gap: 0.4, tab_flex: 16.0, engage: 1.0, end_tab_pull: 0.8,
  // sealed
  cord_d: 2.62, compress: 0.20, groove_w_factor: 1.3, tongue_h: 1.5, tongue_clear: 0.4,
  tpu_base: 0.6, tpu_lip: 0.9, tpu_lean: 1.2,
  flange: null, flange_h: 4.8, flange_h_lid: 5.5,
  // sealed, latch straps
  strap_w: 14.0, strap_t: 3.0, strap_kr: 4.0, strap_pin_d: 3.0, strap_lk: 4.5,
  strap_tab: 5.0, strap_detent: 0.5, strap_catch: 1.0, strap_ramp_deg: 30.0, strap_gap: 0.8, strap_wall_gap: 0.8, strap_pin_clear: null,
  twist_bar_d: 4.0, twist_flat: 1.4, twist_clear: 0.3,
  bed_chamfer: 0.6,
});

export const OPTION_NAMES = Object.freeze(Object.keys(OPTION_DEFAULTS));

/**
 * The complete parameter object: OPTION_DEFAULTS overlaid with `partial`, then
 * the same resolution as bookcase.py parse_args (wall, floor, flange,
 * pin_clear, strap_pin_clear and density from sealed, light and material).
 *
 * Book size: give book_w/book_h/book_t in mm, or width/height/thickness with
 * units 'mm' or 'in' (converted exactly as parse_args does). counts may be an
 * array of ints or a "1,2,3" string. Keys that are not options are dropped.
 *
 * @param {Object} [partial]
 * @returns {Object}
 */
export function defaults(partial = {}) {
  const a = {};
  for (const k of OPTION_NAMES) {
    const v = partial[k];
    a[k] = v === undefined ? OPTION_DEFAULTS[k] : v;
  }
  if (Array.isArray(a.counts)) a.counts = a.counts.slice();
  else if (typeof a.counts === 'string') {
    a.counts = a.counts.split(',').filter(c => c.trim()).map(c => Number(c.trim()));
  }
  if (Array.isArray(a.bed)) a.bed = a.bed.slice();
  a.units = partial.units === 'in' ? 'in' : 'mm';
  const k = a.units === 'in' ? 25.4 : 1.0;
  for (const [dim, key] of [['width', 'book_w'], ['height', 'book_h'], ['thickness', 'book_t']]) {
    if (partial[key] === undefined && partial[dim] !== undefined && partial[dim] !== null) {
      a[key] = Number(partial[dim]) * k;
    }
  }
  if (a.wall === null) a.wall = a.light ? (a.sealed ? 1.2 : 1.6) : (a.sealed ? 1.6 : 2.4);
  if (a.floor === null) a.floor = a.light ? 1.2 : 1.6;
  a.flange_auto = a.flange === null;              // makeCase may narrow it to fit a.bed
  if (a.flange === null) a.flange = Math.max(4.4, 6.0 - a.wall);   // same rim, and outside size, whatever the wall
  if (a.pin_clear === null) a.pin_clear = a.material === 'petg' ? 0.45 : 0.35;
  if (a.strap_pin_clear === null) a.strap_pin_clear = Math.round((a.pin_clear + 0.05) * 1000) / 1000;
  a.density = a.material === 'petg' ? 1.27 : 1.24;                  // g/cm3
  return a;
}

// [min, max] for each number option, in mm (strap_ramp_deg in degrees). Chosen
// to keep the geometry valid (relations between options are checked separately
// in validate()) and the run short. Exported so a form can use them as min/max.
export const LIMITS = Object.freeze({
  book_w: [20, 400], book_h: [20, 400], book_t: [2, 150],
  clear_xy: [0, 5], per_book: [0, 5], clear_z: [0, 10],
  wall: [1.0, 6.0], floor: [0.8, 5.0], corner_r: [0, 15], lip_h: [1.0, 6.0], lip_clear: [0.05, 1.0],
  knuckle_r: [3.0, 12.0], knuckle_gap: [0.2, 1.5], hinge_inset: [0, 20], rib_t: [0, 6.0], rib_spacing: [8, 100], front_rib_d: [0, 4.0],
  pin_d: [3.0, 10.0],
  pin_tip: [0, 1.0], pin_clear: [0.1, 1.0], roof: [0, 2.0], pin_r_base: [1.5, 6.5], pin_r_lid: [1.5, 7.0],
  pin_flat: [0, 1.0], head_r: [2.5, 12.0], head_t: [1.0, 5.0], clip_t: [0.8, 4.0], clip_snap: [0, 0.6],
  end_gap: [0.1, 1.0],
  carry_w: [10, 60], carry_slot: [3, 12], carry_bar: [3, 12], carry_t: [3, 15], carry_post: [3, 15],
  tab_t: [1.0, 4.0], tab_w: [8, 60], tab_window_w: [4, 56], tab_gap: [0.1, 2.0], tab_flex: [6, 40],
  engage: [0.3, 3.0], end_tab_pull: [0, 3.0],
  cord_d: [1.0, 6.0], compress: [0.05, 0.4], groove_w_factor: [1.05, 2.0], tongue_h: [0.5, 4.0],
  tpu_base: [0.2, 2.0], tpu_lip: [0.4, 3.0], tpu_lean: [0, 3.0],
  tongue_clear: [0.1, 1.0], flange: [2.0, 15.0], flange_h: [2.0, 15.0], flange_h_lid: [2.0, 15.0],
  strap_w: [6, 30], strap_t: [1.5, 6.0], strap_kr: [2.5, 8.0], strap_pin_d: [1.5, 8.0], strap_lk: [2.0, 10.0],
  twist_bar_d: [2.5, 8.0], twist_flat: [0.5, 3.5], twist_clear: [0.1, 1.0],
  strap_tab: [2.0, 15.0], strap_detent: [0.1, 1.0], strap_catch: [0.2, 2.0], strap_ramp_deg: [10, 60], strap_gap: [0.2, 2.0], strap_wall_gap: [0.2, 2.0],
  strap_pin_clear: [0.1, 1.2], bed_chamfer: [0, 1.5],
});
// mm of books in the biggest case: each half holds half the stack, and no
// printer validate() takes is taller than 1000 mm; the printer itself is
// the real limit (plan() and fits_your_bed check every part against it)
export const MAX_STACK = 2000;
export const MAX_COUNTS = 10;     // entries in counts
export const MAX_BOOKS = 30;      // books in one case (little books stack low)

/**
 * Human-readable errors for out-of-range or inconsistent input; [] if the
 * parameters are safe to pass to generate(). Expects the output of defaults().
 * @param {Object} a
 * @returns {string[]}
 */
export function validate(a) {
  const errs = [];
  if (!a || typeof a !== 'object') return ['parameters must be an object'];
  const num = k => typeof a[k] === 'number' && Number.isFinite(a[k]);
  for (const [k, [lo, hi]] of Object.entries(LIMITS)) {
    if (!num(k)) errs.push(`${k} must be a number`);
    else if (a[k] < lo || a[k] > hi) errs.push(`${k} must be between ${lo} and ${hi} (got ${a[k]})`);
  }
  for (const k of ['sealed', 'light', 'twist']) if (typeof a[k] !== 'boolean') errs.push(`${k} must be true or false`);
  const oneOf = (k, vals) => { if (!vals.includes(a[k])) errs.push(`${k} must be one of ${vals.join(', ')}`); };
  oneOf('mode', ['inplace', 'pinned', 'both']);
  oneOf('gasket', ['cord', 'tpu']);
  oneOf('straps', ['auto', '4', '3', '6']);
  oneOf('material', ['petg', 'pla']);
  if (typeof a.name !== 'string' || !/^[A-Za-z0-9][A-Za-z0-9_-]{0,39}$/.test(a.name)) {
    errs.push('name must be 1 to 40 letters, digits, - or _, starting with a letter or digit');
  }
  if (!Array.isArray(a.counts) || a.counts.length < 1 || a.counts.length > MAX_COUNTS) {
    errs.push(`counts must list 1 to ${MAX_COUNTS} book counts`);
  } else {
    if (a.counts.some(n => !Number.isInteger(n) || n < 1 || n > MAX_BOOKS)) errs.push(`each count must be a whole number from 1 to ${MAX_BOOKS}`);
    if (new Set(a.counts).size !== a.counts.length) errs.push('counts must not repeat');
  }
  if (a.bed !== null && a.bed !== undefined) {
    if (!Array.isArray(a.bed) || ![2, 3].includes(a.bed.length) || a.bed.some(v => typeof v !== 'number' || !(v >= 50 && v <= 1000))) {
      errs.push('bed must be [width, depth] or [width, depth, height], each 50 to 1000 mm');
    }
  }
  if (errs.length) return errs;     // the relations below need sane numbers

  // relations that keep the geometry valid
  const Wi = a.book_w + 2 * a.clear_xy, Li = a.book_h + 2 * a.clear_xy;
  const nMax = Math.max(...a.counts);
  if (nMax * (a.book_t + a.per_book) + a.clear_z > MAX_STACK) {
    errs.push(`the biggest case holds ${(nMax * (a.book_t + a.per_book)).toFixed(0)} mm of books; the limit is ${MAX_STACK} mm`);
  }
  const r = a.pin_d / 2;
  if (a.knuckle_r < r + a.pin_tip + a.pin_clear + a.roof + 1.0) {
    errs.push('knuckle_r is too small for the pin and its hole (needs pin_d/2 + pin_tip + pin_clear + roof + 1)');
  }
  if (a.pin_r_base < r || a.pin_r_base > r + 1.0) errs.push('pin_r_base must be from pin_d/2 to pin_d/2 + 1');
  if (a.pin_r_lid < a.pin_r_base || a.pin_r_lid > r + 1.5) errs.push('pin_r_lid must be from pin_r_base to pin_d/2 + 1.5');
  if (a.knuckle_r < a.pin_r_lid + a.roof + 1.0) errs.push('knuckle_r is too small for the pinned hinge hole (needs pin_r_lid + roof + 1)');
  if (a.pin_flat > r - 1.0) errs.push('pin_flat must leave at least 1 mm of the rod below its centre');
  const neck = r - 0.8;
  if (neck - a.clip_snap < 0.3) errs.push('clip_snap is too big for the pin: the clip mouth closes up');
  if (a.head_r < r + 1.0) errs.push('head_r must be at least pin_d/2 + 1');
  if (a.twist && a.twist_flat + a.twist_clear >= a.twist_bar_d / 2 - 0.15) {
    errs.push('twist_flat plus twist_clear must leave the bar at least 0.15 mm wider than the slot each side');
  }
  if (a.sealed && a.straps === '3' && !strap3Fits(a)) {
    errs.push(`three latch straps need a book at least ${Math.ceil(2 * (strap3End(a) + strap3Span(a)) - 2 * a.clear_xy)} mm tall (or use 4 straps)`);
  }
  if (a.sealed && a.straps === '6' && !strap6Fits(a)) {
    errs.push(`six latch straps need a book at least ${Math.ceil(strap6MinW(a) - 2 * a.clear_xy)} mm wide (or use 4 straps)`);
  }
  // strap loops sit in two gaps in the hinge, toward the middle
  const layout = hingeLayout(a, Li, a.hinge_inset);
  if (!layout) {
    errs.push(`strap loops need a book at least ${Math.ceil(2 * a.carry_w + 2 * a.knuckle_gap + 5 * (a.carry_post + 2.0) + 2 * a.hinge_inset - 2 * a.clear_xy)} mm tall (or a smaller carry_w)`);
  } else if (layout.s < 3.0) errs.push('hinge_inset leaves the hinge knuckles under 3 mm long');
  if (a.corner_r > Math.min(Wi, Li) / 4) errs.push('corner_r must be at most a quarter of the inside width');
  if (!a.sealed) {
    if (a.wall / 2 - a.lip_clear < 0.3) errs.push('lip_clear must leave at least 0.3 mm of lid wall beside the lip (wall/2 - lip_clear)');
    if (a.tab_window_w > a.tab_w - 4) errs.push('tab_window_w must be at least 4 mm narrower than tab_w');
    if (a.tab_window_w - 1.0 < 2.0) errs.push('tab_window_w is too small for the latch bump');
    if (a.tab_w > Li + 2 * a.wall - 2) errs.push('tab_w must fit the front wall: at most the inside height + 2 x wall - 2 mm');
  } else {
    const Gw = a.groove_w_factor * a.cord_d;
    if (Gw - 2 * a.tongue_clear < 0.6) errs.push('tongue_clear leaves the tongue under 0.6 mm wide');
    const back = a.wall + a.flange;
    if (Gw > back - 0.8) errs.push('the gasket groove is wider than the rim: lower cord_d or groove_w_factor, or raise flange');
    if (a.gasket === 'tpu') {
      // the lip's foot stays on the strip and its top under the tongue
      if (a.tpu_lean / 2 + a.tpu_lip / 2 > (Gw - 0.4) / 2) errs.push('tpu_lean and tpu_lip put the TPU lip off its strip');
      if (a.tpu_lean / 2 + a.tpu_lip / 2 > Gw / 2 - a.tongue_clear) errs.push('tpu_lean and tpu_lip put the top of the TPU lip outside the tongue');
      if (a.tpu_base > a.cord_d - 1) errs.push('tpu_base must leave at least 1 mm of TPU lip');
    }
    // latch strap hook must fit under the flange (bookcase.py raises SystemExit otherwise)
    const s = a.compress * a.cord_d + 0.2;
    const rHalf = a.strap_detent + 0.2;
    const uRc = 0.5 + s / Math.tan(a.strap_ramp_deg * Math.PI / 180) + 0.4 + rHalf;
    if (uRc + rHalf + 0.3 + 0.3 > a.flange) errs.push("latch strap: hook doesn't fit under the flange; raise flange or strap_ramp_deg");
    if (a.strap_pin_d / 2 + a.pin_tip + a.strap_pin_clear + a.roof + 0.8 > a.strap_kr) {
      errs.push('strap_kr is too small for the strap pin and its hole');
    }
    if (a.strap_t < a.strap_kr * 0.25 || a.strap_t > 2 * a.strap_kr) errs.push('strap_t must be from strap_kr/4 to 2 x strap_kr');
    // four latches: two on the front at 1/4 and 3/4 of the height, one on each end
    const span = a.strap_w + 2 * (a.strap_gap + a.strap_lk);
    const ri = Math.max(a.corner_r - a.wall, 0.5);
    if (span + 2 * ri + 2 > Wi) {
      errs.push(`sealed cases need a book at least ${Math.ceil(span + 2 * ri + 2 - 2 * a.clear_xy)} mm wide for the end latches`);
    }
    if (span / 2 + ri + 1 > Li / 4) {
      errs.push(`sealed cases need a book at least ${Math.ceil(4 * (span / 2 + ri + 1) - 2 * a.clear_xy)} mm tall for the front latches`);
    }
  }
  return errs;
}

export function variantName(a) {
  return (a.sealed ? 'sealed' : 'plain') + (a.sealed && a.twist ? '-twist' : '') + (a.light ? '-light' : '') + (a.carry ? '-carry' : '');
}

// ------------------------------------------------- Python-compatible format
// Log and problem lines match bookcase.py's f-strings exactly, including
// Python's round-half-to-even on exact ties.

function roundDecimal(x, d) {
  // exact decimal expansion of the double, then round half to even
  const neg = x < 0 || Object.is(x, -0);
  const s = Math.abs(x).toFixed(100);
  let [ip, fp] = s.split('.');
  const keep = fp.slice(0, d), rest = fp.slice(d);
  let digits = ip + keep;
  let up = false;
  if (rest[0] > '5') up = true;
  else if (rest[0] === '5') {
    if (/[1-9]/.test(rest.slice(1))) up = true;
    else up = (Number(digits[digits.length - 1]) % 2) === 1;
  }
  if (up) {
    const arr = digits.split('');
    let i = arr.length - 1;
    while (i >= 0) {
      if (arr[i] === '9') { arr[i] = '0'; i--; } else { arr[i] = String(Number(arr[i]) + 1); break; }
    }
    if (i < 0) arr.unshift('1');
    digits = arr.join('');
  }
  const il = digits.length - d;
  const out = d > 0 ? digits.slice(0, il) + '.' + digits.slice(il) : digits;
  return (neg ? '-' : '') + out;
}

/** Python format(x, '.{d}f'). */
export function fmtF(x, d) {
  return roundDecimal(x, d);
}

/** Python round(x, d) (round(x) when d is 0). */
export function pyRound(x, d = 0) {
  return Number(roundDecimal(x, d));
}

/** Python format(x, 'g'). */
export function fmtG(x) {
  if (x === 0) return Object.is(x, -0) ? '-0' : '0';
  if (!Number.isFinite(x)) return x > 0 ? 'inf' : x < 0 ? '-inf' : 'nan';
  const e = Number(x.toExponential(5).split('e')[1]);
  const strip = s => (s.includes('.') ? s.replace(/0+$/, '').replace(/\.$/, '') : s);
  if (e >= -4 && e < 6) return strip(fmtF(x, 5 - e));
  let [m, ex] = x.toExponential(5).split('e');
  const n = Number(ex);
  return strip(m) + 'e' + (n < 0 ? '-' : '+') + String(Math.abs(n)).padStart(2, '0');
}

function pyStr(v) {
  return v === null || v === undefined ? 'None' : String(v);
}

// ------------------------------------------------------- WASM object tracking

const TRACKED = Symbol.for('bookcase.mjs.tracked');
const SKIP = new Set(['constructor', 'delete', 'isDeleted', 'deleteLater', 'isAliasOf']);
const arenas = [];
let isHandle = () => false;

function track(v) {
  if (arenas.length === 0) return v;
  const top = arenas[arenas.length - 1];
  if (Array.isArray(v)) {
    for (const x of v) if (isHandle(x)) top.add(x);
  } else if (isHandle(v)) {
    top.add(v);
  }
  return v;
}

function wrapFunctions(obj) {
  for (const name of Object.getOwnPropertyNames(obj)) {
    if (name.startsWith('_') || SKIP.has(name) || ['length', 'name', 'prototype', 'arguments', 'caller'].includes(name)) continue;
    const desc = Object.getOwnPropertyDescriptor(obj, name);
    if (!desc || typeof desc.value !== 'function' || desc.value[TRACKED]) continue;
    const f = desc.value;
    const g = function (...args) { return track(f.apply(this, args)); };
    g[TRACKED] = true;
    Object.defineProperty(obj, name, {...desc, value: g});
  }
}

/** Install the tracker on a manifold-3d module (once). It changes nothing
 *  unless an arena is open, so other code using the module is unaffected. */
function installTracking(wasm) {
  if (!wasm[TRACKED]) {
    for (const C of [wasm.Manifold, wasm.CrossSection]) {
      wrapFunctions(C);                      // static constructors and batch ops
      let p = C.prototype;
      while (p && p !== Object.prototype) {  // methods live on the embind class prototype
        wrapFunctions(p);
        p = Object.getPrototypeOf(p);
      }
    }
    wasm[TRACKED] = true;
  }
  const {Manifold, CrossSection} = wasm;
  isHandle = x => x !== null && typeof x === 'object' && (x instanceof Manifold || x instanceof CrossSection);
}

function freeArena(set) {
  for (const o of set) {
    try { if (!o.isDeleted()) o.delete(); } catch (e) { /* already gone */ }
  }
  set.clear();
}

// Handles stored on a Case (groove_cut): they outlive the method that
// made them, up to the end of the case's root scope.
const persisted = new Set();

function handlesIn(v, out = []) {
  if (Array.isArray(v)) for (const x of v) handlesIn(x, out);
  else if (isHandle(v)) out.push(v);
  return out;
}

/** Keep a handle (or array of them) past the end of the current scope. */
function persist(v) {
  for (const h of handlesIn(v)) persisted.add(h);
  return v;
}

/** Free handles now (a Python temporary that dies here). */
function free(...vs) {
  for (const h of handlesIn(vs)) {
    persisted.delete(h);
    if (!h.isDeleted()) h.delete();
  }
}

/** Run fn with its own arena: every WASM object made inside is freed when it
 *  returns, except a returned handle (or nested array of handles) and any
 *  persisted handle, which move to the enclosing arena. A root scope frees
 *  persisted handles too.
 *
 *  Scoping every function this way also makes object lifetimes match the
 *  Python original, where a function's locals die when it returns. That
 *  matters beyond memory: Manifold flattens nested Booleans of the same kind
 *  into one batch only when no other handle refers to the inner node, so
 *  handles left alive change the triangulation (never the solid). */
function scope(fn, root = false) {
  const set = new Set();
  arenas.push(set);
  let result;
  try {
    result = fn();
  } finally {
    arenas.pop();
    const keep = handlesIn(result);
    for (const x of keep) set.delete(x);
    const up = [];
    for (const x of set) {
      if (persisted.has(x)) {
        if (root) persisted.delete(x);
        else { set.delete(x); up.push(x); }
      }
    }
    freeArena(set);
    track(keep);
    track(up);
  }
  return result;
}

/** fn wrapped so each call runs in its own scope. */
function scoped(fn) {
  return function (...args) { return scope(() => fn.apply(this, args)); };
}

// ---------------------------------------------------------------- helpers
// CS and M are the manifold-3d classes, set by generate() for its run.
let CS = null, M = null;

/** A CrossSection from contours (CCW outlines, Positive fill rule). */
function poly(contours) {
  return track(new CS(contours));
}

/** Python CrossSection.hull_points. */
function _hullPoints(pts) {
  return CS.hull([pts]);
}

/** Python Manifold.transform's 3x4 row-major matrix -> manifold-3d's
 *  column-major Mat4. */
function mat34(r) {
  return [r[0][0], r[1][0], r[2][0], 0,
          r[0][1], r[1][1], r[2][1], 0,
          r[0][2], r[1][2], r[2][2], 0,
          r[0][3], r[1][3], r[2][3], 1];
}

/** Rounded rectangle cross-section from (x0,y0) to (x1,y1). */
function _rrect(x0, y0, x1, y1, r) {
  r = Math.max(Math.min(r, (x1 - x0) / 2 - 0.01, (y1 - y0) / 2 - 0.01), 0.0);
  const sq = CS.square([x1 - x0 - 2 * r, y1 - y0 - 2 * r]).translate([x0 + r, y0 + r]);
  return r > 0 ? sq.offset(r, 'Round', 2.0, CORNER_SEG) : sq;
}

function _slab(cs, z0, z1) {
  return M.extrude(cs, z1 - z0).translate([0, 0, z0]);
}

function _box(x0, y0, z0, x1, y1, z1) {
  return M.cube([x1 - x0, y1 - y0, z1 - z0]).translate([x0, y0, z0]);
}

/** Extrude a cross-section drawn in (x, z) along +y from y0 to y1. */
function _alongY(cs, y0, y1) {
  return M.extrude(cs, y1 - y0).rotate([90, 0, 0]).translate([0, y1, 0]);
}

/** Extrude a cross-section drawn in (y, z) along +x from x0 to x1. */
function _alongX(cs, x0, x1) {
  return M.extrude(cs, x1 - x0).transform(mat34([[0, 0, 1, x0], [1, 0, 0, 0], [0, 1, 0, 0]]));
}

/** Circle with a 45-degree point, so a horizontal hole (or pin) prints
 *  without support. up=+1 points toward +z, -1 toward -z (in the (x, z)
 *  section). cap clips the point at that radius, leaving a short flat. */
function _teardrop(r, up, cap = null) {
  const circ = CS.circle(r, SEG);
  const k = r * Math.sqrt(0.5);
  let v = hullPoints([[-k, up * k], [k, up * k], [0, up * r * Math.sqrt(2)]]);
  if (cap !== null) v = v.intersect(CS.circle(cap, SEG));
  return circ.add(v);
}

/** How far `pin` can move along z (sign +1 up, -1 down) and stay inside
 *  `hole`, both (x, z) cross-sections that start concentric. */
function liftLimit(hole, pin, sign) {
  let lo = 0.0, hi = 5.0;
  for (let i = 0; i < 40; i++) {
    const mid = (lo + hi) / 2;
    if (scope(() => pin.translate([0, sign * mid]).subtract(hole).area()) < 1e-4) lo = mid;
    else hi = mid;
  }
  return lo;
}

function union(parts) {
  parts = parts.filter(p => p !== null && p !== undefined);
  return parts.length ? M.union(parts) : null;
}

const rrect = scoped(_rrect), slab = scoped(_slab), box = scoped(_box), alongY = scoped(_alongY),
  alongX = scoped(_alongX), teardrop = scoped(_teardrop), hullPoints = scoped(_hullPoints);

function range(a, b, step = 1) {
  const out = [];
  for (let i = a; i < b; i += step) out.push(i);
  return out;
}

/** Volume of a temporary, which is then freed. */
function tempVol(m) {
  const v = m.volume();
  free(m);
  return v;
}

// ---------------------------------------------------------------- design
/** Knuckles along the hinge, [[y from, y to, owner]], and the gaps for the
 *  strap loops, [[y from, y to]] (see bookcase.py hinge_layout). Null when
 *  carry loops don't fit. */
function hingeLayout(a, Li, inset) {
  const y0 = inset, y1 = Li - inset, g = a.knuckle_gap, L = y1 - y0;
  const run = (y, owners, s) => {
    const out = [];
    for (const o of owners) { out.push([y, y + s, o]); y += s + g; }
    return [out, y - g];
  };
  if (!a.carry) {
    const k = L > 100 ? 5 : 3;
    const s = (L - (k - 1) * g) / k;
    return {knuckles: run(y0, k === 5 ? ['base', 'lid', 'base', 'lid', 'base'] : ['base', 'lid', 'base'], s)[0], windows: [], s};
  }
  const W = a.carry_w, need = a.carry_post + 2.0;
  for (const [end, mid] of [[['base', 'lid', 'base'], ['base', 'lid', 'base']], [['lid', 'base'], ['base']]]) {
    const n = 2 * end.length + mid.length;
    const s = (L - 2 * W - (n - 3) * g) / n;
    if (s < need) continue;
    const [k1, ya] = run(y0, end, s);
    const [k2, yb] = run(ya + W, mid, s);
    const [k3] = run(yb + W, [...end].reverse(), s);
    return {knuckles: [...k1, ...k2, ...k3], windows: [[ya, ya + W], [yb, yb + W]], s};
  }
  return null;
}

class Case {
  constructor(a, n, mode = 'pinned', straps = 4, rim = null) {
    this.a = a; this.n = n; this.mode = mode;
    const w = a.wall, f = a.floor;
    // interior: x across the book's width, y along its height, z = stack
    this.Wi = a.book_w + 2 * a.clear_xy;
    this.Li = a.book_h + 2 * a.clear_xy;
    this.Di = n * (a.book_t + a.per_book) + a.clear_z;
    // outer half height (base and lid are the same height)
    this.Hh = Math.max(this.Di / 2 + f, 13.0);
    this.sealed = a.sealed;
    this.twist = a.sealed && a.twist;               // twist-on straps, printed on their own
    this.n_straps = a.sealed ? straps : 0;         // sealed: latch straps, 4, 3 or 6
    // rim flange, sealed only; rim: the whole rim (wall + flange), narrowed
    // by makeCase when that is what gets the case onto a.bed
    this.Fw = a.sealed ? (rim !== null ? rim - w : a.flange) : 0.0;
    this.back = w + this.Fw;                       // interior face to outer face at the rim
    this.ax = -this.back - (a.knuckle_r + a.knuckle_gap);   // hinge axis x (z = 0)
    this.ri = Math.max(a.corner_r - w, 0.5);       // inside corner radius
    this.neck_r = a.pin_d / 2 - 0.8;               // printed rod: groove for the clip
    this.inset = a.hinge_inset;
    // carry: two strap loops on the hinge side, toward the middle, each in a
    // gap in the hinge between two base knuckles
    const layout = hingeLayout(a, this.Li, this.inset);
    if (!layout) {
      throw new Error(`--carry: the book is too short for strap loops and a hinge; it needs a height of at least ${Math.ceil(2 * a.carry_w + 2 * a.knuckle_gap + 5 * (a.carry_post + 2.0) + 2 * this.inset - 2 * a.clear_xy)} mm (or a smaller --carry-w)`);
    }
    this.knuckles = layout.knuckles;
    this.windows = layout.windows;
    if (a.carry) {
      this.carry_len = a.carry_w + 2 * a.carry_post;
      this.carry_ys = this.windows.map(([wa]) => wa - a.carry_post);
    }
    // unsealed: the lid wall beside the lip's notch keeps at least 0.95 mm
    this.band = a.sealed ? 0.0 : Math.max(0.0, pyRound(0.95 - (w / 2 - a.lip_clear), 3));
    if (a.sealed) {
      const d = a.cord_d;
      this.zc = this.hingeRise();                  // lid rides this high when latched
      this.Gw = a.groove_w_factor * d;
      this.Gd = (a.tongue_h - this.zc) + d * (1 - a.compress);
      this.g_mid = this.back / 2;                  // groove centre line, offset from interior
      this.strapSetup();
    }
  }

  /** Interior footprint grown by o (concentric rounded rectangle). */
  off(o) {
    return rrect(-o, -o, this.Wi + o, this.Li + o, this.ri + o);
  }

  // ---- shells
  shells() {
    const a = this.a, w = a.wall, Hh = this.Hh;
    if (this.sealed) return this.sealedShells();
    const Li = this.Li;
    const Db = Hh - a.floor;
    const inner = this.off(0);
    const c = a.lip_clear;
    let base = slab(this.off(w), -Hh, 0).subtract(slab(inner, -Db, 1));
    // lip: inner half of front and side walls, standing above the seam.
    // None on the hinge wall (it would hit the lid as it swings).
    const lip = slab(this.off(w / 2).subtract(inner), 0, a.lip_h)
      .subtract(box(-w - 1, -w - 1, -1, c, Li + w + 1, a.lip_h + 1));
    base = base.add(lip);
    let lid = slab(this.off(w), 0, Hh).subtract(slab(inner, -1, Hh - a.floor));
    const notch = slab(this.off(w / 2 + c).subtract(inner), -1, a.lip_h + c)
      .subtract(box(-w - 1, -w - 1, -2, 0, Li + w + 1, a.lip_h + 2));
    if (this.band > 0) {
      const bt = this.band, zb = a.lip_h + c;
      let band = slab(this.off(w + bt), 0, zb).add(M.hull(
        [slab(this.off(w + bt), zb - 0.01, zb), slab(this.off(w), zb + bt, zb + bt + 0.01)]));
      band = band.subtract(slab(this.off(w - 0.01), -1, Hh))
        .intersect(box(0, -w - bt - 1, 0, this.Wi + w + bt + 1, Li + w + bt + 1, Hh));
      lid = lid.add(band);
    }
    return [base, lid.subtract(notch)];
  }

  sealedShells() {
    const a = this.a, w = a.wall, Fw = this.Fw, Hh = this.Hh;
    const inner = this.off(0);
    const B = this.back;
    // base: wall, rim flange with a 45-degree chamfer under it, gasket groove
    let base = slab(this.off(w), -Hh, 0);
    let fl = slab(this.off(B), -a.flange_h, 0);
    let ch = M.hull([slab(this.off(B), -a.flange_h - 0.01, -a.flange_h),
                     slab(this.off(w), -a.flange_h - Fw, -a.flange_h - Fw + 0.01)]);
    base = base.add(fl).add(ch).intersect(box(-B - 1, -B - 1, -Hh, this.Wi + B + 1, this.Li + B + 1, 0));
    base = base.subtract(slab(inner, -(Hh - a.floor), 1));
    const g1 = this.g_mid - this.Gw / 2, g2 = this.g_mid + this.Gw / 2;
    // cut last (in build), after the hinge webs are added
    this.groove_cut = persist(slab(this.off(g2).subtract(this.off(g1)), -this.Gd, 1));
    // lid: wall, flange (taller, to hold the latch slots), chamfer, tongue
    const fh = a.flange_h_lid;
    let lid = slab(this.off(w), 0, Hh);
    fl = slab(this.off(B), 0, fh);
    ch = M.hull([slab(this.off(B), fh, fh + 0.01),
                 slab(this.off(w), fh + Fw - 0.01, fh + Fw)]);
    lid = lid.add(fl).add(ch).intersect(box(-B - 1, -B - 1, 0, this.Wi + B + 1, this.Li + B + 1, Hh));
    lid = lid.subtract(slab(inner, -1, Hh - a.floor));
    const tc = a.tongue_clear;
    lid = lid.add(slab(this.off(g2 - tc).subtract(this.off(g1 + tc)), -a.tongue_h, 0.01));
    return [base, lid];
  }

  // ---- hinge
  /** (x, z) section of one knuckle plus the web joining it to its wall.
   *  Base webs sit below the seam, lid webs above it. rib: the web runs all
   *  the way to the floor (base) or the top panel (lid); see bookcase.py. */
  knuckleProfile(owner, rib = false) {
    const a = this.a;
    const R = a.knuckle_r, ax = this.ax, Hh = this.Hh;
    const wall_x = -a.wall / 2;                    // web runs into the middle of the wall
    let h = (wall_x - ax) + R * Math.sqrt(2);      // 45-degree tangent meets the wall here
    if (rib) h = Math.max(h, Hh);
    const circle = CS.circle(R, SEG).translate([ax, 0]);
    const s = owner === 'base' ? -1 : 1;
    const seg = hullPoints([[wall_x, 0], [wall_x + 0.01, 0], [wall_x, s * h], [wall_x + 0.01, s * h]]);
    const web = CS.hull([circle, seg]);
    const half = CS.square([80, Hh]).translate([ax - 30, owner === 'base' ? -Hh : 0]);
    return circle.add(web.intersect(half));
  }

  /** Start of each hinge rib along a knuckle from ya to yb: one flush with
   *  each end, more between so they're at most rib_spacing apart. */
  ribSpots(ya, yb) {
    const t = this.a.rib_t, L = yb - ya;
    if (L <= 2 * t) return [ya];
    const n = Math.max(2, Math.ceil((L - t) / this.a.rib_spacing) + 1);
    return range(0, n).map(i => ya + i * (L - t) / (n - 1));
  }

  hinge(mode) {
    const a = this.a;
    const Li = this.Li, ax = this.ax;
    const y0 = this.inset, y1 = Li - this.inset;
    this.hinge_len = y1 - y0;
    const prof = {base: this.knuckleProfile('base'), lid: this.knuckleProfile('lid')};
    let base_k = union(this.knuckles.filter(k => k[2] === 'base').map(([ya, yb]) => alongY(prof.base, ya, yb)));
    let lid_k = union(this.knuckles.filter(k => k[2] === 'lid').map(([ya, yb]) => alongY(prof.lid, ya, yb)));
    if (a.rib_t > 0) {
      const rib = {base: this.knuckleProfile('base', true), lid: this.knuckleProfile('lid', true)};
      const ribs = {base: [], lid: []};
      for (const [ya, yb, o] of this.knuckles) {
        for (const y of this.ribSpots(ya, yb)) ribs[o].push(alongY(rib[o], y, y + a.rib_t));
      }
      base_k = union([base_k, ...ribs.base]);
      lid_k = union([lid_k, ...ribs.lid]);
    }
    if (a.carry) {
      // each loop's solid ends brace it into the knuckle beside its gap
      const br = this.carryBrace(), p = a.carry_post;
      base_k = union([base_k, ...this.windows.flatMap(([wa, wb]) => [alongY(br, wa - p, wa), alongY(br, wb, wb + p)])]);
    }

    if (mode === 'inplace') {
      // Solid pin, part of the base, through every knuckle; the lid hole is
      // round with a pointed roof (see bookcase.py).
      const r = a.pin_d / 2, t = a.pin_tip, c = a.pin_clear;
      const pin = alongY(teardrop(r, -1, r + t), y0, y1).translate([ax, 0, 0]);
      const rh = r + t + c;
      const hole = alongY(teardrop(rh, -1, rh + a.roof), -1, Li + 1).translate([ax, 0, 0]);
      base_k = base_k.add(pin);
      lid_k = lid_k.subtract(hole);
    } else {   // pinned: teardrop holes, pointing up in each half's print orientation
      const hb = alongY(teardrop(a.pin_r_base, +1, a.pin_r_base + a.roof), -1, Li + 1).translate([ax, 0, 0]);
      const hl = alongY(teardrop(a.pin_r_lid, -1, a.pin_r_lid + a.roof), -1, Li + 1).translate([ax, 0, 0]);
      base_k = base_k.subtract(hb);
      lid_k = lid_k.subtract(hl);
    }
    return [base_k, lid_k];
  }

  // ---- snap latch (unsealed)
  /** (x, y, outward normal angle, finger-pull size) of each snap tab, on the
   *  wall's outer face: the middle of the front and of each end. The end tabs'
   *  pull is smaller because it adds to the case's length. A book too narrow
   *  for a tab between the end wall's rounded corners gets the front tab only. */
  snapSites() {
    const a = this.a, w = a.wall, Wi = this.Wi, Li = this.Li;
    const sites = [[Wi + w, Li / 2, 0, 1.5]];
    if (Wi - 2 * this.ri >= a.tab_w) {
      sites.push([Wi / 2, Li + w, 90, a.end_tab_pull], [Wi / 2, -w, -90, a.end_tab_pull]);
    }
    return sites;
  }

  /** One snap latch in a local frame: the wall's outer face is x = 0, the tab
   *  is centred on y = 0. Lid: a springy tab hanging over the wall with a
   *  window in it, and a finger pull on its tip. Base: a wedge bump that snaps
   *  into the window. */
  snapLocal(pull) {
    const a = this.a, Hh = this.Hh;
    const tg = a.tab_gap + this.band, tt = a.tab_t, tw = a.tab_w, ww = a.tab_window_w;  // tab clears the seam band
    const c0 = 2.0, wh = 3.6, bh = 4.0;                 // solid, window, bar heights
    const z_bot = -(c0 + wh + bh);
    const z_top = Math.min(Hh, a.tab_flex + c0 + wh);   // tab root (top of the tab)
    const x0 = tg, x1 = tg + tt;

    let tab = box(x0, -tw / 2, z_bot, x1, tw / 2, z_top);
    tab = tab.subtract(box(x0 - 1, -ww / 2, -c0 - wh, x1 + 1, ww / 2, -c0));
    if (pull > 0) {
      const lip = hullPoints([[x1 - 0.01, z_bot], [x1 + pull, z_bot], [x1 - 0.01, z_bot + pull]]);
      tab = tab.add(alongY(lip, -tw / 2, tw / 2));
    }
    let root = box(-0.6, -tw / 2, z_top - 3, x1, tw / 2, z_top);
    const gus = hullPoints([[-0.6, z_top], [x1, z_top], [-0.6, z_top + (x1 + 0.6)]]);
    root = root.add(alongY(gus, -tw / 2, tw / 2));
    root = root.intersect(box(-1, -tw, -Hh, x1 + 1, tw, Hh));
    const lid_latch = tab.add(root);

    const bp = tg + a.engage, bw = ww - 1.0;
    const zb = -c0 - wh + 0.3;
    const bump = hullPoints([[-0.6, zb], [bp, zb], [bp, zb + 0.4],
                             [-0.6, zb + 0.4 + (bp + 0.6) * 2.0]]);
    const base_latch = alongY(bump, -bw / 2, bw / 2);
    return [base_latch, lid_latch];
  }

  /** Snap latches on the front and both ends: [base bumps, lid tabs]. */
  snapLatch() {
    const bumps = [], tabs = [];
    for (const [x, y, ang, pull] of this.snapSites()) {
      const [b, t] = this.snapLocal(pull);
      bumps.push(this.place(b, [x, y, ang]));
      tabs.push(this.place(t, [x, y, ang]));
    }
    return [union(bumps), union(tabs)];
  }

  // ---- latch sites (sealed)
  /** (x, y, outward normal angle in degrees) of each latch strap, on the
   *  wall's outer face (not the flange face): four (two on the front, one on
   *  each end), three (all on the front, so the lid prints shorter) or six
   *  (two on the front and two on each end, spaced like the front's, so the
   *  corners by the hinge are held too). */
  latchSites() {
    const w = this.a.wall, Wi = this.Wi, Li = this.Li;
    if (this.n_straps === 3) {
      const e = strap3End(this.a);
      return [[Wi + w, e, 0], [Wi + w, Li / 2, 0], [Wi + w, Li - e, 0]];
    }
    const front = [[Wi + w, Li * 0.25, 0], [Wi + w, Li * 0.75, 0]];
    if (this.n_straps === 6) {
      return front.concat([[Li + w, 90], [-w, -90]].flatMap(([y, ang]) => [0.25, 0.75].map(f => [Wi * f, y, ang])));
    }
    return front.concat([[Wi / 2, Li + w, 90], [Wi / 2, -w, -90]]);
  }

  place(m, site) {
    const [x, y, ang] = site;
    return m.rotate([0, 0, ang]).translate([x, y, 0]);
  }

  /** How far the gasket can push the lid up at the hinge: the play between
   *  pin and holes, taken from their actual (pointed) shapes. */
  hingeRise() {
    const a = this.a, r = this.a.pin_d / 2;
    return scope(() => {
      if (this.mode === 'inplace') {
        const rh = r + a.pin_tip + a.pin_clear;
        return liftLimit(teardrop(rh, -1, rh + a.roof), teardrop(r, -1, r + a.pin_tip), -1);
      }
      const rod = CS.circle(r, SEG);
      const rb = a.pin_r_base, rl = a.pin_r_lid;
      return (liftLimit(teardrop(rb, +1, rb + a.roof), rod, +1)       // rod up in the base hole
              + liftLimit(teardrop(rl, -1, rl + a.roof), rod, -1));   // lid up round the rod
    });
  }

  // ---- latch straps (sealed, print in place)
  strapSetup() {
    const a = this.a, Fw = this.Fw;
    const kr = a.strap_kr, st = a.strap_t;
    // hinge axis: the knuckle clears the lid wall by strap_wall_gap and the
    // strap plate clears both flanges by at least 0.4 mm; the knuckle's top
    // is flush with the lid's top
    this.uH = Math.max(kr + a.strap_wall_gap, Fw + 0.4 + st - kr);
    // built in: knuckle top flush with the lid's top; twist-on: just above the lid flange
    this.zH = !this.twist ? this.Hh - kr : Math.min(this.Hh - kr, a.flange_h_lid + kr + 1.0);
    this.u_plate = this.uH + kr - st;                 // strap plate's inner face
    this.z_ceil = -a.flange_h;                        // underside of the base flange (world z)
    // the strap hangs (and pulls) at the bottom of its stubs' play, so the
    // hook is raised by that much (see bookcase.py)
    this.s_play = this.strapPlay();
    this.z_top = this.z_ceil - this.zc + this.s_play; // hook's flat top, lid frame
    this.s_ramp = a.compress * a.cord_d + 0.2;        // ramp at the hook's tip
    const u_tip = 0.5;
    this.u_tip = u_tip;
    this.u_f0 = u_tip + this.s_ramp / Math.tan(a.strap_ramp_deg * Math.PI / 180);
    // click ridge on the hook's top: 45-degree sides, a 0.4 mm flat top
    this.r_half = a.strap_detent + 0.2;              // ridge half-width at its root
    this.u_rc = this.u_f0 + 0.4 + this.r_half;        // ridge centre
    this.c_half = this.r_half + 0.3;                  // the catch's V-notch: half-width at its mouth
    this.hook_room = this.u_rc + this.c_half + 0.3;   // flange the hook needs under it
    if (this.hook_room > Fw) {
      throw new Error("latch strap: hook doesn't fit under the flange; raise --flange or --strap-ramp-deg");
    }
    this.z_hb = this.z_top - this.s_ramp - 2.0;       // hook's underside at the tip; it slopes down
    this.z_root = this.z_top - 4.0;                   // to here at the strap, so the root is thick
    this.z_bot = this.z_root - a.strap_tab;           // pull tab below the hook
  }

  /** (u, z) section of a strap's stub pin, closed pose: point faces outward
   *  (down when folded out for printing). */
  strapStubCs() {
    const a = this.a, rp = a.strap_pin_d / 2;
    return teardrop(rp, +1, rp + a.pin_tip).rotate(-90);
  }

  /** (u, z) section of the round hole in a lid knuckle that a stub turns in. */
  strapHoleCs() {
    const a = this.a;
    return CS.circle(a.strap_pin_d / 2 + a.pin_tip + a.strap_pin_clear, SEG);
  }

  // twist-on straps: (u, z) sections centred on the strap's axis
  /** The lid's bar: round, pointed toward the lid's top, vertical flats. */
  twistBarCs() {
    const a = this.a, rb = a.twist_bar_d / 2, f = a.twist_flat;
    return teardrop(rb, +1, rb + a.pin_tip).intersect(CS.square([2 * f, 4 * rb + 4]).translate([-f, -2 * rb - 2]));
  }

  /** The strap's round hole round the bar. */
  twistHoleCs() {
    const a = this.a;
    return CS.circle(a.twist_bar_d / 2 + a.pin_tip + a.twist_clear, SEG);
  }

  /** The slot from the strap's hole out through its knuckle, toward -u closed. */
  twistMouthCs() {
    const a = this.a, hw = a.twist_flat + a.twist_clear;
    return CS.square([3 * a.strap_kr, 2 * hw]).translate([-3 * a.strap_kr, -hw]);
  }

  /** How far a strap drops on its stubs, from centred to resting in the holes. */
  strapPlay() {
    if (this.twist) return liftLimit(this.twistHoleCs(), this.twistBarCs(), +1);
    return liftLimit(this.strapHoleCs(), this.strapStubCs(), -1);
  }

  /** How far a strap, opened deg, hangs below centred on its pivot. */
  strapSag(deg) {
    if (this.twist) return liftLimit(this.twistHoleCs().rotate(deg), this.twistBarCs(), +1);
    return this.s_play;
  }

  /** One strap, closed, centred on its stubs (see bookcase.py). */
  strapLocal() {
    const a = this.a;
    if (this.twist) return this.twistStrapLocal();
    const kr = a.strap_kr, sw = a.strap_w / 2, uH = this.uH, zH = this.zH;
    const g = a.strap_gap, lk = a.strap_lk;
    const knuckle = teardrop(kr, +1).rotate(-90).intersect(CS.square([2 * kr, 4 * kr]).translate([-kr, -2 * kr]));
    let strap = alongY(knuckle.translate([uH, zH]), -sw, sw);
    strap = strap.add(box(this.u_plate, -sw, this.z_bot, uH + kr, sw, zH));
    const d = a.strap_detent, zt = this.z_top, s = this.s_ramp;
    const r0 = this.u_rc - this.r_half, r1 = this.u_rc + this.r_half;
    const hook = poly([[[this.u_tip, this.z_hb], [this.u_plate + 0.01, this.z_root], [this.u_plate + 0.01, zt],
                        [r1, zt], [r1 - d, zt + d], [r0 + d, zt + d], [r0, zt], [this.u_f0, zt],
                        [this.u_tip, zt - s]]]);
    strap = strap.add(alongY(hook, -sw, sw));
    strap = strap.add(alongY(this.strapStubCs().translate([uH, zH]), -sw - g - lk, sw + g + lk));
    // 45-degree bevel on the long edges of the face that lies on the bed
    const c = a.bed_chamfer, uo = uH + kr;
    if (c > 0) {
      for (const sg of [1, -1]) {
        const tri = hullPoints([[uo - c - 1, sg * (sw + 1)], [uo + 1, sg * (sw + 1)], [uo + 1, sg * (sw - c - 1)]]);
        strap = strap.subtract(slab(tri, this.z_bot - 1, this.Hh + 1));
      }
    }
    return strap;
  }

  /** (u, z) outline of a strap, closed: knuckle, plate, hook. */
  strapProfile(knuckle) {
    const a = this.a, kr = a.strap_kr, uH = this.uH, zH = this.zH;
    const d = a.strap_detent, zt = this.z_top, s = this.s_ramp;
    const r0 = this.u_rc - this.r_half, r1 = this.u_rc + this.r_half;
    const hook = poly([[[this.u_tip, this.z_hb], [this.u_plate + 0.01, this.z_root], [this.u_plate + 0.01, zt],
                        [r1, zt], [r1 - d, zt + d], [r0 + d, zt + d], [r0, zt], [this.u_f0, zt],
                        [this.u_tip, zt - s]]]);
    const plate = CS.square([uH + kr - this.u_plate, zH - this.z_bot]).translate([this.u_plate, this.z_bot]);
    return knuckle.translate([uH, zH]).add(plate).add(hook);
  }

  /** A twist-on strap, closed, centred on the lid's bar (see bookcase.py). */
  twistStrapLocal() {
    const a = this.a;
    const prof = this.strapProfile(CS.circle(a.strap_kr, SEG));
    const cut = this.twistHoleCs().add(this.twistMouthCs()).translate([this.uH, this.zH]);
    return alongY(prof.subtract(cut), -a.strap_w / 2, a.strap_w / 2);
  }

  /** Lid knuckles either side of the strap, with the holes the strap's stubs
   *  turn in. Each knuckle's web runs down the lid wall to the flange; its
   *  edges on the bed are bevelled beside the strap. */
  strapKnucklesLocal() {
    const a = this.a, w = this.a.wall;
    const kr = a.strap_kr, sw = a.strap_w / 2, g = a.strap_gap, lk = a.strap_lk;
    const uH = this.uH, zH = this.zH, Hh = this.Hh;
    const td = teardrop(kr, +1).translate([uH, zH]);
    const z0 = Math.min(zH - kr, a.flange_h_lid);
    let prof;
    if (this.twist) {
      // low lug, printed upside down with the lid: its underside 45 degrees or steeper
      const zt = Math.min(Hh, zH + kr * Math.sqrt(2) + uH + w / 2 + 1.0);
      const seg = CS.square([0.01, zt - z0]).translate([-w / 2, z0]);
      prof = CS.hull([td, seg]).intersect(CS.square([40, Hh + 40]).translate([-20, -40]));
    } else {
      const seg = CS.square([0.01, Hh - z0]).translate([-w / 2, z0]);
      prof = CS.hull([td, seg]).intersect(CS.square([40, 40]).translate([-20, Hh - 40]));
    }
    let ks = union([alongY(prof, sw + g, sw + g + lk), alongY(prof, -sw - g - lk, -sw - g)]);
    const c = a.bed_chamfer;
    if (c > 0) {
      for (const sg of [1, -1]) {
        const tri = hullPoints([[sg * (sw + g - 1), Hh - c - 1], [sg * (sw + g - 1), Hh + 1],
                                [sg * (sw + g + c + 1), Hh + 1]]);
        ks = ks.subtract(alongX(tri, 0, uH + kr + 1));
      }
    }
    if (this.twist) {
      // lugs either side, joined by the bar the strap hooks over
      return ks.add(alongY(this.twistBarCs().translate([uH, zH]), -sw - g - lk / 2, sw + g + lk / 2));
    }
    return ks.subtract(alongY(this.strapHoleCs().translate([uH, zH]), -sw - g - lk - 1, sw + g + lk + 1));
  }

  /** Room in the lid's flange chamfer for the strap's knuckle to turn, centred or
   *  resting down on its stubs, and the stubs' holes through the lid. */
  strapLidCutLocal() {
    const a = this.a;
    const kr = a.strap_kr, sw = a.strap_w / 2, g = a.strap_gap, lk = a.strap_lk;
    const c0 = CS.circle(kr + g, SEG).translate([this.uH, this.zH]);
    let room = alongY(CS.hull([c0, c0.translate([0, -this.s_play])]), -sw - g, sw + g);
    room = room.intersect(box(0, -sw - 2, -1, this.uH + kr + 2, sw + 2, this.Hh + 2));
    if (this.twist) return room;
    return room.add(alongY(this.strapHoleCs().translate([this.uH, this.zH]), -sw - g - lk - 1, sw + g + lk + 1));
  }

  /** Under the base flange at a strap: chamfer cut away, groove for the ridge. */
  strapBaseCutLocal() {
    const a = this.a, Fw = this.Fw;
    const hw = a.strap_w / 2 + 0.8;
    const zc_ = this.z_ceil;
    const room = box(0, -hw, zc_ - Fw - 1.5, Fw + 1, hw, zc_);
    const m = this.c_half;
    const dd = Math.min(a.strap_catch, m - 0.05);     // a V-notch: no flat top to bridge
    const groove = poly([[[this.u_rc - m, zc_ - 0.01], [this.u_rc + m, zc_ - 0.01],
                          [this.u_rc + m - dd, zc_ + dd], [this.u_rc - m + dd, zc_ + dd]]]);
    return room.add(alongY(groove, -hw, hw));
  }

  /** Swing a local strap open by `deg` (0 closed, 90 folded out flat). */
  strapPose(m, deg) {
    return m.translate([-this.uH, 0, -this.zH]).rotate([0, -deg, 0]).translate([this.uH, 0, this.zH]);
  }

  straps(deg) {
    return this.latchSites().map(s => this.place(this.strapPose(this.strapLocal(), deg), s));
  }

  strapLatch() {
    const sites = this.latchSites();
    return [union(sites.map(s => this.place(this.strapBaseCutLocal(), s))),
            union(sites.map(s => this.place(this.strapLidCutLocal(), s))),
            union(sites.map(s => this.place(this.strapKnucklesLocal(), s)))];
  }

  // ---- printed hinge rod (pinned mode)
  /** Printed hinge rod on the y axis, head at -y, clip groove at +y. */
  pinLocal() {
    const a = this.a;
    const r = a.pin_d / 2, y0 = this.inset, y1 = this.Li - this.inset, e = a.end_gap;
    const floor = CS.square([40, 40]).translate([-20, -(r - a.pin_flat)]);
    const g0 = y1 + e, g1 = y1 + e + a.clip_t + 0.3;          // groove
    const rod = alongY(CS.circle(r, SEG).intersect(floor), y0 - e, g1 + 1.0);
    const head = alongY(CS.circle(a.head_r, SEG).intersect(floor), y0 - e - a.head_t, y0 - e);
    const neck = alongY(CS.circle(r + 1, SEG).subtract(CS.circle(this.neck_r, SEG)), g0, g1);
    return rod.add(head).subtract(neck);
  }

  /** Snap clip, drawn in the (x, z) plane at y = 0, opening toward -z. */
  clipLocal() {
    const a = this.a;
    let ring = CS.circle(a.head_r, SEG).subtract(CS.circle(this.neck_r + 0.1, SEG));
    const mouth = this.neck_r - a.clip_snap;                  // half-width of the opening
    ring = ring.subtract(CS.square([2 * mouth, a.head_r + 1]).translate([-mouth, -a.head_r - 1]));
    return ring;
  }

  /** Rod and clip where they sit in the closed case (base frame). */
  pinAssembled() {
    const a = this.a;
    const clip = alongY(this.clipLocal(), this.Li - this.inset + a.end_gap + 0.15,
                        this.Li - this.inset + a.end_gap + 0.15 + a.clip_t);
    return this.pinLocal().add(clip).translate([this.ax, 0, 0]);
  }

  /** Rod lying flat along x, plus two clips (one spare), ready for the bed. */
  pinPrint() {
    let rod = this.pinLocal().transform(mat34([[0, 1, 0, 0], [-1, 0, 0, 0], [0, 0, 1, 0]]));   // y -> x
    rod = rod.translate([0, 0, -rod.boundingBox().min[2]]);
    const lo = rod.boundingBox().min;
    rod = rod.translate([-lo[0], -lo[1], 0]);
    const w = rod.boundingBox().max[1] + 3;
    let clip = M.extrude(this.clipLocal(), this.a.clip_t);
    const cb = clip.boundingBox().min;
    clip = clip.translate([-cb[0], -cb[1], 0]);
    return union([rod, clip.translate([0, w, 0]), clip.translate([2 * this.a.head_r + 3, w, 0])]);
  }

  /** Printed TPU ring for the groove: hollow, so it squashes more easily. */
  /** Printed TPU gasket: a flat strip on the groove floor and a thin lip
   *  leaning outward that bends as the lid shuts (as in bookcase.py). */
  gasketTpu() {
    const a = this.a, d = a.cord_d, gm = this.g_mid;
    const hw = (this.Gw - 0.4) / 2;
    const zb = a.tpu_base, t = a.tpu_lip / 2, run = a.tpu_lean;
    const base = slab(this.off(gm + hw).subtract(this.off(gm - hw)), 0, zb);
    const u0 = -run / 2, s = run / (d - zb);
    const lean = (o, z0, z1) => M.hull([z0, z1 - 0.01].map(z => slab(this.off(gm + u0 + s * (z - zb) + o), z, z + 0.01)));
    const lip = lean(t, zb - 0.2, d).subtract(lean(-t, zb - 0.7, d + 0.5));
    return base.add(lip);
  }

  cordLength() {
    const gm = this.g_mid, r = this.ri + this.g_mid;
    return 2 * (this.Wi + this.Li + 4 * gm) - (8 - 2 * Math.PI) * r;
  }

  // ---- assembly
  // ---- strap loops (carry; see bookcase.py)
  /** Loop thickness: carry_t, kept 1 mm above the floor. */
  carryT() {
    return Math.min(this.a.carry_t, this.Hh - this.a.knuckle_r - 1.0);
  }

  /** [bottom, top] of a loop's bar: its top level with the bottom of the
   *  hinge knuckles. */
  carryZ() {
    const top = -this.a.knuckle_r;
    return [top - this.carryT(), top];
  }

  /** (x, z) section of a loop's brace: the knuckle, the loop's bar just
   *  under it, and a web down the wall with a 45 degree underside. */
  carryBrace() {
    const a = this.a, R = a.knuckle_r, ax = this.ax, Hh = this.Hh;
    const wall_x = -a.wall / 2, x_out = -this.back - a.carry_slot - a.carry_bar;
    const [z0, z1] = this.carryZ();
    const circle = CS.circle(R, SEG).translate([ax, 0]);
    const pts = hullPoints([[wall_x, 0], [x_out, z1], [x_out, z0], [wall_x, z0 - (wall_x - x_out)]]);
    const web = CS.hull([circle, pts]);
    return circle.add(web.intersect(CS.square([80, Hh]).translate([ax - 30, -Hh])));
  }

  /** The slot of the loop that starts at y0 (base frame). */
  carrySlotBox(y0) {
    const a = this.a, B = this.back;
    const ys = y0 + a.carry_post;
    const r = Math.min(1.5, a.carry_slot / 2 - 0.01);
    const [z0, z1] = this.carryZ();
    return slab(rrect(-B - a.carry_slot, ys, -B, ys + a.carry_w, r), z0 - 1, z1 + 1);
  }

  /** Two strap loops on the hinge side of the base, toward the middle, each
   *  in a gap in the hinge just under the knuckles, braced into the knuckles
   *  beside it. */
  carryLugs() {
    const a = this.a, B = this.back;
    const x_out = -B - a.carry_slot - a.carry_bar, L = this.carry_len;
    const [z0, z1] = this.carryZ();
    return union(this.carry_ys.map(y0 =>
      slab(rrect(x_out, y0, -a.wall / 2, y0 + L, 2.0), z0, z1).subtract(this.carrySlotBox(y0))));
  }

  /** y of each front rib's middle: opposite each place two hinge knuckles
   *  meet, skipping any near a latch strap or snap tab and any on the
   *  rounded corners (see bookcase.py). */
  frontRibSpots() {
    const a = this.a, t = a.rib_t;
    if (a.front_rib_d <= 0) return [];
    const [sites, half] = this.sealed
      ? [this.latchSites(), a.strap_w / 2 + a.strap_gap + a.strap_lk + 2.0]
      : [this.snapSites(), a.tab_w / 2 + 2.0];
    const latches = sites.filter(st => st[2] === 0).map(st => st[1]);
    const ys = this.knuckles.slice(1).map((k2, i) => (this.knuckles[i][1] + k2[0]) / 2);
    return ys.filter(y => this.ri + t <= y && y <= this.Li - this.ri - t && latches.every(yl => Math.abs(y - yl) > half + t / 2));
  }

  /** Ribs on the front wall's outer face, base and lid, opposite where the
   *  hinge knuckles meet. Plain: front_rib_d deep, each half's full height.
   *  Sealed: under the rim flange, flush with it. */
  frontRibs() {
    const a = this.a, w = a.wall, Hh = this.Hh, x0 = this.Wi + a.wall / 2, t = a.rib_t;
    const ys = this.frontRibSpots();
    if (!ys.length) return [null, null];
    let x1, zb, zl;
    if (this.sealed) {
      x1 = this.Wi + this.back; zb = [-Hh, -a.flange_h]; zl = [a.flange_h_lid, Hh];
    } else {
      x1 = this.Wi + w + a.front_rib_d; zb = [-Hh, 0.0]; zl = [0.0, Hh];
    }
    return [union(ys.map(y => box(x0, y - t / 2, zb[0], x1, y + t / 2, zb[1]))),
            union(ys.map(y => box(x0, y - t / 2, zl[0], x1, y + t / 2, zl[1])))];
  }

  build(mode) {
    let [base, lid] = this.shells();
    if (this.a.carry) {
      const old = base;
      base = base.add(this.carryLugs());
      free(old);
    }
    const [fb, fl] = this.frontRibs();
    if (fb) {
      const ob = base, ol = lid;
      base = base.add(fb); lid = lid.add(fl);
      free(ob, ol, fb, fl);
    }
    const [bk, lk] = this.hinge(mode);
    if (this.sealed) {
      const [bcut, lcut, sk] = this.strapLatch();
      return [base.add(bk).subtract(this.groove_cut).subtract(bcut), lid.subtract(lcut).add(lk).add(sk)];
    }
    const [bl, ll] = this.snapLatch();
    return [base.add(bk).add(bl), lid.add(lk).add(ll)];
  }

  /** Twist-on straps laid out for the bed, each on its side (its width upright). */
  strapsPrint() {
    const parts = [];
    let x = 0.0;
    for (let i = 0; i < this.latchSites().length; i++) {
      let m = this.strapLocal().rotate([90, 0, 0]);
      const b = m.boundingBox();
      m = m.translate([x - b.min[0], -b.min[1], -b.min[2]]);
      x += b.max[0] - b.min[0] + 4.0;
      parts.push(m);
    }
    return union(parts);
  }

  /** A sealed lid as it prints, with its straps folded out flat (a new
   *  handle: callers keep an unsealed lid as it is, since a scoped method
   *  that returned its argument would move it into the caller's scope). */
  lidPrint(lid) {
    const st = this.straps(90), u = union(st), out = lid.add(u);
    free(st, u);
    return out;
  }

  /** Rotate the lid open by `deg` about the hinge axis (180 = flat). */
  openLid(lid, deg) {
    return lid.translate([-this.ax, 0, 0]).rotate([0, -deg, 0]).translate([this.ax, 0, 0]);
  }

  books() {
    const a = this.a;
    return box(a.clear_xy, a.clear_xy, -this.Di / 2 + a.clear_z / 2,
               a.clear_xy + a.book_w, a.clear_xy + a.book_h,
               -this.Di / 2 + a.clear_z / 2 + this.n * (a.book_t + a.per_book) - 0.001);
  }
}

// Every Case method that makes geometry runs in its own scope (see scope()).
for (const name of Object.getOwnPropertyNames(Case.prototype)) {
  if (['constructor', 'latchSites', 'snapSites', 'strapSetup', 'cordLength'].includes(name)) continue;
  Case.prototype[name] = scoped(Case.prototype[name]);
}

const GAUGE_T = 1.2;    // fit test pieces: 6 layers at 0.2 mm
const BAND_WALL = 2.0;  // the fit bands' wall

/** Thin frame with the case's inside footprint: drop a book in to check its
 *  width and height. */
const fitGauge = scoped(function fitGauge(a) {
  const Wi = a.book_w + 2 * a.clear_xy, Li = a.book_h + 2 * a.clear_xy;
  const outer = rrect(-3, -3, Wi + 3, Li + 3, 3);
  // the roundest inside corner of any case style (the thinnest wall, 1.2 mm)
  const inner = rrect(0, 0, Wi, Li, Math.max(a.corner_r - 1.2, 0.5));
  return slab(outer.subtract(inner), 0, GAUGE_T);
});

/** Two rings a book slides through, side by side: one the inside of a
 *  one-book case across its width (width x depth), one along its height
 *  (height x depth). Together they check the thickness too. */
const fitBands = scoped(function fitBands(a) {
  const Wi = a.book_w + 2 * a.clear_xy, Li = a.book_h + 2 * a.clear_xy;
  const Di = a.book_t + a.per_book + a.clear_z;
  const w = BAND_WALL;
  const ring = (x, y0) => rrect(-w, y0 - w, x + w, y0 + Di + w, 0.5 + w).subtract(rrect(0, y0, x, y0 + Di, 0.5));
  return slab(ring(Li, 0).add(ring(Wi, Di + 2 * w + 4)), 0, GAUGE_T);
});

// ---------------------------------------------------------------- output

/** The part whose size decides the bed: the one-piece print, or the
 *  two-piece lid with its straps folded out (never smaller than the base). */
function printPart(c, base, lid, mode) {
  const lp = c.sealed && !c.twist ? c.lidPrint(lid) : lid;
  let out;
  if (mode === 'inplace') {
    const ol = c.openLid(lp, 180);
    out = base.add(ol);
    free(ol);
  } else {
    out = lp.rotate([0, 180, 0]);
  }
  if (lp !== lid) free(lp);
  return out;
}

/** Three straps: how far the end ones sit from the inside ends, as near the
 *  corners as the lid knuckles and the straight wall allow. */
function strap3End(a) {
  const ri = Math.max(a.corner_r - a.wall, 0.5);
  return ri + a.strap_w / 2 + a.strap_gap + a.strap_lk + 2.0;
}

/** Room on the front for three straps: each one's cut through the lid
 *  (strap, gaps and lid knuckles, +1 mm) clear of the next by 1 mm. */
function strap3Span(a) {
  return 2 * (a.strap_w / 2 + a.strap_gap + a.strap_lk + 1.0) + 1.0;
}
function strap3Fits(a) {
  return (a.book_h + 2 * a.clear_xy) / 2 - strap3End(a) >= strap3Span(a);
}

/** Six straps: the inside width that fits two on each end, a quarter of the
 *  way in from each corner (as in bookcase.py). */
function strap6MinW(a) {
  return Math.max(4 * strap3End(a), 2 * strap3Span(a));
}
function strap6Fits(a) {
  return a.book_w + 2 * a.clear_xy >= strap6MinW(a);
}

const GROOVE_SIDE_MIN = 1.0;   // plastic each side of the gasket groove, at the narrowest rim

/** The narrowest rim (wall + flange) a sealed case can have: the strap hook
 *  still fits under the flange and the gasket groove keeps GROOVE_SIDE_MIN
 *  of plastic each side. Rounded up to 0.1 mm. */
function rimMin(c) {
  const need = Math.max(c.Gw + 2 * GROOVE_SIDE_MIN, c.a.wall + c.hook_room);
  return Math.ceil(need * 10 - 1e-6) / 10;
}

/** Calls f with the parts whose size grows with the rim (the one-piece
 *  print, or the base and the lid as printed), then frees what it made. */
function withSizedParts(c, base, lid, mode, f) {
  const pp = printPart(c, base, lid, mode);
  try { return f(mode === 'pinned' ? [pp, base] : [pp]); } finally { free(pp); }
}

/** The case's rim-sized parts all fit the bed (the pin and the twist-on
 *  straps are far smaller). */
function caseFits(c, base, lid, mode, bed) {
  return withSizedParts(c, base, lid, mode, (ms) => ms.every(m => fitsBed(m, bed[0], bed[1], bed[2])));
}

/** How much narrower the rim must be, at least, for the parts to fit the bed:
 *  each part shrinks by 2 mm per mm of rim both ways, or more. */
function rimCutNeeded(c, base, lid, mode, bed) {
  const bw = bed[0] - 2 * BED_MARGIN, bd = bed[1] - 2 * BED_MARGIN;
  return withSizedParts(c, base, lid, mode, (ms) => {
    let need = 0.0;
    for (const m of ms) {
      const b = m.boundingBox();
      const sx = b.max[0] - b.min[0], sy = b.max[1] - b.min[1];
      need = Math.max(need, Math.min(Math.max(0.0, (sx - bw) / 2, (sy - bd) / 2), Math.max(0.0, (sy - bw) / 2, (sx - bd) / 2)));
    }
    return need;
  });
}

/** Build one case: [case, base, lid]. Sealed with straps 'auto' and a bed,
 *  the first that fits of: four latch straps; four with a narrower rim; three
 *  on the front (if the book is tall enough); three with a narrower rim. The
 *  rim narrows only as far as the bed needs, down to rimMin() and only when
 *  flange is left to its default. Every size comes from this book and count,
 *  never a table. */
function makeCase(a, n, mode) {
  const c0 = new Case(a, n, mode, a.straps === '3' || a.straps === '6' ? Number(a.straps) : 4);
  const [base0, lid0] = c0.build(mode);
  if (!(c0.sealed && a.bed) || caseFits(c0, base0, lid0, mode, a.bed)) return [c0, base0, lid0];
  const counts = [c0.n_straps].concat(a.straps === 'auto' && strap3Fits(a) ? [3] : []);
  for (const k of counts) {
    let c = c0, b = base0, l = lid0;
    if (k !== c0.n_straps) {
      c = new Case(a, n, mode, k);
      [b, l] = c.build(mode);
      if (caseFits(c, b, l, mode, a.bed)) { free(base0, lid0); return [c, b, l]; }
    }
    if (a.flange_auto) {
      // start at the narrowing that would just do, then 0.1 mm at a time
      const need = rimCutNeeded(c, b, l, mode, a.bed);
      const lo = rimMin(c);
      let r = pyRound(c.back - Math.max(0.1, Math.ceil(need * 10 - 1e-6) / 10), 1);
      while (r >= lo - 1e-9) {
        const cn = new Case(a, n, mode, k, r);
        const [bn, ln] = cn.build(mode);
        if (caseFits(cn, bn, ln, mode, a.bed)) {
          if (b !== base0) free(b, l);
          free(base0, lid0);
          return [cn, bn, ln];
        }
        free(bn, ln);
        r = pyRound(r - 0.1, 1);
      }
    }
    if (b !== base0) free(b, l);
  }
  return [c0, base0, lid0];
}

function toBed(m) {
  const lo = m.boundingBox().min;
  return m.translate([-lo[0], -lo[1], -lo[2]]);
}

/** Binary STL bytes and mesh statistics from a manifold-3d Mesh. Normals are
 *  computed per face (float32), as most writers do. */
function meshToStl(mesh, header = 'bookcase.mjs') {
  const np = mesh.numProp, vp = mesh.vertProperties, tv = mesh.triVerts;
  const nTri = tv.length / 3;
  const buf = new ArrayBuffer(84 + 50 * nTri);
  const bytes = new Uint8Array(buf);
  for (let i = 0; i < Math.min(80, header.length); i++) bytes[i] = header.charCodeAt(i) & 0x7f;
  const dv = new DataView(buf);
  dv.setUint32(80, nTri, true);
  let o = 84;
  let volume6 = 0, area2 = 0;
  const lo = [Infinity, Infinity, Infinity], hi = [-Infinity, -Infinity, -Infinity];
  const nVert = vp.length / np;
  for (let v = 0; v < nVert; v++) {
    for (let j = 0; j < 3; j++) {
      const c = vp[v * np + j];
      if (c < lo[j]) lo[j] = c;
      if (c > hi[j]) hi[j] = c;
    }
  }
  for (let t = 0; t < nTri; t++) {
    const i0 = tv[3 * t] * np, i1 = tv[3 * t + 1] * np, i2 = tv[3 * t + 2] * np;
    const ax = vp[i0], ay = vp[i0 + 1], az = vp[i0 + 2];
    const bx = vp[i1], by = vp[i1 + 1], bz = vp[i1 + 2];
    const cx = vp[i2], cy = vp[i2 + 1], cz = vp[i2 + 2];
    const ux = bx - ax, uy = by - ay, uz = bz - az;
    const wx = cx - ax, wy = cy - ay, wz = cz - az;
    let nx = uy * wz - uz * wy, ny = uz * wx - ux * wz, nz = ux * wy - uy * wx;
    const len = Math.hypot(nx, ny, nz);
    area2 += len;
    volume6 += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx);
    if (len > 0) { nx /= len; ny /= len; nz /= len; } else { nx = ny = nz = 0; }
    dv.setFloat32(o, nx, true); dv.setFloat32(o + 4, ny, true); dv.setFloat32(o + 8, nz, true);
    dv.setFloat32(o + 12, ax, true); dv.setFloat32(o + 16, ay, true); dv.setFloat32(o + 20, az, true);
    dv.setFloat32(o + 24, bx, true); dv.setFloat32(o + 28, by, true); dv.setFloat32(o + 32, bz, true);
    dv.setFloat32(o + 36, cx, true); dv.setFloat32(o + 40, cy, true); dv.setFloat32(o + 44, cz, true);
    dv.setUint16(o + 48, 0, true);
    o += 50;
  }
  return {
    stl: bytes,
    stats: {volume: volume6 / 6, area: area2 / 2, bbox: [lo, hi], numVert: nVert, numTri: nTri},
  };
}

/** True if the part fits a bw x bd bed at some rotation about z (whole
 *  degrees), with `margin` clear on every side, and, given a build height
 *  bh, is no taller than that as it lies on the bed. */
function fitsBed(m, bw, bd, bh = undefined, margin = BED_MARGIN) {
  if (bh !== undefined && bh !== null) {
    const bb = m.boundingBox();
    if (bb.max[2] - bb.min[2] > bh) return false;
  }
  return scope(() => {
    const hull = m.project().hull();
    for (let deg = 0; deg < 180; deg++) {
      const b = scope(() => hull.rotate(deg).bounds());
      if (b.max[0] - b.min[0] <= bw - 2 * margin && b.max[1] - b.min[1] <= bd - 2 * margin) return true;
    }
    return false;
  });
}

/** The smallest printer in BEDS (by bed area) the part fits, or null. */
function smallestBed(m) {
  const beds = BEDS.slice().sort((p, q) => p[0] * p[1] - q[0] * q[1]);
  for (const [bw, bd, bh, who] of beds) {
    if (fitsBed(m, bw, bd, bh)) return [bw, bd, bh, who];
  }
  return null;
}

/** The smallest printer the part needs, [width, depth, height] in whole mm,
 *  width the longer: its smallest footprint at any rotation about z (whole
 *  degrees), plus `margin` each side, and its height. */
function needBed(m, margin = BED_MARGIN) {
  return scope(() => {
    const hull = m.project().hull();
    let best = null;
    for (let deg = 0; deg < 180; deg++) {
      const b = scope(() => hull.rotate(deg).bounds());
      const w = b.max[0] - b.min[0], d = b.max[1] - b.min[1];
      if (best === null || w * d < best[0] * best[1] - 1e-9) best = [w, d];
    }
    const bb = m.boundingBox();
    const [w, d] = best.map(v => Math.ceil(v + 2 * margin - 1e-6));
    return [Math.max(w, d), Math.min(w, d), Math.ceil(bb.max[2] - bb.min[2] - 1e-6)];
  });
}

function bedText(bed, need) {
  if (bed === null) return `needs a ${need[0]} x ${need[1]} x ${need[2]} printer, bigger than any listed`;
  const [bw, bd, bh, who] = bed;
  return `fits a ${bw} x ${bd} x ${bh} printer or bigger` + (who ? ` (${who})` : '');
}

/** Geometry checks: parts separate, lid swings 0..180 without hitting the
 *  base, books fit, latch straps clear and latching as designed. */
function check(c, base, lid, mode, log) {
  const problems = [];
  const straps = c.sealed;
  if (c.sealed && (c.back - c.Gw) / 2 < GROOVE_SIDE_MIN - 1e-6) {
    problems.push(`only ${fmtF((c.back - c.Gw) / 2, 2)} mm of plastic each side of the gasket groove (want ${fmtG(GROOVE_SIDE_MIN)})`);
  }
  // Python temporaries are freed where CPython would drop them (see scope())
  const lidOpen = straps && !c.twist ? c.lidPrint(lid) : lid;  // straps folded out, as printed
  if (straps && mode === 'pinned' && !c.twist) {
    const parts = lidOpen.decompose(), k = parts.length, want = 1 + c.latchSites().length;
    free(parts);
    if (k !== want) problems.push(`lid print is ${k} bodies, expected ${want} (a strap fused)`);
  }
  if (mode === 'inplace') {
    const ol = c.openLid(lidOpen, 180), both = base.add(ol);
    free(ol);
    const parts = both.decompose();
    free(both);
    const want = 2 + (straps && !c.twist ? c.latchSites().length : 0);
    if (parts.length !== want) problems.push(`open print is ${parts.length} bodies, expected ${want} (parts fused)`);
  }
  let swingBase;
  if (c.sealed) {
    swingBase = base;
  } else {
    const [bl] = c.snapLatch();          // the bump is meant to snap past the tab
    swingBase = base.subtract(bl);
  }
  if (mode === 'pinned') {
    const pin = c.pinAssembled();
    const v = tempVol(pin.intersect(base));
    if (v > 0.01) problems.push(`hinge rod or clip hits the base (${fmtF(tempVol(pin.intersect(base)), 2)} mm3)`);
    const old = swingBase;
    swingBase = swingBase.add(pin);
    if (old !== base) free(old);
  }
  let worst = 0.0;
  for (let deg = 0; deg < 181; deg += 5) {
    const ol = c.openLid(lidOpen, deg), x = swingBase.intersect(ol);
    free(ol);
    worst = Math.max(worst, tempVol(x));
  }
  if (worst > 0.5) problems.push(`lid hits base while swinging (overlap ${fmtF(worst, 2)} mm3)`);
  const bk = c.books();
  if (tempVol(bk.intersect(base)) > 0.01 || tempVol(bk.intersect(lid)) > 0.01) problems.push('books intersect the case');
  if (c.a.carry) {
    // the strap passes through the slot and folds round the bar: keep the
    // slot, and 2 mm above the loop over it, clear of everything
    const [z0, z1] = c.carryZ();
    const slots = c.carry_ys.map(y => c.carrySlotBox(y));
    const su = union(slots), cb = box(-500, -500, z0, 500, 500, z1 + 2.0);
    const room = su.intersect(cb);
    free(slots, su, cb);
    let others = base.add(lid);
    if (mode === 'pinned') {
      const pa = c.pinAssembled(), o2 = others.add(pa);
      free(pa, others);
      others = o2;
    }
    const v = tempVol(room.intersect(others));
    if (v > 0.01) problems.push(`something blocks a strap loop's slot (${fmtF(v, 2)} mm3)`);
    free(room, others);
  }
  let msg = `    check: lid swings 0-180 deg clear (worst overlap ${fmtF(worst, 3)} mm3), books fit`;
  if (straps) msg += '\n' + checkStraps(c, base, lid, problems);
  if (c.twist) msg += '\n' + checkTwist(c, problems);
  log(msg);
  return problems;
}

/** Twist-on straps: the bar passes the strap's slot only near straight out,
 *  never from latched to well past fully open; the straps print apart. */
function checkTwist(c, problems) {
  const a = c.a;
  const bar = c.twistBarCs(), hw = a.twist_flat + a.twist_clear;
  const width = deg => {               // the bar's width across the slot, strap opened deg
    const r = bar.rotate(-deg), b = r.bounds();
    free(r);
    return b.max[1] - b.min[1];
  };
  let tight = Infinity;
  for (let d = 0; d < 61; d++) tight = Math.min(tight, width(d));
  if (tight < 2 * hw + 0.3) {
    problems.push(`a twist-on strap can slip off its bar at up to 60 degrees open (${fmtF(tight, 2)} mm bar, ${fmtF(2 * hw, 2)} mm slot)`);
  }
  if (width(90) > 2 * hw - 0.2) {
    problems.push(`a twist-on strap's slot doesn't pass the bar when it is straight out (${fmtF(width(90), 2)} mm, slot ${fmtF(2 * hw, 2)} mm)`);
  }
  const sp = c.strapsPrint(), parts = sp.decompose(), k = parts.length;
  free(parts, sp);
  if (k !== c.latchSites().length) problems.push(`the twist-on strap print is ${k} bodies, expected ${c.latchSites().length}`);
  let freeFrom = null;
  for (let d = 61; d < 91; d++) if (width(d) <= 2 * hw) { freeFrom = d; break; }
  return `           twist-on: bar ${fmtF(width(0), 2)} mm across the ${fmtF(2 * hw, 2)} mm slot latched, narrowest `
    + `${fmtF(tight, 2)} mm up to 60 degrees; goes on from ${freeFrom} degrees`;
}

/** Latch straps: clear of the case when latched; clear of their own lid
 *  through the whole swing; and the push-down needed while latching. */
function checkStraps(c, base, lid, problems) {
  const a = c.a;
  const zc = c.zc, sq = a.compress * a.cord_d, sp = c.s_play;
  const closed = c.straps(0);
  const lidUp = lid.translate([0, 0, zc]);
  // (s + zc - sp) ^ base: a latched strap rests sp down on its stubs; the
  // translated strap is a temporary, freed before evaluation
  const tv = (s, other) => { const t = s.translate([0, 0, zc - sp]), x = t.intersect(other); free(t); return tempVol(x); };
  const ov = Math.max(...closed.map(s => Math.max(tv(s, base), tv(s, lidUp))));
  if (ov > 0.05) problems.push(`a latch strap hits the case when latched (overlap ${fmtF(ov, 2)} mm3)`);
  let sw = 0.0;
  for (let deg = 0; deg < 91; deg += 5) {
    const st = c.straps(deg);      // centred (as printed) and resting on its stubs
    sw = Math.max(sw, Math.max(...st.map(s => {
      const v0 = tempVol(s.intersect(lid));
      const t = s.translate([0, 0, -c.strapSag(deg)]), v1 = tempVol(t.intersect(lid));
      free(t);
      return Math.max(v0, v1);
    })));
    free(st);
  }
  if (sw > 0.05) problems.push(`a latch strap hits the lid while swinging (overlap ${fmtF(sw, 2)} mm3)`);
  // push-down profile at the first (front) strap, on a crop of the base
  const site = c.latchSites()[0];
  const [x, y] = site;
  const cb = box(x - 2, y - 20, -c.Hh, x + 20, y + 20, c.Hh);
  const crop = base.intersect(cb);
  free(cb);
  const local = c.strapLocal();
  const rest = zc + sq;
  const push = [];
  let free_ = null;
  const hits = (sm, dz) => { const t = sm.translate([0, 0, dz - sp]), xx = t.intersect(crop); free(t); return tempVol(xx); };
  let sm = null;
  for (let deg = 0; deg < 41; deg++) {
    const pose = c.strapPose(local, deg);
    const smNew = c.place(pose, site);
    free(pose);
    if (sm) free(sm);
    sm = smNew;
    let lo = zc - 0.6, hi = rest, p;
    if (hits(sm, hi) < 0.005) {
      p = 0.0;
    } else {
      for (let i = 0; i < 16; i++) {
        const mid = (lo + hi) / 2;
        if (hits(sm, mid) < 0.005) lo = mid;
        else hi = mid;
      }
      p = rest - lo;
    }
    push.push(p);
    if (p === 0.0 && free_ === null) free_ = deg;
  }
  const peak = Math.max(...push);
  if (Math.abs(push[0] - sq) > 0.08) {
    problems.push(`latched strap squeezes the gasket ${fmtF(push[0], 2)} mm, designed ${fmtF(sq, 2)} mm`);
  }
  if (peak > sq + a.strap_detent + 0.15) {
    problems.push(`latching needs the lid pressed ${fmtF(peak, 2)} mm, more than squeeze + click`);
  }
  if (free_ === null) problems.push('latch strap never clears the base rim within 40 degrees');
  return `           straps: play on the stubs ${fmtF(sp, 2)} mm; clear latched (${fmtF(ov, 3)} mm3) and swinging (${fmtF(sw, 3)} mm3); hook clears the rim `
    + `from ${pyStr(free_)} deg open; pressing needed ${fmtF(push[0], 2)} mm latched, peak ${fmtF(peak, 2)} mm at the click`;
}

/**
 * Generate every file for the counts and modes in `params` (from defaults()),
 * as bookcase.py generate() does with a single output folder.
 *
 * @param {Object} wasm   initialised manifold-3d module (after wasm.setup())
 * @param {Object} params from defaults(); check validate(params) first
 * @param {Object} [opts]
 * @param {(line: string) => void} [opts.log]   called with each log line as it is made
 * @param {boolean} [opts.check=true]           run the swing / fit / latch checks (the slow part)
 * @param {(p: {done: number, total: number, stage: string, books: ?number, mode: ?string}) => void} [opts.onProgress]
 * @returns {{files: Array<{name: string, mode: string, variant: string, books: ?number, part: string,
 *            size: number[], bed: ?{w: number, d: number, h: number, printer: string},
 *            need: number[] (the [w, d, h] printer it needs), fits_your_bed: ?boolean,
 *            material: string, grams_solid: number, stats: Object, stl: Uint8Array}>,
 *            problems: string[], log: string[], failed: boolean}}
 */
export function generate(wasm, params, {log: logFn = null, check: doCheck = true, onProgress = null} = {}) {
  if (!wasm || !wasm.Manifold || !wasm.CrossSection) throw new TypeError('generate: pass the initialised manifold-3d module');
  const errs = validate(params);
  if (errs.length) throw new RangeError('generate: invalid parameters: ' + errs.join('; '));
  if (arenas.length) throw new Error('generate: already running');
  installTracking(wasm);
  CS = wasm.CrossSection; M = wasm.Manifold;
  const a = params;
  const lines = [];
  const log = line => { lines.push(line); if (logFn) logFn(line); };
  const counts = a.counts.slice();
  const modes = a.mode === 'both' ? ['inplace', 'pinned'] : [a.mode];
  const v = variantName(a);
  const files = [], written = new Set(), problems = [];
  const total = 1 + counts.length * modes.length;
  let done = 0;
  const progress = (stage, books = null, mode = null) => {
    if (onProgress) onProgress({done, total, stage, books, mode});
  };

  function put(m, mode, fname, n, part, alreadyOnBed = false) {
    if (written.has(fname)) return null;            // parts shared by every count go out once
    return scope(() => {
      const mb = alreadyOnBed ? m : toBed(m);
      const {stl, stats} = meshToStl(mb.getMesh(), `bookcase.mjs ${fname}`);
      written.add(fname);
      const bed = smallestBed(mb);
      const ext = [0, 1, 2].map(j => stats.bbox[1][j] - stats.bbox[0][j]);
      const rec = {
        name: fname, variant: v, mode, books: n, part,
        size: ext.map(e => pyRound(e, 1)),
        bed: bed && {w: bed[0], d: bed[1], h: bed[2], printer: bed[3]}, need: needBed(mb),
        material: part === 'gasket-tpu' ? 'TPU' : a.material.toUpperCase(),
        grams_solid: pyRound(stats.volume / 1000 * (part === 'gasket-tpu' ? 1.21 : a.density)),
        fits_your_bed: a.bed ? fitsBed(mb, a.bed[0], a.bed[1], a.bed[2]) : null,
        stats, stl,
      };
      rec._bed = bed;
      files.push(rec);
      return rec;
    });
  }

  arenas.push(new Set());           // the outer arena: freed in finally, whatever happens
  try {
    log(`book ${fmtF(a.book_w, 2)} x ${fmtF(a.book_h, 2)} x ${fmtF(a.book_t, 2)} mm, ${v}, ${a.material.toUpperCase()}`);
    progress('fit-gauge');
    const gname = `${a.name}-fit-gauge.stl`;
    const g = scope(() => put(fitGauge(a), 'shared', gname, null, 'fit-gauge'));
    if (g) log(`  fit gauge -> ${gname} (${fmtF(g.size[0], 0)} x ${fmtF(g.size[1], 0)} mm)`);
    const bname = `${a.name}-fit-bands.stl`;
    const fb = scope(() => put(fitBands(a), 'shared', bname, null, 'fit-bands'));
    if (fb) log(`  fit bands -> ${bname} (${fmtF(fb.size[0], 0)} x ${fmtF(fb.size[1], 0)} mm)`);
    done++;

    for (const n of counts) {
      for (const mode of modes) {
        scope(() => {                       // root scope: frees everything the case made
          progress('build', n, mode);
          const [c, base, lid] = makeCase(a, n, mode);
          const narrow = c.sealed && c.back < a.wall + a.flange - 1e-9;
          const rimTag = narrow ? `-rim${fmtG(c.back)}` : '';
          const tag = `${a.name}-${n}book-${v}` + (c.n_straps === 3 || c.n_straps === 6 ? `-${c.n_straps}straps` : '') + rimTag;
          const B = c.back;
          log(`  ${n} book(s), ${v}, ${mode === 'inplace' ? 'one piece, print in place' : 'two piece'}: `
              + `inside ${fmtF(c.Wi, 1)} x ${fmtF(c.Li, 1)} x ${fmtF(c.Di, 1)} mm, `
              + `closed outside ${fmtF(c.Wi + 2 * B, 1)} x ${fmtF(c.Li + 2 * B, 1)} x ${fmtF(2 * c.Hh, 1)} mm (rim)`);
          if (doCheck) {
            progress('check', n, mode);
            const probs = scope(() => check(c, base, lid, mode, log));
            for (const pr of probs) log(`    PROBLEM: ${pr}`);
            problems.push(...probs);
          }
          progress('export', n, mode);
          const out = [];
          if (mode === 'inplace') {
            // Python temporaries are freed where CPython would drop them (see scope())
            const open = printPart(c, base, lid, mode);
            out.push(put(open, mode, `${tag}-inplace.stl`, n, 'inplace'));
            free(open);
          } else {
            out.push(put(base, mode, `${tag}-base.stl`, n, 'base'));
            const lp = printPart(c, base, lid, mode);
            out.push(put(lp, mode, `${tag}-lid.stl`, n, 'lid'));
            free(lp);
            if (!written.has(`${a.name}-${v}-hinge-pin.stl`)) {
              out.push(put(c.pinPrint(), mode, `${a.name}-${v}-hinge-pin.stl`, null, 'hinge-pin'));
            }
          }
          if (c.twist) {
            const sp = c.strapsPrint();
            out.push(put(sp, mode, `${tag}-${mode}-straps.stl`, n, 'straps'));
            free(sp);
          }
          if (c.sealed && a.gasket === 'tpu' && !written.has(`${a.name}-${v}${rimTag}-gasket-tpu.stl`)) {
            out.push(put(c.gasketTpu(), mode, `${a.name}-${v}${rimTag}-gasket-tpu.stl`, null, 'gasket-tpu', true));
          }
          for (const r of out.filter(Boolean)) {
            log(`    -> ${r.name}  ${fmtF(r.size[0], 0)} x ${fmtF(r.size[1], 0)} x ${fmtF(r.size[2], 0)} mm, `
                + `~${r.grams_solid} g ${r.material}; ${bedText(r._bed, r.need)}`);
            if (r.fits_your_bed === false) {
              const hint = mode === 'inplace' ? ' (use --mode pinned: base and lid print separately)' : '';
              log(`    NOTE: ${r.name} does not fit your ${a.bed.map(fmtG).join(' x ')} printer${hint}`);
            }
          }
          if (c.n_straps === 3) log("       3 latch straps, all on the front: water-test it, the ends are held by the lid's stiffness alone");
          if (c.n_straps === 6) log("       6 latch straps: two on the front and two on each end, so the corners by the hinge are held too");
          if (narrow) {
            log(`       rim narrowed to ${fmtG(c.back)} mm (from ${fmtG(a.wall + a.flange)}) so it fits your bed: `
                + `${fmtF((c.back - c.Gw) / 2, 2)} mm beside the gasket groove`);
          }
          if (c.sealed && a.gasket === 'cord' && n === counts[0] && mode === modes[0]) {
            log(`       gasket: ${fmtG(a.cord_d)} mm silicone cord, ${fmtF(c.cordLength(), 0)} mm `
                + `(${fmtF(c.cordLength() / 304.8, 2)} ft) per case`);
          }
          done++;
          progress('done', n, mode);
        }, true);
      }
    }
  } finally {
    freeArena(arenas.pop());
    CS = null; M = null;
  }
  for (const f of files) delete f._bed;
  return {files, problems, log: lines, failed: problems.length > 0};
}

// ------------------------------------------------------------ the web lab
// For the website's case lab (not used by bookcase.py or the parity test):
// plan() says which kinds of case fit the visitor's bed for their book, and
// preview() gives one case's meshes to draw. Both skip the slow checks.

/** Run fn() with the kernel set and every WASM object it makes freed after. */
function withKernel(wasm, params, fn) {
  if (!wasm || !wasm.Manifold || !wasm.CrossSection) throw new TypeError('pass the initialised manifold-3d module');
  const errs = validate(params);
  if (errs.length) throw new RangeError('invalid parameters: ' + errs.join('; '));
  if (arenas.length) throw new Error('already running');
  installTracking(wasm);
  CS = wasm.CrossSection; M = wasm.Manifold;
  arenas.push(new Set());
  try {
    return fn();
  } finally {
    freeArena(arenas.pop());
    CS = null; M = null;
  }
}

/** The parts of one case as they go on the bed, as generate() writes them. */
function printedParts(c, base, lid, mode) {
  const parts = mode === 'inplace' ? [{part: 'inplace', m: toBed(printPart(c, base, lid, mode))}]
    : [{part: 'base', m: toBed(base)}, {part: 'lid', m: toBed(printPart(c, base, lid, mode))},
       {part: 'hinge-pin', m: toBed(c.pinPrint())}];
  if (c.twist) parts.push({part: 'straps', m: toBed(c.strapsPrint())});
  return parts;
}

/**
 * Which kinds of case fit: plain and sealed, two pieces and printed in place,
 * built for the largest count in params.counts with light walls (never
 * bigger than regular ones, and a sealed case's rim can narrow further with
 * them). Returns {plain: {pinned, inplace}, sealed: {...}, twist: {...}}
 * (twist: sealed with twist-on straps), each {fits: ?boolean (null without
 * params.bed), bed: smallest listed printer for its biggest part or null,
 * need: [w, d, h] printer that part needs (mm), size: [w, d, h] of that
 * part (mm), straps: 4, 3, 6 or 0, rim: mm (sealed; under
 * 6 when narrowed to fit the bed), regular: whether it fits with regular
 * walls too (null without params.bed; false when only light walls let a
 * sealed rim narrow that far)}. When the book is wide enough for six latch
 * straps it also gives sealed6 and twist6: the same with six straps (no
 * falling back to three).
 */
export function plan(wasm, params, {onProgress = null} = {}) {
  return withKernel(wasm, params, () => {
    const n = Math.max(...params.counts);
    const out = {plain: {}, sealed: {}, twist: {}};
    const designs = [['plain', false, false, 'auto'], ['sealed', true, false, 'auto'], ['twist', true, true, 'auto']];
    if (strap6Fits(defaults({...params, wall: null, light: true, sealed: true}))) {
      designs.push(['sealed6', true, false, '6'], ['twist6', true, true, '6']);
      out.sealed6 = {};
      out.twist6 = {};
    }
    let done = 0;
    for (const [key, sealed, twist, straps] of designs) {
      for (const mode of ['pinned', 'inplace']) {
        if (onProgress) onProgress({done, total: 2 * designs.length});
        scope(() => {
          // params come resolved for one kind of case: the settings that
          // follow from kind and walls are worked out again for each
          const redo = {wall: null, floor: null, flange: null, strap_pin_clear: null, counts: [n], sealed, twist, straps};
          const a = defaults({...params, ...redo, light: true});
          const [c, base, lid] = makeCase(a, n, mode);
          // light walls fit: do regular ones? (the walls step greys them out if not)
          let regular = a.bed ? false : null;
          if (a.bed && caseFits(c, base, lid, mode, a.bed)) {
            const ar = defaults({...params, ...redo, light: false});
            const [cr, br, lr] = makeCase(ar, n, mode);
            regular = caseFits(cr, br, lr, mode, ar.bed);
          }
          let fits = a.bed ? true : null, worst = null, size = [0, 0, 0];
          for (const {m} of printedParts(c, base, lid, mode)) {
            const b = m.boundingBox();
            const sz = [0, 1, 2].map(j => b.max[j] - b.min[j]);
            const bed = smallestBed(m), need = needBed(m);
            // the biggest part: on the biggest listed printer, or past them all, the biggest need
            const rank = (w) => w.bed ? w.bed[0] * w.bed[1] : 1e12 + w.need[0] * w.need[1] * w.need[2];
            if (worst === null || rank({bed, need}) > rank(worst)) { worst = {bed, need}; size = sz; }
            if (a.bed && !fitsBed(m, a.bed[0], a.bed[1], a.bed[2])) fits = false;
          }
          const bed = worst.bed;
          out[key][mode] = {
            fits, bed: bed && {w: bed[0], d: bed[1], h: bed[2], printer: bed[3]}, need: worst.need, size: size.map(v => pyRound(v, 0)),
            straps: c.n_straps, rim: c.sealed ? pyRound(c.back, 1) : 0, regular,
          };
        }, true);
        done++;
      }
    }
    return out;
  });
}

function meshData(m, role) {
  const mesh = m.getMesh(), np = mesh.numProp, vp = mesh.vertProperties;
  const nv = vp.length / np, pos = new Float32Array(nv * 3);
  for (let i = 0; i < nv; i++) {
    pos[3 * i] = vp[np * i]; pos[3 * i + 1] = vp[np * i + 1]; pos[3 * i + 2] = vp[np * i + 2];
  }
  return {role, pos, tri: new Uint32Array(mesh.triVerts)};
}

/**
 * Meshes of one case (params.counts[0] books, params.mode 'pinned' or
 * 'inplace') to draw: {closed, open, printed}, each a list of
 * {role: 'base'|'lid'|'hardware', pos: Float32Array xyz, tri: Uint32Array}.
 * closed and open are in the case frame (z up, hinge along y at x < 0);
 * printed lays the parts out side by side on the bed.
 */
export function preview(wasm, params, {openDeg = 110} = {}) {
  return withKernel(wasm, params, () => {
    const a = params, n = a.counts[0], mode = a.mode === 'inplace' ? 'inplace' : 'pinned';
    const [c, base, lid] = makeCase(a, n, mode);
    const hw = [], hwOpen = [];                     // hinge pin and latch straps
    if (mode === 'pinned') { hw.push(c.pinAssembled()); hwOpen.push(c.pinAssembled()); }
    if (c.sealed) {
      const st = union(c.straps(0));
      hw.push(st);
      hwOpen.push(c.openLid(st, openDeg));
    }
    const closed = [meshData(base, 'base'), meshData(lid, 'lid')];
    const open = [meshData(base, 'base'), meshData(c.openLid(lid, openDeg), 'lid')];
    if (hw.length) {
      closed.push(meshData(union(hw), 'hardware'));
      open.push(meshData(union(hwOpen), 'hardware'));
    }
    // as printed: in a row along x, 10 mm apart
    const printed = [];
    let x = 0;
    for (const {part, m} of printedParts(c, base, lid, mode)) {
      const b = m.boundingBox();
      printed.push(meshData(m.translate([x, 0, 0]), part === 'base' || part === 'inplace' ? 'base'
                                                     : part === 'lid' ? 'lid' : 'hardware'));
      x += b.max[0] - b.min[0] + 10;
    }
    return {closed, open, printed};
  });
}

/** For tests and debugging only: run fn({Case, fitGauge, alongY, slab, ...})
 *  with the kernel set and every WASM object it makes freed afterwards. fn
 *  should return plain data. Not part of the stable API. */
export function _withInternals(wasm, fn) {
  installTracking(wasm);
  CS = wasm.CrossSection; M = wasm.Manifold;
  try {
    return scope(() => fn({Case, fitGauge, alongY, alongX, slab, box, rrect, teardrop, union, toBed, smallestBed, fitsBed, meshToStl}));
  } finally {
    if (arenas.length === 0) { CS = null; M = null; }
  }
}
