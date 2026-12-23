// @ts-nocheck -- mockup (Hiro Row 1 - Body, phase 2): copied from the proof (now DesignHiro's brand pages), typed when the face becomes its package.
import * as THREE from 'three';

// A dot screen: a small image (one value per dot) drawn by a shader as glowing LED dots.
// The image is made on the CPU each frame; the shader adds what makes the dots look like light:
// round dots with a few points off inside, a slow breath out of phase from dot to dot, a hot core, a halo.
// The shader is the renderer's own (dots-gl.js or dots-gpu.js); both give the same uniforms (u.<name>.value).
// What is drawn on it (the face) is draw.js.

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
