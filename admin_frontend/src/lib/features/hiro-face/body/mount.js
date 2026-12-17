// @ts-nocheck -- mockup (Hiro Row 1 - Body, phase 2): Hiro's face mounted in an element, from the proof's main.js
// without its tuning panel, backgrounds or inspector. The page hands it an expression and what Hiro is doing;
// it imports nothing of Svelte or of the admin.
import * as THREE from 'three';
import { loadHead, HeadMotion } from './head.js';
import { DotScreen } from './dots.js';
import { drawFace } from './draw.js';
import { Face } from './face.js';
import { textColumns, drawStripText, STRIP_ROLL_SECONDS } from './strip-text.js';
import { drawStripSign, signValues } from './strip-signs.js';
import { actionValues, powerScreen } from './actions.js';
import { Backdrop, BACKGROUNDS } from './backgrounds.js';

/** The backgrounds behind the head, as the proof named them: Black, then the moving ones. */
export const FACE_BACKGROUNDS = BACKGROUNDS;

// The proof's values (its defaults). How fast a feeling arrives, how long it holds, how it fades and what it leaves at
// rest are each expression's own (expression.js, Timing).
const TUNING = {
  blinkMin: 2.2,
  blinkMax: 6.0,
  blinkMs: 230,
  doubleBlink: 0.18,
  headMotionDeg: 1.4,
  headMotionSpeed: 1.0,
  breathSeconds: 4.2,
  breathBob: 0.035,
  gazeDots: 0.9,
  lagGain: 0.7,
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
  // At rest (not speaking or thinking), the screen's and the top strip's glow and the ears' light keep this share
  // (Michel's values from the test strip's sliders); speaking or thinking, they are full. The change fades over
  // restFadeSeconds.
  restScreen: 0.4,
  restEars: 0.3,
  restFadeSeconds: 1.2,
  ringIntensity: 3.0,
  ringColour: '#19d9ff',
  ringPulse: 0.12,
  stripRows: 9,
  stripDotSize: 0.82,
  stripColour: '#2fd8ff',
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
};

// The headphone rings follow what Hiro is doing: brighter while listening, a quicker pulse while thinking.
const RINGS = {
  idle: { level: 1, pulse: 1.7 },
  listening: { level: 1.35, pulse: 1.7 },
  thinking: { level: 1.1, pulse: 4.5 },
  speaking: { level: 1.2, pulse: 2.4 },
};

const HEAD_W = 9.9;
const DEG = Math.PI / 180;

const smooth = (a, b, x) => {
  const t = Math.min(1, Math.max(0, (x - a) / (b - a)));
  return t * t * (3 - 2 * t);
};
const clamp = (x, lo, hi) => Math.min(hi, Math.max(lo, x));
const sameCols = (a, b) => a.length === b.length && a.every((c, i) => c === b[i]);
// A repeatable random for the flicker: the same frame time gives the same flicker.
const hash = (n) => {
  const x = Math.sin(n * 127.1) * 43758.5453;
  return x - Math.floor(x);
};
const HEAD_H = 7.9;
const HEAD_CY = 0.2;

export async function webGpuOffered() {
  try {
    return Boolean(navigator.gpu && (await navigator.gpu.requestAdapter()));
  } catch {
    return false;
  }
}

/**
 * Mounts the face in `host` (it fills it and follows its size).
 * `renderer` is the one asked for, 'WebGPU' or 'WebGL': WebGPU falls back to WebGL where the browser has none.
 * The face's `renderer` says which one it got.
 * `stepped` (the WhatsApp recorder, phase 8): the face runs no clock of its own; each `step(seconds)` moves it by
 * exactly that much and draws one frame, so a recording is the same whatever the machine's speed (the design's clock
 * rule).
 */
