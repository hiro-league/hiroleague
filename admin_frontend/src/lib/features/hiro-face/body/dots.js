// @ts-nocheck -- mockup (Hiro Row 1 - Body, phase 2): copied from the proof (prototypes/hiro-face), typed when the face becomes its package.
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
      const v = Math.min(1, Math.max(0, this.values[i]));
      sum += v;
      this.bytes[i * 4] = Math.round(v * 255);
    }
    this.texture.needsUpdate = true;
    return sum / this.values.length; // how much of the screen is lit, for the light it casts
  }
}

// --- The face: eyes and mouth drawn as distance fields, in dots from the screen's centre (y up) ---

function sdRoundBox(px, py, hx, hy, r) {
  const qx = Math.abs(px) - hx + r;
  const qy = Math.abs(py) - hy + r;
  return Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) + Math.min(Math.max(qx, qy), 0) - r;
}

function eyeDistance(x, y, side, p) {
  const open = p.open;
  const hx = p.eyeW;
  const hy = Math.max(0.35, p.eyeH * open);
  // cross: both eyes turned in toward the middle (something right between them).
  const px = x - side * p.eyeX - p.gazeX + side * (p.cross ?? 0);
  const py = y - p.eyeY - p.gazeY + (1 - open) * p.eyeH * 0.2;
  const r = Math.min(p.eyeRound, hx, hy);
  let d = sdRoundBox(px, py, hx, hy, r);

  // The top lid: a line cut, higher at the inner side when tilted (a worried look).
  const inner = -side * px;
  const lidLine = hy - p.lidTop * 2 * hy + p.lidTilt * inner;
  d = Math.max(d, (py - lidLine) / Math.sqrt(1 + p.lidTilt * p.lidTilt));

  // A happy squint: the bottom pushed up into an arc.
  if (p.squint > 0.001) {
    const R = hx * 1.7;
    const cy = -hy - R + p.squint * hy * 1.75;
    d = Math.max(d, -(Math.hypot(px, py - cy) - R));
  }
  return d;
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

export function drawFace(screen, p, edgeSoft) {
  const { cols, rows, values } = screen;
  const soft = Math.max(0.2, edgeSoft);
  for (let j = 0; j < rows; j++) {
    const y = j + 0.5 - rows / 2;
    for (let i = 0; i < cols; i++) {
      const x = i + 0.5 - cols / 2;
      const d = Math.min(eyeDistance(x, y, -1, p), eyeDistance(x, y, 1, p), mouthDistance(x, y, p));
      values[j * cols + i] = Math.min(1, Math.max(0, 0.5 - d / soft)) * p.brightness;
    }
  }
}
