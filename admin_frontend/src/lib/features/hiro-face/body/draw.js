// @ts-nocheck -- Hiro Row 1 - Body, phase 4A: typed when the face becomes its package.
// Hiro's expression (expression.js) drawn into the dot screen. Each eye and each corner of
// the mouth has its own values; the marks (tears, a question mark...) are small dot drawings that move.
//
// Everything is in dots from the screen's centre (y up). Each dot gets a brightness: 1 is full, up to 2 (a bright
// brow band), lower inside a shape for a pupil or an open mouth's inside.

const DEG = Math.PI / 180;
// The pupil carries this share of where the eye looks (the rest moves the whole eye), and goes this much further.
const PUPIL_SHARE = 0.8;
const PUPIL_REACH = 1.6;

const clamp01 = (v) => Math.min(1, Math.max(0, v));
const smooth = (a, b, x) => {
  const t = clamp01((x - a) / (b - a));
  return t * t * (3 - 2 * t);
};

function sdRoundBox(px, py, hx, hy, r) {
  const qx = Math.abs(px) - hx + r;
  const qy = Math.abs(py) - hy + r;
  return Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - r;
}

// --- The eyes ------------------------------------------------------------------------------------------------

// One eye's values for this frame. side -1 is the left eye as you look at Hiro, 1 the right.
function eyeOf(p, side) {
  const k = side < 0 ? '_L' : '_R';
  const v = (name) => p[name + k];
  const open = p.open;
  const hx = Math.max(0.5, v('eyeW'));
  const hy = Math.max(0.35, v('eyeH') * open);
  const rest = 1 - PUPIL_SHARE;
  const turn = -side * v('eyeTurn') * DEG;
  const e = {
    side,
    hx,
    hy,
    cx: side * v('eyeX') + p.gazeX * rest - side * (p.cross ?? 0) * rest,
    cy: v('eyeY') + p.gazeY * rest - (1 - open) * v('eyeH') * 0.2,
    cos: Math.cos(turn),
    sin: Math.sin(turn),
    roundTop: Math.min(v('roundTop'), hx, hy),
    roundBottom: Math.min(v('roundBottom'), hx, hy),
    lidTop: v('lidTop'),
    lidTilt: v('lidTilt'),
    lidArch: v('lidArch'),
    lowLid: v('lowLid'),
    lowTilt: v('lowTilt'),
    lowBend: v('lowBend'),
    band: Math.max(-0.9, Math.min(1, v('band'))),
    bandThick: Math.max(0.3, v('bandThick')),
    pupilLevel: v('pupilLevel'),
    pupilSquare: clamp01(v('pupilSquare')),
  };
  // How much of the eye is open in its middle, between its two edges: a pupil needs room.
  const top = Math.min(hy, hy - e.lidTop * 2 * hy);
  const bottom = Math.max(-hy, -hy + e.lowLid * 2 * hy + e.lowBend * hy);
  const room = (top - bottom) / 2;
  const R = Math.max(0, v('pupilSize'));
  e.pupilR = R;
  const roomX = Math.max(0, hx - R - 0.6);
  const midY = (top + bottom) / 2;
  const roomY = Math.max(0, room - R - 0.4);
  e.pupilX = Math.max(-roomX, Math.min(roomX, v('pupilX') + (p.gazeX - side * (p.cross ?? 0)) * PUPIL_SHARE * PUPIL_REACH));
  e.pupilY = midY + Math.max(-roomY, Math.min(roomY, v('pupilY') + p.gazeY * PUPIL_SHARE * PUPIL_REACH));
  // A thin eye (a smile, a squint, a blink) has no room for a pupil: it fades out.
  e.pupilFade = R > 0.05 ? smooth(0.35, 0.8, open) * smooth(R * 0.5, R * 1.3, room) : 0;
  return e;
}

