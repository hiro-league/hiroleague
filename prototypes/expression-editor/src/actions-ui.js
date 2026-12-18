// mockup (Hiro Row 1 - Body, actions on the face): the editor's Actions tab. The face plays the chosen action over
// and over: alone by default, or the way a reply plays it on the chat page, with a sample line Hiro says (subtitles
// under the head, the mouth following the words) and the action before, during or after it. The feeling under it
// moves in first, and the face goes back to rest after. Each play varies a little, as a laugh does.
// Every action the plan names is listed, in its order; the ones not built yet are dimmed. Each built one is of a kind
// (actions.js), and its kind says which values show on the sides: a laugh's beats, eyes, mouth, head and light; turning
// off's stages on the whole screen, its head and its ears. Under the face, its card: the actions, its versions and the
// one Hiro uses, then how it is played here. Kept in actions.json as the signs are in theirs (strip-store.js).
import { KIND_DEFAULTS } from '../../../admin_frontend/src/lib/features/hiro-face/body/actions.js';
import { STRIP_SIGNS } from '../../../admin_frontend/src/lib/features/hiro-face/body/strip-signs.js';
import { speechTiming } from '../../../admin_frontend/src/lib/features/chat-channels/face/mouth-track.ts';

const DRAFT = 'draft';
// The pause between two plays, at rest.
const PAUSE_SECONDS = 1.6;
// How long the feeling moves in before the action.
const ARRIVE_SECONDS = 0.5;
// The line Hiro says, a subtitle at a time, at a speaking pace (seconds per word).
const LINE = ['Ha! That is the best one I have heard all week.', "I'm keeping it for when you need cheering up."];
const WORD_SECONDS = 0.34;

// Every action the plan names, in its order: the ones the face has (actions.json) can be picked; the others show
// what is coming.
const ALL_ACTIONS = [
  { key: 'laughing', label: 'Laughing' },
  { key: 'turns-off', label: 'Turns off' },
  { key: 'crying', label: 'Crying' },
  { key: 'singing', label: 'Singing' },
  { key: 'whistling', label: 'Whistling' },
  { key: 'play-dead', label: 'Play dead' },
  { key: 'falls-asleep', label: 'Falls asleep' },
  { key: 'wakes-up', label: 'Wakes up' },
];

