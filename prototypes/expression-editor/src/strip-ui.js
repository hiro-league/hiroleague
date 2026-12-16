// mockup (Hiro Row 1 - Body, phase 6): the editor's Top strip tab. The face looks at its strip, where the chosen sign
// plays over and over: it rolls in, moves while it holds, rolls out. On the left, its look (a word in the strip's
// font, or a picture of dots drawn here) and how it comes in; on the right, how it moves and its timing. Under the
// face, the sign's card: the signs, a new one, a copy of this one, its name for one of Michel's, its versions and the
// one Hiro uses. Kept in strip-signs.json, as expressions are in theirs (strip-store.js).
import { STRIP_SIGN_DEFAULTS } from '../../../admin_frontend/src/lib/features/hiro-face/body/strip-signs.js';

const DRAFT = 'draft';
// The picture's drawing grid: the strip's height, and as wide as a sign is likely to need.
const GRID_ROWS = 9;
const GRID_COLS = 24;
// The pause between two plays of the sign.
const PAUSE_SECONDS = 0.8;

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
const title = (name) => name.charAt(0).toUpperCase() + name.slice(1);
const whole = (v) => ({ ...STRIP_SIGN_DEFAULTS, ...structuredClone(v) });
const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Which movement uses which number.
const MOVES = [
  { id: 'still', label: 'Still', uses: [] },
  { id: 'shake', label: 'Shake', uses: ['every', 'amount'] },
  { id: 'hop', label: 'Hop', uses: ['every', 'amount'] },
  { id: 'beat', label: 'Beat', uses: ['every', 'bright'] },
  { id: 'flash', label: 'Flash', uses: ['every', 'bright'] },
  { id: 'wave', label: 'Wave', uses: ['every', 'amount'] },
  { id: 'dots', label: 'Dots one by one', uses: ['every'] },
];
const COMES_IN = [
  { id: 'together', label: 'Together' },
  { id: 'word by word', label: 'Word by word' },
  { id: 'pop up', label: 'Pops up' },
];
const NUMBERS = {
  comesGap: { label: 'Between words', min: 0.05, max: 1, step: 0.01, unit: 's' },
  every: { label: 'Every', min: 0.3, max: 4, step: 0.05, unit: 's' },
  amount: { label: 'How far', min: 1, max: 4, step: 1, unit: 'dots' },
  bright: { label: 'How bright', min: 0, max: 1, step: 0.05, unit: '' },
  hold: { label: 'Holds', min: 1, max: 8, step: 0.5, unit: 's' },
  roll: { label: 'Rolls in and out', min: 0.2, max: 1.5, step: 0.05, unit: 's' },
};

// A new sign starts as a word, still.
const NEW_SIGN = { ...STRIP_SIGN_DEFAULTS, text: 'NEW' };