// The eye's distance field at a point from its own centre (px right, py up), already turned.
function eyeShape(e, px, py) {
  const { hx, hy, side } = e;
  let d = sdRoundBox(px, py, hx, hy, py > 0 ? e.roundTop : e.roundBottom);
  const inner = -side * px;
  const t = px / hx;
  // The top edge, which does the brow's work: comes down, leans, bends.
  const top = hy - e.lidTop * 2 * hy + e.lidTilt * inner - e.lidArch * hy * t * t;
  const topSlope = -side * e.lidTilt - (2 * e.lidArch * hy * px) / (hx * hx);
  d = Math.max(d, (py - top) / Math.sqrt(1 + topSlope * topSlope));
  // The bottom edge: comes up, leans, bends (up in the middle: a smile's arc).
  const bottom = -hy + e.lowLid * 2 * hy + e.lowTilt * inner + e.lowBend * hy * (1 - t * t);
  const bottomSlope = -side * e.lowTilt - (2 * e.lowBend * hy * px) / (hx * hx);
  d = Math.max(d, (bottom - py) / Math.sqrt(1 + bottomSlope * bottomSlope));
  return d;
}

// The eye at a dot of the screen: how much of the dot it covers times its brightness there.
function eyeAt(e, x, y, soft) {
  const qx = x - e.cx;
  const qy = y - e.cy;
  const px = qx * e.cos + qy * e.sin;
  const py = -qx * e.sin + qy * e.cos;
  const d = eyeShape(e, px, py);
  const cover = clamp01(0.5 - d / soft);
  if (cover <= 0) return 0;
  let level = 1;
  if (e.pupilFade > 0) {
    const R = e.pupilR;
    const inside = clamp01(0.5 - sdRoundBox(px - e.pupilX, py - e.pupilY, R, R, R * (1 - e.pupilSquare)) / soft);
    level += (e.pupilLevel - level) * inside * e.pupilFade;
  }
  if (Math.abs(e.band) > 0.001) {
    // The band: the dots of the eye whose neighbour just above is already outside it, whatever the top's shape.
    const above = eyeShape(e, px, py + e.bandThick);
    level += (1 + e.band - level) * clamp01(0.5 + above / soft);
  }
  return cover * level;
}

// --- The mouth -----------------------------------------------------------------------------------------------

function mouthOf(p) {
  return {
    x: p.mouthX,
    y: p.mouthY,
    outL: Math.max(0.5, p.cornerOut_L),
    outR: Math.max(0.5, p.cornerOut_R),
    upL: p.cornerUp_L,
    upR: p.cornerUp_R,
    thick: Math.max(0.6, p.mouthThick),
    taper: clamp01(p.mouthTaper),
    topUp: p.lipTopUp,
    bottomDown: p.lipBottomDown,
    wave: p.wave,
    waves: Math.max(0.5, p.waves),
    open: smooth(0, 0.3, p.mouthOpen),
    rim: Math.max(0.3, p.rim),
    inside: clamp01(p.insideLevel),
  };
}

// A free curve through the two corners, its middle at the mouth's height; the lips around it.
function mouthAt(m, x, y, soft) {
  const dx = x - m.x;
  const left = dx < 0;
  const out = left ? m.outL : m.outR;
  const up = left ? m.upL : m.upR;
  const u = dx / out;
  let d;
  let depth;
  if (Math.abs(u) <= 1) {
    const w2 = 1 - u * u;
    const mid = m.y + up * u * u + m.wave * Math.sin(m.waves * Math.PI * u) * w2;
    const th = (m.thick * (1 - m.taper * u * u)) / 2;
    let top = mid + th + m.topUp * w2;
    let bottom = mid - th - m.bottomDown * w2;
    if (top < bottom) top = bottom = (top + bottom) / 2;
    const slope = (2 * up * u) / out;
    const k = Math.sqrt(1 + slope * slope);
    depth = Math.min(top - y, y - bottom);
    d = y > top ? (y - top) / k : y < bottom ? (bottom - y) / k : -depth / k;
  } else {
    // Past a corner: a round end.
    const ex = (left ? -1 : 1) * out;
    const r = Math.max(0.3, (m.thick * (1 - m.taper)) / 2);
    d = Math.hypot(dx - ex, y - (m.y + up)) - r;
    depth = -d;
  }
  const cover = clamp01(0.5 - d / soft);
  if (cover <= 0) return 0;
  let level = 1;
  // Open: the inside dims behind a bright rim.
  if (m.open > 0) level -= (1 - m.inside) * m.open * clamp01((depth - m.rim) / Math.max(0.35, soft * 0.6));
  return cover * level;
}

