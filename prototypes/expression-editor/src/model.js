// mockup (Hiro Row 1 - Body, phase 4A): the general expression. Every value an expression can set, grouped the way
// the editor shows them, with neutral's value, its range and the words the editor labels it with.
//
// An expression is a full set of these values. Strength blends from neutral towards it. The eyes and the mouth's
// corners have a value for each side (left and right as you look at Hiro): the editor links them until they differ.
//
// Positions and sizes are in dots from the screen's centre (y up); angles in degrees; "how fast" values are
// multipliers of neutral's (1 is neutral's).

export const SIDES = ['L', 'R'];

// Each field: [key, label, neutral, min, max, step]. A field with `sided` has a key for each side (key + '_L', '_R').
const f = (key, label, neutral, min, max, step = 0.01) => ({ key, label, neutral, min, max, step });

export const GROUPS = [
  {
    id: 'eyes',
    title: 'Eyes',
    sided: true,
    parts: [
      {
        title: 'Shape',
        fields: [
          f('eyeX', 'Out from the middle', 10.4, 4, 16),
          f('eyeY', 'Up or down', 1.6, -8, 10),
          f('eyeW', 'Wide', 5.4, 1, 9),
          f('eyeH', 'Tall', 5.0, 0.5, 9),
          f('eyeTurn', 'Turned (inner side up)', 0, -35, 35, 0.5),
          f('roundTop', 'Round at the top', 2.4, 0, 6),
          f('roundBottom', 'Round at the bottom', 2.4, 0, 6),
        ],
      },
      {
        title: 'Top edge (the brow)',
        fields: [
          f('lidTop', 'Comes down', 0, -0.2, 1),
          f('lidTilt', 'Leans (inner side up)', 0, -1.2, 1.2),
          f('lidArch', 'Bends (middle up)', 0, -1, 1),
        ],
      },
      {
        title: 'Bottom edge',
        fields: [
          f('lowLid', 'Comes up', 0, -0.5, 1),
          f('lowTilt', 'Leans (inner side up)', 0, -1.2, 1.2),
          f('lowBend', 'Bends (middle up)', 0, -1, 2),
        ],
      },
      {
        title: 'Pupil',
        fields: [
          f('pupilSize', 'Size', 1.7, 0, 4),
          f('pupilX', 'Left or right', 0, -3, 3),
          f('pupilY', 'Up or down', 0, -3, 3),
          f('pupilLevel', 'Brightness', 0.35, 0, 2),
          f('pupilSquare', 'Square', 0, 0, 1),
        ],
      },
      {
        title: 'Brow band',
        fields: [f('band', 'Brightness', 0, -0.9, 1), f('bandThick', 'Thickness', 1.2, 0.3, 3)],
      },
    ],
  },
  {
    id: 'mouth',
    title: 'Mouth',
    parts: [
      {
        title: 'Where',
        fields: [f('mouthY', 'Up or down', -9.2, -15, -2), f('mouthX', 'Left or right', 0, -6, 6)],
      },
      {
        title: 'Corners',
        sided: true,
        fields: [f('cornerOut', 'Out from the middle', 4.6, 0.5, 12), f('cornerUp', 'Up', 1.4, -6, 6)],
      },
      {
        title: 'Lips',
        fields: [
          f('mouthThick', 'Thickness', 2.2, 0.6, 8),
          f('mouthTaper', 'Thinner at the ends', 0.35, 0, 1),
          f('lipTopUp', 'Top lip lifts (middle)', 0, -2, 5),
          f('lipBottomDown', 'Bottom lip drops (middle)', 0, -2, 6),
          f('wave', 'Wavy', 0, -2, 2),
          f('waves', 'Waves', 2, 1, 6, 0.5),
        ],
      },
      {
        title: 'Open',
        fields: [
          f('mouthOpen', 'Opens (dark inside)', 0, 0, 1),
          f('rim', 'Rim thickness', 1.0, 0.3, 3),
          f('insideLevel', 'Inside brightness', 0.25, 0, 1),
        ],
      },
    ],
  },
  {
    id: 'head',
    title: 'Head',
    parts: [
      {
        title: 'Pose',
        fields: [
          f('headPitch', 'Nods up', 0, -15, 15, 0.1),
          f('headRoll', 'Tilts', 0, -15, 15, 0.1),
          f('headYaw', 'Turns', 0, -20, 20, 0.1),
          f('headDrop', 'Sinks', 0, -1, 1),
        ],
      },
      {
        title: 'Moves while it holds',
        fields: [
          f('bounce', 'Bounces', 0, 0, 2),
          f('nodKeep', 'Keeps nodding', 0, 0, 2),
          f('shake', 'Shakes no', 0, 0, 2),
          f('sway', 'Sways', 0, 0, 2),
          f('tremble', 'Trembles', 0, 0, 2),
          f('moveSpeed', 'How fast it moves', 1, 0.2, 3),
        ],
      },
      {
        title: 'As it arrives',
        fields: [f('joltPitch', 'Jolts up', 0, -5, 5, 0.1), f('joltRoll', 'Jolts sideways', 0, -5, 5, 0.1)],
      },
    ],
  },
  {
    id: 'look',
    title: 'Eyes moving',
    parts: [
      {
        title: 'Blinks',
        fields: [f('blinkRate', 'How often', 1, 0, 4), f('blinkSpeed', 'How fast', 1, 0.3, 3)],
      },
      {
        title: 'Where it looks',
        fields: [
          f('lookX', 'Left or right', 0, -3, 3),
          f('lookY', 'Up or down', 0, -2, 2),
          f('glances', 'Glances around', 1, 0, 3),
          f('glanceSpeed', 'How fast it glances', 1, 0.3, 4),
        ],
      },
    ],
  },
  {
    id: 'light',
    title: 'Light',
    parts: [
      {
        title: 'Screen',
        fields: [
          { ...f('colour', 'Colour', '#FFB01E'), colour: true },
          f('glow', 'Glow', 1, 0.2, 2),
          f('pulse', 'Pulses', 0, 0, 1),
          f('pulseSpeed', 'How fast it pulses', 1, 0.2, 4),
          f('flicker', 'Flickers', 0, 0, 1),
        ],
      },
      {
        title: 'Ears',
        fields: [{ ...f('earColour', 'Colour', '#19D9FF'), colour: true }, f('ears', 'Brightness', 1, 0, 2)],
      },
      {
        title: 'Breathing',
        fields: [f('breathRate', 'How fast', 1, 0.2, 3), f('breathDepth', 'How deep', 1, 0, 3)],
      },
    ],
  },
  {
    id: 'marks',
    title: 'Marks',
    parts: [
      {
        title: '',
        fields: [
          f('tears', 'Tears', 0, 0, 1),
          f('sweat', 'Sweat drop', 0, 0, 1),
          f('blush', 'Blush', 0, 0, 1),
          f('question', 'Question mark', 0, 0, 1),
          f('exclaim', 'Exclamation mark', 0, 0, 1),
          f('zzz', 'Sleepy Zs', 0, 0, 1),
          f('heart', 'Heart', 0, 0, 1),
          f('anger', 'Cross mark', 0, 0, 1),
        ],
      },
    ],
  },
  {
    id: 'timing',
    title: 'Timing',
    parts: [
      {
        title: '',
        fields: [
          f('arriveHz', 'Arrives (how fast)', 1.6, 0.2, 6),
          f('hold', 'Holds (seconds)', 8, 0.5, 30, 0.5),
          f('fadeHz', 'Fades (how fast)', 0.2, 0.05, 2),
          f('restShare', 'Stays at rest', 0.35, 0, 1),
        ],
      },
    ],
  },
];

