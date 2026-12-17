// @ts-nocheck -- mockup (Hiro Row 1 - Body, actions on the face): an action is an event with a beginning and an end,
// played over everything else on the face (the feeling, what Hiro is doing, idle life), then gone. The standard names
// it (`expression.action`); how it looks and moves is Hiro's body's: its values, kept with their versions in
// actions.json and changed in the expression editor's Actions tab.
//
// Each action is of a kind, and a kind is a way of moving with its own values:
// - beats (laughing): a run of beats ("ha"s). While it lasts the eyes squeeze into arcs, the mouth smiles wide and the
//   head tips back; on each beat the mouth opens, the head bounces and rocks, and the light flashes. It builds up,
//   the beats come quick, then slow down and get smaller, and it settles. Strength is the same laugh further: fewer,
//   smaller beats at low strength (a chuckle). Each laugh varies a little, from the face's seeded random.
// - power (turns off): stages in time, on the whole screen rather than the face's parts, like an old TV: the picture
//   squashes to a bright line, the line shrinks to a dot, the dot lingers and fades; the ears and the strip go dark
//   and the head sinks. It stays off, then comes back on, by the same way reversed or flickering on.
import ACTIONS_FILE from './actions.json';

/** Each kind's values: what a version doesn't say is this. Sizes are at full strength. */
export const KIND_DEFAULTS = {
  beats: {
    // The beats
    beats: 7, // how many at full strength
    every: 0.17, // seconds between the first beats
    slows: 1.9, // the last beats are this many times further apart
    fades: 0.35, // the last beat's size, as a share of the first's
    vary: 0.3, // how much each laugh differs (0: always the same)
    build: 0.18, // seconds it takes to build up
    settle: 0.8, // seconds it takes to settle after the last beat
    // The eyes, while it lasts
    squeeze: 0.85, // squeezed into arcs (0 open, 1 thin arcs)
    eyeBeat: 0.15, // squeezed a little more on each beat
    // The mouth
    smile: 1.6, // corners up, while it lasts (dots)
    wide: 1.4, // corners out, while it lasts (dots)
    mouthBeat: 0.9, // how far it opens on each beat (0 to 1)
    lipBeat: 1.6, // the bottom lip drops on each beat (dots)
    mouthDuring: 0.35, // over the words: the share of the mouth's laugh kept, so the words keep their shape
    // The head
    tipBack: 4, // tipped back while it lasts (degrees)
    headBeat: 2.6, // bounces up on each beat (degrees)
    rock: 1.2, // rocks side to side, a beat each way (degrees)
    // The light
    glowBeat: 0.35, // the screen flashes brighter on each beat
    earsBeat: 0.6, // the ears flash on each beat
    // The top strip
    strip: 'haha', // the strip's sign that comes with it ('' for none)
  },
  power: {
    // Turning off
    squash: 0.16, // seconds for the picture to squash to a line
    shrink: 0.22, // seconds for the line to shrink to a dot
    lineFlash: 0.9, // how much brighter the line flashes
    dotLingers: 0.7, // seconds the dot stays and fades
    // Off
    stays: 2.5, // seconds it stays off (in a chat, until its next message: later)
    // Turning on
    comesOn: 'reverse', // or 'flicker'
    onTime: 0.45, // seconds it takes to come back
    flickers: 3, // how many times it flickers (flicker)
    // The head
    sinks: 0.5, // how far it sinks, off (0 to 1)
    nodsDown: 6, // how far it nods down, off (degrees)
    droop: 0.9, // seconds it takes to sink and nod down
    // The ears and the strip
    earsFade: 0.6, // seconds the ears take to go dark
    stripFade: 0.3, // seconds the strip takes to go dark
    strip: '', // the strip's sign that comes with it ('' for none)
  },
};

/** The keys Hiro's body plays, in the file's order. */
export const ACTIONS = Object.keys(ACTIONS_FILE).filter((k) => !k.startsWith('_'));

/** An action's kind, from the file. */
export function kindOf(key, data = ACTIONS_FILE) {
  return data[key]?.kind ?? null;
}

/** The values of the version Hiro uses for an action, whole, with its `kind`; null for a key the body doesn't have.
 *  @param {string} key
 *  @param {Record<string, any>} [data] the actions' file (actions.json when not given) */
export function actionValues(key, data = ACTIONS_FILE) {
  const entry = key.startsWith('_') ? null : data[key];
  if (!entry || !KIND_DEFAULTS[entry.kind]) return null;
  const v = entry.versions.find((x) => x.id === entry.uses) ?? entry.versions[0];
  return { kind: entry.kind, ...KIND_DEFAULTS[entry.kind], ...v?.values };
}

const clamp01 = (x) => Math.min(1, Math.max(0, x));
const smooth = (x) => {
  const t = clamp01(x);
  return t * t * (3 - 2 * t);
};

