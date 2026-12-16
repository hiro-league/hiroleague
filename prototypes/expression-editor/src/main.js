// mockup (Hiro Row 1 - Body, phase 4A): the expression editor. The face in the middle is phase 4's proof face (its
// head, its dots and its light), drawn from the general expression; the list on the left and the values on the right
// are ui.js.
import * as THREE from 'three';
import { loadHead, HeadMotion } from './head.js';
import { DotScreen } from './dots.js';
import { drawFace } from './draw.js';
import { buildStripText, drawStripText } from './strip-text.js';
import { Face } from './face.js';
import { Backdrop, BACKGROUNDS } from './backgrounds.js';
import { buildEditor } from './ui.js';

// How Hiro looks: phase 4's proof defaults (its settings.js), which the editor doesn't change.
const LOOK = {
  columns: 45,
  dotSize: 0.72,
  subGrid: 0.55,
  unlitLevel: 0.05,
  dotBreath: 0.07,
  phaseSpread: 1.0,
  halo: 0.35,
  glow: 3.2,
  edgeSoft: 0.9,
  hotCore: 0.35,
  ringFadeSeconds: 0.9,
  ringIntensity: 3.0,
  ringPulse: 0.12,
  restScreen: 0.4,
  restEars: 0.3,
  restFadeSeconds: 1.2,
  stripText: 'I am Hiro',
  stripRows: 9,
  stripColour: '#2fd8ff',
  stripGlow: 2.2,
  stripDotSize: 0.82,
  exposure: 1.0,
  envIntensity: 1.0,
  keyLight: 1.6,
  screenLight: 1.4,
  bloomStrength: 0.2,
  bloomRadius: 0.3,
  bloomThreshold: 1.0,
  lensFov: 13,
  segmentRoughness: 0.28,
  segmentMetal: 0.2,
  segmentCoat: 1.0,
  glassReflection: 0.6,
  headMotionDeg: 1.4,
  headMotionSpeed: 1.0,
  breathBob: 0.035,
  lagGain: 0.7,
};

async function hasWebGPU() {
  try {
    return Boolean(navigator.gpu && (await navigator.gpu.requestAdapter()));
  } catch {
    return false;
  }
}

const stage = document.getElementById('face');
const scene = new THREE.Scene();
const backdrop = new Backdrop(scene);
const camera = new THREE.PerspectiveCamera(LOOK.lensFov, 1, 1, 400);
const HEAD_W = 9.9;
const HEAD_H = 7.9;
const HEAD_CY = 0.2;
const key = new THREE.DirectionalLight(0xffffff, LOOK.keyLight);
key.position.set(-5, 7, 10);
scene.add(key);

const { createView } = (await hasWebGPU()) ? await import('./render-gpu.js') : await import('./render-gl.js');
const view = await createView(stage, scene, camera, LOOK);
const renderer = view.renderer;
renderer.toneMapping = THREE.ACESFilmicToneMapping;
renderer.toneMappingExposure = LOOK.exposure;
scene.environmentIntensity = LOOK.envIntensity;
view.setBloom(LOOK.bloomStrength, LOOK.bloomRadius, LOOK.bloomThreshold);

const rig = await loadHead();
scene.add(rig.neck);
for (const m of rig.materials.segments) {
  m.roughness = LOOK.segmentRoughness;
  m.metalness = LOOK.segmentMetal;
  if ('clearcoat' in m) m.clearcoat = LOOK.segmentCoat;
}