export async function mountFace(host, { bodyUrl, renderer: chosen, seed = 1, stepped = false }) {
  const s = TUNING;
  const rendererName = chosen === 'WebGL' || !(await webGpuOffered()) ? 'WebGL' : 'WebGPU';

  const scene = new THREE.Scene();
  scene.background = new THREE.Color(0x000000);
  const camera = new THREE.PerspectiveCamera(s.lensFov, 1, 1, 400);
  const key = new THREE.DirectionalLight(0xffffff, s.keyLight);
  key.position.set(-5, 7, 10);
  scene.add(key);

  const { createView } = rendererName === 'WebGPU' ? await import('./render-gpu.js') : await import('./render-gl.js');
  const view = await createView(host, scene, camera, s);
  // What is behind the head: one of the proof's backgrounds, or nothing at all (see-through, over the page).
  const backdrop = new Backdrop(scene);
  let seeThrough = false;
  const showBehind = () => {
    if (seeThrough) scene.background = null;
    view.setTransparent(seeThrough);
  };
  const renderer = view.renderer;
  const canvas = renderer.domElement;
  canvas.style.display = 'block';
  canvas.style.width = '100%';
  canvas.style.height = '100%';

  const rig = await loadHead(bodyUrl);
  scene.add(rig.neck);

  const screenMeta = rig.meta.screen;
  const screen = new DotScreen(s.columns, Math.round((s.columns * screenMeta.h) / screenMeta.w), view.makeDotMaterial);
  rig.materials.screen.material = screen.material;
  // The top strip: dark, or showing text (what Hiro is doing, set by the page).
  const stripMeta = rig.meta.strip;
  const strip = new DotScreen(Math.round((s.stripRows * stripMeta.w) / stripMeta.h), s.stripRows, view.makeDotMaterial);
  rig.materials.strip.material = strip.material;
  strip.upload();

  const glass = new THREE.MeshPhysicalMaterial({
    color: 0x000000,
    roughness: 0.04,
    metalness: 0,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
  });
  for (const mesh of rig.materials.glass) mesh.material = glass;

  const screenLight = new THREE.PointLight(0xffaa33, 0, 7, 2);
  screenLight.position.set(0, 0, 0.165);
  rig.head.add(screenLight);
  const ringLights = ['headphone_left', 'headphone_right'].map((name) => {
    const light = new THREE.PointLight(s.ringColour, 0, 3.5, 2);
    light.position.set(rig.parts[name].position.x * 0.97, -0.3, 0.7);
    rig.head.add(light);
    return light;
  });

  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = s.exposure;
  scene.environmentIntensity = s.envIntensity;
  view.setBloom(s.bloomStrength, s.bloomRadius, s.bloomThreshold);
  for (const m of rig.materials.segments) {
    m.roughness = s.segmentRoughness;
    m.metalness = s.segmentMetal;
    if ('clearcoat' in m) m.clearcoat = s.segmentCoat;
  }
  glass.envMapIntensity = s.glassReflection;
  for (const d of [screen, strip]) {
    const u = d.u;
    u.dotSize.value = d === strip ? s.stripDotSize : s.dotSize;
    u.subGrid.value = d === strip ? 0 : s.subGrid;
    u.breath.value = s.dotBreath;
    u.phaseSpread.value = s.phaseSpread;
    u.halo.value = s.halo;
    u.hotCore.value = s.hotCore;
    u.colourOff.value.setScalar(s.unlitLevel);
  }
  strip.u.colourOn.value.set(s.stripColour);
  // The strip's full glow, lowered with the screen's at rest.
  const stripGlow = strip.u.glow.value;

  const face = new Face(s, seed);
  const motion = new HeadMotion(rig, s);

  // A change of size clears the canvas and its glow's buffers. While the size keeps changing (a resize being
  // dragged), the last picture is stretched to fit, which keeps its shape; once it stops, it is redrawn sharp at the
  // new size and painted at once, so no blank frame shows. A new shape (docked into a wider spot) redraws at once.
  let drawnAspect = 0;
  let settle = 0;
  function onResize() {
    const aspect = Math.max(32, host.clientWidth) / Math.max(32, host.clientHeight);
    clearTimeout(settle);
    if (!drawnAspect || Math.abs(aspect - drawnAspect) > 0.02) resize();
    else settle = setTimeout(resize, 140);
  }

  function resize() {
    const w = Math.max(32, host.clientWidth);
    const h = Math.max(32, host.clientHeight);
    drawnAspect = w / h;
    // A small face is drawn at a higher resolution than the page: it costs little at that size and keeps its dots.
    const ratio = Math.min(4, window.devicePixelRatio * (w < 120 ? 3 : w < 260 ? 1.5 : 1));
    view.setSize(w, h, ratio);
    backdrop.resize(w, h);
    showBehind();
    canvas.style.width = '100%';
    canvas.style.height = '100%';
    camera.aspect = w / h;
    const half = Math.tan((s.lensFov * Math.PI) / 360);
    // The head fits the part of the picture between the buttons' bar (insetTop) and the subtitles (insetBottom), then
    // is drawn at its zoom.
    const free = Math.max(16, h - frameInset - frameBelow) / h;
    const dist = (Math.max(HEAD_H / 2 / half / free, HEAD_W / 2 / (half * camera.aspect)) * 1.08) / frameZoom;
    // Moving the camera (looking straight ahead) puts the head in the middle of that part. With subtitles under it, the
    // head sits at the bottom of its part instead, a few pixels over them, and the room it doesn't fill (it fits by
    // its width) goes above it: no tall gap between the head and the words.
    const perPx = (2 * dist * half) / h;
    let aimY = HEAD_CY + perPx * ((frameInset - frameBelow) / 2);
    if (focus) {
      focusY ??= new THREE.Box3().setFromObject(focus).getCenter(new THREE.Vector3()).y;
      aimY += (focusY - aimY) * focusShare;
    }
    if (frameBelow > 0 && drawn) {
      // Fix: HEAD_H is taller than the head as drawn, so seating it by HEAD_H left a tall gap; the head's own
      // measured bottom sits a few pixels over the subtitles, as long as its top stays under the bar.
      const seated = drawn.min.y + perPx * (h / 2 - frameBelow - 4);
      const highest = drawn.max.y - perPx * (h / 2 - frameInset);
      if (seated >= highest) aimY = Math.max(aimY, seated);
    }
    camera.position.set(0, aimY, dist);
    camera.lookAt(0, aimY, 0);
    camera.far = dist * 4;
    camera.updateProjectionMatrix();
    fitDots((h * ratio) / (2 * dist * half));
    if (running && last >= 0) view.render(0);
  }

  // How the dots are drawn follows how many pixels each one gets. Big, a dot is a small grid of points with a few
  // off; small, those points are narrower than a pixel and shimmer as gaps, so each dot becomes one solid light,
  // and at the smallest the dots merge into solid eyes and mouth.
  function fitDots(pxPerUnit) {
    const pxPerDot = (screenMeta.w * pxPerUnit) / s.columns;
    screen.u.subGrid.value = s.subGrid * smooth(4, 9, pxPerDot);
    screen.u.dotSize.value = s.dotSize + (1.45 - s.dotSize) * (1 - smooth(1.2, 4, pxPerDot));
    // The unlit dots are a faint grid; that small, they only show as a grid of lines, so they fade out.
    screen.u.colourOff.value.setScalar(s.unlitLevel * smooth(1.5, 4.5, pxPerDot));
    // The strip's dots are smaller still (it is a thin bar), and get the same care.
    const pxPerStripDot = (stripMeta.w * pxPerUnit) / strip.cols;
    strip.u.dotSize.value = s.stripDotSize + (1.45 - s.stripDotSize) * (1 - smooth(1.2, 4, pxPerStripDot));
    strip.u.colourOff.value.setScalar(s.unlitLevel * smooth(1.5, 4.5, pxPerStripDot));
  }

  // What the strip shows: its text (what Hiro is doing, set by the page), or a sign that goes with a reply while the
  // sign holds; each is { cols } or { sign, at }, the sign its values. What it rolls away from (up and out) while the
  // next rolls in from below, when that started, and how long the roll takes (a sign's own roll, coming or going).
  let stripText = [];
  let stripSign = null;
  let stripShowing = null;
  let stripLeaving = null;
  let stripChangedAt = -Infinity;
  let stripRoll = STRIP_ROLL_SECONDS;
  const stripEmpty = (c) => !c || (!c.sign && !c.cols.length);
  function drawStrip(c, dy) {
    if (stripEmpty(c)) return;
    if (c.sign) drawStripSign(strip, c.sign, time - c.at, dy);
    else drawStripText(strip, c.cols, time, dy, false);
  }
  // Shows the sign while it holds, else the text; a change rolls, except the first text, which shows at once.
  function showStrip() {
    const next = stripSign ? { sign: stripSign.values, at: stripSign.at } : { cols: stripText };
    const now = stripShowing;
    if (now && (now.sign ? now.sign === next.sign && now.at === next.at : !next.sign && sameCols(now.cols, next.cols)))
      return;
    if (!stripEmpty(now)) {
      stripLeaving = now;
      stripChangedAt = time;
      stripRoll = next.sign?.roll ?? now.sign?.roll ?? STRIP_ROLL_SECONDS;
    }
    stripShowing = next;
    if (stripEmpty(stripShowing) && !stripLeaving) {
      strip.values.fill(0);
      strip.upload();
    }
  }

  // The part looked at instead of the whole head (the editor's Top strip tab), and its height, measured once.
  let focus = null;
  let focusY = null;
  let focusShare = 1;
  let frameInset = 0;
  let frameBelow = 0;
  // The head's real top and bottom (world units), measured on its first frame at rest: the subtitles go right under it.
  let drawn = null;
  let frameZoom = 1;
  const observer = new ResizeObserver(onResize);
  observer.observe(host);

  // Carried around. The head hangs from where it is held: it leans with how fast it goes, measured from where it is
  // each frame and smoothed over a few, so one jumpy mouse event does nothing; through a soft curve, so a fast trip
  // leans more but never past a modest angle. Its lean is a loose spring: when the trip stops it swings back past
  // upright and settles, more after a fast trip that stopped short than a slow one. A fast trip may also surprise it
  // or make it dizzy, by chance, once per trip.
  let carry = null;

  let ringLevel = 0;
  let ringPhase = 0;
  let pulsePhase = 0;
  // 1 while speaking or thinking, 0 at rest, moving between the two smoothly: a light fades, never switches.
  let awake = 0;
  let restScreen = s.restScreen;
  let restEars = s.restEars;
  let time = 0;
  let last = -1;
  let running = true;
  resize();

  function frame(now) {
    // The real time of this frame is handed to the face; nothing in it reads the clock.
    const dt = last < 0 ? 0 : Math.min((now - last) / 1000, 0.1);
    last = now;
    time += dt;

    if (carry) carried(dt);
    const p = face.update(dt);
    // A feeling's small jolt of the head as it arrives: the expression's own.
    if (face.arrived) {
      motion.nudge(face.arrived.pitch, face.arrived.roll);
      face.arrived = null;
    }
    motion.update(dt, p);
    if (!drawn) {
      drawn = new THREE.Box3().setFromObject(rig.neck);
      resize();
    }
    drawFace(screen, p, s.edgeSoft, time);
    // An action on the whole screen (turning off) redraws what was just drawn.
    if (p.power) powerScreen(screen, p.power);
    const lit = screen.upload();
    // The expression's light: its glow, a slow pulse, a flicker now and then.
    pulsePhase += dt * p.pulseSpeed * Math.PI * 1.6;
    const flickerAt = Math.floor(time * 14);
    const flick = hash(flickerAt) < 0.3 * p.flicker ? 1 - 0.6 * p.flicker * hash(flickerAt + 0.5) : 1;
    const glow = Math.max(0, p.glow * (1 + p.pulse * 0.45 * Math.sin(pulsePhase)) * flick);
    screen.u.time.value = time;
    screen.u.colourOn.value.copy(face.out);
    const busy = face.doing === 'speaking' || face.doing === 'thinking' ? 1 : 0;
    awake += Math.sign(busy - awake) * Math.min(Math.abs(busy - awake), dt / Math.max(0.05, s.restFadeSeconds));
    const eased = awake * awake * (3 - 2 * awake);
    const screenShare = restScreen + (1 - restScreen) * eased;
    const earShare = restEars + (1 - restEars) * eased;
    screen.u.glow.value = s.glow * glow * screenShare;
    strip.u.glow.value = stripGlow * screenShare * p.stripShare;
    strip.u.time.value = time;
    if (!seeThrough) backdrop.update(time);
    // A sign that has held its time gives the strip back to its text.
    if (stripSign && time >= stripSign.until) {
      stripSign = null;
      showStrip();
    }
    const rolled = (time - stripChangedAt) / stripRoll;
    if (rolled < 1) {
      // Rolling: the old one goes up and out, the new one comes up from below and stops in place.
      const e = rolled * rolled * (3 - 2 * rolled);
      const away = strip.rows;
      strip.values.fill(0);
      drawStrip(stripLeaving, -Math.round(e * away));
      drawStrip(stripShowing, Math.round((1 - e) * away));
      strip.upload();
    } else if (!stripEmpty(stripShowing)) {
      strip.values.fill(0);
      drawStrip(stripShowing, 0);
      strip.upload();
    } else if (stripLeaving) {
      stripLeaving = null;
      strip.values.fill(0);
      strip.upload();
    }

    screenLight.color.copy(face.out);
    screenLight.intensity = s.screenLight * lit * 60 * glow * screenShare;

    const ring = RINGS[face.doing] ?? RINGS.idle;
    const fade = Math.max(0.05, s.ringFadeSeconds);
    ringLevel += Math.sign(ring.level - ringLevel) * Math.min(Math.abs(ring.level - ringLevel), dt / fade);
    ringPhase += dt * ring.pulse;
    const pulse = 1 + s.ringPulse * Math.sin(ringPhase);
    // The ears: what Hiro is doing sets their pulse, the expression their colour and brightness.
    const ears = Math.max(0, p.ears) * ringLevel * pulse * earShare * p.earsShare;
    for (const m of rig.materials.rings) {
      m.emissive.copy(face.ears);
      m.emissiveIntensity = s.ringIntensity * ears;
    }
    for (const l of ringLights) {
      l.color.copy(face.ears);
      l.intensity = 2.2 * ears * (s.ringIntensity / 4);
    }

    view.render(dt);
  }
  function carried(dt) {
    const c = carry;
    if (dt > 0) {
      const k = 1 - Math.exp(-dt / 0.09);
      c.vx += ((c.x - c.px) / dt - c.vx) * k;
      c.vy += ((c.y - c.py) / dt - c.vy) * k;
    }
    c.px = c.x;
    c.py = c.y;
    const speed = Math.hypot(c.vx, c.vy);
    if (c.held && speed > 900) c.fast += dt;
    if (c.held && !c.rolled && speed > 1100) {
      c.rolled = true;
      const r = Math.random();
      c.reaction = r < 0.3 ? 'surprised' : r < 0.55 ? 'dizzy' : null;
      if (c.reaction) face.react(c.reaction);
    }
    const ax = Math.tanh(c.vx / 900);
    const ay = Math.tanh(c.vy / 900);
    motion.lean(-ax * 5 * DEG, ax * 9 * DEG, ay * 4 * DEG);
    if (c.reaction !== 'dizzy' && speed > 150) face.lookToward(ax * 1.8, -ay * 1.2);
    if (!c.held && time >= c.until) {
      carry = null;
      motion.lean(0, 0, 0);
    }
  }

  // Stepped, the face's time is only what step() hands it.
  let steppedMs = 0;
  if (!stepped) renderer.setAnimationLoop(frame);

  return {
    renderer: rendererName,
    /** Stepped only: moves the face's clock by `seconds` and draws one frame. */
    step(seconds) {
      steppedMs += seconds * 1000;
      frame(steppedMs);
    },
    /** A feeling by name, as expressions.json has it (the version Hiro uses), at a strength; it holds for
     *  holdSeconds (the expression's own hold when not given), then fades to rest. */
    setExpression(name, strength, holdSeconds) {
      face.setExpression(name, strength, holdSeconds);
    },
    /** Shows these values (a full expression) at a strength: the expression editor, while a value changes.
     *  Options: hold (seconds, then it fades to rest), jolt (the head's jolt and a blink), base (neutral's values when
     *  neutral itself is the one changed). */
    show(values, strength, options) {
      face.show(values, strength, options);
    },
    setDoing(doing) {
      face.setDoing(doing);
    },
    /** How much of the screen's and the strip's glow and of the ears' light stays at rest, 0 to 1 (the dev admin's face test
     *  tunes them). */
    setRestGlow(screenShare, earShare) {
      restScreen = clamp(screenShare, 0, 1);
      restEars = clamp(earShare, 0, 1);
    },
    /** The mouth's beats for the words being said now; null when none. */
    say(beats) {
      face.say(beats);
    },
    /** How loud Hiro's voice is now, as a function giving 0 to 1 (or null when it can't be heard); null when it has
     *  no voice. */
    setVoice(level) {
      face.setVoice(level);
    },
    /** What is behind the head: one of FACE_BACKGROUNDS. */
    setBackground(kind) {
      backdrop.set(kind);
      showBehind();
    },
    /** Nothing behind the head: it is drawn straight over the page. */
    setSeeThrough(on) {
      seeThrough = on;
      if (!on) backdrop.set(backdrop.kind);
      showBehind();
    },
    /** Text on the strip at the top of the head; empty leaves it dark. */
    setStripText(text) {
      stripText = textColumns(text ?? '');
      showStrip();
    },
    /** A sign on the strip, by its key (strip-signs.json, the version Hiro uses), for its own hold, then back to its
     *  text. It rolls in, plays from the moment it is in place, and rolls out; a new sign replaces one still showing.
     *  A key the body doesn't have shows nothing. */
    showStripSign(key) {
      const values = signValues(key);
      if (values) this.showStripSignValues(values);
    },
    /** A sign's values, whole (strip-signs.js): the expression editor, while a value changes. */
    showStripSignValues(values) {
      const at = time + Math.max(0.05, values.roll);
      stripSign = { values, at, until: at + Math.max(0, values.hold) };
      showStrip();
    },
    /** The sign showing takes these values (the expression editor, while a value moves), keeping where it is in its
     *  play; with none showing, nothing happens. */
    updateStripSign(values) {
      if (!stripSign) return;
      stripSign.values = values;
      stripSign.until = stripSign.at + Math.max(0, values.hold);
      if (stripShowing?.sign) stripShowing.sign = values;
    },
    /** Looks at the head (null), or moves its aim towards one of its parts ('strip') by `share` (1: the part in the
     *  middle): the expression editor's Top strip tab. */
    setFocus(part, share = 1) {
      focus = part ? (rig.parts[part] ?? null) : null;
      focusShare = share;
      focusY = null;
      resize();
    },
    /** An action, by its key (actions.json, the version Hiro uses), at a strength, played over everything until it
     *  ends; with its strip's sign when it has one. `during`: over words being said (a laugh keeps its own
     *  `mouthDuring` share of its mouth). Returns how long it lasts (s); 0 for a key the body doesn't have. */
    act(key, strength = 1, { during = false } = {}) {
      const values = actionValues(key);
      return values ? this.actValues(values, strength, { during }) : 0;
    },
    /** An action's values, whole, with its kind (actions.js): the expression editor, while a value changes. */
    actValues(values, strength = 1, { during = false } = {}) {
      const seconds = face.act(values, strength, { mouth: during ? (values.mouthDuring ?? 1) : 1 });
      if (values.strip) this.showStripSign(values.strip);
      return seconds;
    },
    /** Where the mouse is, from the face's centre in face widths (x right, y down); null when it is gone. */
    look(x, y) {
      face.look(x, y);
    },
    /** How the head sits in its picture: room left free at the top (px, under the buttons' bar), its zoom, and room
     *  left free at the bottom (px, for the subtitles). */
    setFrame(insetTop, zoom, insetBottom = 0) {
      if (insetTop === frameInset && zoom === frameZoom && insetBottom === frameBelow) return;
      frameInset = insetTop;
      frameBelow = insetBottom;
      frameZoom = zoom;
      resize();
    },
    /** A click somewhere: it blinks, twice for a double click. */
    blink(twice = false) {
      face.blink(0);
      if (twice) face.blinkQueue = 1;
    },
    /** Picked up, where it is on the page (px). */
    dragStart(x, y) {
      carry = { x, y, px: x, py: y, vx: 0, vy: 0, fast: 0, held: true, rolled: false, reaction: null, until: 0 };
    },
    /** Carried to here (px). */
    dragMove(x, y) {
      if (!carry) return;
      carry.x = x;
      carry.y = y;
    },
    /** Put down: it swings and settles; dizzy sways longer the longer it went fast. */
    dragEnd() {
      if (!carry) return;
      carry.held = false;
      carry.until = time + 1.6;
      const fast = Math.min(1, carry.fast / 1.2);
      if (carry.reaction === 'dizzy') {
        motion.wobble(0.8 + 1.2 * fast, 0.4 + 0.6 * fast);
        face.react('dizzy', 0.6 + 1.0 * fast);
      } else if (carry.reaction === 'surprised') {
        face.react('surprised', 0.4);
      }
    },
    /** Stops drawing while nobody sees it (a hidden card); its time doesn't run meanwhile. */
    setPaused(paused) {
      if (stepped || !running === paused) return;
      running = !paused;
      last = -1;
      renderer.setAnimationLoop(paused ? null : frame);
    },
    dispose() {
      renderer.setAnimationLoop(null);
      clearTimeout(settle);
      observer.disconnect();
      scene.traverse((o) => {
        o.geometry?.dispose?.();
        const mats = Array.isArray(o.material) ? o.material : o.material ? [o.material] : [];
        for (const m of mats) m.dispose?.();
      });
      screen.texture?.dispose();
      strip.texture?.dispose();
      scene.environment?.dispose?.();
      renderer.dispose();
      canvas.remove();
    },
  };
}