// --- The marks -----------------------------------------------------------------------------------------------

// Small dot drawings: '#' is a lit dot. Drawn from their top-left dot.
const STAMPS = {
  question: ['.###.', '#...#', '....#', '...#.', '..#..', '.....', '..#..'],
  exclaim: ['##', '##', '##', '##', '##', '..', '##'],
  z: ['####', '..#.', '.#..', '####'],
  note: ['.###', '.#.#', '.#.#', '##.#', '##..'],
  heart: ['.##.##.', '#######', '#######', '.#####.', '..###..', '...#...'],
  heartSmall: ['##.##', '#####', '.###.', '..#..'],
  anger: ['##.##', '#...#', '.....', '#...#', '##.##'],
};

function stamp(values, cols, rows, rowsOf, left, top, level) {
  if (level <= 0.01) return;
  const i0 = Math.round(left + cols / 2);
  const j0 = Math.round(top + rows / 2);
  rowsOf.forEach((line, r) => {
    for (let c = 0; c < line.length; c++) {
      if (line[c] !== '#') continue;
      const i = i0 + c;
      const j = j0 - r;
      if (i < 0 || i >= cols || j < 0 || j >= rows) continue;
      values[j * cols + i] = Math.max(values[j * cols + i], level);
    }
  });
}

// A round drop at (x, y) with radius r: drawn softly, so it slides smoothly between dots.
function drop(values, cols, rows, x, y, r, level, soft) {
  if (level <= 0.01) return;
  for (let j = Math.floor(y - r - 2 + rows / 2); j <= Math.ceil(y + r + 3 + rows / 2); j++) {
    for (let i = Math.floor(x - r - 2 + cols / 2); i <= Math.ceil(x + r + 2 + cols / 2); i++) {
      if (i < 0 || i >= cols || j < 0 || j >= rows) continue;
      const px = i + 0.5 - cols / 2 - x;
      const py = j + 0.5 - rows / 2 - y;
      // A drop: round below, a point above.
      const d = Math.min(Math.hypot(px, py) - r, Math.hypot(px * 1.8, py - r * 0.9) - r * 0.55);
      const v = clamp01(0.5 - d / soft) * level;
      values[j * cols + i] = Math.max(values[j * cols + i], v);
    }
  }
}

function dash(values, cols, rows, x0, y0, x1, y1, w, level, soft) {
  for (let j = Math.floor(Math.min(y0, y1) - 2 + rows / 2); j <= Math.ceil(Math.max(y0, y1) + 2 + rows / 2); j++) {
    for (let i = Math.floor(Math.min(x0, x1) - 2 + cols / 2); i <= Math.ceil(Math.max(x0, x1) + 2 + cols / 2); i++) {
      if (i < 0 || i >= cols || j < 0 || j >= rows) continue;
      const px = i + 0.5 - cols / 2;
      const py = j + 0.5 - rows / 2;
      const ax = x1 - x0;
      const ay = y1 - y0;
      const t = clamp01(((px - x0) * ax + (py - y0) * ay) / (ax * ax + ay * ay));
      const d = Math.hypot(px - x0 - ax * t, py - y0 - ay * t) - w;
      values[j * cols + i] = Math.max(values[j * cols + i], clamp01(0.5 - d / soft) * level);
    }
  }
}

