import GUI from 'lil-gui';
import { FEELINGS } from './face.js';
import { DEFAULTS, saveSettings, clearSettings } from './settings.js';
import { STRIP_FONTS, STRIP_MOTIONS } from './strip-text.js';
import { BACKGROUNDS } from './backgrounds.js';

// What each setting does, shown when the pointer rests on its row.
const TIPS = {
  renderer: 'Which drawing engine the browser uses. WebGPU is the newer one and needs an https page; WebGL runs everywhere. The page reloads when you switch.',

  viewSize: 'How much of the browser window the face takes: 1 is the whole window, smaller shows it in a box in the middle.',
  background: 'What is behind the head: plain black, or a moving picture.',
  backgroundLevel: 'How bright the background is. Lower keeps the eye on the face.',

  feeling: 'The feeling Hiro shows now.',
  strength: 'How strongly the feeling shows: 0 is the neutral face, 1 is the full feeling.',
  transitionHz: 'How fast the face moves from one feeling to the next. Higher is snappier.',
  autoDemo: 'Walk through the feelings by itself, one after the other.',
  demoSeconds: 'How long each feeling stays during the walk-through.',

  blink: 'Make Hiro blink once, now.',
  blinkMin: 'The shortest wait between two blinks, in seconds.',
  blinkMax: 'The longest wait between two blinks, in seconds.',
  blinkMs: 'How long one blink takes, closing and opening, in thousandths of a second.',
  doubleBlink: 'How often a blink is followed at once by a second one: 0 never, 1 always.',
  headMotionDeg: 'How far the head drifts by itself while idle, in degrees.',
  headMotionSpeed: 'How fast that idle drift is.',
  breathSeconds: 'How long one breath takes, in and out.',
  breathBob: 'How far the head rises and falls with each breath.',
  gazeDots: 'How far the eyes shift when Hiro looks around, in dots.',
  lagGain: 'How much the headphones and the top strip trail behind when the head moves. 0 makes them rigid.',

  columns: 'How many dots wide the face screen is. More dots give a finer face with smaller dots.',
  dotSize: 'The size of each dot inside its cell: 1 makes dots touch, smaller leaves dark gaps.',
  subGrid: 'How much each lit dot looks like a cluster of tiny LED points, some of them off. 0 is a smooth dot.',
  unlitLevel: 'How visible the dots that are off are. 0 hides them.',
  glow: 'How bright the lit dots are. Brighter dots also feed more glow around them.',
  halo: 'The soft light each lit dot spreads into the gaps around it.',
  hotCore: 'How much the brightest dots turn white-hot in the middle.',
  dotBreath: 'How much each dot slowly brightens and dims by itself.',
  phaseSpread: 'Whether the dots breathe together (0) or each in its own time (1).',
  edgeSoft: 'How soft the edges of the eyes and mouth are: low is crisp, high fades over more dots.',

  ringsOn: 'Turn the headphone lights on or off. They fade; they never switch.',
  ringFadeSeconds: 'How long the headphone lights take to fade on or off.',
  ringIntensity: 'How bright the headphone lights are.',
  ringColour: 'The colour of the headphone lights.',
  ringPulse: 'How much the headphone lights slowly pulse. 0 is steady.',

  stripText: 'The text shown on the strip above the head.',
  stripFont: 'Dot font: a classic LED font, clear on few dots (English letters, digits and signs). System font: the browser\'s font, any language, less clear on few dots.',
  stripRows: 'How many dots high the strip is. More dots give larger or finer text; the dot font doubles its size at 16 and triples at 23.',
  stripMotion: 'How the text moves on the strip.',
  stripSpeed: 'How fast the text moves.',
  stripColour: 'The colour of the strip\'s text.',
  stripGlow: 'How bright the strip\'s text is.',
  stripDotSize: 'The size of each dot of the strip inside its cell.',
  stripSubGrid: 'The tiny LED points inside each dot of the strip. They hurt small text, so they start at 0.',

  toneMapping: 'How very bright light is squeezed into what a screen can show. It changes contrast and how colours burn out.',
  exposure: 'The overall brightness of the picture, like a camera\'s exposure.',
  envIntensity: 'The strength of the studio lights reflected in the glossy parts.',
  keyLight: 'The strength of the main light, from the upper left.',
  screenLight: 'How much the face screen lights the frame around it, in its own colour.',
  bloomStrength: 'Bloom is the glow that spills out of bright things. This is how strong it is.',
  bloomRadius: 'How far the glow spreads.',
  bloomThreshold: 'How bright something must be before it glows. Lower makes more things glow.',
  renderScale: 'Draw at a lower resolution to gain speed on a slow device. 1 is full sharpness.',
  lensFov: 'The camera\'s lens. A small angle is a long lens, which shows the head flat from the front; a wide angle adds depth and distortion.',

  segmentRoughness: 'How matte the coloured segments are: 0 is a mirror, 1 is chalk.',
  segmentMetal: 'How metallic the coloured segments look.',
  segmentCoat: 'A clear glossy layer over the segments, like car paint.',
  glassReflection: 'How much the glass over the face screen reflects the studio.',

  copy: 'Copy every value as text, to send back for settling.',
  reset: 'Put every value back to its starting value. The renderer stays as it is.',
};