const screenMeta = rig.meta.screen;
const screen = new DotScreen(LOOK.columns, Math.round((LOOK.columns * screenMeta.h) / screenMeta.w), view.makeDotMaterial);
rig.materials.screen.material = screen.material;
const stripMeta = rig.meta.strip;
const strip = new DotScreen(Math.round((LOOK.stripRows * stripMeta.w) / stripMeta.h), LOOK.stripRows, view.makeDotMaterial);
rig.materials.strip.material = strip.material;
for (const d of [screen, strip]) {
  const u = d.u;
  u.dotSize.value = d === strip ? LOOK.stripDotSize : LOOK.dotSize;
  u.subGrid.value = d === strip ? 0 : LOOK.subGrid;
  u.breath.value = LOOK.dotBreath;
  u.phaseSpread.value = LOOK.phaseSpread;
  u.halo.value = LOOK.halo;
  u.hotCore.value = LOOK.hotCore;
  u.colourOff.value.setScalar(LOOK.unlitLevel);
}
strip.u.colourOn.value.set(LOOK.stripColour);
const stripText = buildStripText(LOOK.stripText, 'Dot font', LOOK.stripRows);

const glass = new THREE.MeshPhysicalMaterial({
  color: 0x000000,
  roughness: 0.04,
  metalness: 0,
  transparent: true,
  depthWrite: false,
  blending: THREE.AdditiveBlending,
});
glass.envMapIntensity = LOOK.glassReflection;
for (const mesh of rig.materials.glass) mesh.material = glass;

const screenLight = new THREE.PointLight(0xffaa33, 0, 7, 2);
screenLight.position.set(0, 0, 0.165);
rig.head.add(screenLight);
const ringLights = ['headphone_left', 'headphone_right'].map((name) => {
  const light = new THREE.PointLight(0x19d9ff, 0, 3.5, 2);
  const part = rig.parts[name];
  light.position.set(part.position.x * 0.97, -0.3, 0.7);
  rig.head.add(light);
  return light;
});

// The view fills its box. The face starts at half the size that would fill it (as on the proof: 100%); the wheel
// and the Zoom slider move the camera nearer or further, straight at the face.
let viewPx = 1;
let home = 1; // the camera's distance at 100%
let zoom = 1;
const ZOOM_RANGE = [0.4, 10]; // the proof's: from 2.5 times as far to 10 times as near
const zoomWatchers = [];
function placeCamera() {
  const dist = home / zoom;
  camera.position.set(0, HEAD_CY, dist);
  camera.lookAt(0, HEAD_CY, 0);
  // Far from a head a few units deep, the depth range stays tight around it, so the dots and their glass don't
  // fight over which is in front (phase 4's fix).
  camera.near = Math.max(0.05, dist - 30);
  camera.far = dist + 30;
  camera.updateProjectionMatrix();
  // Small dots get a soft edge about a pixel wide, so they don't shimmer (phase 4's fitDots, at the real distance).
  const half = Math.tan((LOOK.lensFov * Math.PI) / 360);
  const pxPerUnit = viewPx / (2 * dist * half);
  screen.u.edge.value = Math.max(0.07, 1.2 / ((screenMeta.w * pxPerUnit) / LOOK.columns));
  strip.u.edge.value = Math.max(0.07, 1.2 / ((stripMeta.w * pxPerUnit) / strip.cols));
  for (const run of zoomWatchers) run(zoom);
}
function resize() {
  const w = Math.max(64, stage.clientWidth);
  const h = Math.max(48, stage.clientHeight);
  const ratio = Math.min(window.devicePixelRatio, 2);
  view.setSize(w, h, ratio);
  backdrop.resize(w, h);
  camera.aspect = w / h;
  const half = Math.tan((LOOK.lensFov * Math.PI) / 360);
  home = Math.max(HEAD_H / 2 / half, HEAD_W / 2 / (half * camera.aspect)) * 1.08 * 2;
  viewPx = h * ratio;
  placeCamera();
}
const viewControls = {
  backgrounds: BACKGROUNDS,
  setBackground: (name) => backdrop.set(name),
  zoomRange: ZOOM_RANGE,
  zoom: () => zoom,
  setZoom(z) {
    zoom = Math.min(ZOOM_RANGE[1], Math.max(ZOOM_RANGE[0], z));
    placeCamera();
  },
  reset() {
    viewControls.setZoom(1);
  },
  onZoom: (run) => zoomWatchers.push(run),
};
stage.addEventListener(
  'wheel',
  (e) => {
    e.preventDefault();
    viewControls.setZoom(zoom * Math.exp(-e.deltaY * 0.0015));
  },
  { passive: false },
);
new ResizeObserver(resize).observe(stage);

