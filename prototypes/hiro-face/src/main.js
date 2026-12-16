import * as THREE from 'three';
import { loadHead, HeadMotion } from './head.js';
import { DotScreen, drawFace } from './dots.js';
import { buildStripText, drawStripText, drawStripRoll, STRIP_ROLL_SECONDS } from './strip-text.js';
import { Backdrop } from './backgrounds.js';
import { Face } from './face.js';
import { tunePoses } from './feeling-tuning.js';
import { loadSettings, saveSettings } from './settings.js';
import { buildPanel } from './panel.js';
import { buildBars } from './bars.js';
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

// How the dots are drawn follows how many pixels each one gets (set once the head is loaded). The size comes from
// where the camera really is, every frame: the wheel zooms the view, so the fitted distance is only its start.
let fitDots = () => {};
let viewPx = 1; // the view's height in drawn pixels
const headCentre = new THREE.Vector3(0, HEAD_CY, 0);
const smooth = (a, b, x) => {
  const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};

function resize() {
  // The view is the whole window; the wheel makes the face smaller or larger in it.
  const w = Math.max(64, window.innerWidth);
  const h = Math.max(48, window.innerHeight);
  stage.style.width = `${w}px`;
  stage.style.height = `${h}px`;
  backdrop.resize(w, h);
  const ratio = Math.min(window.devicePixelRatio, 2) * s.renderScale;
  view.setSize(w, h, ratio);
  camera.aspect = w / h;
  camera.fov = s.lensFov;
  // Fit the whole head, whichever of width or height is tighter.
  const half = Math.tan((s.lensFov * Math.PI) / 360);
  const dist = Math.max(HEAD_H / 2 / half, HEAD_W / 2 / (half * camera.aspect)) * 1.08;
  // It starts twice that far, the face at half the size that would fill the view (how it is mostly looked at).
  look.fit(dist * 2); // puts the camera there, unless the person has turned or zoomed the view
  camera.updateProjectionMatrix();
  viewPx = h * ratio;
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
// Big, a dot is a small grid of points with a few off; small, those points are narrower than a pixel and shimmer as
// gaps, so each dot becomes one solid light, and at the smallest the dots merge into solid eyes and mouth.
fitDots = (pxPerUnit) => {
  // Drawn sharp, a dot's edge, its gaps and its inner points land on some pixels and miss others once they are near
  // a pixel wide, and the pattern jumps as the head drifts. So a dot's edge is never narrower than about a pixel, and
  // each fine thing is let go while it is still a few pixels wide: first the points inside a dot, then the unlit
  // dots' faint grid, then the gaps between lit dots (the dots merge into solid eyes and mouth).
  const fit = (d, pxPerDot, dotSize) => {
    d.u.edge.value = Math.max(0.07, 1.2 / pxPerDot);
    d.u.dotSize.value = dotSize + (2 - dotSize) * (1 - smooth(3, 6, pxPerDot));
    d.u.colourOff.value.setScalar(s.unlitLevel * smooth(4, 7, pxPerDot));
  };
  const pxPerDot = (screenMeta.w * pxPerUnit) / s.columns;
  screen.u.subGrid.value = s.subGrid * smooth(6, 11, pxPerDot);
  fit(screen, pxPerDot, s.dotSize);
  // The strip's dots are smaller still (it is a thin bar), and get the same care.
  const pxPerStripDot = (stripMeta.w * pxPerUnit) / strip.cols;
  strip.u.subGrid.value = s.stripSubGrid * smooth(6, 11, pxPerStripDot);
  fit(strip, pxPerStripDot, s.stripDotSize);
};
let stripText = null; // the text as a picture of dots, rebuilt when the words, the font or the strip's dots change
let stripKey = '';
// What the strip says while Hiro does something, as the admin's page has it (chat-channels/face/face-doing.ts);
// otherwise the panel's text.
const STRIP_WORDS = { thinking: 'Thinking', speaking: 'Talking' };
let stripWords = '';
let stripLeaving = null; // the text rolling away while new words roll in, and when that began
let stripChangedAt = -Infinity;
function stripNow(time) {
  const words = STRIP_WORDS[face.doing] ?? s.stripText;
  const rows = Math.round(s.stripRows);
  const key = `${words}|${s.stripFont}|${rows}`;
  if (key === stripKey) return;
  // New words roll in (the old ones up and out); a new font or size just shows.
  if (stripText && words !== stripWords) {
    stripLeaving = stripText;
    stripChangedAt = time;
  }
  stripKey = key;
  stripWords = words;
  stripText = buildStripText(words, s.stripFont, rows);
}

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

const inspector = buildInspector(rig, look); // the explode slider above the view and the parts list on the left

tunePoses(s); // the poses as the panel has them, before the face reads its first one
const face = new Face(s);
const motion = new HeadMotion(rig, s);
let ringLevel = s.ringsOn ? 1 : 0;
let ringPhase = 0;
// The ears' light by what Hiro is doing: how bright, and how fast it pulses.
const RINGS = {
  idle: { level: 1, pulse: 1.7 },
  listening: { level: 1.35, pulse: 1.7 },
  thinking: { level: 1.1, pulse: 4.5 },
  speaking: { level: 1.2, pulse: 2.4 },
};
// 1 while speaking or thinking, 0 at rest, moving between the two smoothly: a light fades, never switches.
let awake = 0;

// It looks at the mouse: from the face's centre in face widths (x right, y down); gone when the mouse leaves.
window.addEventListener('pointermove', (e) => {
  if (!s.watchMouse) return face.look(null, null);
  const r = stage.getBoundingClientRect();
  face.look((e.clientX - (r.left + r.width / 2)) / r.width, (e.clientY - (r.top + r.height / 2)) / r.width);
});
document.addEventListener('pointerleave', () => face.look(null, null));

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
  for (const l of ringLights) l.color.set(s.ringColour);
  backdrop.set(s.background);
  scene.backgroundIntensity = s.backgroundLevel;
  resize();
}