/** An action's timeline, worked out once as it starts (`end`: when it is over, seconds). `rand` gives 0 to 1. */
export function actionPlan(v, strength, rand = () => 0.5) {
  return v.kind === 'power' ? powerPlan(v, strength) : laughPlan(v, strength, rand);
}

/** What the action adds to the face at `t` seconds from its start; null once it is over. */
export function actionFrame(v, plan, t) {
  return v.kind === 'power' ? powerFrame(v, plan, t) : laughFrame(v, plan, t);
}

// --- beats: laughing ----------------------------------------------------------------------------------------------

// The eye squeezed shut in a laugh: an arc of light. Values of the eye's shape (expression.js), at full squeeze.
const ARC = { roundTop: 9, lidTop: 0, lidArch: 0, lowLid: 0.1, lowBend: 1.55, lowTilt: 0 };

/** The laugh's beats: each { at, dur, size } (seconds from its start, size 0 to 1), and when it is over. */
export function laughPlan(v, strength, rand = () => 0.5) {
  const s = clamp01(strength);
  const n = Math.max(2, Math.round(v.beats * (0.35 + 0.65 * s)));
  const wobble = () => (rand() - 0.5) * v.vary;
  const beats = [];
  let at = v.build * 0.5;
  for (let i = 0; i < n; i++) {
    const k = i / (n - 1);
    const gap = v.every * (1 + (v.slows - 1) * k ** 1.5) * (1 + 0.6 * wobble());
    const size = (1 + (v.fades - 1) * k) * (1 + wobble()) * (0.45 + 0.55 * s);
    beats.push({ at, dur: gap * 0.85, size: clamp01(size) });
    at += gap;
  }
  const last = beats[n - 1];
  return { beats, strength: s, lastBeat: last.at + last.dur, end: last.at + last.dur + v.settle };
}

/**
 * The laugh at `t`: offsets for the expression's values (`values`), values pulled towards a shape (`toward`: [value,
 * how far]), the head's extra turn (degrees, added after its springs, as shaking no is), how far its mouth opens, and
 * the light's flash.
 */
export function laughFrame(v, plan, t) {
  if (t < 0 || t >= plan.end) return null;
  const s = plan.strength;
  const size = 0.45 + 0.55 * s;
  // The envelope: up over `build`, held through the beats, down over `settle`.
  const held = smooth(t / Math.max(0.01, v.build)) * (1 - smooth((t - plan.lastBeat) / Math.max(0.01, v.settle)));
  // The beat sounding now: a quick bump, sharper going up than coming down.
  let beat = 0;
  let side = 1;
  plan.beats.forEach((b, i) => {
    const u = (t - b.at) / b.dur;
    if (u < 0 || u > 1) return;
    const bump = Math.sin(Math.PI * u ** 0.7) ** 1.5 * b.size;
    if (bump > beat) {
      beat = bump;
      side = i % 2 ? -1 : 1;
    }
  });
  // The eyes are pulled towards an arc (^ ^), whatever the feeling gave them.
  const squeeze = clamp01(v.squeeze * held * size + v.eyeBeat * beat);
  const toward = {};
  for (const [k, x] of Object.entries(ARC)) {
    toward[`${k}_L`] = [x, squeeze];
    toward[`${k}_R`] = [x, squeeze];
  }
  const out = {};
  for (const sd of ['L', 'R']) {
    out[`cornerUp_${sd}`] = v.smile * held * size;
    out[`cornerOut_${sd}`] = v.wide * held * size + 0.4 * v.wide * beat;
  }
  out.lipBottomDown = v.lipBeat * beat;
  return {
    values: out,
    toward,
    mouth: clamp01(v.mouthBeat * beat),
    pitch: v.tipBack * held * size + v.headBeat * beat,
    roll: v.rock * beat * side,
    glow: v.glowBeat * beat,
    ears: v.earsBeat * beat,
  };
}

/** How long an action of these values lasts at this strength, on average (seconds): what the page waits for. */
export function actionSeconds(v, strength) {
  return actionPlan(v, strength).end;
}

// --- power: turns off, and back on --------------------------------------------------------------------------------

/** Its stages' times (seconds from its start): off by `offAt`, on again from `onAt`, over at `end`. Strength doesn't
 *  change a power action. */
export function powerPlan(v) {
  const offAt = v.squash + v.shrink + v.dotLingers;
  const onAt = offAt + v.stays;
  const onFor = v.comesOn === 'flicker' ? v.onTime * (1 + 0.5 * v.flickers) : v.onTime;
  return { offAt, onAt, onFor, end: onAt + onFor + 0.05 };
}

/**
 * The screen at `t`: `screen` says how the face's picture is drawn ({ sy, sx, line, dot, level }: squashed to `sy` of
 * its height and `sx` of its width, a line as bright as `line`, a dot as bright as `dot`, everything times `level`),
 * and the share of the ears' and the strip's light kept, the head's nod down (degrees) and sink.
 */
