// mockup (Hiro Row 1 - Body, phase 4A): the editor's page around the face. The values on both sides of the face,
// orange where the expression changes them from neutral; above the face, the background and the zoom; under it, the
// expression's card (its name opens the picker of all expressions; arrows step through them and their families; its
// version opens the list of versions), at the left of how it is shown. Under its name, the feeling's meaning (phase
// 10): the core's words for what counts as it, which Hiro's mind and the decision model read; changed in place.
import { GROUPS, SIDES, FIELD, DEFAULTS, full, sparse, changedFrom, valuesOf } from '../../../admin_frontend/src/lib/features/hiro-face/body/expression.js';

// The families of the requirements' list ("Hiro Row 1 - Body - Requirements"), in its order; Michel's own last.
const FAMILIES = ['At rest', 'Bright', 'Warm', 'Curious', 'Unsure', 'Uneasy', 'Low', 'Firm'];

const DRAFT = 'draft';
const UI_KEY = 'hiro-expression-editor-view';
// Which side of the face each group of values stands on.
const LEFT = ['eyes', 'look', 'light'];

const el = (tag, props = {}, ...children) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(props)) {
    if (k === 'class') n.className = v;
    else if (k.startsWith('on')) n.addEventListener(k.slice(2), v);
    else if (k === 'text') n.textContent = v;
    else if (v !== false && v !== null && v !== undefined) n.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) if (c !== null && c !== undefined && c !== false) n.append(c);
  return n;
};

// "Today, 10:15 PM", "Yesterday, 9:02 AM", "Mon, Dec 14, 9:05 AM".
function when(iso) {
  const d = new Date(iso);
  const now = new Date();
  const day = (x) => new Date(x.getFullYear(), x.getMonth(), x.getDate()).getTime();
  const days = Math.round((day(now) - day(d)) / 86400000);
  const h = d.getHours();
  const time = `${h % 12 || 12}:${String(d.getMinutes()).padStart(2, '0')} ${h < 12 ? 'AM' : 'PM'}`;
  if (days === 0) return `Today, ${time}`;
  if (days === 1) return `Yesterday, ${time}`;
  const wd = ['Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat'][d.getDay()];
  const mo = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][d.getMonth()];
  const year = d.getFullYear() === now.getFullYear() ? '' : `, ${d.getFullYear()}`;
  return `${wd}, ${mo} ${d.getDate()}${year}, ${time}`;
}

const decimals = (step) => (step >= 1 ? 0 : step >= 0.1 ? 1 : 2);
const same = (a, b) => JSON.stringify(sparse(a)) === JSON.stringify(sparse(b));
const title = (name) => name.charAt(0).toUpperCase() + name.slice(1);
const familyOf = (e) => (e.where === 'Yours' ? 'Yours' : e.family);

