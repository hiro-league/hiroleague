import * as THREE from 'three';
import { Spring } from './spring.js';
import EXPRESSIONS from './expressions.json';

// What moves the face: the feeling (a pose blended in by its strength), and idle life on top of it
// (blinks, the gaze moving, breathing, the head drifting). Every value follows a spring, so nothing jumps.

const SHAPE_KEYS = [
  'eyeX', 'eyeY', 'eyeW', 'eyeH', 'eyeRound', 'lidTop', 'lidTilt', 'squint',
  'mouthY', 'mouthW', 'mouthCurve', 'mouthThick', 'mouthTaper',
  'glow', 'headPitch', 'headRoll', 'bounce', 'breathRate',
];

export const FEELINGS = Object.keys(EXPRESSIONS).filter((k) => !k.startsWith('_'));

function linearColour(hex) {
  return new THREE.Color(hex); // three keeps colours linear; the hex is read as sRGB
}

export class Face {
  constructor(settings) {
    this.s = settings;
    const n = EXPRESSIONS.neutral;
    this.springs = Object.fromEntries(SHAPE_KEYS.map((k) => [k, new Spring(n[k], settings.transitionHz)]));
    const c = linearColour(n.colour);
    this.colour = [new Spring(c.r), new Spring(c.g), new Spring(c.b)];
    this.gazeX = new Spring(0, 6, 0.9);
    this.gazeY = new Spring(0, 6, 0.9);
    this.nextGaze = 1.5;
    this.blinkStart = -1;
    this.nextBlink = 1.2;
    this.blinkQueue = 0;
    this.time = 0;
    this.params = {};
    this.out = new THREE.Color();
    this.setFeeling(settings.feeling, settings.strength);
  }

  setFeeling(name, strength) {
    const n = EXPRESSIONS.neutral;
    const pose = EXPRESSIONS[name] ?? n;
    this.feeling = name;
    for (const k of SHAPE_KEYS) {
      this.springs[k].target = n[k] + (pose[k] - n[k]) * strength;
    }
    const cn = linearColour(n.colour);
    const cp = linearColour(pose.colour);
    const c = cn.clone().lerp(cp, strength);
    this.colour[0].target = c.r;
    this.colour[1].target = c.g;
    this.colour[2].target = c.b;
    // A feeling arriving is a small event: Hiro blinks into it, as people do.
    if (this.time > 0.5) this.blink(0.05);
  }

  blink(delay = 0) {
    this.nextBlink = this.time + delay;
  }

  blinkOpenness() {
    const s = this.s;
    const t = this.time;
    if (this.blinkStart < 0 && t >= this.nextBlink) {
      this.blinkStart = t;
    }
    if (this.blinkStart < 0) return 1;
    const dur = s.blinkMs / 1000;
    const close = dur * 0.32;
    const hold = dur * 0.12;
    const u = t - this.blinkStart;
    let open;
    if (u < close) open = 1 - (u / close) ** 2; // the lid falls fast
    else if (u < close + hold) open = 0;
    else if (u < dur) {
      const k = (u - close - hold) / (dur - close - hold);
      open = 1 - (1 - k) ** 3; // and opens softly
    } else {
      this.blinkStart = -1;
      if (this.blinkQueue > 0) {
        this.blinkQueue--;
        this.nextBlink = t + 0.09;
      } else {
        this.nextBlink = t + s.blinkMin + Math.random() * Math.max(0, s.blinkMax - s.blinkMin);
        if (Math.random() < s.doubleBlink) this.blinkQueue = 1;
      }
      open = 1;
    }
    return Math.max(0, open);
  }

  update(dt) {
    const s = this.s;
    this.time += dt;
    for (const k of SHAPE_KEYS) {
      this.springs[k].freq = s.transitionHz;
      this.springs[k].step(dt);
    }
    for (const c of this.colour) {
      c.freq = s.transitionHz;
      c.step(dt);
    }

    // The gaze moves now and then, a small quick move held for a while.
    if (this.time >= this.nextGaze) {
      const back = Math.random() < 0.45;
      this.gazeX.target = back ? 0 : (Math.random() * 2 - 1) * s.gazeDots;
      this.gazeY.target = back ? 0 : (Math.random() * 2 - 1) * s.gazeDots * 0.5;
      this.nextGaze = this.time + 1.2 + Math.random() * 3.0;
    }
    this.gazeX.step(dt);
    this.gazeY.step(dt);

    const p = this.params;
    for (const k of SHAPE_KEYS) p[k] = this.springs[k].x;
    p.open = this.blinkOpenness();
    p.gazeX = this.gazeX.x;
    p.gazeY = this.gazeY.x;

    // Breathing: the dots rise and fall a little with the breath.
    const breathPhase = (this.time / s.breathSeconds) * p.breathRate * Math.PI * 2;
    p.breath = Math.sin(breathPhase);
    p.brightness = 1 + 0.06 * p.breath;
    this.out.setRGB(this.colour[0].x, this.colour[1].x, this.colour[2].x);
    return p;
  }
}