function drawMarks(screen, p, time, soft) {
  const { cols, rows, values } = screen;
  const b = p.brightness;
  const right = cols / 2;
  const top = rows / 2;
  for (const side of [-1, 1]) {
    const k = side < 0 ? '_L' : '_R';
    const ex = side * p[`eyeX${k}`];
    const ey = p[`eyeY${k}`];
    const eh = p[`eyeH${k}`];
    const ew = p[`eyeW${k}`];
    // Tears: drops from under each eye's inner side, falling, one after another.
    if (p.tears > 0.01) {
      for (let n = 0; n < 2; n++) {
        const u = (time * 0.45 + n * 0.5 + (side > 0 ? 0.25 : 0)) % 1;
        const y = ey - eh - 0.6 - u * 9;
        drop(values, cols, rows, ex - side * ew * 0.35, y, 0.7, p.tears * (1 - u * 0.7) * b, soft);
      }
    }
    // Blush: three short slanted strokes under each eye.
    if (p.blush > 0.01) {
      const by = ey - eh - 2.2;
      for (let n = -1; n <= 1; n++) {
        const x = ex + side * 1.5 + n * 1.8;
        dash(values, cols, rows, x - 0.5, by - 0.6, x + 0.5, by + 0.6, 0.3, 0.7 * p.blush * b, soft);
      }
    }
  }
  // A sweat drop beside the right eye, sliding down slowly.
  if (p.sweat > 0.01) {
    const u = (time * 0.18) % 1;
    const x = p.eyeX_R + p.eyeW_R + 2.6;
    drop(values, cols, rows, x, p.eyeY_R + p.eyeH_R + 1 - u * 4, 1.0, p.sweat * Math.min(1, (1 - u) * 3) * b, soft);
  }
  // Signs above the right eye, at the screen's top corner, each moving its own way.
  const sx = Math.min(right - 7, p.eyeX_R + 4);
  const sy = top - 3;
  const bob = Math.round(Math.sin(time * 2.4));
  stamp(values, cols, rows, STAMPS.question, sx, sy + bob, p.question * b);
  stamp(values, cols, rows, STAMPS.exclaim, sx + 1, sy + (Math.sin(time * 9) > 0.6 ? 1 : 0), p.exclaim * b);
  if (p.zzz > 0.01) {
    // Three Zs rise one after another, fading in and out.
    for (let n = 0; n < 3; n++) {
      const u = (time * 0.35 + n / 3) % 1;
      const level = p.zzz * Math.sin(Math.PI * u) * b;
      stamp(values, cols, rows, STAMPS.z, sx - 4 + u * 7, sy - 6 + u * 6, level);
    }
  }
  if (p.notes > 0.01) {
    // Music notes rise from beside the mouth, one after another, swaying, fading in and out.
    for (let n = 0; n < 3; n++) {
      const u = (time * 0.4 + n / 3) % 1;
      const level = p.notes * Math.sin(Math.PI * u) * b;
      const x = p.eyeX_R * 0.6 + 2 + Math.sin((u + n) * Math.PI * 2) * 1.5;
      stamp(values, cols, rows, STAMPS.note, x, p.mouthY + 2 + u * 9, level);
    }
  }
  if (p.heart > 0.01) {
    // A heart that beats.
    const beat = (time * 1.2) % 1 < 0.18;
    stamp(values, cols, rows, beat ? STAMPS.heart : STAMPS.heartSmall, beat ? sx - 1 : sx, sy, p.heart * b);
  }
  if (p.anger > 0.01) {
    const throb = 0.6 + 0.4 * Math.abs(Math.sin(time * 4));
    stamp(values, cols, rows, STAMPS.anger, sx, sy, p.anger * throb * b);
  }
}

/** Draws the face into the screen's dots: both eyes, the mouth, then the marks over them. */
export function drawFace(screen, p, edgeSoft, time) {
  const { cols, rows, values } = screen;
  const soft = Math.max(0.2, edgeSoft);
  const eyes = [eyeOf(p, -1), eyeOf(p, 1)];
  const mouth = mouthOf(p);
  for (let j = 0; j < rows; j++) {
    const y = j + 0.5 - rows / 2;
    for (let i = 0; i < cols; i++) {
      const x = i + 0.5 - cols / 2;
      const v = Math.max(eyeAt(eyes[0], x, y, soft), eyeAt(eyes[1], x, y, soft), mouthAt(mouth, x, y, soft));
      values[j * cols + i] = v * p.brightness;
    }
  }
  drawMarks(screen, p, time, soft);
}
