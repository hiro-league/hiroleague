// Every value the tuning panel can change, with its starting value. The panel keeps changes in the browser
// (localStorage), and "Copy values" gives them as JSON to settle in the findings.
export const DEFAULTS = {
  // Renderer: 'WebGPU' or 'WebGL'; empty until the first visit picks the better one for this browser.
  renderer: '',

  // The view
  viewSize: 1.0,
  background: 'Black',
  backgroundLevel: 1.0,

  // Feeling
  feeling: 'neutral',
  strength: 1.0,
  transitionHz: 1.6,
  autoDemo: true,
  demoSeconds: 4.0,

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
    return { ...DEFAULTS, ...saved };
  } catch {
    return { ...DEFAULTS };
  }
}

export function saveSettings(s) {
  const changed = { _v: VERSION };
  for (const k of Object.keys(s)) if (s[k] !== DEFAULTS[k]) changed[k] = s[k];
  localStorage.setItem(KEY, JSON.stringify(changed));
}

export function clearSettings() {
  localStorage.removeItem(KEY);
}