// Every field once, with the side it belongs to (sided fields appear once per side).
export const FIELDS = [];
for (const g of GROUPS) {
  for (const part of g.parts) {
    const sided = g.sided || part.sided;
    for (const field of part.fields) {
      if (sided) for (const side of SIDES) FIELDS.push({ ...field, key: `${field.key}_${side}`, base: field.key, side, group: g.id });
      else FIELDS.push({ ...field, base: field.key, group: g.id });
    }
  }
}
export const FIELD = Object.fromEntries(FIELDS.map((x) => [x.key, x]));
export const NUMBER_KEYS = FIELDS.filter((x) => !x.colour).map((x) => x.key);
export const COLOUR_KEYS = FIELDS.filter((x) => x.colour).map((x) => x.key);
// Timing is the expression's own, never blended by strength.
export const TIMING_KEYS = ['arriveHz', 'hold', 'fadeHz', 'restShare'];

export const NEUTRAL = Object.fromEntries(FIELDS.map((x) => [x.key, x.neutral]));

/** A full expression: neutral's values, with these over them. */
export function full(values) {
  return { ...NEUTRAL, ...values };
}

/** Both sides of a sided value at once: { eyeX: 10 } → { eyeX_L: 10, eyeX_R: 10 }; other keys pass through. */
export function bothSides(values) {
  const out = {};
  for (const [k, v] of Object.entries(values)) {
    if (FIELD[k]) out[k] = v;
    else if (FIELD[`${k}_L`]) {
      out[`${k}_L`] = v;
      out[`${k}_R`] = v;
    } else out[k] = v;
  }
  return out;
}

