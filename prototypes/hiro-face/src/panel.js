import GUI from 'lil-gui';
import { FEELINGS } from './face.js';
import { DEFAULTS, saveSettings } from './settings.js';
import { lightOf } from './feeling-tuning.js';
import { STRIP_FONTS, STRIP_MOTIONS } from './strip-text.js';

// What each setting does, shown when the pointer rests on its row.
export const TIPS = {
  renderer: 'Which drawing engine the browser uses. WebGPU is the newer one and needs an https page; WebGL runs everywhere. The page reloads when you switch.',

  background: 'What is behind the head: plain black, or a moving picture.',
  backgroundLevel: 'How bright the background is. Lower keeps the eye on the face.',

  feeling: 'The feeling Hiro shows now.',
  strength: 'How strongly the feeling shows: 0 is the neutral face, 1 is the full feeling.',
  transitionHz: 'How fast the face moves from one feeling to the next. Higher is snappier.',
  fadeToRest: 'On: a feeling holds for some seconds, then fades slowly to a resting face that keeps a trace of it, as in Hiro. Off: it stays until the next one, so a pose can be looked at.',
  holdSeconds: 'How long a feeling holds before it starts to fade.',
  restShare: 'How much of the feeling the resting face keeps.',
  doing: 'What Hiro is doing, shown on top of the feeling: idle, listening, thinking (eyes up and to a side) or speaking (the mouth moves).',
  watchMouse: 'Hiro looks at the mouse: all the time when it is near, now and then when it is far.',

  feelingColour: 'The colour of the dots in the feeling shown now. It is kept in this browser, and "Copy values" gives it.',
  feelingGlow: 'How bright the dots are in the feeling shown now: 1 is neutral\'s, above is brighter, below is dimmer.',
  feelColour: 'How much of its own colour each feeling takes: 1 is all of it; 0, every feeling keeps the neutral colour.',
  feelGlow: 'How much brighter or dimmer feelings make the dots: 1 is each pose\'s own; 0, the same glow in every feeling; above 1 is more.',
  feelHead: 'How much the head tilts with a feeling (forward, back, to a side), and its small jolt as the feeling arrives. 0 keeps the head still.',
  feelBounce: 'How much the head bobs in a lively feeling (happy, surprised). 0 is none.',
  feelBreath: 'How much a feeling changes how fast Hiro breathes: 0, always the same.',

  browTop: 'Tried on top of the pose: lowers the top edge of both eyes (a brow coming down); below 0 lifts it.',
  browTilt: 'Tried on top of the pose: tilts the top edge. Above 0 the inner ends rise (worried, sad); below 0 they drop (stern, doubtful).',
  browArch: 'Tried on top of the pose: bends the top edge. Above 0 it arches up in the middle (raised brows); below 0 it dips (pinched; it shows once the edge is lowered).',
  browBand: 'A band along the top edge of each eye, as a brow: above 0 it is brighter than the eye, below 0 darker. The rest of the eye keeps its brightness. 0 is no band.',
  browThick: 'How many dots thick the band is.',
  pupil: 'A dimmer patch inside each eye, which moves where Hiro looks.',
  pupilLevel: 'How bright the pupil is against the eye around it: 0 is dark, 1 is the same as the eye (no pupil to see).',
  pupilSize: 'The pupil\'s radius, in dots.',
  pupilSquare: 'The pupil\'s shape: 0 is round, 1 is square, in between a square with rounded corners.',
  pupilShare: 'How much of a look the pupil does: 0, the whole eye moves as before; 1, the eye stays and only the pupil moves.',
  pupilReach: 'How far the pupil travels for the same look.',
  mouthInside: 'An open mouth shows a dim inside behind a bright rim; a shut one stays a solid bar.',
  mouthLevel: 'How bright the inside of the open mouth is: 0 is dark, 1 is the same as the rim (a solid shape, as before).',
  lipThick: 'How many dots thick the bright rim is.',
  mouthOpenTry: 'Opens the mouth by hand, as one syllable does, to look at it.',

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
  restScreen: 'At rest (not thinking or speaking), the share of their glow the face screen and the top strip keep.',
  restEars: 'At rest, the share of their light the headphones keep.',
  restFadeSeconds: 'How long the lights take to fade between rest and full.',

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

  copy: 'Copy this section\'s values as text, to send back for settling.',
  reset: 'Put this section\'s values back to their starting values.',
  copyLeft: 'Copy every value of this panel (with the feelings\' own colours and glows, and the buttons under the face), to send back for settling.',
  resetLeft: 'Put every value of this panel back to its starting value, with the buttons under the face and every feeling\'s own colour and glow.',
  copyRight: 'Copy every value of this panel (with the background), to send back for settling.',
  resetRight: 'Put every value of this panel back to its starting value, with the background. The renderer stays as it is.',
  resetOne: 'Back to its starting value.',
  copyFeeling: 'Copy the colour and glow of the feeling shown now, as text, to send back for settling.',
  resetFeeling: 'Put the colour and glow of the feeling shown now back to the pose\'s own.',
};

