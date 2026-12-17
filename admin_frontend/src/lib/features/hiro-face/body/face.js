// @ts-nocheck -- mockup (Hiro Row 1 - Body, phase 2): the proof's face.js, with the design's layers added:
// the feeling (an expression by its strength, held, then faded to rest), what Hiro is doing on top of it, and idle
// life. Phase 4A: the expression is the general one (expression.js), each with its versions in expressions.json; the
// face shows the version Hiro uses.
import * as THREE from 'three';
import { Spring } from './spring.js';
import EXPRESSIONS from './expressions.json';
import { NUMBER_KEYS, atStrength, bothSides, expressionsOf, valuesOf } from './expression.js';
import { actionFrame, actionPlan } from './actions.js';

export const FEELINGS = expressionsOf(EXPRESSIONS).map((e) => e.name);

// What Hiro is doing changes how the face behaves on top of the feeling: offsets added to the expression.
const DOING = {
  idle: {},
  listening: bothSides({ eyeH: 0.5, eyeW: 0.25, eyeY: 0.3, headPitch: 1.6, glow: 0.12 }),
  thinking: bothSides({ lidTop: 0.16, eyeH: -0.4, cornerOut: -1.3, cornerUp: -1.1, headRoll: 3.5, headPitch: -1.2 }),
  speaking: { glow: 0.1, bounce: 0.25 },
};
const DOING_KEYS = [...new Set(Object.values(DOING).flatMap((d) => Object.keys(d)))];

// How it takes being carried around (mockup): offsets added on top, for the trip and a moment after.
const REACT = {
  surprised: bothSides({ eyeH: 1.6, eyeW: 0.6, eyeY: 0.4, lidTop: -0.1, cornerOut: -2.4, cornerUp: -1.4, mouthThick: 1.6, mouthOpen: 1, headPitch: -2 }),
  dizzy: bothSides({ lidTop: 0.22, eyeH: -0.5, cornerUp: -1.8, cornerOut: -0.8, mouthTaper: 0.3 }),
};
const REACT_KEYS = [...new Set(Object.values(REACT).flatMap((d) => Object.keys(d)))];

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

export class Face {
  constructor(settings, seed = 1) {
    this.s = settings;
    this.rand = seeded(seed);
    // Neutral: what strength blends from, and where the face starts.
    this.base = valuesOf(EXPRESSIONS, 'neutral') ?? atStrength({}, 0);
    const n = this.base;
    this.springs = Object.fromEntries(NUMBER_KEYS.map((k) => [k, new Spring(n[k], n.arriveHz)]));
    this.doingSprings = Object.fromEntries(DOING_KEYS.map((k) => [k, new Spring(0, 2.2)]));
    this.reactSprings = Object.fromEntries(REACT_KEYS.map((k) => [k, new Spring(0, 4, 0.7)]));
    this.reacting = null;
    this.reactUntil = Infinity;
    // Where the mouse is (in the gaze's units), and where it was when the face last took notice of it.
    this.pointer = null;
    this.noticed = null;
    this.carriedUntil = -1;
    // Looking at the mouse, it turns its head a little too, and its eyes cross for something right between them.
    this.turnX = new Spring(0, 1.6, 0.9);
    this.turnY = new Spring(0, 1.6, 0.9);
    this.cross = new Spring(0, 6, 0.8);
    this.lookingAtMouse = false;
    this.nextTrack = 0;
    this.colour = rgbSprings(n.colour);
    this.earColour = rgbSprings(n.earColour);
    this.gazeX = new Spring(0, 6, 0.9);
    this.gazeY = new Spring(0, 6, 0.9);
    this.mouthOpen = new Spring(0, 9, 0.8);
    // The mouth's shape while it speaks: -1 wide ("e", "i"), 1 round ("o", "u").
    this.mouthRound = new Spring(0, 8, 0.9);
    // What it says: the beats of the words being shown, and how loud the voice is now when there is one.
    this.track = null;
    this.voiceLevel = null;
    this.nextGaze = 1.5;
    this.nextSyllable = 0;
    this.blinkStart = -1;
    this.nextBlink = 1.2;
    this.blinkQueue = 0;
    this.breathPhase = 0;
    this.time = 0;
    this.feeling = 'neutral';
    this.target = n;
    this.until = Infinity;
    // What the face rests at once a feeling has faded: neutral, keeping a trace of the last reply's feeling, so a
    // concerned reply doesn't fade to a smile.
    this.rest = n;
    this.fading = false;
    this.doing = 'idle';
    this.params = {};
    this.out = new THREE.Color();
    this.ears = new THREE.Color();
    // Set when a feeling arrives: the head's jolt reads it once.
    this.arrived = null;
    // An action (a laugh, turning off), played over everything else until it ends: its values, its timeline, when it
    // started, and the share of its mouth kept (less over words being said).
    this.action = null;
  }

