// Every value the tuning panel can change, with its starting value. The panel keeps changes in the browser
// (localStorage), and "Copy values" gives them as JSON to settle in the findings.
export const DEFAULTS = {
  // Renderer: 'WebGPU' or 'WebGL'; empty until the first visit picks the better one for this browser.
  renderer: '',

  // The view
  background: 'Black',
  backgroundLevel: 1.0,

  // Feeling
  feeling: 'neutral',
  strength: 1.0,
  transitionHz: 1.6,
  // A feeling holds, then fades slowly to rest, where it leaves a share of itself. Here it stays until the next
  // one unless "Fade to rest" is on, so a pose can be looked at.
  fadeToRest: false,
  holdSeconds: 8,
  fadeHz: 0.2,
  restShare: 0.35,
  doing: 'idle',
  watchMouse: true,
  autoDemo: true,
  demoSeconds: 4.0,

  // What a feeling changes besides the shape, and how much of each shows: 1 is the pose's own, 0 none of it.
  feelColour: 1.0,
  feelGlow: 1.0,
  feelHead: 1.0,
  feelBounce: 1.0,
  feelBreath: 1.0,
  // A feeling's colour and glow where the panel changed them: { sad: { colour: '#5aa7ff', glow: 0.7 } }.
  feelingEdits: {},

  // Detail inside the shapes: brows, the pupil, the open mouth
  browTop: 0.0,
  browTilt: 0.0,
  browArch: 0.0,
  browBand: 0.0,
  browThick: 1.2,
  pupil: true,
  pupilLevel: 0.35,
  pupilSize: 1.7,
  pupilSquare: 0.0,
  pupilShare: 0.8,
  pupilReach: 1.6,
  mouthInside: true,
  mouthLevel: 0.25,
  lipThick: 1.0,
  mouthOpenTry: 0.0,

  // Life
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

  // Dots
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

  // Headphone lights
  ringsOn: true,
  ringFadeSeconds: 0.9,
  ringIntensity: 3.0,
  ringColour: '#19d9ff',
  ringPulse: 0.12,
  // At rest the screen, the strip and the ears keep this share of their light; thinking or speaking, all of it.
  restScreen: 0.4,
  restEars: 0.3,
  restFadeSeconds: 1.2,

  // Top strip
  stripText: 'I am Hiro',
  stripFont: 'Dot font',
  stripRows: 9,
  stripMotion: 'Still',
  stripSpeed: 1.0,
  stripColour: '#2fd8ff',
  stripGlow: 2.2,
  stripDotSize: 0.82,
  stripSubGrid: 0.0,

  // Light and look
  toneMapping: 'ACES',
  exposure: 1.0,
  envIntensity: 1.0,
  keyLight: 1.6,
  screenLight: 1.4,
  bloomStrength: 0.2,
  bloomRadius: 0.3,
  bloomThreshold: 1.0,
  renderScale: 1.0,

  // Camera
  lensFov: 13,

  // Materials
  segmentRoughness: 0.28,
  segmentMetal: 0.2,
  segmentCoat: 1.0,
  glassReflection: 0.6,
};

const KEY = 'hiro-face-proof-settings';
const VERSION = 2;

// Only the values that differ from the defaults are kept, so a value never touched follows a default that changes.
export function loadSettings() {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) || '{}');
    if (saved._v !== VERSION) {
      // The first format kept every value: one equal to its default of that time was never chosen.
      const before = { ...DEFAULTS, bloomStrength: 0.55 };
      for (const k of Object.keys(saved)) if (saved[k] === before[k]) delete saved[k];
    }
    delete saved._v;
    for (const k of Object.keys(saved)) if (!(k in DEFAULTS)) delete saved[k]; // a setting the page no longer has
    // The feelings' own colours and glows are a list of their own: never the defaults' list itself.
    return { ...DEFAULTS, ...saved, feelingEdits: { ...saved.feelingEdits } };
  } catch {
    return { ...DEFAULTS, feelingEdits: {} };
  }
}

export function saveSettings(s) {
  const changed = { _v: VERSION };
  for (const k of Object.keys(s)) {
    const differs = k === 'feelingEdits' ? Object.keys(s[k]).length > 0 : s[k] !== DEFAULTS[k];
    if (differs) changed[k] = s[k];
  }
  localStorage.setItem(KEY, JSON.stringify(changed));
}

export function clearSettings() {
  localStorage.removeItem(KEY);
}
