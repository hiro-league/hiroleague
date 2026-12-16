import * as THREE from 'three';

// A dot screen: a small image (one value per dot) drawn by a shader as glowing LED dots.
// The image is made on the CPU each frame; the shader adds what makes the dots look like light:
// round dots with a few points off inside, a slow breath out of phase from dot to dot, a hot core, a halo.
// The shader is the renderer's own (dots-gl.js or dots-gpu.js); both give the same uniforms (u.<name>.value).

export class DotScreen {
  constructor(cols, rows, makeDotMaterial) {
    const { material, u } = makeDotMaterial();
    this.material = material;
    this.u = u;
    this.resize(cols, rows);
  }

  resize(cols, rows) {
    if (this.cols === cols && this.rows === rows) return;
    this.cols = cols;
    this.rows = rows;
    this.values = new Float32Array(cols * rows);
    this.bytes = new Uint8Array(cols * rows * 4);
    this.texture?.dispose();
    this.texture = new THREE.DataTexture(this.bytes, cols, rows, THREE.RGBAFormat);
    this.texture.magFilter = THREE.NearestFilter;
    this.texture.minFilter = THREE.NearestFilter;
    this.texture.needsUpdate = true;
    this.u.field.value = this.texture;
    this.u.grid.value.set(cols, rows);
  }

  upload() {
    let sum = 0;
    for (let i = 0; i < this.values.length; i++) {
      // A dot can be brighter than full (a brow band, up to twice): red holds 0 to 1, green the part above.
      const v = Math.min(2, Math.max(0, this.values[i]));
      const lit = Math.min(1, v);
      sum += lit;
      this.bytes[i * 4] = Math.round(lit * 255);
      this.bytes[i * 4 + 1] = Math.round((v - lit) * 255);
    }
    this.texture.needsUpdate = true;
    return sum / this.values.length; // how much of the screen is lit, for the light it casts
  }
}

// --- The face: eyes and mouth drawn as distance fields, in dots from the screen's centre (y up) ---
//
// Each dot has its own brightness. With no `detail` every lit dot of an eye or of the mouth has the same one. With
// it, the levels inside a shape say more with the same dots: the eye's pupil (a dimmer patch that carries the gaze),
// a band along the eye's top edge (a brow, brighter or darker than the eye), and the inside of an open mouth (dim
// behind a bright rim).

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

// How much of the gaze the pupil carries: the rest still moves the whole eye.
function pupilShare(detail) {
  return detail?.pupil ? clamp01(detail.pupilShare) : 0;
}

// One eye's distance field at a point given from the eye's own centre (px right, py up).
function eyeLocal(px, py, side, p) {
  const hx = p.eyeW;
  const hy = Math.max(0.35, p.eyeH * p.open);
  const r = Math.min(p.eyeRound, hx, hy);
  let d = sdRoundBox(px, py, hx, hy, r);

  // The top edge, which does the brow's work: a cut that comes down (lidTop), leans (lidTilt: higher at the inner
  // side, a worried look; lower there, a stern one) and bends (lidArch: up in the middle, an arched brow; down, a
  // pinched one).
  const inner = -side * px;
  const arch = p.lidArch ?? 0;
  const t = px / hx;
  const lidLine = hy - p.lidTop * 2 * hy + p.lidTilt * inner - arch * hy * t * t;
  const slope = -side * p.lidTilt - (2 * arch * hy * px) / (hx * hx);
  d = Math.max(d, (py - lidLine) / Math.sqrt(1 + slope * slope));

  // A happy squint: the bottom pushed up into an arc.
  if (p.squint > 0.001) {
    const R = hx * 1.7;
    const cy = -hy - R + p.squint * hy * 1.75;
    d = Math.max(d, -(Math.hypot(px, py - cy) - R));
  }
  return d;
}

// The eye at a dot of the screen: its distance, and (kept in `at`) the point from the eye's own centre.
const at = { px: 0, py: 0 };
function eyeDistance(x, y, side, p, share) {
  const rest = 1 - share;
  // cross: both eyes turned in toward the middle (something right between them).
  at.px = x - side * p.eyeX - p.gazeX * rest + side * (p.cross ?? 0) * rest;
  at.py = y - p.eyeY - p.gazeY * rest + (1 - p.open) * p.eyeH * 0.2;
  return eyeLocal(at.px, at.py, side, p);
}