  /** An action, played over everything until it ends: its values (actions.js, with its kind) at a strength.
   *  `mouth`: the share of a laugh's mouth kept (1; less while words are said over it). Returns its length (s). */
  act(values, strength = 1, { mouth = 1 } = {}) {
    const plan = actionPlan(values, strength, this.rand);
    this.action = { values, plan, start: this.time, mouth };
    // No blink while the eyes are squeezed; one as it ends.
    this.blinkStart = -1;
    this.nextBlink = this.time + plan.end + 0.1;
    return plan.end;
  }

  // A feeling moves in, holds for its time, then fades to rest. The hold given wins over the expression's own (the
  // page holds a feeling while its words are said).
  setExpression(name, strength = 1, holdSeconds) {
    const values = valuesOf(EXPRESSIONS, name);
    const known = values ? name : 'neutral';
    const v = values ?? this.base;
    const before = this.feeling;
    this.show(v, Math.max(0, Math.min(1, strength)), { hold: known === 'neutral' ? Infinity : (holdSeconds ?? v.hold), jolt: before !== known });
    this.feeling = known;
  }

  /** Shows these values (a full expression) at a strength: what the expression editor shows while it is changed.
   *  `base` is neutral's values when neutral itself is the one being changed. */
  show(values, strength, { hold = Infinity, jolt = true, base = null } = {}) {
    if (base) this.base = base;
    const v = atStrength(values, strength, this.base);
    this.target = v;
    this.fading = false;
    this.until = this.time + hold;
    this.rest = atStrength(values, strength * v.restShare, this.base);
    for (const k of NUMBER_KEYS) this.springs[k].target = v[k];
    setRgb(this.colour, v.colour);
    setRgb(this.earColour, v.earColour);
    if (jolt) {
      this.arrived = { pitch: v.joltPitch, roll: v.joltRoll };
      if (this.time > 0.5) this.blink(0.05);
    }
  }

  /** The mouth's beats for the words being said now ({ at, dur, open, round, shut }, seconds from now); null when
   *  none. */
  say(beats) {
    this.track = beats?.length ? { beats, start: this.time, i: 0 } : null;
  }

  /** How loud the voice is now (a function giving 0 to 1, or null when it can't be heard); null when there is none. */
  setVoice(level) {
    this.voiceLevel = level;
  }

  /** The beat being said now, or null between beats. */
  beatNow() {
    const tr = this.track;
    if (!tr) return null;
    const t = this.time - tr.start;
    while (tr.i < tr.beats.length && t >= tr.beats[tr.i].at + tr.beats[tr.i].dur) tr.i++;
    const b = tr.beats[tr.i];
    return b && t >= b.at ? { ...b, u: (t - b.at) / b.dur } : null;
  }

  setDoing(doing) {
    if (!DOING[doing] || doing === this.doing) return;
    this.doing = doing;
    for (const k of DOING_KEYS) this.doingSprings[k].target = DOING[doing][k] ?? 0;
    this.nextGaze = this.time; // look somewhere that fits at once
  }

  /** A reaction on top of the face (surprised, dizzy), for some seconds or until the next; null ends it. */
  react(name, seconds = Infinity) {
    const r = REACT[name] ? name : null;
    this.reacting = r;
    this.reactUntil = r ? this.time + seconds : Infinity;
    for (const k of REACT_KEYS) this.reactSprings[k].target = r ? (REACT[r][k] ?? 0) : 0;
  }