const el = (tag, props = {}, ...children) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') n.className = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else if (k === 'text') n.textContent = v;
    else if (k === 'value') n.value = v;
    else if (v !== false && v !== null && v !== undefined) n.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) n.append(c);
  return n;
};
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Each value: its label, its range, its unit.
const NUMBERS = {
  // beats
  beats: { label: 'How many', min: 2, max: 14, step: 1, unit: '' },
  every: { label: 'Apart at first', min: 0.08, max: 0.4, step: 0.01, unit: 's' },
  slows: { label: 'Slows down', min: 1, max: 4, step: 0.05, unit: '×' },
  fades: { label: 'Last beat size', min: 0.05, max: 1, step: 0.05, unit: '' },
  vary: { label: 'Each laugh differs', min: 0, max: 1, step: 0.05, unit: '' },
  build: { label: 'Builds up', min: 0.05, max: 1, step: 0.01, unit: 's' },
  settle: { label: 'Settles', min: 0.1, max: 2.5, step: 0.05, unit: 's' },
  squeeze: { label: 'Squeezed into arcs', min: 0, max: 1, step: 0.05, unit: '' },
  eyeBeat: { label: 'More on each beat', min: 0, max: 0.5, step: 0.01, unit: '' },
  smile: { label: 'Smiles (corners up)', min: 0, max: 4, step: 0.1, unit: 'dots' },
  wide: { label: 'Wide (corners out)', min: 0, max: 4, step: 0.1, unit: 'dots' },
  mouthBeat: { label: 'Opens on each beat', min: 0, max: 1, step: 0.05, unit: '' },
  lipBeat: { label: 'Bottom lip drops', min: 0, max: 4, step: 0.1, unit: 'dots' },
  mouthDuring: { label: 'Kept over the words', min: 0, max: 1, step: 0.05, unit: '' },
  tipBack: { label: 'Tips back', min: 0, max: 12, step: 0.5, unit: '°' },
  headBeat: { label: 'Bounces on each beat', min: 0, max: 8, step: 0.1, unit: '°' },
  rock: { label: 'Rocks side to side', min: 0, max: 5, step: 0.1, unit: '°' },
  glowBeat: { label: 'Screen flashes', min: 0, max: 1, step: 0.05, unit: '' },
  earsBeat: { label: 'Ears flash', min: 0, max: 1.5, step: 0.05, unit: '' },
  // sobs
  sobs: { label: 'How many', min: 1, max: 12, step: 1, unit: '' },
  squint: { label: 'Pulled into the crying shape', min: 0, max: 1, step: 0.05, unit: '' },
  tears: { label: 'Tears', min: 0, max: 1, step: 0.05, unit: '' },
  frown: { label: 'Turns down (corners)', min: 0, max: 5, step: 0.1, unit: 'dots' },
  wobble: { label: 'Trembles', min: 0, max: 2, step: 0.05, unit: '' },
  gasp: { label: 'Opens on each sob', min: 0, max: 1, step: 0.05, unit: '' },
  hangs: { label: 'Hangs down', min: 0, max: 15, step: 0.5, unit: '°' },
  shudder: { label: 'Jerks up on each sob', min: 0, max: 8, step: 0.1, unit: '°' },
  shake: { label: 'Tips side to side', min: 0, max: 4, step: 0.1, unit: '°' },
  dims: { label: 'Screen dims', min: 0, max: 0.8, step: 0.05, unit: '' },
  earsDim: { label: 'Ears dim', min: 0, max: 1, step: 0.05, unit: '' },
  // song
  notes: { label: 'How many', min: 2, max: 14, step: 1, unit: '' },
  hold: { label: 'Each note held', min: 0.2, max: 1, step: 0.05, unit: '' },
  open: { label: 'Opens on each note', min: 0, max: 1, step: 0.05, unit: '' },
  narrow: { label: 'Into an "o" (corners in)', min: 0, max: 4, step: 0.1, unit: 'dots' },
  pucker: { label: 'Puckered lips', min: 0, max: 2.5, step: 0.05, unit: '' },
  eyes: { label: 'Half closed', min: 0, max: 1, step: 0.05, unit: '' },
  look: { label: 'Looks up', min: 0, max: 3, step: 0.1, unit: '' },
  sway: { label: 'Sways side to side', min: 0, max: 10, step: 0.1, unit: '°' },
  bob: { label: 'Nods with each note', min: 0, max: 5, step: 0.1, unit: '°' },
  musicNotes: { label: 'Music notes', min: 0, max: 1, step: 0.05, unit: '' },
  // rest
  fall: { label: 'Goes down', min: 0, max: 4, step: 0.05, unit: 's' },
  wake: { label: 'Comes back', min: 0.05, max: 4, step: 0.05, unit: 's' },
  lids: { label: 'Eyes close', min: 0, max: 1, step: 0.05, unit: '' },
  nods: { label: 'Nods down', min: 0, max: 15, step: 0.5, unit: '°' },
  rolls: { label: 'Tips to the side', min: 0, max: 20, step: 0.5, unit: '°' },
  slack: { label: 'Mouth hangs open', min: 0, max: 1, step: 0.05, unit: '' },
  breathes: { label: 'Breathes (head rises and falls)', min: 0, max: 4, step: 0.1, unit: '°' },
  zzz: { label: 'Sleepy Zs', min: 0, max: 1, step: 0.05, unit: '' },
  blinks: { label: 'Blinks', min: 0, max: 5, step: 1, unit: '' },
  stretch: { label: 'Stretches', min: 0, max: 8, step: 0.1, unit: '°' },
  jolt: { label: 'Jerks up', min: 0, max: 8, step: 0.1, unit: '°' },
  // power
  squash: { label: 'Squashes to a line', min: 0.04, max: 1, step: 0.01, unit: 's' },
  shrink: { label: 'Line shrinks to a dot', min: 0.04, max: 1, step: 0.01, unit: 's' },
  lineFlash: { label: 'Line flashes', min: 0, max: 2, step: 0.05, unit: '' },
  dotLingers: { label: 'Dot lingers', min: 0, max: 2.5, step: 0.05, unit: 's' },
  stays: { label: 'Stays', min: 0.5, max: 8, step: 0.5, unit: 's' },
  onTime: { label: 'Takes', min: 0.1, max: 2, step: 0.05, unit: 's' },
  flickers: { label: 'Flickers', min: 1, max: 8, step: 1, unit: '' },
  sinks: { label: 'Sinks', min: 0, max: 1, step: 0.05, unit: '' },
  nodsDown: { label: 'Nods down', min: 0, max: 15, step: 0.5, unit: '°' },
  droop: { label: 'Takes', min: 0.1, max: 3, step: 0.05, unit: 's' },
  earsFade: { label: 'Ears go dark', min: 0.05, max: 2, step: 0.05, unit: 's' },
  stripFade: { label: 'Strip goes dark', min: 0.05, max: 2, step: 0.05, unit: 's' },
};

