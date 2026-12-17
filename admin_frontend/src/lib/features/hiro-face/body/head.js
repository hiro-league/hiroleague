// @ts-nocheck -- mockup (Hiro Row 1 - Body, phase 2): from the proof's head.js; the parts load from the body's folder.
// Phase 4A: the movement takes the expression's head values (turn, sink, nodding, shaking no, swaying, trembling,
// how fast it moves).
import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { Spring } from './spring.js';

// Hiro's head: the parts built in Blender, put together under a small skeleton:
//   neck (the pivot below the head) → head → every part.
// The segments, connectors and screen are fixed to the head. The headphones and the strip hang on springs,
// so they trail the head's moves a little and settle.

const DEG = Math.PI / 180;
const NECK_DROP = 3.4; // the neck pivot sits this far below the head's centre

export async function loadHead(bodyUrl) {
  const manifest = await (await fetch(bodyUrl + 'parts.json')).json();
  const loader = new GLTFLoader();
  const neck = new THREE.Group();
  neck.name = 'neck';
  neck.position.y = -NECK_DROP;
  const head = new THREE.Group();
  head.name = 'head';
  head.position.y = NECK_DROP;
  neck.add(head);

  const parts = {};
  const materials = { segments: [], rings: [], glass: [], screen: null, strip: null };
  const meta = {};
  const loaded = await Promise.all(manifest.parts.map((p) => loader.loadAsync(bodyUrl + p.file)));
  manifest.parts.forEach((p, i) => {
    const root = loaded[i].scene;
    root.name = p.file.replace('.glb', '');
    head.add(root);
    parts[root.name] = root.children.find((c) => c.name === root.name) ?? root;
    if (p.display_width) meta[p.kind] = { w: p.display_width, h: p.display_height };
    root.traverse((o) => {
      if (!o.isMesh) return;
      const m = o.material;
      if (m.name.startsWith('segment_')) materials.segments.push(m);
      if (m.name === 'ring_light') materials.rings.push(m);
      if (m.name === 'screen_display') materials.screen = o;
      if (m.name === 'strip_display') materials.strip = o;
      if (m.name === 'glass') materials.glass.push(o);
    });
  });
  return { neck, head, parts, materials, meta };
}

export class HeadMotion {
  constructor(rig, settings) {
    this.rig = rig;
    this.s = settings;
    this.pitch = new Spring(0, 1.2, 0.9);
    this.roll = new Spring(0, 1.2, 0.9);
    this.yaw = new Spring(0, 1.0, 0.9);
    this.lagPitch = new Spring(0, 1.8, 0.45);
    this.lagRoll = new Spring(0, 1.8, 0.45);
    // Leaning while carried: a little loose, so it overshoots as it settles.
    this.leanRoll = new Spring(0, 2.2, 0.4);
    this.leanYaw = new Spring(0, 2.2, 0.4);
    this.leanPitch = new Spring(0, 2.2, 0.4);
    this.wobbleLeft = 0;
    this.wobbleTotal = 1;
    this.wobbleStrength = 1;
    this.hanging = ['headphone_left', 'headphone_right', 'strip'].map((n) => rig.parts[n]).filter(Boolean);
    this.rest = new Map(this.hanging.map((p) => [p, p.rotation.clone()]));
    this.t = 0;
  }

  /** Leans by these angles (radians) while it is carried; 0, 0, 0 to settle. */
  lean(roll, yaw, pitch) {
    this.leanRoll.target = roll;
    this.leanYaw.target = yaw;
    this.leanPitch.target = pitch;
  }

  /** Sways from side to side for some seconds, dying away (dizzy, after being carried); strength 0 to 1. */
  wobble(seconds, strength = 1) {
    this.wobbleLeft = seconds;
    this.wobbleTotal = seconds;
    this.wobbleStrength = strength;
  }

  nudge(pitchDeg, rollDeg) {
    this.pitch.v += pitchDeg * DEG * 6;
    this.roll.v += rollDeg * DEG * 6;
  }

  update(dt, p) {
    const s = this.s;
    this.t += dt * s.headMotionSpeed;
    const t = this.t;
    const a = s.headMotionDeg * DEG;
    // Idle drift: a few slow waves that never line up, so it doesn't look like a loop.
    const idleRoll = a * (Math.sin(t * 0.37) + 0.55 * Math.sin(t * 0.83 + 1.3));
    const idlePitch = a * 0.7 * (Math.sin(t * 0.29 + 0.5) + 0.5 * Math.sin(t * 0.71 + 2.1));
    const idleYaw = a * 0.8 * Math.sin(t * 0.23 + 2.0);
    // What the expression keeps doing while it holds (the editor's general expression), at its own speed.
    this.m = (this.m ?? 0) + dt * p.moveSpeed;
    const m = this.m;
    const bounce = p.bounce * 1.6 * DEG * Math.max(0, Math.sin(m * 4.2)) ** 2;
    const nod = p.nodKeep * 2.5 * DEG * Math.sin(m * 2.4);
    const swayRoll = p.sway * 3.5 * DEG * Math.sin(m * 1.3);

    this.pitch.target = (p.headPitch + (p.turnPitch ?? 0)) * DEG + idlePitch + bounce + nod;
    this.roll.target = p.headRoll * DEG + idleRoll + swayRoll;
    this.yaw.target = idleYaw + ((p.headYaw ?? 0) + (p.turnYaw ?? 0)) * DEG;
    this.pitch.step(dt);
    this.roll.step(dt);
    this.yaw.step(dt);
    this.leanRoll.step(dt);
    this.leanYaw.step(dt);
    this.leanPitch.step(dt);
    let sway = 0;
    if (this.wobbleLeft > 0) {
      this.wobbleLeft = Math.max(0, this.wobbleLeft - dt);
      sway = 5 * DEG * this.wobbleStrength * (this.wobbleLeft / this.wobbleTotal) * Math.sin(this.wobbleLeft * 11);
    }
    // Shaking no and trembling are quicker than the springs follow: added after them.
    const shake = p.shake * 6 * DEG * Math.sin(m * 5.5);
    const tremble = p.tremble * 0.7 * DEG;
    const shiver = (k) => Math.sin(m * 41 + k) * 0.6 + Math.sin(m * 67 + 2 * k) * 0.4;

    // An action (a laugh's bounces, nodding down as it turns off) moves past the springs too.
    const hp = (p.actionPitch ?? 0) * DEG;
    const hr = (p.actionRoll ?? 0) * DEG;
    this.rig.neck.rotation.set(
      this.pitch.x + this.leanPitch.x + tremble * shiver(0) + hp,
      this.yaw.x + this.leanYaw.x + shake,
      this.roll.x + this.leanRoll.x + sway + tremble * shiver(1.7) + hr
    );
    this.drop = this.drop ?? new Spring(0, 1.2, 1);
    this.drop.target = p.headDrop ?? 0;
    this.drop.step(dt);
    this.rig.head.position.y = NECK_DROP + p.breath * s.breathBob - this.drop.x * 0.6;

    this.lagPitch.target = this.pitch.x;
    this.lagRoll.target = this.roll.x;
    this.lagPitch.step(dt);
    this.lagRoll.step(dt);
    const dp = (this.lagPitch.x - this.pitch.x) * s.lagGain;
    const dr = (this.lagRoll.x - this.roll.x) * s.lagGain;
    for (const part of this.hanging) {
      const r = this.rest.get(part);
      part.rotation.set(r.x + dp, r.y, r.z + dr);
    }
  }
}
