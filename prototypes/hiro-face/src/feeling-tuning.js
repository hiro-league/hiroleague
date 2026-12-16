// What a feeling changes besides the face's shape (its colour, its glow, the head's tilt, the bounce, how fast it
// breathes), and how much of each the proof lets through. The poses the face reads (expressions.json) are rewritten
// from their own values, so the face's own code stays the same as Hiro's.
import * as THREE from 'three';
import EXPRESSIONS from './expressions.json';

// The poses as the file gives them.
const OWN = JSON.parse(JSON.stringify(EXPRESSIONS));

// Each value a feeling moves away from neutral, and the setting that says how much of that move shows.
const SHARES = { glow: 'feelGlow', headPitch: 'feelHead', headRoll: 'feelHead', bounce: 'feelBounce', breathRate: 'feelBreath' };

/** A feeling's colour and glow as the panel shows them: changed here, or the pose's own. */
export function lightOf(s, name) {
  const own = OWN[name] ?? OWN.neutral;
  const edit = s.feelingEdits[name] ?? {};
  return { colour: edit.colour ?? own.colour, glow: edit.glow ?? own.glow };
}

/** Rewrites every pose: its own values, the colour and glow changed here, and the share of each that shows. */
export function tunePoses(s) {
  const base = lightOf(s, 'neutral');
  const neutral = { ...OWN.neutral, ...base };
  Object.assign(EXPRESSIONS.neutral, base);
  for (const name of Object.keys(OWN)) {
    if (name.startsWith('_') || name === 'neutral') continue;
    const light = lightOf(s, name);
    const own = { ...OWN[name], ...light };
    const pose = EXPRESSIONS[name];
    for (const [k, share] of Object.entries(SHARES)) pose[k] = neutral[k] + (own[k] - neutral[k]) * s[share];
    // All of its colour is the colour itself; less is a mix with neutral's.
    pose.colour =
      s.feelColour >= 1
        ? light.colour
        : `#${new THREE.Color(neutral.colour).lerp(new THREE.Color(light.colour), s.feelColour).getHexString()}`;
  }
}