function mixColour(a, b, t) {
  const pa = parseInt(a.slice(1), 16);
  const pb = parseInt(b.slice(1), 16);
  const ch = (p, s) => (p >> s) & 255;
  const c = (s) => Math.round(ch(pa, s) + (ch(pb, s) - ch(pa, s)) * t);
  return `#${((c(16) << 16) | (c(8) << 8) | c(0)).toString(16).padStart(6, '0').toUpperCase()}`;
}

/** The expression at a strength: neutral moved towards it (0 neutral, 1 all of it). Timing is the expression's. */
export function atStrength(values, strength) {
  const e = full(values);
  const out = {};
  for (const k of NUMBER_KEYS) out[k] = NEUTRAL[k] + (e[k] - NEUTRAL[k]) * strength;
  for (const k of COLOUR_KEYS) out[k] = mixColour(NEUTRAL[k], e[k], Math.max(0, Math.min(1, strength)));
  for (const k of TIMING_KEYS) out[k] = e[k];
  return out;
}

/** The keys whose value differs from neutral's: what this expression changes. */
export function changedFromNeutral(values) {
  const e = full(values);
  return new Set(FIELDS.filter((x) => (x.colour ? e[x.key].toUpperCase() !== x.neutral.toUpperCase() : Math.abs(e[x.key] - x.neutral) > 1e-6)).map((x) => x.key));
}

/** The values that differ from neutral's, rounded: what a version keeps and what Copy gives. */
export function sparse(values) {
  const e = full(values);
  const out = {};
  for (const k of changedFromNeutral(e)) out[k] = FIELD[k].colour ? e[k] : Math.round(e[k] * 1000) / 1000;
  return out;
}

// --- Today's expressions, in the general form ------------------------------------------------------------------
// The face Hiro has today has one value for both eyes and both corners, a squint for the bottom edge, and the
// pupil, brow band and mouth's inside as settings shared by all expressions (phase 4's proof). They become the
// general values here, so each of today's expressions looks as it does now.

// The head's small jolt as each feeling arrives (phase 4's proof, main.js).
const JOLTS = {
  happy: [2.2, -1],
  concerned: [-1.2, 1.6],
  surprised: [3, 0],
  sad: [-2.4, 0.8],
  curious: [0.6, 3.2],
};

export function fromToday(name, pose, neutralPose) {
  const p = { ...neutralPose, ...pose };
  const out = {
    eyeX: p.eyeX,
    eyeY: p.eyeY,
    eyeW: p.eyeW,
    eyeH: p.eyeH,
    roundTop: p.eyeRound,
    roundBottom: p.eyeRound,
    lidTop: p.lidTop,
    lidTilt: p.lidTilt,
    lidArch: p.lidArch ?? 0,
    mouthY: p.mouthY,
    cornerOut: p.mouthW,
    cornerUp: p.mouthCurve,
    mouthThick: p.mouthThick,
    mouthTaper: p.mouthTaper,
    mouthOpen: Math.min(1, p.mouthGap ?? 0),
    colour: p.colour.toUpperCase(),
    glow: p.glow,
    headPitch: p.headPitch,
    headRoll: p.headRoll,
    bounce: p.bounce,
    breathRate: p.breathRate,
  };
  // Today's happy squint pushes the eye's bottom up into an arc of radius 1.7 x its width: the same arc as a
  // bottom edge that comes up and bends.
  if (p.squint > 0) {
    out.lowLid = (1.75 * p.squint * p.eyeH - 0.325 * p.eyeW) / (2 * p.eyeH);
    out.lowBend = (0.325 * p.eyeW) / p.eyeH;
  }
  const jolt = JOLTS[name];
  if (jolt) [out.joltPitch, out.joltRoll] = jolt;
  return sparse(full(bothSides(out)));
}