  /** The mouse, from the face's centre in face widths (x right, y down); null when it has left. */
  look(x, y) {
    this.pointer = x === null || y === null ? null : { x, y };
    if (!this.pointer) return;
    // A far move it hasn't seen: it notices after a moment, not at once. (Near, it watches all the time.)
    const n = this.noticed;
    const moved = !n || Math.hypot(this.pointer.x - n.x, this.pointer.y - n.y) > 0.4;
    if (moved && this.nextGaze - this.time > 0.9 && this.doing !== 'thinking') {
      this.nextGaze = this.time + 0.25 + this.rand() * 0.7;
    }
  }

  /** Where its eyes go to look at the mouse (dots), and its head turn (degrees). */
  aimAt(ptr, reach = 1) {
    this.gazeX.target = Math.max(-2.6, Math.min(2.6, ptr.x * 3.2)) * reach;
    this.gazeY.target = Math.max(-1.8, Math.min(1.8, -ptr.y * 3.2)) * reach;
    this.turnX.target = Math.max(-1, Math.min(1, ptr.x)) * 7;
    this.turnY.target = Math.max(-1, Math.min(1, ptr.y)) * 3.5;
  }

  /** How close the mouse is: 'inside' the head, 'near' it, 'far', or null (gone, or not now). */
  attention() {
    const ptr = this.pointer;
    if (!ptr || this.doing === 'thinking' || this.reacting || this.time < this.carriedUntil) return null;
    if (Math.abs(ptr.x) < 0.42 && Math.abs(ptr.y) < 0.36) return 'inside';
    return Math.hypot(ptr.x, ptr.y) < 1.1 ? 'near' : 'far';
  }

  /** While carried: looks where it is going. */
  lookToward(x, y) {
    this.gazeX.target = x;
    this.gazeY.target = y;
    this.carriedUntil = this.time + 0.3;
  }

  blink(delay = 0) {
    this.nextBlink = this.time + delay;
  }

  blinkOpenness(p) {
    const s = this.s;
    const t = this.time;
    if (this.blinkStart < 0 && t >= this.nextBlink) this.blinkStart = t;
    if (this.blinkStart < 0) return 1;
    // The expression's blinks: how fast one is, and how often they come (none at 0).
    const dur = s.blinkMs / 1000 / Math.max(0.2, p.blinkSpeed);
    const close = dur * 0.32;
    const hold = dur * 0.12;
    const u = t - this.blinkStart;
    let open;
    if (u < close) open = 1 - (u / close) ** 2;
    else if (u < close + hold) open = 0;
    else if (u < dur) {
      const k = (u - close - hold) / (dur - close - hold);
      open = 1 - (1 - k) ** 3;
    } else {
      this.blinkStart = -1;
      if (this.blinkQueue > 0) {
        this.blinkQueue--;
        this.nextBlink = t + 0.09;
      } else {
        // Thinking blinks less; listening a little more.
        const rate = (this.doing === 'thinking' ? 1 / 1.6 : this.doing === 'listening' ? 1.25 : 1) * p.blinkRate;
        this.nextBlink = rate <= 0.01 ? Infinity : t + (s.blinkMin + this.rand() * Math.max(0, s.blinkMax - s.blinkMin)) / rate;
        if (this.rand() < s.doubleBlink) this.blinkQueue = 1;
      }
      open = 1;
    }
    return Math.max(0, open);
  }

  glance(p) {
    const s = this.s;
    const r = this.rand;
    // Aware of the mouse far away: often looks at it, a quick look with a turn of the head, but doesn't stare.
    this.lookingAtMouse = false;
    this.turnX.target = 0;
    this.turnY.target = 0;
    const towardMouse = this.doing === 'listening' || this.doing === 'speaking' ? 0.75 : 0.6;
    if (this.attention() === 'far' && r() < towardMouse) {
      this.noticed = { ...this.pointer };
      this.lookingAtMouse = true;
      this.aimAt(this.pointer);
      return 1.0 + r() * 1.8;
    }
    // The expression's own look (where it looks, how much it glances around, how fast).
    const pace = Math.max(0.3, p.glanceSpeed);
    if (this.doing === 'thinking') {
      // Looks up and to one side while it thinks, now and then the other side.
      const side = r() < 0.5 ? -1 : 1;
      this.gazeX.target = p.lookX + side * (1.2 + r() * 0.6);
      this.gazeY.target = p.lookY + 1.0 + r() * 0.5;
      return (1.8 + r() * 2.2) / pace;
    }
    const reach = s.gazeDots * p.glances;
    if (this.doing === 'listening' || this.doing === 'speaking') {
      // Looks at the person, with small moves.
      this.gazeX.target = p.lookX + (r() * 2 - 1) * reach * 0.3;
      this.gazeY.target = p.lookY + (r() * 2 - 1) * reach * 0.15;
      return (1.5 + r() * 2.5) / pace;
    }
    const back = r() < 0.45 || reach < 0.01;
    this.gazeX.target = p.lookX + (back ? 0 : (r() * 2 - 1) * reach);
    this.gazeY.target = p.lookY + (back ? 0 : (r() * 2 - 1) * reach * 0.5);
    return (1.2 + r() * 3.0) / pace / Math.max(0.5, Math.sqrt(p.glances || 0.25));
  }

