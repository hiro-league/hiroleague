import * as THREE from 'three';
import { loadHead, HeadMotion } from './head.js';
import { DotScreen, drawFace } from './dots.js';
import { buildStripText, drawStripText } from './strip-text.js';
import { Backdrop } from './backgrounds.js';
import { Face, FEELINGS } from './face.js';
import { loadSettings, saveSettings } from './settings.js';
import { buildPanel } from './panel.js';
import { createLook, buildInspector } from './inspect.js';

const s = loadSettings();

// Two renderers, the same head: the WebGPU renderer where the browser has WebGPU, else the plain WebGL one.
// The first visit picks; the panel's Renderer switch changes it (the page reloads).
async function hasWebGPU() {
  try {
    return Boolean(navigator.gpu && (await navigator.gpu.requestAdapter()));
  } catch {
    return false;
  }
}
if (s.renderer !== 'WebGPU' && s.renderer !== 'WebGL') {
  s.renderer = (await hasWebGPU()) ? 'WebGPU' : 'WebGL';
  saveSettings(s);
}
const TONE = {
  ACES: THREE.ACESFilmicToneMapping,
  AgX: THREE.AgXToneMapping,
  Neutral: THREE.NeutralToneMapping,
};

// --- Renderer, scene, camera -------------------------------------------------------------------------------
const stage = document.getElementById('stage');
const scene = new THREE.Scene();
const backdrop = new Backdrop(scene);

// A long lens far away: the head reads flat from the front, yet it is a real 3D object.
const camera = new THREE.PerspectiveCamera(s.lensFov, 1, 1, 400);
const HEAD_W = 9.9;
const HEAD_H = 7.9;
const HEAD_CY = 0.2;

const key = new THREE.DirectionalLight(0xffffff, s.keyLight);
key.position.set(-5, 7, 10);
scene.add(key);

const { createView } = s.renderer === 'WebGPU' ? await import('./render-gpu.js') : await import('./render-gl.js');
const view = await createView(stage, scene, camera, s);
const renderer = view.renderer;
const look = createLook(camera, stage, HEAD_CY); // the mouse turns, zooms and moves the view (inspect.js)

function resize() {
  // The view is the whole window, or a smaller box of the same shape in its middle.
  const part = Math.min(1, Math.max(0.1, s.viewSize));
  const w = Math.max(64, Math.round(window.innerWidth * part));
  const h = Math.max(48, Math.round(window.innerHeight * part));
  stage.style.width = `${w}px`;
  stage.style.height = `${h}px`;
  stage.style.borderRadius = part < 1 ? '14px' : '0';
  backdrop.resize(w, h);
  const ratio = Math.min(window.devicePixelRatio, 2) * s.renderScale;
  view.setSize(w, h, ratio);
  camera.aspect = w / h;
  camera.fov = s.lensFov;
  // Fit the whole head, whichever of width or height is tighter.
  const half = Math.tan((s.lensFov * Math.PI) / 360);
  const dist = Math.max(HEAD_H / 2 / half, HEAD_W / 2 / (half * camera.aspect)) * 1.08;
  look.fit(dist); // puts the camera there, unless the person has turned or zoomed the view
  camera.updateProjectionMatrix();
}
window.addEventListener('resize', resize);

// --- The head ------------------------------------------------------------------------------------------------
const rig = await loadHead();
scene.add(rig.neck);

const screenMeta = rig.meta.screen;
const screen = new DotScreen(s.columns, Math.round((s.columns * screenMeta.h) / screenMeta.w), view.makeDotMaterial);
rig.materials.screen.material = screen.material;

const stripMeta = rig.meta.strip;
const stripCols = (rows) => Math.round((rows * stripMeta.w) / stripMeta.h);
const strip = new DotScreen(stripCols(s.stripRows), s.stripRows, view.makeDotMaterial);
rig.materials.strip.material = strip.material;
let stripText = null; // the text as a picture of dots, rebuilt when the text, the font or the strip's dots change
let stripKey = '';

// The glass over the screen adds only its reflections, so the dots behind it keep their full light.
const glass = new THREE.MeshPhysicalMaterial({
  color: 0x000000,
  roughness: 0.04,
  metalness: 0,
  transparent: true,
  depthWrite: false,
  blending: THREE.AdditiveBlending,
});
for (const mesh of rig.materials.glass) mesh.material = glass;

// Lights that come from the face itself: the screen's glow on the segments, and each headphone ring.
const screenLight = new THREE.PointLight(0xffaa33, 0, 7, 2);
// Just behind the glass: it lights the segments' inner edges, and the glass shows no hot spot from it.
screenLight.position.set(0, 0, 0.165);
rig.head.add(screenLight);
const ringLights = ['headphone_left', 'headphone_right'].map((name) => {
  const light = new THREE.PointLight(0x19d9ff, 0, 3.5, 2);
  const part = rig.parts[name];
  light.position.set(part.position.x * 0.97, -0.3, 0.7);
  rig.head.add(light);
  return light;
});

buildInspector(rig, look); // the explode slider above the view and the parts list on the left

const face = new Face(s);
const motion = new HeadMotion(rig, s);
let ringLevel = s.ringsOn ? 1 : 0;