const face = new Face();
const motion = new HeadMotion(rig, LOOK);

stage.addEventListener('pointermove', (e) => {
  const r = stage.getBoundingClientRect();
  const w = Math.min(r.width, (r.height * HEAD_W) / HEAD_H);
  face.look((e.clientX - (r.left + r.width / 2)) / w, (e.clientY - (r.top + r.height / 2)) / w);
});
stage.addEventListener('pointerleave', () => face.look(null, null));

buildEditor(face, viewControls);
window.hiro = { face, screen }; // for looking inside from the console

const RINGS = {
  idle: { level: 1, pulse: 1.7 },
  listening: { level: 1.35, pulse: 1.7 },
  thinking: { level: 1.1, pulse: 4.5 },
  speaking: { level: 1.2, pulse: 2.4 },
};
let ringLevel = 1;
let ringPhase = 0;
let awake = 0;
let pulsePhase = 0;
const hash = (n) => {
  const x = Math.sin(n * 127.1) * 43758.5453;
  return x - Math.floor(x);
};

const clock = new THREE.Clock();
let time = 0;
resize();
renderer.setAnimationLoop(() => {
  const dt = Math.min(clock.getDelta(), 0.1);
  time += dt;
  const p = face.update(dt);
  if (face.arrived) {
    motion.nudge(face.arrived.pitch, face.arrived.roll);
    face.arrived = null;
  }
  motion.update(dt, p);
  drawFace(screen, p, LOOK.edgeSoft, time);
  const lit = screen.upload();

  const busy = face.doing === 'speaking' || face.doing === 'thinking' ? 1 : 0;
  awake += Math.sign(busy - awake) * Math.min(Math.abs(busy - awake), dt / LOOK.restFadeSeconds);
  const woke = awake * awake * (3 - 2 * awake);
  const screenShare = LOOK.restScreen + (1 - LOOK.restScreen) * woke;
  const earShare = LOOK.restEars + (1 - LOOK.restEars) * woke;

  // The expression's light: its glow, a slow pulse, a flicker now and then.
  pulsePhase += dt * p.pulseSpeed * Math.PI * 2 * 0.8;
  const pulse = 1 + p.pulse * 0.45 * Math.sin(pulsePhase);
  const n = Math.floor(time * 14);
  const flick = hash(n) < 0.25 * p.flicker + 0.05 * p.flicker ? 1 - 0.6 * p.flicker * hash(n + 0.5) : 1;
  const glow = Math.max(0, p.glow * pulse * flick);

  const u = screen.u;
  u.time.value = time;
  u.colourOn.value.copy(face.out);
  u.glow.value = LOOK.glow * glow * screenShare;
  strip.u.glow.value = LOOK.stripGlow * screenShare;
  strip.u.time.value = time;
  drawStripText(strip, stripText, 'Still', time, 1);
  strip.upload();
  screenLight.color.copy(face.out);
  screenLight.intensity = LOOK.screenLight * lit * 60 * glow * screenShare;

  // The ears: what Hiro is doing sets their pulse, the expression their colour and brightness.
  const ring = RINGS[face.doing] ?? RINGS.idle;
  ringLevel += Math.sign(ring.level - ringLevel) * Math.min(Math.abs(ring.level - ringLevel), dt / LOOK.ringFadeSeconds);
  ringPhase += dt * ring.pulse;
  const ringPulse = 1 + LOOK.ringPulse * Math.sin(ringPhase);
  const ears = Math.max(0, p.ears) * ringLevel * ringPulse * earShare;
  for (const m of rig.materials.rings) {
    m.emissive.copy(face.ears);
    m.emissiveIntensity = LOOK.ringIntensity * ears;
  }
  for (const l of ringLights) {
    l.color.copy(face.ears);
    l.intensity = 2.2 * ears * (LOOK.ringIntensity / 4);
  }
  backdrop.update(time);
  view.render(dt);
});
