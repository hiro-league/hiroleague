// @ts-nocheck -- mockup (Hiro Row 1 - Body, phase 6): the top strip's signs, a word or a symbol that goes with what
// Hiro says. The standard names a sign by its key (`expression.strip`); how it looks and moves is Hiro's body's: its
// values, kept with their versions in strip-signs.json and changed in the expression editor's Top strip tab.
// A sign is drawn at `t`, the seconds since it came, so it is alive while it holds: it comes in (together, a word at
// a time, or popping up from below), then moves (shakes, hops, beats, flashes, waves, or its dots appear one by one).
// It rolls in and out with the strip's roll (mount.js).
import { textColumns } from './strip-text.js';
import SIGNS from './strip-signs.json';

/** A sign's values: what a version doesn't say is this. */
export const STRIP_SIGN_DEFAULTS = {
  look: 'word', // or 'picture'
  text: '',
  picture: [],
  comesIn: 'together', // 'word by word', 'pop up'
  comesGap: 0.28, // seconds between words coming in
  moves: 'still', // 'shake', 'hop', 'beat', 'flash', 'wave', 'dots'
  every: 1.3, // seconds between two of its movements
  amount: 2, // dots it moves by (shake, hop, wave)
  bright: 0.8, // how much brighter it gets (beat, flash)
  hold: 3, // seconds it holds once in place
  roll: 0.6 // seconds it takes to roll in, and out
};

/** The keys Hiro's body draws, in the file's order. */
export const STRIP_SIGNS = Object.keys(SIGNS).filter((k) => !k.startsWith('_'));

/** The values of the version Hiro uses for a sign, whole; null for a key the body doesn't have.
 *  @param {string} key
 *  @param {Record<string, any>} [data] the signs' file (strip-signs.json when not given) */
export function signValues(key, data = SIGNS) {
  const entry = key.startsWith('_') ? null : data[key];
  if (!entry) return null;
  const v = entry.versions.find((x) => x.id === entry.uses) ?? entry.versions[0];
  return { ...STRIP_SIGN_DEFAULTS, ...v?.values };
}

/** A space between words, in dots (as the strip's text has it). */
const SPACE = 3;

/** Lights one dot, `row` counted from the strip's top; outside the strip it is unseen. Never dims a brighter dot. */
function put(strip, x, row, v) {
  if (x < 0 || x >= strip.cols || row < 0 || row >= strip.rows) return;
  // The dot image runs bottom-up: row 0 of the image is the strip's bottom.
  const i = (strip.rows - 1 - row) * strip.cols + x;
  if (strip.values[i] < v) strip.values[i] = v;
}

/** One piece of a sign (a word, a dot, a picture) as the dots it lights: [x, row] from its own top left. */
function piece(cols) {
  const dots = [];
  cols.forEach((bits, c) => {
    for (let r = 0; r < 7; r++) if (bits & (1 << r)) dots.push([c, r]);
  });
  return { dots, width: cols.length, height: 7 };
}

function pictureOf(rows) {
  const dots = [];
  rows.forEach((line, r) => {
    for (let c = 0; c < line.length; c++) if (line[c] === '#') dots.push([c, r]);
  });
  return { dots, width: Math.max(0, ...rows.map((l) => l.length)), height: rows.length };
}

/** The dots one further out on every side: a piece "bigger" for a beat. */
function grown(dots) {
  const seen = new Set();
  const out = [];
  for (const [x, y] of dots)
    for (const [dx, dy] of [[0, 0], [1, 0], [-1, 0], [0, 1], [0, -1]]) {
      const k = `${x + dx},${y + dy}`;
      if (!seen.has(k)) {
        seen.add(k);
        out.push([x + dx, y + dy]);
      }
    }
  return out;
}