// --- Applying the panel's values ---------------------------------------------------------------------------
function apply() {
  renderer.toneMapping = TONE[s.toneMapping] ?? THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = s.exposure;
  scene.environmentIntensity = s.envIntensity;
  key.intensity = s.keyLight;
  view.setBloom(s.bloomStrength, s.bloomRadius, s.bloomThreshold);
  for (const m of rig.materials.segments) {
    m.roughness = s.segmentRoughness;
    m.metalness = s.segmentMetal;
    if ('clearcoat' in m) m.clearcoat = s.segmentCoat;
  }
  glass.envMapIntensity = s.glassReflection;
  const rows = Math.round((s.columns * screenMeta.h) / screenMeta.w);
  screen.resize(Math.round(s.columns), rows);
  const stripRows = Math.round(s.stripRows);
  strip.resize(stripCols(stripRows), stripRows);
  for (const d of [screen, strip]) {
    const u = d.u;
    // The strip's dots are small on screen: its own dot size, and no points inside by default, keep letters clear.
    u.dotSize.value = d === strip ? s.stripDotSize : s.dotSize;
    u.subGrid.value = d === strip ? s.stripSubGrid : s.subGrid;
    u.breath.value = s.dotBreath;
    u.phaseSpread.value = s.phaseSpread;
    u.halo.value = s.halo;
    u.hotCore.value = s.hotCore;
    u.colourOff.value.setScalar(s.unlitLevel);
  }
  strip.u.colourOn.value.set(s.stripColour);
  strip.u.glow.value = s.stripGlow;
  for (const l of ringLights) l.color.set(s.ringColour);
  const textKey = `${s.stripText}|${s.stripFont}|${stripRows}`;
  if (textKey !== stripKey) {
    stripKey = textKey;
    stripText = buildStripText(s.stripText, s.stripFont, stripRows);
  }
  backdrop.set(s.background);
  scene.backgroundIntensity = s.backgroundLevel;
  resize();
}

// --- Feelings: buttons, and a demo that walks through them -------------------------------------------------
const buttons = document.getElementById('feelings');
function showFeeling(name) {
  for (const b of buttons.children) b.classList.toggle('on', b.dataset.feeling === name);
}
function setFeeling(name) {
  const before = face.feeling;
  s.feeling = name;
  face.setFeeling(name, s.strength);
  if (before !== name) {
    if (name === 'happy') motion.nudge(2.2, -1);
    if (name === 'concerned') motion.nudge(-1.2, 1.6);
  }
  showFeeling(name);
}
for (const name of FEELINGS) {
  const b = document.createElement('button');
  b.textContent = name;
  b.dataset.feeling = name;
  b.onclick = () => {
    s.autoDemo = false;
    panel.refresh();
    setFeeling(name);
  };
  buttons.appendChild(b);
}
const DEMO = ['happy', 'neutral', 'concerned', 'neutral'];
let demoIndex = 0;
let demoNext = 2;

const panel = buildPanel(s, {
  apply,
  feeling: (name) => setFeeling(name),
  strength: () => face.setFeeling(s.feeling, s.strength),
  blink: () => face.blink(),
});

// --- The frame loop, and the frame rate ---------------------------------------------------------------------
const stats = document.getElementById('stats');
let frames = 0;
let worst = 0;
let statT = 0;
window.hiroFps = { fps: 0, worstMs: 0, renderer: view.name };

window.hiro = { s, apply, view, glass, scene, renderer }; // for looking inside from the console

const clock = new THREE.Clock();
let time = 0;
apply();
setFeeling(s.feeling);

renderer.setAnimationLoop(() => {
  const raw = clock.getDelta();
  const dt = Math.min(raw, 0.1);
  time += dt;

  if (s.autoDemo && time >= demoNext) {
    setFeeling(DEMO[demoIndex % DEMO.length]);
    demoIndex++;
    demoNext = time + s.demoSeconds;
  }

  const p = face.update(dt);
  motion.update(dt, p);

  drawFace(screen, p, s.edgeSoft);
  const lit = screen.upload();
  const u = screen.u;
  u.time.value = time;
  u.colourOn.value.copy(face.out);
  u.glow.value = s.glow * p.glow;
  strip.u.time.value = time;
  drawStripText(strip, stripText, s.stripMotion, time, s.stripSpeed);
  strip.upload();
  backdrop.update(time);
  look.update();

  // The screen lights the metal around it in its own colour, as much as it is lit.
  screenLight.color.copy(face.out);
  screenLight.intensity = s.screenLight * lit * 60 * p.glow;

  // The headphone rings fade on and off; they never switch.
  const fade = Math.max(0.05, s.ringFadeSeconds);
  ringLevel += Math.sign((s.ringsOn ? 1 : 0) - ringLevel) * Math.min(Math.abs((s.ringsOn ? 1 : 0) - ringLevel), dt / fade);
  const eased = ringLevel * ringLevel * (3 - 2 * ringLevel);
  const pulse = 1 + s.ringPulse * Math.sin(time * 1.7);
  for (const m of rig.materials.rings) {
    m.emissive.set(s.ringColour);
    m.emissiveIntensity = s.ringIntensity * eased * pulse;
  }
  for (const l of ringLights) l.intensity = 2.2 * eased * pulse * (s.ringIntensity / 4);

  view.render(dt);

  frames++;
  worst = Math.max(worst, raw * 1000);
  statT += raw;
  if (statT >= 1) {
    const fps = frames / statT;
    window.hiroFps = { fps, worstMs: worst, renderer: view.name };
    const size = renderer.getDrawingBufferSize(new THREE.Vector2());
    stats.textContent = `${view.name}  ${fps.toFixed(0)} fps  worst ${worst.toFixed(0)} ms\n${size.x}x${size.y}  ${view.gpu}`;
    frames = 0;
    worst = 0;
    statT = 0;
  }
});