export function buildStripTab(face, store) {
  let name = store.names()[0];
  let showing = null; // a version's id, or DRAFT
  let values = null;
  let pop = null;
  let deleteArmed = false;
  let painting = null; // while the mouse paints the picture: '#' or '.'

  const left = document.getElementById('strip-left-values');
  const right = document.getElementById('strip-right-values');
  const card = document.getElementById('strip-card');

  const versionOf = (n, id) => store.version(n, id);
  const base = () => versionOf(name, showing === DRAFT ? store.draft(name).from : showing);

  // --- The face: the sign plays, rolls out, pauses, and plays again ---------------------------------------------
  let loop = null;
  function play() {
    clearTimeout(loop);
    face.showSign(values);
    loop = setTimeout(play, (2 * values.roll + values.hold + PAUSE_SECONDS) * 1000);
  }
  function stop() {
    clearTimeout(loop);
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

  // A value changed: the sign on the face takes it at once, and it is kept as this sign's changes, not kept yet.
  // `redraw` false leaves the values on the sides as they are (the word being typed keeps its place).
  function change(patch, restart = false, redraw = true) {
    values = { ...values, ...patch };
    const from = showing === DRAFT ? store.draft(name).from : showing;
    if (same(values, whole(versionOf(name, from).values))) {
      store.clearDraft(name);
      showing = from;
    } else {
      store.setDraft(name, from, values);
      showing = DRAFT;
    }
    if (restart) play();
    else face.updateSign(values);
    renderCard();
    if (redraw) renderGroups();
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

  function newSign() {
    select(store.create('new', NEW_SIGN));
  }

  function duplicate() {
    select(store.create(name, values, showing === DRAFT ? null : showing));
  }

  // --- The card under the face -------------------------------------------------------------------------------
  function renderCard() {
    const names = store.names();
    const step = (d) => select(names[(names.indexOf(name) + d + names.length) % names.length]);
    const yours = store.get(name).where === 'Yours';
    const arrow = (text, label, run) => el('button', { class: 'arrow', title: label, 'aria-label': label, text, onclick: run });
    const b = base();
    card.replaceChildren(
      el(
        'div',
        { class: 'card-title' },
        el('span', { class: 'badge', text: 'Mockup' }),
        arrow('◀', 'The sign before', () => step(-1)),
        el('div', { class: 'pills', role: 'radiogroup', 'aria-label': 'Signs' }, ...names.map((n) => el('button', { class: `pill${n === name ? ' on' : ''}`, role: 'radio', 'aria-checked': String(n === name), text: title(n), onclick: () => select(n) }))),
        arrow('▶', 'The next sign', () => step(1)),
        el(
          'button',
          { class: `version-btn${showing === DRAFT ? ' draft' : ''}`, 'aria-haspopup': 'dialog', title: 'Versions', onclick: (ev) => openVersions(ev.currentTarget) },
          showing === DRAFT ? el('span', { class: 'dot' }) : null,
          showing === DRAFT ? 'Changes, not kept' : b.label,
          showing === store.get(name).uses ? el('span', { class: 'star', title: 'The version Hiro uses', text: '★' }) : null,
          el('span', { class: 'caret', text: '▾' }),
        ),
      ),
      el(
        'div',
        { class: 'actions' },
        showing === DRAFT ? el('button', { class: 'btn primary', onclick: keepVersion, text: 'Keep as a version' }) : null,
        showing === DRAFT ? el('button', { class: 'btn', onclick: undo, text: 'Undo changes' }) : null,
        el('button', { class: 'btn', onclick: newSign, text: '+ New sign' }),
        el('button', { class: 'btn', onclick: duplicate, text: `Duplicate ${title(name)}` }),
        yours
          ? el('input', {
              class: 'name-input',
              value: name,
              'aria-label': 'Name',
              onchange: (ev) => {
                const was = name;
                const to = store.rename(was, ev.target.value);
                select(to, showing === DRAFT ? DRAFT : showing.replace(`${was}:`, `${to}:`));
              },
            })
          : null,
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
              select(store.get(name) ? name : store.names()[0]);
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

  // --- The values on both sides ------------------------------------------------------------------------------
  function renderGroups() {
    left.replaceChildren(group('Look', lookBody()), group('Comes in', comesInBody()));
    right.replaceChildren(group('Movement', movementBody()), group('Timing', [numberRow('hold'), numberRow('roll')]));
  }

  // A group as the expressions tab has them; its count is how many of its values differ from the version.
  function group(label, body) {
    return el('details', { class: 'group', open: true }, el('summary', {}, label), ...[body].flat());
  }

  const moved = (key) => {
    const b = whole(base().values);
    return !same(values[key], b[key]);
  };

  function seg(options, current, pick, label) {
    return el(
      'div',
      { class: 'seg', role: 'radiogroup', 'aria-label': label },
      ...options.map((o) => el('button', { class: o.id === current ? 'on' : '', role: 'radio', 'aria-checked': String(o.id === current), text: o.label, onclick: () => pick(o.id) })),
    );
  }

  function numberRow(key) {
    const n = NUMBERS[key];
    const decimals = n.step >= 1 ? 0 : n.step >= 0.1 ? 1 : 2;
    const out = el('span', { class: 'num-out', text: `${values[key].toFixed(decimals)} ${n.unit}`.trim() });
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
        oninput: (ev) => {
          const v = Number(ev.target.value);
          out.textContent = `${v.toFixed(decimals)} ${n.unit}`.trim();
          values = { ...values, [key]: v };
          face.updateSign(values);
        },
        onchange: (ev) => change({ [key]: Number(ev.target.value) }),
      }),
      out,
      el('button', { class: 'reset', title: 'As the version has it', 'aria-label': `${n.label}: as the version has it`, text: '↺', onclick: () => change({ [key]: whole(base().values)[key] }) }),
    );
  }

  function lookBody() {
    const kind = seg(
      [
        { id: 'word', label: 'Word' },
        { id: 'picture', label: 'Picture' },
      ],
      values.look,
      (look) => change({ look }, true),
      'Look',
    );
    const head = el('div', { class: `part-head${moved('look') ? ' moved' : ''}` }, kind);
    if (values.look === 'word') {
      const input = el('input', {
        class: 'name-input wide',
        value: values.text,
        'aria-label': 'Word',
        oninput: (ev) => change({ text: ev.target.value.toUpperCase() }, true, false),
      });
      return [head, el('div', { class: 'part-head' }, 'Letters, numbers and ! . , ? - : \''), input];
    }
    return [head, pictureGrid(), el('div', { class: 'actions' }, el('button', { class: 'btn', text: 'Clear', onclick: () => change({ picture: [] }, true) }))];
  }

  // The picture as a grid of dots: click a dot to light it or put it out; drag to paint the same way.
  function pictureGrid() {
    const rows = Array.from({ length: GRID_ROWS }, (_, r) => (values.picture[r] ?? '').padEnd(GRID_COLS, '.').slice(0, GRID_COLS).split(''));
    const save = () => {
      // Kept without the empty dots at each line's end and the empty lines at the bottom.
      const lines = rows.map((r) => r.join('').replace(/\.+$/, ''));
      while (lines.length && !lines[lines.length - 1]) lines.pop();
      change({ picture: lines.map((l) => l || '.') }, false);
    };
    const grid = el('div', { class: 'dot-grid', style: `grid-template-columns: repeat(${GRID_COLS}, 1fr)`, role: 'grid', 'aria-label': 'Picture' });
    rows.forEach((row, r) =>
      row.forEach((c, x) => {
        const cell = el('span', { class: `dot-cell${c === '#' ? ' on' : ''}` });
        const set = (to) => {
          rows[r][x] = to;
          cell.classList.toggle('on', to === '#');
        };
        cell.addEventListener('pointerdown', (ev) => {
          ev.preventDefault();
          painting = rows[r][x] === '#' ? '.' : '#';
          set(painting);
          document.addEventListener('pointerup', end, { once: true });
        });
        cell.addEventListener('pointerenter', () => painting && set(painting));
        grid.append(cell);
      }),
    );
    const end = () => {
      if (!painting) return;
      painting = null;
      save();
    };
    return grid;
  }

  function comesInBody() {
    const rows = [el('div', { class: `part-head${moved('comesIn') ? ' moved' : ''}` }, seg(COMES_IN, values.comesIn, (comesIn) => change({ comesIn }, true), 'Comes in'))];
    if (values.comesIn === 'word by word') rows.push(numberRow('comesGap'));
    return rows;
  }

  function movementBody() {
    const move = MOVES.find((m) => m.id === values.moves) ?? MOVES[0];
    return [
      el('div', { class: `part-head moves${moved('moves') ? ' moved' : ''}` }, seg(MOVES, values.moves, (moves) => change({ moves }, true), 'Movement')),
      ...move.uses.map(numberRow),
    ];
  }

  function renderAll() {
    closePop();
    renderCard();
    renderGroups();
  }

  return {
    /** The tab opens: the sign plays on the strip. */
    open() {
      if (!values) select(name);
      else play();
    },
    close() {
      stop();
      closePop();
    },
  };
}
