// mockup (Hiro Row 1 - Body, phase 4A): Claude's expressions, each with its versions. Today's six come from phase 4's
// expressions file (phase4-expressions.json, the file Hiro's face reads, as phase 4 has it), turned into the general
// values; the others are Claude's first drafts of the list in "Hiro Row 1 - Body - Requirements", to try the general
// values on. Only the values that differ from neutral are written.
import TODAY from './phase4-expressions.json';
import { bothSides, fromToday } from './model.js';

// The groups of the requirements' list, in its order.
export const FAMILIES = ['At rest', 'Bright', 'Warm', 'Curious', 'Unsure', 'Uneasy', 'Low', 'Firm'];

// Where each of today's expressions stands now in Hiro.
const TODAY_FAMILY = { neutral: 'At rest', happy: 'Bright', concerned: 'Uneasy', surprised: 'Curious', sad: 'Low', curious: 'Curious' };
const IN_HIRO = new Set(['neutral', 'happy', 'concerned']);

// Claude's first drafts. Keys without _L or _R set both sides.
const NEW = {
  calm: ['At rest', { lidTop: 0.22, lowLid: 0.08, eyeH: 4.6, cornerUp: 1.0, cornerOut: 4.2, glow: 0.9, colour: '#FFA82A', headPitch: -1, breathRate: 0.75, breathDepth: 1.3, glances: 0.5, blinkRate: 0.8, ears: 0.7 }],
  excited: ['Bright', { eyeH: 6.4, eyeW: 6.0, eyeY: 2.6, roundTop: 3, roundBottom: 3, pupilSize: 2.2, cornerOut: 6.0, cornerUp: 3.2, lipBottomDown: 2.2, mouthOpen: 1, mouthThick: 2.6, colour: '#FFD43A', glow: 1.45, pulse: 0.35, pulseSpeed: 2.2, bounce: 1.4, moveSpeed: 1.5, headPitch: 3, joltPitch: 3.5, blinkRate: 1.3, glanceSpeed: 1.8, breathRate: 1.5, ears: 1.6, arriveHz: 3 }],
  amused: ['Bright', { lidTop: 0.1, lowLid: 0.35, lowBend: 0.7, mouthX: 0.6, cornerUp_L: 1.6, cornerUp_R: 3.4, cornerOut_R: 5.4, mouthThick: 2.4, headRoll: -4, sway: 0.6, bounce: 0.5, moveSpeed: 1.8, colour: '#FFC233', glow: 1.2, joltRoll: -1.5 }],
  playful: ['Bright', { eyeW_L: 5.6, eyeH_L: 5.6, lidTop_R: 0.25, lowLid_R: 0.55, lowBend_R: 0.8, mouthX: -0.5, cornerUp: 2.6, lipBottomDown: 1.0, mouthOpen: 0.6, headRoll: 7, sway: 0.8, moveSpeed: 1.3, colour: '#FFB84A', glow: 1.2, glances: 1.4, joltRoll: 2 }],
  proud: ['Bright', { lidTop: 0.2, lowLid: 0.25, lowBend: 0.5, band: 0.4, cornerUp: 2.4, cornerOut: 5, mouthThick: 2.0, headPitch: 6, nodKeep: 0.3, moveSpeed: 0.6, glow: 1.25, colour: '#FFC02A', joltPitch: 2 }],
  grateful: ['Bright', { lowLid: 0.3, lowBend: 0.6, lidTilt: 0.25, cornerUp: 2.4, headPitch: -3, nodKeep: 0.6, moveSpeed: 0.7, colour: '#FFB347', glow: 1.15, joltPitch: -1.5 }],
  approving: ['Bright', { lidTop: 0.12, cornerUp: 2.0, cornerOut: 4.8, nodKeep: 1.2, colour: '#FFC02A', glow: 1.1, joltPitch: -1.5 }],
  affectionate: ['Warm', { lowLid: 0.4, lowBend: 0.8, lidTilt: 0.2, pupilSize: 2.3, blush: 1, heart: 0.8, cornerUp: 2.6, cornerOut: 4.4, mouthThick: 2.0, headRoll: -6, sway: 0.4, moveSpeed: 0.6, colour: '#FF9A4A', glow: 1.2, pulse: 0.2, pulseSpeed: 0.8 }],
  empathetic: ['Warm', { lidTilt: 0.5, lidTop: 0.12, eyeH: 4.8, cornerUp: 0.6, cornerOut: 4.0, headRoll: 5, headPitch: -2, nodKeep: 0.3, moveSpeed: 0.6, colour: '#FFA048', glow: 0.9, glances: 0.4, breathRate: 0.8 }],
  hopeful: ['Warm', { lidTilt: 0.35, eyeY: 2.4, lookY: 1.2, pupilY: 0.6, cornerUp: 1.6, cornerOut: 4, headPitch: 4, colour: '#FFC24A', glow: 1.1, glances: 0.5 }],
  interested: ['Curious', { eyeH: 5.6, pupilSize: 2.1, lidArch: 0.3, cornerOut: 3.4, cornerUp: 0.9, headPitch: 1, headYaw: -4, colour: '#C8E070', glow: 1.1, glances: 0.4, blinkRate: 0.7 }],
  impressed: ['Curious', { eyeH: 6.3, eyeW: 5.8, lidArch: 0.5, band: 0.3, cornerOut: 3.0, cornerUp: -0.2, lipTopUp: 1.0, lipBottomDown: 2.2, mouthOpen: 1, mouthTaper: 0, headPitch: 4, joltPitch: 2.5, nodKeep: 0.4, colour: '#FFE45A', glow: 1.35 }],
  confused: ['Unsure', { eyeH_L: 4.4, lidTop_L: 0.25, lidTilt_L: -0.4, eyeH_R: 6.0, lidArch_R: 0.6, mouthThick: 1.8, mouthTaper: 0.1, wave: 0.8, waves: 2.5, cornerUp_L: -0.6, cornerUp_R: 0.8, headRoll: 9, headYaw: 4, lookX: 1.2, lookY: 1.0, question: 1, colour: '#B9A6FF', glow: 0.95, glances: 1.5, glanceSpeed: 0.7, joltRoll: 3 }],
  doubtful: ['Unsure', { lidTop_L: 0.38, lidTilt_L: -0.3, lidTop_R: 0.1, lidArch_R: 0.4, lowLid: 0.15, mouthX: 1.2, cornerUp_L: -0.8, cornerUp_R: 0.6, cornerOut_L: 3.0, cornerOut_R: 3.8, mouthThick: 1.8, headRoll: -4, headPitch: -2, shake: 0.35, moveSpeed: 0.5, lookX: -1.5, colour: '#E0B070', glow: 0.85 }],
  embarrassed: ['Unsure', { eyeH: 4.4, lowLid: 0.3, lowBend: 0.5, lidTilt: 0.3, lookX: -2, lookY: -1.2, blush: 1, sweat: 0.6, wave: 0.7, waves: 3, cornerOut: 3.2, cornerUp: 0.4, mouthThick: 1.7, headDrop: 0.5, headPitch: -5, headRoll: 5, colour: '#FF8C6A', glow: 0.9, glances: 0.6 }],
  sorry: ['Uneasy', { lidTilt: 0.8, lidTop: 0.25, eyeH: 4.2, eyeY: 0.6, lookY: -1.2, pupilY: -0.6, cornerUp: -1.6, cornerOut: 3.4, mouthThick: 1.7, wave: 0.3, headPitch: -7, headDrop: 0.3, headRoll: 3, colour: '#FF9A5A', glow: 0.75, breathRate: 0.7, blinkRate: 1.4, joltPitch: -2 }],
  disappointed: ['Low', { lidTop: 0.4, lidTilt: 0.2, eyeH: 4.0, eyeY: 0.4, lookY: -0.8, cornerUp: -2.0, cornerOut: 4.4, mouthThick: 1.6, mouthTaper: 0.5, headPitch: -5, headRoll: -2, shake: 0.15, moveSpeed: 0.6, colour: '#8AA8D8', glow: 0.75, breathRate: 0.7, breathDepth: 1.6 }],
  tired: ['Low', { lidTop: 0.55, lowLid: 0.1, eyeH: 4.4, eyeY: 0.6, blinkRate: 0.6, blinkSpeed: 0.45, cornerUp: 0, cornerOut: 3.6, mouthThick: 1.6, headPitch: -6, headRoll: 4, headDrop: 0.4, sway: 0.4, moveSpeed: 0.4, zzz: 1, glow: 0.6, colour: '#C89A50', breathRate: 0.55, breathDepth: 1.8, glances: 0.3, arriveHz: 0.6, ears: 0.5 }],
  bored: ['Low', { lidTop: 0.45, lowLid: 0.05, lookX: 2, lookY: 0.5, cornerOut: 4, cornerUp: -0.3, mouthThick: 1.6, mouthX: 1.0, headRoll: -7, headPitch: -2, glances: 0.4, glanceSpeed: 0.4, blinkRate: 0.7, glow: 0.7, colour: '#B8A070', breathRate: 0.6, breathDepth: 1.5 }],
  disagreeing: ['Firm', { lidTilt: -0.35, lidTop: 0.2, cornerUp: -0.9, mouthThick: 1.9, cornerOut: 3.6, shake: 1.0, moveSpeed: 1.2, headPitch: -1, colour: '#FF7A3A' }],
  annoyed: ['Firm', { lidTilt: -0.6, lidTop: 0.3, lowLid: 0.15, eyeH: 4.4, band: 0.6, cornerUp: -1.0, cornerOut: 3.8, wave: 0.3, mouthThick: 1.8, mouthTaper: 0.1, anger: 1, headPitch: -2, headRoll: -2, colour: '#FF5A2A', glow: 1.1, flicker: 0.25, tremble: 0.15 }],
  determined: ['Firm', { lidTilt: -0.5, lidTop: 0.22, lowLid: 0.18, band: 0.5, pupilSize: 1.4, cornerUp: -0.3, cornerOut: 4.2, mouthThick: 2.6, mouthTaper: 0.05, headPitch: -4, joltPitch: -2, nodKeep: 0.2, colour: '#FF8A1C', glow: 1.3, pulse: 0.15, breathRate: 1.2 }],
  scared: ['Uneasy', { eyeH: 6.8, eyeW: 5.8, lidTilt: 0.5, lidArch: 0.3, pupilSize: 1.0, pupilLevel: 0.2, wave: 1.1, waves: 4, cornerUp: -1.4, cornerOut: 4.6, lipTopUp: 0.4, lipBottomDown: 1.4, mouthOpen: 1, mouthThick: 1.8, headPitch: -5, headDrop: 0.3, tremble: 1.0, moveSpeed: 1.4, joltPitch: -4, glances: 2.6, glanceSpeed: 3, blinkRate: 1.8, sweat: 1, colour: '#D8E8FF', glow: 0.9, flicker: 0.4, breathRate: 2.2, breathDepth: 1.4, arriveHz: 4 }],
};

const at = '2026-12-15T22:00:00';

function claudeVersion(name, values) {
  return { id: `${name}:claude-1`, label: 'Claude 1', by: 'Claude', at, values };
}

/** Every expression Claude made: { name, family, where, versions }. `where`: in Hiro, a test pose, or new. */
export function claudeExpressions() {
  const list = [];
  const neutral = TODAY.neutral;
  for (const name of Object.keys(TODAY)) {
    if (name.startsWith('_')) continue;
    const where = IN_HIRO.has(name) ? 'In Hiro' : 'Test';
    list.push({ name, family: TODAY_FAMILY[name] ?? 'At rest', where, versions: [claudeVersion(name, fromToday(name, TODAY[name], neutral))] });
  }
  for (const [name, [family, values]] of Object.entries(NEW)) {
    list.push({ name, family, where: 'New', versions: [claudeVersion(name, bothSides(values))] });
  }
  return list;
}