// --- Feelings, and a demo that walks through them -----------------------------------------------------------
function setFeeling(name) {
  const before = face.feeling;
  s.feeling = name;
  // It stays until the next one, so a pose can be looked at; with "Fade to rest" it holds, then fades, as in Hiro.
  face.setExpression(name, s.strength, s.fadeToRest ? s.holdSeconds : Infinity);
  if (before !== name) {
    const k = s.feelHead; // the head's small jolt as a feeling arrives follows how much the head moves with feelings
    if (name === 'happy') motion.nudge(2.2 * k, -1 * k);
    if (name === 'concerned') motion.nudge(-1.2 * k, 1.6 * k);
    if (name === 'surprised') motion.nudge(3 * k, 0);
    if (name === 'sad') motion.nudge(-2.4 * k, 0.8 * k);
    if (name === 'curious') motion.nudge(0.6 * k, 3.2 * k);
  }
  bars.sync();
  panel.feelingShown();
}
const DEMO = ['happy', 'neutral', 'concerned', 'neutral'];
let demoIndex = 0;
let demoNext = 2;

const panel = buildPanel(s, {
  apply,
  feeling: (name) => setFeeling(name),
  strength: () => face.pose(s.feeling, s.strength),
  tune: () => {
    tunePoses(s);
    face.pose(s.feeling, s.strength);
  },
  doing: () => face.setDoing(s.doing),
  blink: () => face.blink(),
  sync: () => bars.sync(), // the buttons around the face, after a panel's Defaults
});
// The buttons around the face: feelings and doing under it, the background above it.
const bars = buildBars(
  s,
  {
    apply,
    feeling: (name) => setFeeling(name),
    strength: () => face.pose(s.feeling, s.strength),
    doing: () => face.setDoing(s.doing),
  },
  inspector.bar,
);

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
face.setDoing(s.doing);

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
  // Tried by hand on top of the pose: the top edge of the eyes (the brows), and the mouth opened as a syllable does.
  p.lidTop += s.browTop;
  p.lidTilt += s.browTilt;
  p.lidArch += s.browArch;
  const open = s.mouthOpenTry;
  p.mouthThick += open * 2.6;
  p.mouthW += open * 0.7;
  p.mouthY -= open * 0.5;
  p.mouthCurve *= 1 - 0.5 * open;
  p.mouthGap += open;
  motion.update(dt, p);

  // The settings hold the levels inside the shapes (pupil, brow band, the mouth's inside).
  drawFace(screen, p, s.edgeSoft, s);
  const lit = screen.upload();
  const busy = face.doing === 'speaking' || face.doing === 'thinking' ? 1 : 0;
  awake += Math.sign(busy - awake) * Math.min(Math.abs(busy - awake), dt / Math.max(0.05, s.restFadeSeconds));
  const woke = awake * awake * (3 - 2 * awake);
  const screenShare = s.restScreen + (1 - s.restScreen) * woke;
  const earShare = s.restEars + (1 - s.restEars) * woke;
  const u = screen.u;
  u.time.value = time;
  u.colourOn.value.copy(face.out);
  u.glow.value = s.glow * p.glow * screenShare;
  strip.u.glow.value = s.stripGlow * screenShare;
  strip.u.time.value = time;
  stripNow(time);
  const rolled = (time - stripChangedAt) / STRIP_ROLL_SECONDS;
  if (rolled < 1) drawStripRoll(strip, stripLeaving, stripText, smooth(0, 1, rolled));
  else drawStripText(strip, stripText, s.stripMotion, time, s.stripSpeed);
  strip.upload();
  backdrop.update(time);
  look.update();
  // Zoomed out, the camera is far from a head only a few units deep: the depth range is kept tight around the head,
  // so surfaces that lie close together (the dots under their glass) don't fight over which is in front.
  const away = camera.position.distanceTo(headCentre);
  camera.near = Math.max(0.5, away - 30);
  camera.far = away + 30;
  camera.updateProjectionMatrix();
  fitDots(viewPx / (2 * away * Math.tan((camera.fov * Math.PI) / 360)));

  // The screen lights the metal around it in its own colour, as much as it is lit.
  screenLight.color.copy(face.out);
  screenLight.intensity = s.screenLight * lit * 60 * p.glow * screenShare;

  // The headphone rings fade on and off; they never switch.
  const fade = Math.max(0.05, s.ringFadeSeconds);
  const ring = RINGS[face.doing] ?? RINGS.idle;
  const ringTo = s.ringsOn ? ring.level : 0;
  ringLevel += Math.sign(ringTo - ringLevel) * Math.min(Math.abs(ringTo - ringLevel), dt / fade);
  ringPhase += dt * ring.pulse;
  const pulse = 1 + s.ringPulse * Math.sin(ringPhase);
  for (const m of rig.materials.rings) {
    m.emissive.set(s.ringColour);
    m.emissiveIntensity = s.ringIntensity * ringLevel * pulse * earShare;
  }
  for (const l of ringLights) l.intensity = 2.2 * ringLevel * pulse * (s.ringIntensity / 4) * earShare;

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