// A sign's pieces, laid out once for each values object it is drawn with: words a space apart (with "dots one by
// one", the text's last dots stand apart), or one picture.
const LAID = new WeakMap();
function laidOut(v) {
  let l = LAID.get(v);
  if (l) return l;
  const pieces = [];
  let trailing = 0;
  if (v.look === 'picture') pieces.push(pictureOf(v.picture));
  else {
    let text = String(v.text).toUpperCase().trim();
    if (v.moves === 'dots') {
      const m = /\.+$/.exec(text);
      trailing = m ? m[0].length : 0;
      text = text.slice(0, text.length - trailing);
    }
    for (const w of text.split(/\s+/).filter(Boolean)) pieces.push(piece(textColumns(w)));
  }
  let x = 0;
  for (const p of pieces) {
    p.x = x;
    x += p.width + SPACE;
  }
  const dots = [];
  if (trailing) {
    x -= SPACE - 1; // the dots follow the word, one dot apart
    for (let i = 0; i < trailing; i++) {
      const d = piece(textColumns('.'));
      d.x = x;
      d.isDot = true;
      dots.push(d);
      x += d.width + 1;
    }
    x += SPACE - 1;
  }
  l = { pieces, dots, width: Math.max(0, x - SPACE) };
  LAID.set(v, l);
  return l;
}

const smooth = (x) => (x <= 0 ? 0 : x >= 1 ? 1 : x * x * (3 - 2 * x));

/** Draws a sign over what the strip holds (clear it first): its values (signValues), `t` seconds since it came, `dy`
 *  dots down (up when negative) while it rolls. */
export function drawStripSign(strip, values, t, dy = 0) {
  if (!values) return;
  const v = values;
  t = Math.max(0, t);
  const { pieces, dots, width } = laidOut(v);
  const n = pieces.length;
  if (!n) return;
  const x0 = Math.floor((strip.cols - width) / 2);
  const every = Math.max(0.1, v.every);

  // Coming in.
  const gap = Math.max(0, v.comesGap);
  const inFor = v.comesIn === 'word by word' ? (n - 1) * gap + 0.3 : v.comesIn === 'pop up' ? 1.2 : 0;
  const pop = v.comesIn === 'pop up' && t < 1.2 ? Math.round(9 * Math.exp(-5 * t) * Math.cos(10 * t)) : 0;
  const since = t - inFor; // how long it has been in place, moving

  // Its movement, for the whole sign or for one of its pieces.
  let shiftX = 0;
  let shiftY = 0;
  let level = 1;
  let big = false;
  let waveStep = -1;
  if (since > 0) {
    const phase = since % every;
    if (v.moves === 'shake' && phase < 0.6) shiftX = Math.round(v.amount * Math.sin(phase * Math.PI * 2 * 5));
    if (v.moves === 'hop' && phase > every - 0.14) shiftY = -Math.round(v.amount);
    if (v.moves === 'wave') waveStep = Math.floor(phase / (every / (n + 1)));
  }
  if (v.moves === 'beat') {
    // lub-dub: two beats close together, then a rest.
    const p = t % every;
    const beat = Math.max(Math.exp(-(((p - 0.05) / 0.07) ** 2)), 0.8 * Math.exp(-(((p - 0.3) / 0.07) ** 2)));
    level = 0.75 + v.bright * beat;
    big = beat > 0.35;
  }
  if (v.moves === 'flash') level = 1 + v.bright * (t < every ? Math.exp(-t / 0.25) : 0.5 * Math.exp(-(t % every) / 0.2));

  pieces.forEach((p, i) => {
    let bright = level;
    if (v.comesIn === 'word by word') {
      const landed = t - i * gap;
      if (landed < 0) return;
      bright = Math.max(bright, 1 + 0.8 * Math.exp(-landed / 0.15));
    }
    const top = Math.floor((strip.rows - p.height) / 2) + dy + pop + shiftY - (i === waveStep ? Math.round(v.amount) : 0);
    const left = x0 + p.x + shiftX;
    for (const [x, y] of big ? grown(p.dots) : p.dots) put(strip, left + x, top + y, Math.min(2, bright));
  });

  // Dots one by one: each comes in turn, softly, then they start again.
  if (dots.length) {
    const step = every / (dots.length + 1.5);
    const phase = t % every;
    dots.forEach((d, i) => {
      const came = phase - (i + 1) * step;
      if (came < 0) return;
      const top = Math.floor((strip.rows - d.height) / 2) + dy + pop;
      for (const [x, y] of d.dots) put(strip, x0 + d.x + x, top + y, 0.4 + 0.6 * smooth(came / 0.15));
    });
  }
}