  // Advances everything that moves by dt (handed in: the face never reads the clock).
  update(dt) {
    const s = this.s;
    this.time += dt;

    if (this.time >= this.until) {
      this.until = Infinity;
      this.fading = true;
      for (const k of NUMBER_KEYS) this.springs[k].target = this.rest[k];
      setRgb(this.colour, this.rest.colour);
      setRgb(this.earColour, this.rest.earColour);
      // At rest it is neutral again, whatever trace it keeps: the next feeling, even the same one, moves it.
      this.feeling = 'neutral';
    }
    const hz = this.fading ? this.target.fadeHz : this.target.arriveHz;
    for (const k of NUMBER_KEYS) {
      this.springs[k].freq = hz;
      this.springs[k].step(dt);
    }
    for (const c of [...this.colour, ...this.earColour]) {
      c.freq = hz;
      c.step(dt);
    }
    for (const k of DOING_KEYS) this.doingSprings[k].step(dt);
    if (this.time >= this.reactUntil) this.react(null);
    for (const k of REACT_KEYS) this.reactSprings[k].step(dt);

    const p = this.params;
    for (const k of NUMBER_KEYS) p[k] = this.springs[k].x + (this.doingSprings[k]?.x ?? 0) + (this.reactSprings[k]?.x ?? 0);
    // An action plays over the rest: what it does this frame (nothing once it ends).
    const hap = this.action;
    const h = hap ? actionFrame(hap.values, hap.plan, this.time - hap.start) : null;
    if (hap && !h) this.action = null;
    if (h) {
      for (const [k, x] of Object.entries(h.values ?? {})) p[k] += k.startsWith('corner') || k === 'lipBottomDown' ? x * hap.mouth : x;
      for (const [k, [x, w]] of Object.entries(h.toward ?? {})) p[k] += (x - p[k]) * w;
      if (h.drop) p.headDrop += h.drop;
    }

    if (this.reacting === 'dizzy') {
      // Dizzy: the eyes roll round and round.
      this.gazeX.target = Math.cos(this.time * 7) * 1.2;
      this.gazeY.target = Math.sin(this.time * 7) * 0.7;
      this.nextGaze = this.time + 0.4;
    } else if (this.time < this.carriedUntil) {
      this.nextGaze = Math.max(this.nextGaze, this.time + 0.4);
    } else {
      const near = this.attention();
      if (near === 'inside' || near === 'near') {
        // Close to it: it watches the mouse all the time; the closer, the quicker it follows.
        this.lookingAtMouse = true;
        this.noticed = { ...this.pointer };
        if (near === 'inside' || this.time >= this.nextTrack) {
          this.aimAt(this.pointer);
          this.nextTrack = this.time + 0.1 + this.rand() * 0.15;
        }
        this.nextGaze = this.time + 0.5 + this.rand() * 0.6;
      } else if (this.time >= this.nextGaze) this.nextGaze = this.time + this.glance(p);
    }
    // Right between its eyes: they cross toward it, more the nearer the middle.
    const ptr = this.pointer;
    const between = this.attention() === 'inside' && Math.abs(ptr.x) < 0.13 && Math.abs(ptr.y + 0.04) < 0.16;
    this.cross.target = between ? 2.0 * (1 - Math.abs(ptr.x) / 0.13) : 0;
    // A look at the mouse is quicker than wandering eyes, so the two read apart; closer is quicker still.
    const watch = this.attention();
    const quick = !this.lookingAtMouse ? 3.5 * Math.max(0.3, p.glanceSpeed) : watch === 'inside' ? 14 : watch === 'near' ? 10 : 8;
    this.gazeX.freq = quick;
    this.gazeY.freq = quick;
    this.gazeX.step(dt);
    this.gazeY.step(dt);
    this.turnX.step(dt);
    this.turnY.step(dt);
    this.cross.step(dt);

    // Speaking the words being shown: with a voice, the mouth opens as loud as it is; without, it opens once per
    // syllable. The syllable gives the mouth its shape either way.
    const voice = this.doing === 'speaking' ? (this.voiceLevel?.() ?? null) : null;
    const beat = this.doing === 'speaking' ? this.beatNow() : null;
    if (beat) this.mouthRound.target = beat.round;
    else if (voice === null) this.mouthRound.target = 0;
    if (voice !== null) {
      this.mouthOpen.target = voice;
    } else if (this.doing === 'speaking' && this.track) {
      // A syllable opens from lips a little apart, one after "m", "b" or "p" from shut; between words they close.
      const base = beat?.shut ? 0 : 0.25;
      this.mouthOpen.target = beat ? beat.open * (base + (1 - base) * Math.sin(Math.PI * beat.u)) : 0;
    } else if (this.doing === 'speaking' && h && hap.mouth >= 1) {
      // An action before its words: the mouth is the action's.
      this.mouthOpen.target = 0;
    } else if (this.doing === 'speaking') {
      // Speaking with no words to follow (an old clip played again): syllables at random, with short pauses.
      if (this.time >= this.nextSyllable) {
        const pause = this.rand() < 0.12;
        this.mouthOpen.target = pause ? 0 : 0.3 + this.rand() * 0.7;
        this.nextSyllable = this.time + (pause ? 0.25 + this.rand() * 0.3 : 0.08 + this.rand() * 0.12);
      }
    } else {
      this.mouthOpen.target = 0;
    }
    this.mouthOpen.step(dt);
    this.mouthRound.step(dt);
    const open = Math.max(0, this.mouthOpen.x);
    const round = this.mouthRound.x;

    // Round is narrower and taller; wide is wider and flatter. An open mouth shows its inside.
    p.mouthThick += open * (2.6 + 0.8 * round);
    p.cornerOut_L += open * (0.7 - 1.6 * round);
    p.cornerOut_R += open * (0.7 - 1.6 * round);
    p.mouthY -= open * 0.5;
    p.cornerUp_L *= 1 - 0.5 * open;
    p.cornerUp_R *= 1 - 0.5 * open;
    p.mouthOpen = Math.min(1, p.mouthOpen + open);
    // The action's own: a laugh's mouth opens on each beat, over whatever the words do; its head moves past the
    // springs; its light flashes; a power action redraws the whole screen and dims the ears and the strip.
    p.actionPitch = h?.pitch ?? 0;
    p.actionRoll = h?.roll ?? 0;
    p.power = h?.screen ?? null;
    p.earsShare = h?.earsShare ?? 1;
    p.stripShare = h?.stripShare ?? 1;
    if (h) {
      const laugh = (h.mouth ?? 0) * hap.mouth;
      p.mouthOpen = Math.min(1, p.mouthOpen + laugh);
      p.mouthThick += laugh * 2.4;
      p.mouthY -= laugh * 0.4;
      p.glow += h.glow ?? 0;
      p.ears += h.ears ?? 0;
    }
    p.open = this.blinkOpenness(p);
    p.gazeX = this.gazeX.x;
    p.gazeY = this.gazeY.x;
    p.turnYaw = this.turnX.x;
    p.turnPitch = this.turnY.x;
    p.cross = this.cross.x;

    this.breathPhase += (dt / s.breathSeconds) * p.breathRate * Math.PI * 2;
    p.breath = Math.sin(this.breathPhase) * p.breathDepth;
    p.brightness = 1 + 0.06 * p.breath;
    this.out.setRGB(this.colour[0].x, this.colour[1].x, this.colour[2].x);
    this.ears.setRGB(this.earColour[0].x, this.earColour[1].x, this.earColour[2].x);
    return p;
  }
}
