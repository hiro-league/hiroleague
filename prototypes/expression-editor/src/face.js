// mockup (Hiro Row 1 - Body, phase 4A): the face's layers for the general expression, after phase 4's proof face.js:
// the expression (blended in by its strength, held, then faded to rest), what Hiro is doing on top of it, and idle
// life (blinks, glances, looking at the mouse). Every value moves on a spring: nothing jumps.
import * as THREE from 'three';
import { Spring } from './spring.js';
import { NEUTRAL, NUMBER_KEYS, atStrength, bothSides } from './model.js';

// What Hiro is doing changes the face on top of the expression: offsets added to it (the admin's face's, in the
// general values).
const DOING = {
  idle: {},
  listening: bothSides({ eyeH: 0.5, eyeW: 0.25, eyeY: 0.3, headPitch: 1.6, glow: 0.12 }),
  thinking: bothSides({ lidTop: 0.16, eyeH: -0.4, cornerOut: -1.3, cornerUp: -1.1, headRoll: 3.5, headPitch: -1.2 }),
  speaking: { glow: 0.1, bounce: 0.25 },
};
const DOING_KEYS = [...new Set(Object.values(DOING).flatMap((d) => Object.keys(d)))];

// A small seeded random: the same seed gives the same blinks and glances (the design's clock rule).
function seeded(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

// Neutral's life, which an expression's "how often" and "how fast" values multiply.
const BLINK = { min: 2.2, max: 6.0, ms: 230, double: 0.18 };
const GAZE_DOTS = 0.9;
const BREATH_SECONDS = 4.2;

export class Face {
  constructor(seed = 1) {
    this.rand = seeded(seed);
    this.springs = Object.fromEntries(NUMBER_KEYS.map((k) => [k, new Spring(NEUTRAL[k], 1.6)]));
    this.doingSprings = Object.fromEntries(DOING_KEYS.map((k) => [k, new Spring(0, 2.2)]));
    this.colour = rgbSprings(NEUTRAL.colour);
    this.earColour = rgbSprings(NEUTRAL.earColour);
    this.gazeX = new Spring(0, 3.5, 0.9);
    this.gazeY = new Spring(0, 3.5, 0.9);
    this.cross = new Spring(0, 6, 0.8);
    this.mouthOpen = new Spring(0, 9, 0.8);
    this.pointer = null;
    this.watchMouse = false;
    this.nextGaze = 1.5;
    this.nextSyllable = 0;
    this.blinkStart = -1;
    this.nextBlink = 1.2;
    this.blinkQueue = 0;
    this.breathPhase = 0;
    this.time = 0;
    this.target = { ...NEUTRAL };
    this.until = Infinity;
    this.rest = null;
    this.fading = false;
    this.doing = 'idle';
    this.params = {};
    this.out = new THREE.Color();
    this.ears = new THREE.Color();
    this.arrived = null; // set when an expression arrives: the head's jolt reads it once
    this.show({}, 1);
  }

  /** Shows an expression (its values) at a strength. It stays, unless hold is given: then it holds, then fades. */
  show(values, strength, { hold = Infinity, jolt = true } = {}) {
    const v = atStrength(values, strength);
    this.target = v;
    this.fading = false;
    this.until = this.time + hold;
    this.rest = atStrength(values, strength * v.restShare);
    for (const k of NUMBER_KEYS) this.springs[k].target = v[k];
    setRgb(this.colour, v.colour);
    setRgb(this.earColour, v.earColour);
    if (jolt) this.arrived = { pitch: v.joltPitch, roll: v.joltRoll };
    if (this.time > 0.5 && jolt) this.blink(0.05);
  }

  setDoing(doing) {
    if (!DOING[doing] || doing === this.doing) return;
    this.doing = doing;
    for (const k of DOING_KEYS) this.doingSprings[k].target = DOING[doing][k] ?? 0;
    this.nextGaze = this.time;
  }

  /** The mouse, from the face's centre in face widths (x right, y down); null when it has left. */
  look(x, y) {
    this.pointer = x === null || y === null ? null : { x, y };
  }

  blink(delay = 0) {
    this.nextBlink = this.time + delay;
  }

  blinkOpenness(v) {
    const t = this.time;
    if (this.blinkStart < 0 && t >= this.nextBlink) this.blinkStart = t;
    if (this.blinkStart < 0) return 1;
    const dur = BLINK.ms / 1000 / Math.max(0.2, v.blinkSpeed);
    const close = dur * 0.32;
    const hold = dur * 0.12;
    const u = t - this.blinkStart;
    if (u < close) return 1 - (u / close) ** 2;
    if (u < close + hold) return 0;
    if (u < dur) return 1 - (1 - (u - close - hold) / (dur - close - hold)) ** 3;
    this.blinkStart = -1;
    if (this.blinkQueue > 0) {
      this.blinkQueue--;
      this.nextBlink = t + 0.09;
    } else {
      // "How often" divides the time between blinks; none at 0.
      const rate = (this.doing === 'thinking' ? 0.6 : this.doing === 'listening' ? 1.25 : 1) * v.blinkRate;
      this.nextBlink = rate <= 0.01 ? Infinity : t + (BLINK.min + this.rand() * (BLINK.max - BLINK.min)) / rate;
      if (this.rand() < BLINK.double) this.blinkQueue = 1;
    }
    return 1;
  }

  // Where the eyes go next: the expression's own look, and glances around it.
  glance(v) {
    const r = this.rand;
    const ptr = this.pointer;
    if (this.watchMouse && ptr) {
      this.gazeX.target = Math.max(-2.6, Math.min(2.6, ptr.x * 3.2));
      this.gazeY.target = Math.max(-1.8, Math.min(1.8, -ptr.y * 3.2));
      return 0.1;
    }
    const reach = GAZE_DOTS * v.glances;
    const back = r() < 0.45 || reach < 0.01;
    this.gazeX.target = v.lookX + (back ? 0 : (r() * 2 - 1) * reach);
    this.gazeY.target = v.lookY + (back ? 0 : (r() * 2 - 1) * reach * 0.5);
    if (this.doing === 'thinking') {
      this.gazeX.target += (r() < 0.5 ? -1 : 1) * 1.3;
      this.gazeY.target += 1.1;
    }
    // More glancing is quicker glancing too; "how fast" shortens the time between glances.
    return (1.2 + r() * 3.0) / Math.max(0.3, v.glanceSpeed) / Math.max(0.5, Math.sqrt(v.glances || 0.25));
  }

  // Advances everything that moves by dt (handed in: the face never reads the clock).
  update(dt) {
    this.time += dt;
    if (this.time >= this.until) {
      this.until = Infinity;
      this.fading = true;
      for (const k of NUMBER_KEYS) this.springs[k].target = this.rest[k];
      setRgb(this.colour, this.rest.colour);
      setRgb(this.earColour, this.rest.earColour);
    }
    const v = this.target;
    const hz = this.fading ? v.fadeHz : v.arriveHz;
    for (const k of NUMBER_KEYS) {
      this.springs[k].freq = hz;
      this.springs[k].step(dt);
    }
    for (const c of [...this.colour, ...this.earColour]) {
      c.freq = hz;
      c.step(dt);
    }
    for (const k of DOING_KEYS) this.doingSprings[k].step(dt);

    const p = this.params;
    for (const k of NUMBER_KEYS) p[k] = this.springs[k].x + (this.doingSprings[k]?.x ?? 0);

    if (this.time >= this.nextGaze) this.nextGaze = this.time + this.glance(p);
    const quick = this.watchMouse && this.pointer ? 10 : 3.5 * p.glanceSpeed;
    this.gazeX.freq = quick;
    this.gazeY.freq = quick;
    this.gazeX.step(dt);
    this.gazeY.step(dt);
    this.cross.step(dt);

    // Speaking: syllables at random, with short pauses (the admin's face follows the words and the voice).
    if (this.doing === 'speaking') {
      if (this.time >= this.nextSyllable) {
        const pause = this.rand() < 0.12;
        this.mouthOpen.target = pause ? 0 : 0.3 + this.rand() * 0.7;
        this.nextSyllable = this.time + (pause ? 0.25 + this.rand() * 0.3 : 0.08 + this.rand() * 0.12);
      }
    } else this.mouthOpen.target = 0;
    this.mouthOpen.step(dt);
    const open = Math.max(0, this.mouthOpen.x);
    // A syllable opens the mouth: taller, a little wider and lower, less curved, its inside showing.
    p.mouthThick += open * 2.6;
    p.cornerOut_L += open * 0.7;
    p.cornerOut_R += open * 0.7;
    p.mouthY -= open * 0.5;
    p.cornerUp_L *= 1 - 0.5 * open;
    p.cornerUp_R *= 1 - 0.5 * open;
    p.mouthOpen = Math.min(1, p.mouthOpen + open);

    p.open = this.blinkOpenness(p);
    p.gazeX = this.gazeX.x;
    p.gazeY = this.gazeY.x;
    p.cross = this.cross.x;
    this.breathPhase += (dt / BREATH_SECONDS) * p.breathRate * Math.PI * 2;
    p.breath = Math.sin(this.breathPhase) * p.breathDepth;
    p.brightness = 1 + 0.06 * p.breath;
    this.out.setRGB(this.colour[0].x, this.colour[1].x, this.colour[2].x);
    this.ears.setRGB(this.earColour[0].x, this.earColour[1].x, this.earColour[2].x);
    return p;
  }
}

function rgbSprings(hex) {
  const c = new THREE.Color(hex);
  return [new Spring(c.r), new Spring(c.g), new Spring(c.b)];
}

function setRgb(springs, hex) {
  const c = new THREE.Color(hex);
  springs[0].target = c.r;
  springs[1].target = c.g;
  springs[2].target = c.b;
}