// The tuning panels, kept in the browser between visits: the face itself on the right (the dots, the lights, the
// look), and on the left what Hiro feels and does and how that shows.
export function buildPanel(s, on) {
  const gui = new GUI({ title: 'Tune Hiro' });
  const left = new GUI({ title: 'Feelings' });
  left.domElement.classList.add('left');
  for (const g of [gui, left]) {
    if (window.innerWidth < 700) g.close();
    g.onFinishChange(() => saveSettings(s));
  }
  const changed = () => {
    saveSettings(s);
    on.apply();
  };

  const tip = (controller, key) => {
    if (TIPS[key]) controller.domElement.title = TIPS[key];
    return controller;
  };
  const add = (folder, key, ...range) => tip(folder.add(s, key, ...range), key);
  const colour = (folder, key) => tip(folder.addColor(s, key), key);

  // Copy and Defaults side by side at the end of a section.
  const copyText = async (values) => {
    const text = JSON.stringify(values, null, 2);
    console.log(text);
    try {
      await navigator.clipboard.writeText(text);
    } catch {
      window.prompt('The values:', text);
    }
  };
  const pair = (folder, copy, reset, tips = ['copy', 'reset']) => {
    const row = document.createElement('div');
    row.className = 'section-pair';
    for (const [text, run, key] of [['Copy', copy, tips[0]], ['Defaults', reset, tips[1]]]) {
      const b = document.createElement('button');
      b.textContent = text;
      b.title = TIPS[key];
      b.onclick = () => void run();
      row.append(b);
    }
    folder.$children.append(row);
  };
  // A section of the settings: Copy gives its values; Defaults puts them back and redraws what they touch.
  const section = (folder) => {
    const keys = folder.controllers.filter((c) => c.object === s).map((c) => c.property);
    pair(
      folder,
      () => copyText(Object.fromEntries(keys.map((k) => [k, s[k]]))),
      () => {
        for (const k of keys) s[k] = DEFAULTS[k];
        saveSettings(s);
        on.apply();
        on.tune();
        if (keys.includes('feeling')) on.feeling(s.feeling);
        on.sync();
        refresh();
      },
    );
  };

  // --- The left panel: feelings ----------------------------------------------------------------------------
  const feel = left.addFolder('Feeling');
  add(feel, 'feeling', FEELINGS).name('Feeling').onChange((v) => on.feeling(v)).listen();
  add(feel, 'transitionHz', 0.3, 5, 0.05).name('Move speed (Hz)');
  add(feel, 'demoSeconds', 1.5, 12, 0.5).name('Seconds each');
  add(feel, 'holdSeconds', 1, 30, 0.5).name('Hold (s)');
  add(feel, 'restShare', 0, 1, 0.01).name('Kept at rest');

  // The colour and glow of the feeling shown now: the pose's own until changed here.
  const one = left.addFolder('This feeling');
  const shown = { colour: '#000000', glow: 1 };
  const edit = (key, value) => {
    if (!s.feelingEdits[s.feeling]) s.feelingEdits[s.feeling] = {};
    s.feelingEdits[s.feeling][key] = value;
    on.tune();
  };
  tip(one.addColor(shown, 'colour'), 'feelingColour').name('Colour').onChange((v) => edit('colour', v));
  tip(one.add(shown, 'glow', 0.3, 2, 0.01), 'feelingGlow').name('Glow').onChange((v) => edit('glow', v));
  pair(
    one,
    () => copyText({ [s.feeling]: lightOf(s, s.feeling) }),
    () => {
      delete s.feelingEdits[s.feeling];
      saveSettings(s);
      on.tune();
      feelingShown();
    },
    ['copyFeeling', 'resetFeeling'],
  );
  function feelingShown() {
    Object.assign(shown, lightOf(s, s.feeling));
    one.title(`This feeling: ${s.feeling}`);
    one.controllers.forEach((c) => c.updateDisplay());
  }
  feelingShown();

  const all = left.addFolder('All feelings');
  add(all, 'feelColour', 0, 1, 0.01).name('Colour change').onChange(() => on.tune());
  add(all, 'feelGlow', 0, 2, 0.01).name('Glow change').onChange(() => on.tune());
  add(all, 'feelHead', 0, 2, 0.01).name('Head tilt').onChange(() => on.tune());
  add(all, 'feelBounce', 0, 2, 0.01).name('Head bounce').onChange(() => on.tune());
  add(all, 'feelBreath', 0, 2, 0.01).name('Breathing change').onChange(() => on.tune());

  const doing = left.addFolder('Doing');
  add(doing, 'restScreen', 0, 1, 0.01).name('Screen at rest');
  add(doing, 'restEars', 0, 1, 0.01).name('Ears at rest');
  add(doing, 'restFadeSeconds', 0.1, 4, 0.05).name('Rest fade (s)');

  const detail = left.addFolder('Brows, pupil, mouth');
  add(detail, 'browTop', -0.3, 0.6, 0.01).name('Brow: lower');
  add(detail, 'browTilt', -1, 1, 0.01).name('Brow: tilt');
  add(detail, 'browArch', -1, 1, 0.01).name('Brow: arch');
  add(detail, 'browBand', -0.9, 1, 0.01).name('Brow: band');
  add(detail, 'browThick', 0.5, 3, 0.05).name('Brow: band thickness');
  add(detail, 'pupil').name('Pupil');
  add(detail, 'pupilLevel', 0, 1, 0.01).name('Pupil: brightness');
  add(detail, 'pupilSize', 0.5, 4, 0.05).name('Pupil: size');
  add(detail, 'pupilSquare', 0, 1, 0.01).name('Pupil: square');
  add(detail, 'pupilShare', 0, 1, 0.01).name('Pupil: does the looking');
  add(detail, 'pupilReach', 0.5, 4, 0.05).name('Pupil: travel');
  add(detail, 'mouthInside').name('Open mouth: inside');
  add(detail, 'mouthLevel', 0, 1, 0.01).name('Open mouth: inside brightness');
  add(detail, 'lipThick', 0.4, 2.5, 0.05).name('Open mouth: rim');
  add(detail, 'mouthOpenTry', 0, 1, 0.01).name('Open the mouth (try)');

  // --- The right panel: the face itself --------------------------------------------------------------------
  // The renderer is chosen at load, so switching it reloads the page.
  add(gui, 'renderer', ['WebGPU', 'WebGL']).name('Renderer').onChange(() => {
    saveSettings(s);
    location.reload();
  });

  const view = gui.addFolder('View');
  add(view, 'backgroundLevel', 0, 2, 0.01).name('Background brightness').onChange(changed);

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

  for (const folder of [feel, all, doing, detail, view, life, dots, rings, strip, look, mats]) section(folder);

  // A whole panel: its own settings, and those its buttons around the face hold.
  const keysOf = (g) => g.controllersRecursive().filter((c) => c.object === s).map((c) => c.property);
  const leftKeys = [...keysOf(left), 'strength', 'autoDemo', 'fadeToRest', 'doing', 'watchMouse'];
  // The renderer is this browser's choice, not a look: it stays.
  const rightKeys = [...keysOf(gui).filter((k) => k !== 'renderer'), 'background'];
  const valuesOf = (keys) => Object.fromEntries(keys.map((k) => [k, s[k]]));
  pair(
    left,
    () => copyText({ ...valuesOf(leftKeys), feelingEdits: s.feelingEdits }),
    () => {
      for (const k of leftKeys) s[k] = DEFAULTS[k];
      s.feelingEdits = {};
      saveSettings(s);
      on.tune();
      on.feeling(s.feeling);
      on.doing();
      on.sync();
      refresh();
    },
    ['copyLeft', 'resetLeft'],
  );
  pair(
    gui,
    () => copyText(valuesOf(rightKeys)),
    () => {
      for (const k of rightKeys) s[k] = DEFAULTS[k];
      saveSettings(s);
      on.apply();
      on.sync();
      refresh();
    },
    ['copyRight', 'resetRight'],
  );
  left.$children.lastChild.classList.add('whole');
  gui.$children.lastChild.classList.add('whole');

  // Each setting has a small button that puts it alone back to its starting value; it is faint while the value is
  // the starting one.
  const resets = [];
  const resetOne = (c, reset, atStart) => {
    const b = document.createElement('button');
    b.className = 'reset-one';
    b.textContent = '\u21ba';
    b.title = TIPS.resetOne;
    b.onclick = () => {
      reset();
      saveSettings(s);
      showResets();
    };
    c.domElement.append(b);
    resets.push(() => b.classList.toggle('changed', !atStart()));
  };
  function showResets() {
    for (const r of resets) r();
  }
  for (const c of [...gui.controllersRecursive(), ...left.controllersRecursive()]) {
    if (c.object !== s || c.property === 'renderer') continue;
    resetOne(c, () => c.setValue(DEFAULTS[c.property]), () => s[c.property] === DEFAULTS[c.property]);
  }
  // The feeling shown now: its colour or glow goes back to the pose's own.
  for (const c of one.controllers) {
    if (c.object !== shown) continue;
    const key = c.property;
    resetOne(
      c,
      () => {
        if (s.feelingEdits[s.feeling]) delete s.feelingEdits[s.feeling][key];
        on.tune();
        feelingShown();
      },
      () => s.feelingEdits[s.feeling]?.[key] === undefined,
    );
  }
  for (const g of [gui, left]) {
    g.onChange(showResets);
    // A box's text is picked on entering it, so a new value can be typed straight over it. The click that entered
    // it would put the caret back, so that one click's release is ignored.
    let entered = null;
    g.domElement.addEventListener('focusin', (e) => {
      const box = e.target;
      if (!(box instanceof HTMLInputElement) || (box.type !== 'text' && box.type !== 'number')) return;
      box.select();
      entered = box;
    });
    g.domElement.addEventListener('mouseup', (e) => {
      if (e.target === entered) e.preventDefault();
      entered = null;
    });
  }
  showResets();

  function refresh() {
    for (const g of [gui, left]) g.controllersRecursive().forEach((c) => c.updateDisplay());
    feelingShown();
    showResets();
  }
  return { refresh, feelingShown };
}