// Which values each kind shows, in groups: left side, then right side.
const KIND_GROUPS = {
  beats: {
    left: [
      ['Beats', ['beats', 'every', 'slows', 'fades', 'vary']],
      ['Builds and settles', ['build', 'settle']],
      ['Eyes', ['squeeze', 'eyeBeat']],
    ],
    right: [
      ['Mouth', ['smile', 'wide', 'mouthBeat', 'lipBeat', 'mouthDuring']],
      ['Head', ['tipBack', 'headBeat', 'rock']],
      ['Light', ['glowBeat', 'earsBeat']],
      ['Top strip', ['strip']],
    ],
  },
  sobs: {
    left: [
      ['Sobs', ['sobs', 'every', 'vary']],
      ['Builds and settles', ['build', 'settle']],
      ['Eyes', ['squint', 'tears']],
    ],
    right: [
      ['Mouth', ['frown', 'wobble', 'gasp', 'lipBeat', 'mouthDuring']],
      ['Head', ['hangs', 'shudder', 'shake']],
      ['Light', ['dims', 'earsDim']],
      ['Top strip', ['strip']],
    ],
  },
  song: {
    left: [
      ['Notes', ['notes', 'every', 'hold', 'vary']],
      ['Starts and ends', ['build', 'settle']],
      ['Eyes', ['eyes', 'look']],
    ],
    right: [
      ['Mouth', ['open', 'narrow', 'pucker', 'lipBeat', 'mouthDuring']],
      ['Head', ['sway', 'bob']],
      ['Light and marks', ['glowBeat', 'earsBeat', 'musicNotes']],
      ['Top strip', ['strip']],
    ],
  },
  rest: {
    left: [
      ['Its stages', ['fall', 'stays', 'wake']],
      ['Down', ['lids', 'slack', 'zzz']],
      ['Coming back', ['blinks', 'stretch', 'jolt']],
    ],
    right: [
      ['Head', ['nods', 'rolls', 'sinks', 'breathes']],
      ['Light', ['dims', 'earsDim']],
      ['Top strip', ['strip']],
    ],
  },
  power: {
    left: [
      ['Turning off', ['squash', 'shrink', 'lineFlash', 'dotLingers']],
      ['Off', ['stays']],
      ['Turning on', ['comesOn', 'onTime', 'flickers']],
    ],
    right: [
      ['Head', ['sinks', 'nodsDown', 'droop']],
      ['Ears and strip', ['earsFade', 'stripFade']],
      ['Top strip', ['strip']],
    ],
  },
};
const COMES_ON = [
  { id: 'reverse', label: 'The same way back' },
  { id: 'flicker', label: 'Flickers on' },
];

const WHEN = [
  { id: 'alone', label: 'Alone' },
  { id: 'before', label: 'Before the words' },
  { id: 'during', label: 'During' },
  { id: 'after', label: 'After' },
];
const FEELINGS = [
  { id: 'neutral', label: 'Neutral' },
  { id: 'happy', label: 'Happy' },
  { id: 'amused', label: 'Amused' },
  { id: 'tired', label: 'Tired' },
];
const STRENGTHS = [
  { id: 0.25, label: '25%' },
  { id: 0.5, label: '50%' },
  { id: 0.75, label: '75%' },
  { id: 1, label: '100%' },
];

