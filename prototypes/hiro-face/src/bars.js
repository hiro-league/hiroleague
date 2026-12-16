// The controls used most, as buttons around the face rather than in the panels: under it, what Hiro feels (the
// feelings, their strength, the walk-through, fading to rest) and what it is doing; above it, the background.
import { FEELINGS } from './face.js';
import { BACKGROUNDS } from './backgrounds.js';
import { saveSettings } from './settings.js';
import { TIPS } from './panel.js';

const DOINGS = ['idle', 'listening', 'thinking', 'speaking'];

function el(tag, cls = '', text = '') {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text) e.textContent = text;
  return e;
}

/** Builds the bars; `top` is the row above the face that takes the background buttons. Returns sync(), which shows
 *  the settings as they are now (call it after anything else changes them). */
export function buildBars(s, on, top) {
  const syncs = [];
  const sync = () => syncs.forEach((f) => f());
  const pill = (parent, text, tip, run, isOn) => {
    const b = el('button', 'pill', text);
    if (tip) b.title = tip;
    b.onclick = () => {
      run();
      saveSettings(s);
      sync();
    };
    parent.append(b);
    syncs.push(() => b.classList.toggle('on', isOn()));
    return b;
  };
  // A setting that is on or off, as a button that stays lit while it is on.
  const toggle = (parent, text, key, then = () => {}) =>
    pill(parent, text, TIPS[key], () => {
      s[key] = !s[key];
      then();
    }, () => s[key]);

  const bottom = el('div', 'bars');

  const doing = el('div', 'bar-block');
  const doingRow = el('div', 'bar-row');
  for (const name of DOINGS) {
    pill(doingRow, name, TIPS.doing, () => {
      s.doing = name;
      on.doing();
    }, () => s.doing === name);
  }
  doingRow.append(el('span', 'bar-gap'));
  toggle(doingRow, 'Looks at the mouse', 'watchMouse');
  doing.append(doingRow);

  const feel = el('div', 'bar-block');
  const feelRow = el('div', 'bar-row');
  for (const name of FEELINGS) {
    pill(feelRow, name, '', () => {
      s.autoDemo = false;
      on.feeling(name);
    }, () => s.feeling === name);
  }
  const optionRow = el('div', 'bar-row');
  const strength = el('label', 'bar-strength', 'Strength');
  strength.title = TIPS.strength;
  const slider = el('input');
  Object.assign(slider, { type: 'range', min: 0, max: 1, step: 0.01 });
  const value = el('span', 'bar-value');
  slider.addEventListener('input', () => {
    s.strength = Number(slider.value);
    value.textContent = `${Math.round(s.strength * 100)}%`;
    on.strength();
  });
  slider.addEventListener('change', () => saveSettings(s));
  syncs.push(() => {
    slider.value = String(s.strength);
    value.textContent = `${Math.round(s.strength * 100)}%`;
  });
  strength.append(slider, value);
  optionRow.append(strength);
  toggle(optionRow, 'Walk through feelings', 'autoDemo');
  toggle(optionRow, 'Fade to rest', 'fadeToRest', () => on.feeling(s.feeling));
  feel.append(feelRow, optionRow);

  bottom.append(doing, feel);
  document.body.append(bottom);

  const backgrounds = el('div', 'bar-row');
  for (const name of BACKGROUNDS) {
    pill(backgrounds, name, TIPS.background, () => {
      s.background = name;
      on.apply();
    }, () => s.background === name);
  }
  top.append(backgrounds);

  sync();
  return { sync };
}