export function powerFrame(v, plan, t) {
  if (t < 0 || t >= plan.end) return null;
  let screen;
  if (t < plan.offAt) {
    // Turning off: squash, shrink, the dot lingers.
    const squash = t / Math.max(0.01, v.squash);
    const shrink = (t - v.squash) / Math.max(0.01, v.shrink);
    const linger = (t - v.squash - v.shrink) / Math.max(0.01, v.dotLingers);
    if (squash < 1) screen = { sy: 1 - smooth(squash), sx: 1, line: v.lineFlash * smooth(squash), dot: 0, level: 1 };
    else if (shrink < 1) screen = { sy: 0, sx: 1 - smooth(shrink), line: 1 + v.lineFlash * (1 - shrink), dot: 0, level: 1 };
    else screen = { sy: 0, sx: 0, line: 0, dot: 2 * (1 - smooth(linger)), level: 1 };
  } else if (t < plan.onAt) {
    screen = { sy: 0, sx: 0, line: 0, dot: 0, level: 1 };
  } else {
    const u = clamp01((t - plan.onAt) / Math.max(0.01, plan.onFor));
    if (v.comesOn === 'flicker') {
      // The picture comes back whole, flickering: a few on-offs, each on longer, then steady.
      const n = Math.max(1, Math.round(v.flickers));
      const k = u * (n + 1);
      const on = k >= n || k % 1 > 0.55 - 0.35 * (k / (n + 1));
      screen = { sy: 1, sx: 1, line: 0, dot: 0, level: on ? 0.4 + 0.6 * (k / (n + 1)) : 0.05 };
    } else {
      // The same way back: a dot, a line growing, the picture opening from it.
      const dot = u / 0.3;
      const grow = (u - 0.3) / 0.3;
      const open = (u - 0.6) / 0.4;
      if (dot < 1) screen = { sy: 0, sx: 0, line: 0, dot: 2 * smooth(dot), level: 1 };
      else if (grow < 1) screen = { sy: 0, sx: smooth(grow), line: 1 + v.lineFlash, dot: 0, level: 1 };
      else screen = { sy: smooth(open), sx: 1, line: v.lineFlash * (1 - smooth(open)), dot: 0, level: 1 };
    }
  }
  // The ears and the strip fade with it, and come back as it comes on; the head droops while it is off.
  const back = t < plan.onAt ? 0 : smooth((t - plan.onAt) / Math.max(0.01, plan.onFor));
  const ears = t < plan.onAt ? 1 - smooth(t / Math.max(0.01, v.earsFade)) : back;
  const strip = t < plan.onAt ? 1 - smooth(t / Math.max(0.01, v.stripFade)) : back;
  const droop = t < plan.onAt ? smooth(t / Math.max(0.01, v.droop)) : 1 - back;
  return { screen, earsShare: ears, stripShare: strip, pitch: -v.nodsDown * droop, drop: v.sinks * droop };
}

/** Draws the screen as a power action has it, over the face just drawn (`d`: the dot screen; the middle is the same whichever way its rows run). */
export function powerScreen(d, fx) {
  const { cols, rows, values } = d;
  const src = values.slice();
  values.fill(0);
  const cy = (rows - 1) / 2;
  const cx = (cols - 1) / 2;
  // The picture, squashed towards the middle row and narrowed towards the middle column.
  if (fx.sy > 0.04 && fx.sx > 0.02) {
    for (let y = 0; y < rows; y++) {
      const sy = Math.round(cy + (y - cy) / fx.sy);
      if (sy < 0 || sy >= rows) continue;
      for (let x = 0; x < cols; x++) {
        const sx = Math.round(cx + (x - cx) / fx.sx);
        if (sx < 0 || sx >= cols) continue;
        values[y * cols + x] = src[sy * cols + sx];
      }
    }
  }
  // The line across the middle, as wide as the picture is.
  if (fx.line > 0 && fx.sx > 0) {
    const half = (fx.sx * cols) / 2;
    const thick = fx.sy > 0.15 ? 0 : 1;
    for (let y = Math.floor(cy) - thick; y <= Math.ceil(cy) + thick; y++) {
      if (y < 0 || y >= rows) continue;
      const level = y === Math.floor(cy) || y === Math.ceil(cy) ? fx.line : fx.line * 0.35;
      for (let x = 0; x < cols; x++) if (Math.abs(x - cx) <= half) values[y * cols + x] = Math.max(values[y * cols + x], level);
    }
  }
  // The dot in the middle, with a faint ring.
  if (fx.dot > 0) {
    for (let y = Math.floor(cy) - 1; y <= Math.ceil(cy) + 1; y++)
      for (let x = Math.floor(cx) - 1; x <= Math.ceil(cx) + 1; x++) {
        const centre = (y === Math.floor(cy) || y === Math.ceil(cy)) && (x === Math.floor(cx) || x === Math.ceil(cx));
        values[y * cols + x] = Math.max(values[y * cols + x], centre ? fx.dot : fx.dot * 0.2);
      }
  }
  if (fx.level !== 1) for (let i = 0; i < values.length; i++) values[i] *= fx.level;
}
