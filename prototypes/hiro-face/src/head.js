import * as THREE from 'three';
import { GLTFLoader } from 'three/addons/loaders/GLTFLoader.js';
import { Spring } from './spring.js';

// Hiro's head: the parts built in Blender (public/models), put together under a small skeleton:
//   neck (the pivot below the head) → head → every part.
// The segments, connectors and screen are fixed to the head. The headphones and the strip hang on springs,
// so they trail the head's moves a little and settle.

const DEG = Math.PI / 180;
const NECK_DROP = 3.4; // the neck pivot sits this far below the head's centre

export async function loadHead() {
  const manifest = await (await fetch('/models/parts.json')).json();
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
  const loaded = await Promise.all(manifest.parts.map((p) => loader.loadAsync('/models/' + p.file)));
  manifest.parts.forEach((p, i) => {
    const root = loaded[i].scene;
    root.name = p.file.replace('.glb', '');
    head.add(root);
    // A part with a pivot (an empty in Blender) is that node: rotating it turns the part on its own pivot.
    // (getObjectByName would find the root itself, which has the same name, so look among its children.)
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
    this.bob = 0;
    // The hanging parts follow a slower, bouncier copy of the head's angles.
    this.lagPitch = new Spring(0, 1.8, 0.45);
    this.lagRoll = new Spring(0, 1.8, 0.45);
    this.hanging = ['headphone_left', 'headphone_right', 'strip'].map((n) => rig.parts[n]).filter(Boolean);
    this.rest = new Map(this.hanging.map((p) => [p, p.rotation.clone()]));
    this.t = 0;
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
    // A happy head bounces a little.
    const bounce = p.bounce * 1.6 * DEG * Math.max(0, Math.sin(this.t * 4.2)) ** 2;

    this.pitch.target = p.headPitch * DEG + idlePitch + bounce;
    this.roll.target = p.headRoll * DEG + idleRoll;
    this.yaw.target = idleYaw;
    this.pitch.step(dt);
    this.roll.step(dt);
    this.yaw.step(dt);

    const head = this.rig.neck;
    head.rotation.set(this.pitch.x, this.yaw.x, this.roll.x);
    this.rig.head.position.y = NECK_DROP + p.breath * s.breathBob;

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