export function buildEditor(face, viewControls, store, meanings) {
  const view = (() => {
    const start = { strength: 1, doing: 'idle', onlyChanges: false, open: {}, fadeToRest: false, background: 'Black' };
    try {
      return { ...start, ...JSON.parse(sessionStorage.getItem(UI_KEY) || '{}') };
    } catch {
      return start;
    }
  })();
  const keepView = () => sessionStorage.setItem(UI_KEY, JSON.stringify(view));

  let name = view.name && store.get(view.name) ? view.name : 'happy';
  let showing = null; // a version's id, or DRAFT
  let values = { ...DEFAULTS };
  // Neutral as Hiro shows it (the version it uses), or as it is being changed: what strength blends from and what
  // the orange labels compare with.
  const neutralNow = () => (name === 'neutral' ? values : (valuesOf(store.data, 'neutral') ?? DEFAULTS));
  let linked = {}; // per sided group or part: both sides move together
  let deleteArmed = false;

  const card = document.getElementById('card');
  const sides = { left: document.getElementById('left-values'), right: document.getElementById('right-values') };
  const filters = [document.getElementById('left-filter'), document.getElementById('right-filter')];
  const barTop = document.getElementById('bar-top');
  const barBottom = document.getElementById('bar-bottom');

  // How the chosen expression is shown: at its strength; with "Fade to rest", held for its time, then faded.
  const show = (jolt) => face.show(values, view.strength, { jolt, hold: view.fadeToRest ? values.hold : Infinity, base: neutralNow() });

  // --- Choosing ----------------------------------------------------------------------------------------------
  function select(n, id = null) {
    name = n;
    view.name = n;
    keepView();
    deleteArmed = false;
    const draft = store.draft(n);
    if (id === null) id = draft ? DRAFT : store.usedId(n);
    showing = id;
    values = full(id === DRAFT ? draft.values : (store.version(n, id)?.values ?? {}));
    linked = {};
    for (const g of GROUPS) {
      if (g.sided) linked[g.id] = sidesMatch(g.parts.flatMap((p) => p.fields));
      for (const p of g.parts) if (p.sided) linked[`${g.id}:${p.title}`] = sidesMatch(p.fields);
    }
    show(true);
    renderCard();
    renderGroups();
  }

  function sidesMatch(fields) {
    return fields.every((f) => Math.abs(values[`${f.key}_L`] - values[`${f.key}_R`]) < 1e-6);
  }

  function baseVersion() {
    const id = showing === DRAFT ? store.draft(name)?.from : showing;
    return store.version(name, id);
  }

  // A value moved: the face shows it at once, and it is kept as this expression's unsaved changes.
  function change(keys, v) {
    for (const k of keys) values[k] = v;
    const base = baseVersion();
    const before = showing;
    if (base && same(values, full(base.values))) {
      store.clearDraft(name);
      showing = base.id;
    } else {
      store.setDraft(name, base?.id ?? null, values);
      showing = DRAFT;
    }
    show(false);
    if (before !== showing) renderCard();
    for (const k of keys) rows.get(k)?.();
  }

  // --- The expression card, under the face ------------------------------------------------------------------
  // The expression's name opens the picker; the arrows beside it step to the next or the one before, and the small
  // arrows above step through the families. The version shown is a small button that opens the list of versions.
  const families = () => {
    const all = store.list();
    return [...FAMILIES, 'Yours'].filter((f) => all.some((x) => familyOf(x) === f));
  };
  // Every expression in the picker's order: family by family.
  const ordered = () => {
    const all = store.list();
    return families().flatMap((f) => all.filter((x) => familyOf(x) === f).map((x) => x.name));
  };
  function step(by) {
    const list = ordered();
    select(list[(list.indexOf(name) + by + list.length) % list.length]);
  }
  function stepFamily(by) {
    const fams = families();
    const next = fams[(fams.indexOf(familyOf(store.get(name))) + by + fams.length) % fams.length];
    select(store.list().find((x) => familyOf(x) === next).name);
  }

  function renderCard() {
    const e = store.get(name);
    const used = store.usedId(name);
    const base = baseVersion();
    const arrow = (text, label, run, cls = 'arrow') => el('button', { class: cls, title: label, 'aria-label': label, text, onclick: run });
    const versionLabel = showing === DRAFT ? 'Changes, not kept' : (base?.label ?? '');
    const draftActions =
      showing === DRAFT
        ? el('div', { class: 'actions' }, el('button', { class: 'btn primary', onclick: keepVersion, text: 'Keep as a version' }), el('button', { class: 'btn', onclick: undo, text: 'Undo changes' }))
        : '';
    card.replaceChildren(
      el(
        'div',
        { class: 'family-step' },
        arrow('‹', 'The family before', () => stepFamily(-1), 'arrow small'),
        el('span', { text: familyOf(e) }),
        arrow('›', 'The next family', () => stepFamily(1), 'arrow small'),
      ),
      el(
        'div',
        { class: 'card-title' },
        arrow('◀', 'The expression before (←)', () => step(-1)),
        el(
          'button',
          { class: 'pick-btn', 'aria-haspopup': 'dialog', 'aria-expanded': 'false', title: 'All expressions', onclick: (ev) => openPop(ev.currentTarget, 'picker') },
          el('span', { class: 'pick-name', text: title(name) }),
          el('span', { class: 'caret', text: '▾' }),
        ),
        arrow('▶', 'The next expression (→)', () => step(1)),
        el(
          'button',
          {
            class: `version-btn${showing === DRAFT ? ' draft' : ''}`,
            'aria-haspopup': 'dialog',
            title: 'Versions',
            onclick: (ev) => openPop(ev.currentTarget, 'versions'),
          },
          showing === DRAFT ? el('span', { class: 'dot' }) : null,
          versionLabel,
          showing !== DRAFT && showing === used ? el('span', { class: 'star', title: 'The version Hiro uses', text: '★' }) : null,
          el('span', { class: 'caret', text: '▾' }),
        ),
      ),
      meaningBox(),
      draftActions,
    );
  }

  /** The feeling's meaning, changed in place and kept when it is left (Enter, or a click away); none for an
   *  expression that isn't one of the core's feelings. */
  function meaningBox() {
    const words = meanings.get(name);
    if (words === null) return null;
    const box = el('textarea', { class: 'meaning', rows: '2', 'aria-label': `The meaning of ${name}`, title: 'Meaning' });
    box.value = words;
    const keep = async () => {
      if (!box.value.trim()) box.value = meanings.get(name);
      else if (await meanings.set(name, box.value)) box.classList.add('kept');
    };
    box.addEventListener('change', keep);
    box.addEventListener('input', () => box.classList.remove('kept'));
    box.addEventListener('keydown', (ev) => {
      // Enter keeps it; the arrow keys move inside the words, never to another expression
      ev.stopPropagation();
      if (ev.key === 'Enter') {
        ev.preventDefault();
        box.blur();
      }
    });
    return box;
  }

  // One small card at a time opens above the expression card: the picker, or the versions.
  let pop = null;
  function openPop(anchor, kind) {
    const was = pop?.kind;
    closePop();
    if (was === kind) return;
    const box = el('div', { class: `pop ${kind}`, role: 'dialog', 'aria-label': kind === 'picker' ? 'Expressions' : 'Versions' });
    pop = { kind, box, anchor };
    anchor.setAttribute('aria-expanded', 'true');
    if (kind === 'picker') drawPicker(box);
    else drawVersions(box);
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
    pop.anchor.setAttribute('aria-expanded', 'false');
    pop = null;
    document.removeEventListener('pointerdown', outside);
  }

  // The picker: families on its left, the chosen family's expressions on its right; at its foot, a new expression,
  // this one duplicated, its values copied, and its name for one of Michel's.
  function drawPicker(box) {
    let fam = familyOf(store.get(name));
    const draw = () => {
      const all = store.list();
      const e = store.get(name);
      box.replaceChildren(
        el(
          'div',
          { class: 'picker-body' },
          el(
            'div',
            { class: 'families' },
            ...families().map((f) =>
              el('button', { class: `family${f === fam ? ' on' : ''}`, onclick: () => ((fam = f), draw()) }, f, el('span', { class: 'n', text: String(all.filter((x) => familyOf(x) === f).length) })),
            ),
          ),
          el(
            'div',
            { class: 'names' },
            ...all
              .filter((x) => familyOf(x) === fam)
              .map((x) =>
                el(
                  'button',
                  { class: `name-btn${x.name === name ? ' on' : ''}`, onclick: () => (closePop(), select(x.name)) },
                  el('span', { class: 'grow', text: title(x.name) }),
                  store.draft(x.name) ? el('span', { class: 'dot', title: 'Changes not kept' }) : null,
                  x.where === 'Yours' ? null : el('span', { class: `chip chip-${x.where.replace(' ', '-').toLowerCase()}`, text: x.where }),
                ),
              ),
          ),
        ),
        el(
          'div',
          { class: 'pop-foot' },
          el('button', { class: 'btn', onclick: () => (closePop(), newExpression()), text: '+ New expression' }),
          el('button', { class: 'btn', onclick: () => (closePop(), duplicate()), text: `Duplicate ${title(name)}` }),
          el('button', { class: 'btn', onclick: copyValues, text: 'Copy values' }),
          e.where === 'Yours'
            ? el('input', {
                class: 'name-input',
                value: name,
                'aria-label': 'Name',
                onchange: (ev) => {
                  const to = store.rename(name, ev.target.value);
                  closePop();
                  select(to, showing === DRAFT ? DRAFT : showing.replace(`${name}:`, `${to}:`));
                },
              })
            : null,
          el('span', { class: 'feedback', id: 'feedback' }),
        ),
      );
    };
    draw();
  }

  // The versions: every version of this expression, newest first, the one Hiro uses starred; at its foot, what can
  // be done with the version shown.
  function drawVersions(box) {
    const e = store.get(name);
    const used = store.usedId(name);
    const draft = store.draft(name);
    const base = baseVersion();
    const rowOf = (id, label, meta, star) =>
      el(
        'button',
        { class: `vrow${showing === id ? ' on' : ''}`, onclick: () => (closePop(), select(name, id)) },
        el('span', { class: 'v-label', text: label }),
        el('span', { class: 'star', title: star ? 'The version Hiro uses' : '', text: star ? '★' : '' }),
        el('span', { class: 'v-meta', text: meta }),
      );
    const foot = [];
    if (showing !== DRAFT && showing !== used) foot.push(el('button', { class: 'btn', onclick: () => (store.use(name, showing), closePop(), renderCard()), text: '★ Use in Hiro' }));
    if (showing !== DRAFT && base?.by === 'Michel') {
      foot.push(
        el('button', {
          class: `btn${deleteArmed ? ' danger' : ''}`,
          onclick: () => {
            if (!deleteArmed) {
              deleteArmed = true;
              return drawVersions(box);
            }
            closePop();
            store.remove(name, base.id);
            select(store.get(name) ? name : 'neutral');
          },
          text: deleteArmed ? `Delete ${base.label}?` : 'Delete version',
        }),
      );
    }
    box.replaceChildren(
      el(
        'div',
        { class: 'vlist' },
        draft ? rowOf(DRAFT, 'Changes, not kept', `From ${store.version(name, draft.from)?.label ?? 'neutral'}`, false) : null,
        ...[...e.versions].reverse().map((v) => rowOf(v.id, v.label, `${v.from ? `From ${store.version(name, v.from)?.label ?? v.from} · ` : ''}${when(v.at)}`, v.id === used)),
      ),
      foot.length ? el('div', { class: 'pop-foot' }, ...foot) : '',
    );
  }

  // The arrow keys step through the expressions (← →) and the families (↑ ↓), unless a value has the keyboard.
  document.addEventListener('keydown', (ev) => {
    if (ev.key === 'Escape') return closePop();
    // The arrows step through expressions only on their own tab.
    if (document.body.dataset.tab !== 'expressions') return;
    if (ev.target.closest?.('input, textarea, select') || ev.ctrlKey || ev.metaKey || ev.altKey) return;
    const keys = { ArrowLeft: () => step(-1), ArrowRight: () => step(1), ArrowUp: () => stepFamily(-1), ArrowDown: () => stepFamily(1) };
    if (!keys[ev.key]) return;
    ev.preventDefault();
    closePop();
    keys[ev.key]();
  });

  // Above each side's values: all of them, or only those the expression changes from neutral (both sides follow).
  function filterBox() {
    const pick = (only, label) =>
      el('button', {
        role: 'radio',
        'aria-checked': String(view.onlyChanges === only),
        class: view.onlyChanges === only ? 'on' : '',
        text: label,
        onclick: () => {
          view.onlyChanges = only;
          keepView();
          renderGroups();
        },
      });
    return el('div', { class: 'seg', role: 'radiogroup', 'aria-label': 'Values shown' }, pick(false, 'All values'), pick(true, 'Only what it changes'));
  }

  function newExpression() {
    const made = store.create('new expression', neutralNow());
    select(made.name, made.version.id);
  }

  function keepVersion() {
    const base = baseVersion();
    const v = store.keep(name, values, base?.id ?? null);
    select(name, v.id);
  }

  function undo() {
    const base = baseVersion();
    store.clearDraft(name);
    select(name, base?.id ?? store.usedId(name));
  }

  function duplicate() {
    const e = store.get(name);
    const base = baseVersion();
    const made = store.create(name, values, base ? `${title(name)}, ${base.label}` : null);
    select(made.name, made.version.id);
  }

  async function copyValues() {
    const base = baseVersion();
    const text = JSON.stringify({ expression: name, version: showing === DRAFT ? `changes to ${base?.label}` : base?.label, values: sparse(values) }, null, 2);
    const out = document.getElementById('feedback');
    try {
      await navigator.clipboard.writeText(text);
      out.textContent = 'Copied.';
      out.className = 'feedback ok';
    } catch {
      out.textContent = 'The browser refused to copy.';
      out.className = 'feedback bad';
    }
  }

  // --- The values, on both sides of the face ------------------------------------------------------------------
  const rows = new Map(); // key → its row's refresh

  function renderGroups() {
    rows.clear();
    for (const f of filters) f.replaceChildren(filterBox());
    const moved = changedFrom(values, neutralNow());
    for (const [side, box] of Object.entries(sides)) {
      const groups = GROUPS.filter((g) => LEFT.includes(g.id) === (side === 'left'));
      box.replaceChildren(...groups.map((g) => group(g, moved)).filter(Boolean));
    }
  }

  function group(g, moved) {
    const keys = g.parts.flatMap((p) => p.fields.flatMap((f) => (g.sided || p.sided ? SIDES.map((s) => `${f.key}_${s}`) : [f.key])));
    const count = keys.filter((k) => moved.has(k)).length;
    if (view.onlyChanges && !count) return null;
    return el(
      'details',
      { class: 'group', open: view.open[g.id] ?? true, ontoggle: (ev) => ((view.open[g.id] = ev.target.open), keepView()) },
      el(
        'summary',
        {},
        el('span', { text: g.title }),
        count ? el('span', { class: 'count', title: 'Values it changes from neutral', text: String(count) }) : null,
        g.sided ? linkBox(g.id, g.parts.flatMap((p) => p.fields), 'Both eyes the same') : null,
      ),
      ...g.parts.map((p) => part(g, p, moved)).filter(Boolean),
    );
  }

  function linkBox(id, fields, label) {
    return el(
      'label',
      { class: 'check small', onclick: (ev) => ev.stopPropagation() },
      el('input', {
        type: 'checkbox',
        checked: linked[id],
        onchange: (ev) => {
          linked[id] = ev.target.checked;
          // Linking makes the right side follow the left.
          if (linked[id]) for (const f of fields) if (values[`${f.key}_R`] !== values[`${f.key}_L`]) change([`${f.key}_R`], values[`${f.key}_L`]);
          renderGroups();
        },
      }),
      label,
    );
  }

  function part(g, p, moved) {
    const sided = g.sided || p.sided;
    const linkId = g.sided ? g.id : `${g.id}:${p.title}`;
    const fields = p.fields.filter((f) => !view.onlyChanges || (sided ? SIDES.some((s) => moved.has(`${f.key}_${s}`)) : moved.has(f.key)));
    if (!fields.length) return null;
    return el(
      'div',
      { class: 'part' },
      p.title || p.sided ? el('div', { class: 'part-head' }, el('span', { text: p.title }), p.sided ? linkBox(linkId, p.fields, 'Both sides the same') : null) : null,
      ...fields.map((f) => (sided ? sidedRow(f, linked[linkId]) : row(f.key, f.label))),
    );
  }

  function sidedRow(f, together) {
    if (together) return row(`${f.key}_L`, f.label, [`${f.key}_L`, `${f.key}_R`]);
    return el('div', { class: 'pair' }, el('div', { class: 'pair-label', text: f.label }), row(`${f.key}_L`, 'Left', null, true), row(`${f.key}_R`, 'Right', null, true));
  }

  // One value: its label, a slider with neutral's place marked, the number, and a reset to the version's value.
  function row(key, label, keys = null, sub = false) {
    const f = FIELD[key];
    const targets = keys ?? [key];
    const reset = el('button', {
      class: 'reset',
      title: 'Back to the version',
      'aria-label': `${label}: back to the version`,
      text: '↺',
      onclick: () => change(targets, full(baseVersion()?.values ?? {})[key]),
    });
    let controls;
    let refresh;
    if (f.colour) {
      const pick = el('input', { type: 'color', value: values[key].toLowerCase(), 'aria-label': label, oninput: (ev) => change(targets, ev.target.value.toUpperCase()) });
      const hex = el('span', { class: 'hex' });
      controls = [pick, hex];
      refresh = () => {
        pick.value = values[key].toLowerCase();
        hex.textContent = values[key];
      };
    } else {
      const dec = decimals(f.step);
      const range = el('input', {
        type: 'range',
        min: f.min,
        max: f.max,
        step: f.step,
        value: values[key],
        'aria-label': label,
        style: `--n:${((neutralNow()[key] - f.min) / (f.max - f.min)) * 100}%`,
        oninput: (ev) => change(targets, Number(ev.target.value)),
      });
      const num = el('input', {
        type: 'number',
        class: 'num',
        step: f.step,
        value: values[key].toFixed(dec),
        'aria-label': `${label}, number`,
        onfocus: (ev) => ev.target.select(),
        onchange: (ev) => {
          const v = Number(ev.target.value);
          if (Number.isFinite(v)) change(targets, v);
        },
      });
      controls = [range, num];
      refresh = () => {
        range.value = values[key];
        if (document.activeElement !== num) num.value = values[key].toFixed(dec);
      };
    }
    // Orange: this expression changes it from neutral. Hovering the label says neutral's value.
    const neutral = f.colour ? neutralNow()[key] : neutralNow()[key].toFixed(decimals(f.step));
    const lab = el('span', { class: 'label', text: label, title: `${f.label}: neutral is ${neutral}` });
    const box = el('div', { class: `row${sub ? ' sub' : ''}` }, lab, ...controls, reset);
    const update = () => {
      refresh();
      const base = full(baseVersion()?.values ?? {});
      const differs = (k) => (f.colour ? values[k] !== base[k] : Math.abs(values[k] - base[k]) > 1e-6);
      const n = neutralNow();
      const fromNeutral = (k) => (f.colour ? values[k].toUpperCase() !== n[k].toUpperCase() : Math.abs(values[k] - n[k]) > 1e-6);
      box.classList.toggle('moved', targets.some(fromNeutral));
      box.classList.toggle('edited', targets.some(differs));
    };
    update();
    for (const k of targets) rows.set(k, update);
    return box;
  }

  // --- Above the face: the background, the zoom --------------------------------------------------------------
  function renderBarTop() {
    const [zMin, zMax] = viewControls.zoomRange;
    const zoom = el('input', {
      type: 'range',
      min: Math.log(zMin),
      max: Math.log(zMax),
      step: 0.01,
      value: Math.log(viewControls.zoom()),
      'aria-label': 'Zoom',
      oninput: (ev) => viewControls.setZoom(Math.exp(Number(ev.target.value))),
    });
    const pct = el('span', { class: 'num-out' });
    viewControls.onZoom((z) => {
      if (document.activeElement !== zoom) zoom.value = String(Math.log(z));
      pct.textContent = `${Math.round(z * 100)}%`;
    });
    pct.textContent = `${Math.round(viewControls.zoom() * 100)}%`;
    const backgrounds = el(
      'div',
      { class: 'pills', role: 'radiogroup', 'aria-label': 'Background' },
      ...viewControls.backgrounds.map((b) =>
        el('button', {
          role: 'radio',
          'aria-checked': String(view.background === b),
          class: `pill${view.background === b ? ' on' : ''}`,
          text: b,
          onclick: () => {
            view.background = b;
            keepView();
            viewControls.setBackground(b);
            for (const pill of backgrounds.children) {
              const on = pill.textContent === b;
              pill.classList.toggle('on', on);
              pill.setAttribute('aria-checked', String(on));
            }
          },
        }),
      ),
    );
    barTop.replaceChildren(
      backgrounds,
      el('div', { class: 'bar-line' }, el('label', { class: 'slider' }, 'Zoom', zoom, pct), el('button', { class: 'pill', onclick: () => viewControls.reset(), text: 'Reset view' })),
    );
  }

  // --- Under the face: how the expression is shown -----------------------------------------------------------
  function renderBarBottom() {
    const doings = [
      ['idle', 'Idle'],
      ['listening', 'Listening'],
      ['thinking', 'Thinking'],
      ['speaking', 'Speaking'],
    ];
    const pct = el('span', { class: 'num-out', text: `${Math.round(view.strength * 100)}%` });
    const toggle = (label, on, run) =>
      el('button', {
        class: `pill${on ? ' on' : ''}`,
        'aria-pressed': String(on),
        text: label,
        onclick: () => {
          run();
          keepView();
          renderBarBottom();
        },
      });
    barBottom.replaceChildren(
      el(
        'div',
        { class: 'bar-line' },
        el('span', { class: 'badge', text: 'Mockup' }),
        ...doings.map(([k, label]) =>
          toggle(label, view.doing === k, () => {
            view.doing = k;
            face.setDoing(k);
          }),
        ),
      ),
      el(
        'div',
        { class: 'bar-line' },
        el(
          'label',
          { class: 'slider' },
          'Strength',
          el('input', {
            type: 'range',
            min: 0,
            max: 1,
            step: 0.05,
            value: view.strength,
            'aria-label': 'Strength',
            oninput: (ev) => {
              view.strength = Number(ev.target.value);
              pct.textContent = `${Math.round(view.strength * 100)}%`;
              keepView();
              show(false);
            },
          }),
          pct,
        ),
        toggle('Fade to rest', view.fadeToRest, () => {
          view.fadeToRest = !view.fadeToRest;
          show(false);
        }),
        el('button', { class: 'pill', onclick: play, title: 'From neutral: it arrives, holds, then fades to rest', text: 'Play' }),
        toggle('Looks at the mouse', face.watchMouse, () => {
          face.watchMouse = !face.watchMouse;
          if (!face.watchMouse) face.lookAway();
        }),
      ),
    );
  }

  // Neutral first, then the expression arrives, holds for its time and fades to rest, as in Hiro.
  let playing = null;
  function play() {
    clearTimeout(playing);
    face.show(neutralNow(), 1, { jolt: false, base: neutralNow() });
    playing = setTimeout(() => face.show(values, view.strength, { hold: values.hold, base: neutralNow() }), 1200);
  }

  face.setDoing(view.doing);
  viewControls.setBackground(view.background);
  renderBarTop();
  renderBarBottom();
  select(name);
}
