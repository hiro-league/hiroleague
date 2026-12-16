import * as THREE from 'three';

// The dot screen's shader for the WebGL renderer (GLSL). Its twin for the WebGPU renderer is dots-gpu.js:
// keep the two drawing the same dots.

const vertexShader = /* glsl */ `
  varying vec2 vUv;
  void main() {
    vUv = uv;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`;

const fragmentShader = /* glsl */ `
  uniform sampler2D field;
  uniform vec2 grid;
  uniform float time;
  uniform vec3 colourOn;
  uniform vec3 colourOff;
  uniform float glow;
  uniform float dotSize;
  uniform float edge;
  uniform float subGrid;
  uniform float breath;
  uniform float phaseSpread;
  uniform float halo;
  uniform float hotCore;
  varying vec2 vUv;

  float hash(vec2 p) {
    p = fract(p * vec2(123.34, 456.21));
    p += dot(p, p + 45.32);
    return fract(p.x * p.y);
  }

  void main() {
    // glTF's UVs run top-down; the dot image runs bottom-up.
    vec2 g = vec2(vUv.x, 1.0 - vUv.y) * grid;
    vec2 cell = floor(g);
    vec2 f = fract(g) - 0.5;
    vec4 texel = texture2D(field, (cell + 0.5) / grid);
    float b = texel.r + texel.g; // green: the part brighter than full

    // Each dot breathes on its own phase and speed, so the screen feels organic.
    float h = hash(cell);
    float speed = 1.4 + 0.5 * hash(cell + 17.0);
    float lit = b * (1.0 + breath * sin(time * speed + h * 6.2831 * phaseSpread));

    float r = length(f);
    float rad = dotSize * 0.5 * (1.0 + 0.04 * sin(time * 0.9 + h * 12.0) * b);
    float edgeIn = rad - 0.5 * edge - 0.035;
    float body = 1.0 - smoothstep(edgeIn, edgeIn + edge, r);

    // A lit dot is itself a small grid of points, a few of them off.
    vec2 sp = (f + 0.5) * 3.0;
    vec2 sid = floor(sp);
    float point = 1.0 - smoothstep(0.28, 0.46, length(fract(sp) - 0.5));
    float off = step(0.82, hash(cell * 3.0 + sid + 5.0));
    float sub = mix(1.0, (0.35 + 0.65 * point) * (1.0 - 0.75 * off), subGrid);

    vec3 hot = mix(colourOn, vec3(1.0, 0.96, 0.85), hotCore * smoothstep(0.5, 1.2, lit));
    vec3 col = colourOff * body * (1.0 - smoothstep(0.0, 0.4, lit));
    col += hot * lit * glow * body * sub;
    col += colourOn * lit * glow * halo * exp(-r * r * 9.0);
    gl_FragColor = vec4(col, 1.0);
  }
`;

export function makeDotMaterial() {
  const material = new THREE.ShaderMaterial({
    vertexShader,
    fragmentShader,
    uniforms: {
      field: { value: null },
      grid: { value: new THREE.Vector2(1, 1) },
      time: { value: 0 },
      colourOn: { value: new THREE.Color('#ffb01e') },
      colourOff: { value: new THREE.Color(0.05, 0.05, 0.055) },
      glow: { value: 3 },
      dotSize: { value: 0.72 },
      // How wide a dot's edge is, in dots. The page widens it to about a pixel when the dots are small, so a dot's
      // edge never falls between pixels: sharp edges that small show as stripes that jump.
      edge: { value: 0.07 },
      subGrid: { value: 0.5 },
      breath: { value: 0.07 },
      phaseSpread: { value: 1 },
      halo: { value: 0.35 },
      hotCore: { value: 0.35 },
    },
  });
  return { material, u: material.uniforms };
}