// The brightness inside an eye, at the point `at`: its body (full), its pupil, and the band along its top edge.
function eyeLevel(side, p, detail, soft, share) {
  let level = 1;
  const hx = p.eyeW;
  const hy = Math.max(0.35, p.eyeH * p.open);

  if (detail.pupil) {
    // The pupil goes where the eye looks, further than the eye itself moves, and stays inside the eye.
    const R = Math.max(0.3, detail.pupilSize);
    const reach = share * detail.pupilReach;
    const roomX = Math.max(0, hx - R - 0.6);
    const roomY = Math.max(0, hy - R - 0.6);
    const cx = Math.max(-roomX, Math.min(roomX, (p.gazeX - side * (p.cross ?? 0)) * reach));
    const cy = Math.max(-roomY, Math.min(roomY, p.gazeY * reach));
    // Round at 0, square at 1: a box whose corners round less as pupilSquare grows.
    const corner = R * (1 - clamp01(detail.pupilSquare ?? 0));
    let cover = clamp01(0.5 - sdRoundBox(at.px - cx, at.py - cy, R, R, corner) / soft);
    // A smiling eye is a thin arc, and a closing eye a thin line: no room for a pupil, so it fades out.
    cover *= (1 - smooth(0.15, 0.45, p.squint)) * smooth(0.35, 0.8, p.open);
    level += (clamp01(detail.pupilLevel) - level) * cover;
  }

  const band = Math.max(-0.9, Math.min(1, detail.browBand));
  if (Math.abs(band) > 0.001) {
    // The band: the dots of the eye whose neighbour just above is already outside it, whatever the top edge's shape.
    // Its level is the eye's full brightness moved by browBand: brighter above 0, darker below; the rest of the eye
    // stays as it is.
    const above = eyeLocal(at.px, at.py + Math.max(0.3, detail.browThick), side, p);
    level += (1 + band - level) * clamp01(0.5 + above / soft);
  }
  return level;
}

function mouthDistance(x, y, p) {
  const w = Math.max(0.5, p.mouthW);
  const t = x / w;
  const ax = Math.abs(t);
  const thick = Math.max(0.6, p.mouthThick * (1 - p.mouthTaper * Math.min(1, ax) ** 2));
  if (ax <= 1) {
    const fy = p.mouthY + p.mouthCurve * t * t;
    const slope = (2 * p.mouthCurve * x) / (w * w);
    return Math.abs(y - fy) / Math.sqrt(1 + slope * slope) - thick / 2;
  }
  const ex = Math.sign(x) * w;
  return Math.hypot(x - ex, y - (p.mouthY + p.mouthCurve)) - thick / 2;
}

/** Draws the face into the screen's dots. `detail` is optional: the levels inside the shapes
 *  ({ pupil, pupilLevel, pupilSize, pupilSquare, pupilShare, pupilReach, browBand, browThick, mouthInside, mouthLevel, lipThick }). */
export function drawFace(screen, p, edgeSoft, detail = null) {
  const { cols, rows, values } = screen;
  const soft = Math.max(0.2, edgeSoft);
  const share = pupilShare(detail);
  // An open mouth (a pose's mouthGap, or a syllable being said) shows its inside; a shut one stays a solid bar.
  const gap = detail?.mouthInside ? smooth(0, 0.3, p.mouthGap ?? 0) : 0;
  const innerSoft = Math.max(0.35, soft * 0.6);
  for (let j = 0; j < rows; j++) {
    const y = j + 0.5 - rows / 2;
    for (let i = 0; i < cols; i++) {
      const x = i + 0.5 - cols / 2;
      let d = mouthDistance(x, y, p);
      let level = 1;
      if (gap > 0) level -= (1 - clamp01(detail.mouthLevel)) * gap * clamp01((-d - detail.lipThick) / innerSoft);
      for (let side = -1; side <= 1; side += 2) {
        const de = eyeDistance(x, y, side, p, share);
        if (de < d) {
          d = de;
          level = detail && de < soft ? eyeLevel(side, p, detail, soft, share) : 1;
        }
      }
      values[j * cols + i] = clamp01(0.5 - d / soft) * level * p.brightness;
    }
  }
}