// The tuning panel: every value Michel may want to adjust, kept in the browser between visits.
export function buildPanel(s, on) {
  const gui = new GUI({ title: 'Tune Hiro' });
  if (window.innerWidth < 700) gui.close();
  const changed = () => {
    saveSettings(s);
    on.apply();
  };
  gui.onFinishChange(() => saveSettings(s));

  const tip = (controller, key) => {
    if (TIPS[key]) controller.domElement.title = TIPS[key];
    return controller;
  };
  const add = (folder, key, ...range) => tip(folder.add(s, key, ...range), key);
  const colour = (folder, key) => tip(folder.addColor(s, key), key);

  // The renderer is chosen at load, so switching it reloads the page.
  add(gui, 'renderer', ['WebGPU', 'WebGL']).name('Renderer').onChange(() => {
    saveSettings(s);
    location.reload();
  });

  const view = gui.addFolder('View');
  add(view, 'viewSize', 0.15, 1, 0.01).name('Face size').onChange(changed);
  add(view, 'background', BACKGROUNDS).name('Background').onChange(changed);
  add(view, 'backgroundLevel', 0, 2, 0.01).name('Background brightness').onChange(changed);

  const feel = gui.addFolder('Feeling');
  add(feel, 'feeling', FEELINGS).name('Feeling').onChange((v) => on.feeling(v)).listen();
  add(feel, 'strength', 0, 1, 0.01).name('Strength').onChange(() => on.strength());
  add(feel, 'transitionHz', 0.3, 5, 0.05).name('Move speed (Hz)');
  add(feel, 'autoDemo').name('Walk through feelings').listen();
  add(feel, 'demoSeconds', 1.5, 12, 0.5).name('Seconds each');

  const life = gui.addFolder('Life').close();
  tip(life.add(on, 'blink'), 'blink').name('Blink now');
  add(life, 'blinkMin', 0.5, 8, 0.1).name('Blink every, from (s)');
  add(life, 'blinkMax', 1, 12, 0.1).name('Blink every, to (s)');
  add(life, 'blinkMs', 100, 500, 5).name('Blink length (ms)');
  add(life, 'doubleBlink', 0, 1, 0.01).name('Double blinks');
  add(life, 'headMotionDeg', 0, 5, 0.05).name('Head drift (deg)');
  add(life, 'headMotionSpeed', 0.2, 3, 0.05).name('Head drift speed');
  add(life, 'breathSeconds', 2, 10, 0.1).name('Breath (s)');
  add(life, 'breathBob', 0, 0.15, 0.005).name('Breath rise');
  add(life, 'gazeDots', 0, 3, 0.05).name('Gaze moves (dots)');
  add(life, 'lagGain', 0, 2, 0.05).name('Headphones trail');

  const dots = gui.addFolder('Dots').close();
  add(dots, 'columns', 30, 80, 1).name('Columns').onChange(changed);
  add(dots, 'dotSize', 0.3, 1, 0.01).name('Dot size').onChange(changed);
  add(dots, 'subGrid', 0, 1, 0.01).name('LED points').onChange(changed);
  add(dots, 'unlitLevel', 0, 0.2, 0.005).name('Unlit dots').onChange(changed);
  add(dots, 'glow', 0.5, 8, 0.05).name('Glow');
  add(dots, 'halo', 0, 1.5, 0.01).name('Halo').onChange(changed);
  add(dots, 'hotCore', 0, 1, 0.01).name('Hot core').onChange(changed);
  add(dots, 'dotBreath', 0, 0.3, 0.005).name('Dot breathing').onChange(changed);
  add(dots, 'phaseSpread', 0, 1, 0.01).name('Out of phase').onChange(changed);
  add(dots, 'edgeSoft', 0.2, 3, 0.05).name('Edge softness');

  const rings = gui.addFolder('Headphone lights').close();
  add(rings, 'ringsOn').name('On');
  add(rings, 'ringFadeSeconds', 0.1, 4, 0.05).name('Fade (s)');
  add(rings, 'ringIntensity', 0, 12, 0.1).name('Intensity');
  colour(rings, 'ringColour').name('Colour').onChange(changed);
  add(rings, 'ringPulse', 0, 0.5, 0.01).name('Pulse');

  const strip = gui.addFolder('Top strip').close();
  add(strip, 'stripText').name('Text').onFinishChange(changed);
  add(strip, 'stripMotion', STRIP_MOTIONS).name('Motion');
  add(strip, 'stripSpeed', 0.2, 3, 0.05).name('Motion speed');
  add(strip, 'stripFont', STRIP_FONTS).name('Font').onChange(changed);
  add(strip, 'stripRows', 7, 24, 1).name('Dots high').onChange(changed);
  colour(strip, 'stripColour').name('Colour').onChange(changed);
  add(strip, 'stripGlow', 0.2, 8, 0.05).name('Glow').onChange(changed);
  add(strip, 'stripDotSize', 0.3, 1, 0.01).name('Dot size').onChange(changed);
  add(strip, 'stripSubGrid', 0, 1, 0.01).name('LED points').onChange(changed);

  const look = gui.addFolder('Light and look').close();
  add(look, 'toneMapping', ['ACES', 'AgX', 'Neutral']).name('View transform').onChange(changed);
  add(look, 'exposure', 0.3, 2.5, 0.01).name('Exposure').onChange(changed);
  add(look, 'envIntensity', 0, 3, 0.01).name('Studio light').onChange(changed);
  add(look, 'keyLight', 0, 6, 0.05).name('Key light').onChange(changed);
  add(look, 'screenLight', 0, 5, 0.05).name('Screen lights the metal');
  add(look, 'bloomStrength', 0, 3, 0.01).name('Bloom').onChange(changed);
  add(look, 'bloomRadius', 0, 1, 0.01).name('Bloom radius').onChange(changed);
  add(look, 'bloomThreshold', 0, 3, 0.01).name('Bloom threshold').onChange(changed);
  add(look, 'renderScale', 0.4, 1, 0.05).name('Render scale').onChange(changed);
  add(look, 'lensFov', 4, 40, 0.5).name('Lens (fov deg)').onChange(changed);

  const mats = gui.addFolder('Materials').close();
  add(mats, 'segmentRoughness', 0, 1, 0.01).name('Segments roughness').onChange(changed);
  add(mats, 'segmentMetal', 0, 1, 0.01).name('Segments metallic').onChange(changed);
  add(mats, 'segmentCoat', 0, 1, 0.01).name('Segments clear coat').onChange(changed);
  add(mats, 'glassReflection', 0, 4, 0.05).name('Glass reflection').onChange(changed);

  const actions = {
    copy: async () => {
      const text = JSON.stringify(s, null, 2);
      console.log(text);
      try {
        await navigator.clipboard.writeText(text);
      } catch {
        window.prompt('The values:', text);
      }
    },
    reset: () => {
      // The renderer is this browser's choice, not a look: it stays.
      const renderer = s.renderer;
      clearSettings();
      Object.assign(s, DEFAULTS, { renderer });
      saveSettings(s);
      gui.controllersRecursive().forEach((c) => c.updateDisplay());
      on.apply();
      on.feeling(s.feeling);
    },
  };
  tip(gui.add(actions, 'copy'), 'copy').name('Copy values');
  tip(gui.add(actions, 'reset'), 'reset').name('Back to defaults');

  return { refresh: () => gui.controllersRecursive().forEach((c) => c.updateDisplay()) };
}