/** `face`: act(values, strength, { during }), setExpression, setDoing, say, setStripText; `words`, the element the
 *  subtitles show in. */
export function buildActionsTab(face, store, words) {
  let name = store.names()[0];
  let showing = null; // a version's id, or DRAFT
  let values = null;
  let pop = null;
  let deleteArmed = false;
  // How it is played here (the page's own, not the action's).
  let when = 'alone';
  let feeling = 'happy';
  let strength = 1;

  const left = document.getElementById('action-left-values');
  const right = document.getElementById('action-right-values');
  const card = document.getElementById('action-card');

  const kind = () => store.get(name).kind;
  const whole = (v) => ({ kind: kind(), ...KIND_DEFAULTS[kind()], ...structuredClone(v) });
  const versionOf = (n, id) => store.version(n, id);
  const base = () => versionOf(name, showing === DRAFT ? store.draft(name).from : showing);

  // --- The face: the action, alone or with a reply's words, played over and over ------------------------------------
  let timers = [];
  const later = (seconds, run) => timers.push(setTimeout(run, seconds * 1000));
  function stop() {
    for (const t of timers) clearTimeout(t);
    timers = [];
    face.say(null);
    words.replaceChildren();
  }

  // The line, a subtitle at a time, each word lit as it is said; `done` when the last goes.
  function sayLine(done) {
    let at = 0;
    for (const text of LINE) {
      const seconds = text.split(/\s+/).length * WORD_SECONDS;
      const { beats, words: spoken } = speechTiming(text, seconds);
      later(at, () => {
        const spans = spoken.map((w) => el('span', { class: 'word', text: `${w.text} ` }));
        words.replaceChildren(...spans);
        face.say(beats);
        spoken.forEach((w, k) => later(w.at, () => spans.forEach((s, j) => s.classList.toggle('lit', j === k))));
      });
      at += seconds;
    }
    later(at, () => {
      face.say(null);
      words.replaceChildren();
      done();
    });
  }

  function play() {
    stop();
    const v = values;
    // The feeling moves in and holds while it plays. With words, Hiro speaks from the action or the first word on
    // (speaking with nothing to say moves the mouth at random); alone, it acts at rest.
    face.setExpression(feeling, strength, 60);
    const speak = () => {
      face.setDoing('speaking');
      face.setStripText('Talking');
    };
    const rest = () => {
      face.setDoing('idle');
      face.setStripText('I am Hiro');
      // The feeling's hold ends: it fades to rest, keeping its trace, as on the chat page.
      face.setExpression(feeling, strength, 0.01);
      later(PAUSE_SECONDS, play);
    };
    later(ARRIVE_SECONDS, () => {
      if (when === 'alone') {
        const seconds = face.act(v, strength);
        later(seconds + 0.3, rest);
      } else if (when === 'before') {
        speak();
        const seconds = face.act(v, strength);
        later(seconds, () => sayLine(() => later(0.6, rest)));
      } else if (when === 'during') {
        speak();
        sayLine(() => later(0.6, rest));
        later(0.25, () => face.act(v, strength, { during: true }));
      } else {
        speak();
        sayLine(() => {
          const seconds = face.act(v, strength);
          later(seconds + 0.4, rest);
        });
      }
    });
  }

  // --- Choosing --------------------------------------------------------------------------------------------------
  function select(n, id = null) {
    name = n;
    deleteArmed = false;
    if (id === null) id = store.draft(n) ? DRAFT : store.get(n).uses;
    showing = id;
    values = whole(id === DRAFT ? store.draft(n).values : versionOf(n, id).values);
    renderAll();
    play();
  }

  // A value changed: it is kept as this action's changes, not kept yet, and the face plays it again.
  function change(patch) {
    values = { ...values, ...patch };
    const from = showing === DRAFT ? store.draft(name).from : showing;
    if (same(values, whole(versionOf(name, from).values))) {
      store.clearDraft(name);
      showing = from;
    } else {
      store.setDraft(name, from, values);
      showing = DRAFT;
    }
    renderCard();
    renderGroups();
    play();
  }

  function keepVersion() {
    const v = store.keep(name, values, store.draft(name).from);
    select(name, v.id);
  }

  function undo() {
    const from = store.draft(name).from;
    store.clearDraft(name);
    select(name, from);
  }

  // --- The card under the face -------------------------------------------------------------------------------
  function seg(options, current, pick, label) {
    return el(
      'div',
      { class: 'seg', role: 'radiogroup', 'aria-label': label },
      ...options.map((o) => el('button', { class: o.id === current ? 'on' : '', role: 'radio', 'aria-checked': String(o.id === current), text: o.label, onclick: () => pick(o.id) })),
    );
  }

  function renderCard() {
    const built = new Set(store.names());
    const b = base();
    const pill = (a) =>
      built.has(a.key)
        ? el('button', { class: `pill${a.key === name ? ' on' : ''}`, role: 'radio', 'aria-checked': String(a.key === name), text: a.label, onclick: () => select(a.key) })
        : el('button', { class: 'pill later', role: 'radio', 'aria-checked': 'false', 'aria-disabled': 'true', title: 'Not built yet', text: a.label });
    // An action of Michel's made here (none yet) shows after the plan's.
    const extra = store.names().filter((n) => !ALL_ACTIONS.some((a) => a.key === n)).map((n) => ({ key: n, label: n }));
    card.replaceChildren(
      el(
        'div',
        { class: 'card-title' },
        el('span', { class: 'badge', text: 'Mockup' }),
        el('div', { class: 'pills', role: 'radiogroup', 'aria-label': 'Actions' }, ...[...ALL_ACTIONS, ...extra].map(pill)),
      ),
      el(
        'div',
        { class: 'card-title' },
        el(
          'button',
          { class: `version-btn${showing === DRAFT ? ' draft' : ''}`, 'aria-haspopup': 'dialog', title: 'Versions', onclick: (ev) => openVersions(ev.currentTarget) },
          showing === DRAFT ? el('span', { class: 'dot' }) : null,
          showing === DRAFT ? 'Changes, not kept' : b.label,
          showing === store.get(name).uses ? el('span', { class: 'star', title: 'The version Hiro uses', text: '★' }) : null,
          el('span', { class: 'caret', text: '▾' }),
        ),
        showing === DRAFT ? el('button', { class: 'btn primary', onclick: keepVersion, text: 'Keep as a version' }) : null,
        showing === DRAFT ? el('button', { class: 'btn', onclick: undo, text: 'Undo changes' }) : null,
      ),
      el(
        'div',
        { class: 'play-row' },
        seg(WHEN, when, (w) => ((when = w), renderCard(), play()), 'With words'),
        seg(FEELINGS, feeling, (f) => ((feeling = f), renderCard(), play()), 'The feeling under it'),
        kind() === 'beats' ? seg(STRENGTHS, strength, (s) => ((strength = s), renderCard(), play()), 'Strength') : null,
      ),
    );
  }

  function openVersions(anchor) {
    if (pop) return closePop();
    const box = el('div', { class: 'pop versions', role: 'dialog', 'aria-label': 'Versions' });
    const draw = () => {
      const entry = store.get(name);
      const uses = entry.uses;
      const draft = store.draft(name);
      const b = base();
      const foot = [];
      if (showing !== DRAFT && showing !== uses) foot.push(el('button', { class: 'btn', text: '★ Use in Hiro', onclick: () => (store.use(name, showing), renderCard(), draw()) }));
      if (showing !== DRAFT && b?.by === 'Michel')
        foot.push(
          el('button', {
            class: `btn${deleteArmed ? ' danger' : ''}`,
            text: deleteArmed ? `Delete ${b.label}?` : 'Delete version',
            onclick: () => {
              if (!deleteArmed) {
                deleteArmed = true;
                return draw();
              }
              closePop();
              store.remove(name, b.id);
              select(name);
            },
          }),
        );
      const row = (id, label, meta, star) =>
        el(
          'button',
          { class: `vrow${id === showing ? ' on' : ''}`, onclick: () => (closePop(), select(name, id)) },
          el('span', { text: label }),
          el('span', { class: 'star', title: star ? 'The version Hiro uses' : '', text: star ? '★' : '' }),
          el('span', { class: 'v-meta', text: meta }),
        );
      box.replaceChildren(
        el(
          'div',
          { class: 'vlist' },
          draft ? row(DRAFT, 'Changes, not kept', `From ${versionOf(name, draft.from)?.label ?? ''}`, false) : null,
          ...[...entry.versions].reverse().map((v) => row(v.id, v.label, `by ${v.by}${v.from ? ` · from ${versionOf(name, v.from)?.label ?? v.from}` : ''}`, v.id === uses)),
        ),
        foot.length ? el('div', { class: 'pop-foot' }, ...foot) : '',
      );
    };
    draw();
    pop = { box, anchor };
    document.body.append(box);
    const r = card.getBoundingClientRect();
    box.style.left = `${Math.max(8, r.left)}px`;
    box.style.top = `${Math.max(8, r.top - box.offsetHeight - 8)}px`;
    setTimeout(() => document.addEventListener('pointerdown', outside), 0);
  }
  function outside(ev) {
    if (pop && !pop.box.contains(ev.target) && !pop.anchor.contains(ev.target)) closePop();
  }
  function closePop() {
    if (!pop) return;
    pop.box.remove();
    pop = null;
    document.removeEventListener('pointerdown', outside);
  }

  // --- The values on both sides: its kind's ------------------------------------------------------------------
  function renderGroups() {
    const groups = KIND_GROUPS[kind()];
    const side = (list) => list.map(([label, keys]) => group(label, keys.map(valueRow)));
    left.replaceChildren(...side(groups.left));
    right.replaceChildren(...side(groups.right));
  }

  function group(label, body) {
    return el('details', { class: 'group', open: true }, el('summary', {}, label), ...[body].flat());
  }

  const moved = (key) => !same(values[key], whole(base().values)[key]);

  function valueRow(key) {
    if (key === 'strip') return stripRow();
    if (key === 'comesOn') return el('div', { class: `part-head${moved(key) ? ' moved' : ''}` }, seg(COMES_ON, values.comesOn, (comesOn) => change({ comesOn }), 'Comes on'));
    return numberRow(key);
  }

  function numberRow(key) {
    const n = NUMBERS[key];
    const decimals = n.step >= 1 ? 0 : n.step >= 0.1 ? 1 : 2;
    const show = (x) => `${Number(x).toFixed(decimals)} ${n.unit}`.trim();
    const out = el('span', { class: 'num-out', text: show(values[key]) });
    return el(
      'div',
      { class: `row${moved(key) ? ' moved edited' : ''}` },
      el('span', { class: 'label', text: n.label }),
      el('input', {
        type: 'range',
        min: n.min,
        max: n.max,
        step: n.step,
        value: values[key],
        'aria-label': n.label,
        oninput: (ev) => (out.textContent = show(ev.target.value)),
        onchange: (ev) => change({ [key]: Number(ev.target.value) }),
      }),
      out,
      el('button', { class: 'reset', title: 'As the version has it', 'aria-label': `${n.label}: as the version has it`, text: '↺', onclick: () => change({ [key]: whole(base().values)[key] }) }),
    );
  }

  // The strip's sign that comes with it, one of the signs Hiro's body has, or none.
  function stripRow() {
    const options = [{ id: '', label: 'None' }, ...STRIP_SIGNS.map((k) => ({ id: k, label: k.charAt(0).toUpperCase() + k.slice(1) }))];
    return el('div', { class: `part-head${moved('strip') ? ' moved' : ''}` }, seg(options, values.strip, (strip) => change({ strip }), 'Sign'));
  }

  function renderAll() {
    closePop();
    renderCard();
    renderGroups();
  }

  return {
    /** The tab opens: the action plays. */
    open() {
      if (!values) select(name);
      else play();
    },
    close() {
      stop();
      closePop();
      face.setDoing('idle');
      face.setExpression('neutral', 1);
    },
  };
}
