import * as THREE from 'three';
import { OrbitControls } from 'three/addons/controls/OrbitControls.js';

// Inspecting the head: turning it with the mouse, pulling its parts apart, and a list of its parts to show or
// hide. None of it is Hiro's: it is for looking at the model.

// --- Kept across a reload: the view, the explode and the parts list, for this tab only -------------------------
const KEPT = 'hiro-inspect';
const kept = (() => {
  try {
    return JSON.parse(sessionStorage.getItem(KEPT)) ?? {};
  } catch {
    return {};
  }
})();
const keepers = [];
window.addEventListener('pagehide', () => {
  const state = {};
  for (const keep of keepers) keep(state);
  sessionStorage.setItem(KEPT, JSON.stringify(state));
});

// --- New models: the page reloads when Blender writes them --------------------------------------------------------
// Vite doesn't watch public/, so the page asks for parts.json each second; build_parts.py writes it last, with the
// build's time, so a change means every part is on disk.
function watchModels() {
  if (!import.meta.env.DEV) return;
  let first = null;
  const look = async () => {
    try {
      const text = await (await fetch('/models/parts.json', { cache: 'no-store' })).text();
      if (first === null) first = text;
      else if (text !== first) return location.reload();
    } catch {
      // The file is being written, or the server is restarting: ask again next time.
    }
    setTimeout(look, 1000);
  };
  look();
}

// --- Looking: drag turns the head, the wheel zooms, Alt+drag (or the right button) moves it ----------------------
export function createLook(camera, dom, centreY) {
  const controls = new OrbitControls(camera, dom);
  controls.enableDamping = true;
  controls.dampingFactor = 0.12;
  controls.zoomToCursor = true;
  controls.target.set(0, centreY, 0);
  let home = 0;
  let moved = false;
  // How near and how far the wheel goes, from where the view starts: the zoom slider's range too.
  const NEAREST = 0.1;
  const FARTHEST = 2.5;
  const offset = new THREE.Vector3();
  controls.addEventListener('start', () => {
    moved = true;
  });
  // OrbitControls moves on Ctrl or Shift + drag; Alt is added here, read before the controls see the press.
  const turn = controls.mouseButtons.LEFT;
  dom.addEventListener(
    'pointerdown',
    (e) => {
      controls.mouseButtons.LEFT = e.altKey ? THREE.MOUSE.PAN : turn;
    },
    { capture: true },
  );
  // Alt alone opens the browser's menu on Windows, which takes the keyboard away from the page.
  for (const type of ['keydown', 'keyup']) {
    window.addEventListener(type, (e) => {
      if (e.key === 'Alt') e.preventDefault();
    });
  }

  function place() {
    camera.position.set(0, centreY, home);
    controls.target.set(0, centreY, 0);
    camera.lookAt(controls.target);
    controls.update();
  }

  if (kept.view) {
    moved = true;
    camera.position.fromArray(kept.view.position);
    controls.target.fromArray(kept.view.target);
    controls.update();
  }
  keepers.push((state) => {
    if (moved) state.view = { position: camera.position.toArray(), target: controls.target.toArray() };
  });

  return {
    // The page fits the head at this distance; the view goes there until the person moves it.
    fit(dist) {
      home = dist;
      controls.minDistance = dist * NEAREST;
      controls.maxDistance = dist * FARTHEST;
      camera.near = Math.max(0.05, dist * 0.004);
      camera.far = dist * 4;
      if (!moved) place();
    },
    reset() {
      moved = false;
      place();
    },
    // The zoom, as the wheel sets it: 1 where the view starts, 2 twice as near.
    zoomRange: [1 / FARTHEST, 1 / NEAREST],
    zoom() {
      return home / camera.position.distanceTo(controls.target);
    },
    setZoom(z) {
      offset.subVectors(camera.position, controls.target).setLength(home / z);
      camera.position.copy(controls.target).add(offset);
      moved = true;
      controls.update();
    },
    onChange(run) {
      controls.addEventListener('change', run);
    },
    update() {
      controls.update();
    },
  };
}

// --- The parts: their plain names, and where each piece goes when the head is pulled apart -----------------------

const PART_NAMES = {
  segment_top_left: 'Top left segment',
  segment_top_right: 'Top right segment',
  segment_left: 'Left segment',
  segment_right: 'Right segment',
  segment_bottom_left: 'Bottom left segment',
  segment_bottom_right: 'Bottom right segment',
  connector_top: 'Top connector',
  connector_bottom: 'Bottom connector',
  screen: 'Screen',
  strip: 'Top strip',
  headphone_left: 'Left headphone',
  headphone_right: 'Right headphone',
  headband: 'Headband',
};
const GROUPS = [
  ['segment', 'Segments'],
  ['connector', 'Connectors'],
  ['screen', 'Screen'],
  ['strip', 'Top strip'],
  ['headphone', 'Headphones'],
  ['headband', 'Headband'],
];
const PIECE_NAMES = {
  bezel: 'Frame',
  display: 'Dots',
  glass: 'Glass',
  holder: 'Holder',
  shell: 'Shell',
  plate: 'Face plate',
  neon: 'Neon',
  hinge: 'Hinge',
  washer_in: 'Inner washer',
  washer_out: 'Outer washer',
  hinge_cap: 'Hinge cap',
  hinge_light: 'Hinge light',
  body: 'Barrel',
  neck_l: 'Left neck',
  neck_r: 'Right neck',
  band_l: 'Left groove',
  band_r: 'Right groove',
  left: 'Left half',
  right: 'Right half',
};

function pieceName(suffix) {
  if (PIECE_NAMES[suffix]) return PIECE_NAMES[suffix];
  if (suffix.startsWith('connector_')) return `Middle ${pieceName(suffix.slice(10)).toLowerCase()}`;
  return suffix.replace(/_/g, ' ');
}

// Where a piece moves inside its part, at full explode (units; x right, y up, z towards the viewer).
// `inward` is +1 for the left headphone and -1 for the right: towards the head.
function pieceMove(kind, suffix, inward) {
  const spool = { body: [0, 0, 0], neck_l: [-0.55, 0, 0], neck_r: [0.55, 0, 0], band_l: [-0.3, 0, 0], band_r: [0.3, 0, 0] };
  if (kind === 'screen') return { bezel: [0, 0, 0], display: [0, 0, 1.4], glass: [0, 0, 2.8] }[suffix];
  if (kind === 'strip') return { holder: [0, 0, 0], display: [0, 0, 1.0] }[suffix];
  if (kind === 'connector') return spool[suffix];
  if (kind === 'headband') {
    if (suffix === 'left') return [-0.7, 0, 0];
    if (suffix === 'right') return [0.7, 0, 0];
    const m = spool[suffix.replace('connector_', '')];
    return m && [m[0] * 0.7, 0.5, 0];
  }
  if (kind === 'headphone') {
    const out = -inward;
    return {
      shell: [0, 0, 0],
      plate: [inward * 1.0, 0, 0.5],
      neon: [inward * 1.9, 0, 0.5],
      hinge: [0, 1.0, 0],
      washer_in: [inward * 0.45, 1.0, 0],
      washer_out: [out * 0.45, 1.0, 0],
      hinge_cap: [out * 0.8, 1.0, 0],
      hinge_light: [out * 1.1, 1.0, 0],
    }[suffix];
  }
  return null;
}

// --- The inspector: the explode slider above the view and the parts list on the left ----------------------------
export function buildInspector(rig, look) {
  addStyle();
  rig.neck.updateMatrixWorld(true);
  const toHead = rig.head.matrixWorld.clone().invert();
  const box = new THREE.Box3();
  const centreOf = (obj) => box.setFromObject(obj).applyMatrix4(toHead).getCenter(new THREE.Vector3());

  const all = new THREE.Box3();
  const parts = [];
  for (const name of Object.keys(rig.parts)) {
    const root = rig.head.children.find((c) => c.name === name);
    if (!root) continue;
    const kind = GROUPS.find(([k]) => name.startsWith(k))?.[0] ?? 'other';
    const inward = name.endsWith('_left') ? 1 : -1;
    const meshes = [];
    root.traverse((o) => {
      if (!o.isMesh) return;
      const suffix = o.name.startsWith(name + '_') ? o.name.slice(name.length + 1) : o.name;
      const move = pieceMove(kind, suffix, inward);
      meshes.push({ mesh: o, rest: o.position.clone(), move: new THREE.Vector3(...(move ?? [0, 0, 0])), suffix });
    });
    all.union(box.setFromObject(root).applyMatrix4(toHead));
    parts.push({ name, kind, root, rest: root.position.clone(), centre: centreOf(root), meshes });
  }
  const middle = all.getCenter(new THREE.Vector3());

  // Each part moves away from the head's middle, as far as it already is from it; its pieces move by the table.
  function explode(amount) {
    for (const p of parts) {
      const away = p.centre.clone().sub(middle);
      away.z = 0;
      p.root.position.copy(p.rest).addScaledVector(away, amount * 0.45);
      if (p.meshes.length < 2) continue;
      for (const m of p.meshes) m.mesh.position.copy(m.rest).addScaledVector(m.move, amount);
    }
  }

  // The bar above the view: its first row here, more rows added by the page (`bar` below).
  const bar = el('div', 'inspect-bar');
  const first = el('div', 'inspect-row-top');
  const label = el('label', '', 'Explode');
  const slider = el('input');
  Object.assign(slider, { type: 'range', min: 0, max: 1, step: 0.01, value: 0 });
  const value = el('span', 'inspect-value', '0%');
  slider.addEventListener('input', () => {
    const a = Number(slider.value);
    value.textContent = `${Math.round(a * 100)}%`;
    explode(a);
  });
  // The zoom: the wheel's, as a slider (on a log scale, so each step zooms by the same share).
  const zoomLabel = el('label', '', 'Zoom');
  const zoom = el('input');
  const [zMin, zMax] = look.zoomRange;
  Object.assign(zoom, { type: 'range', min: Math.log(zMin), max: Math.log(zMax), step: 0.01, value: 0 });
  const zoomValue = el('span', 'inspect-value', '100%');
  let zooming = false;
  const showZoom = () => {
    const z = look.zoom();
    if (!zooming) zoom.value = String(Math.log(z));
    zoomValue.textContent = `${Math.round(z * 100)}%`;
  };
  zoom.addEventListener('pointerdown', () => (zooming = true));
  zoom.addEventListener('pointerup', () => (zooming = false));
  zoom.addEventListener('input', () => {
    look.setZoom(Math.exp(Number(zoom.value)));
    showZoom();
  });
  look.onChange(showZoom);
  zoomLabel.append(zoom, zoomValue);
  const resetView = el('button', '', 'Reset view');
  // Back to the view the page starts with: put together again, from the front.
  resetView.onclick = () => {
    look.reset();
    slider.value = '0';
    slider.dispatchEvent(new Event('input'));
  };
  label.append(slider, value);
  first.append(label, zoomLabel, resetView);
  bar.append(first);
  document.body.append(bar);

  // The parts list.
  const allMeshes = parts.flatMap((p) => p.meshes.map((m) => m.mesh));
  const panel = el('div', 'inspect-tree closed'); // closed at first: open, it would cover the head's left side
  const head = el('div', 'inspect-title', 'Parts');
  const body = el('div', 'inspect-body');
  head.onclick = () => panel.classList.toggle('closed');
  const tools = el('div', 'inspect-tools');
  const showAll = el('button', '', 'Show all');
  const hideAll = el('button', '', 'Hide all');
  showAll.onclick = () => setVisible(allMeshes, true);
  hideAll.onclick = () => setVisible(allMeshes, false);
  tools.append(showAll, hideAll);
  body.append(tools);
  panel.append(head, body);
  document.body.append(panel);

  const rows = [];
  let soloed = null; // the row whose "only" is on: its button turns into "all", which shows everything again
  function setVisible(meshes, on) {
    for (const m of meshes) m.visible = on;
    soloed = null;
    refresh();
  }
  function only(r) {
    if (soloed === r) return setVisible(allMeshes, true);
    for (const m of allMeshes) m.visible = r.meshes.includes(m);
    soloed = r;
    refresh();
  }
  function refresh() {
    for (const r of rows) {
      const shown = r.meshes.filter((m) => m.visible).length;
      r.box.checked = shown === r.meshes.length;
      r.box.indeterminate = shown > 0 && shown < r.meshes.length;
      const on = r === soloed;
      r.solo.textContent = on ? 'all' : 'only';
      r.solo.title = on ? 'Show all again' : `Show only: ${r.text}`;
      r.solo.classList.toggle('on', on);
    }
  }

  function row(parent, text, meshes, depth, children) {
    const line = el('div', 'inspect-row');
    line.style.paddingLeft = `${4 + depth * 14}px`;
    const twist = el('span', 'inspect-twist', children ? '▸' : '');
    const b = el('input');
    b.type = 'checkbox';
    b.onchange = () => setVisible(meshes, b.checked);
    const name = el('span', 'inspect-name', text);
    const solo = el('button', 'inspect-only', 'only');
    const r = { box: b, meshes, text, solo, inner: null };
    solo.onclick = () => only(r);
    line.append(twist, b, name, solo);
    parent.append(line);
    rows.push(r);
    if (!children) {
      name.onclick = () => setVisible(meshes, !b.checked);
      return;
    }
    const inner = el('div', 'inspect-children closed');
    parent.append(inner);
    r.inner = inner;
    r.twist = twist;
    const open = () => {
      inner.classList.toggle('closed');
      twist.textContent = inner.classList.contains('closed') ? '▸' : '▾';
    };
    twist.onclick = open;
    name.onclick = open;
    children(inner, depth + 1);
  }

  const pieceRows = (p) => (parent, depth) => {
    for (const m of p.meshes) row(parent, pieceName(m.suffix), [m.mesh], depth);
  };
  for (const [kind, title] of GROUPS) {
    const group = parts.filter((p) => p.kind === kind);
    if (!group.length) continue;
    const meshes = group.flatMap((p) => p.meshes.map((m) => m.mesh));
    if (group.length === 1) {
      // A group of one part (the screen, the strip, the headband) lists that part's pieces directly.
      const p = group[0];
      row(body, title, meshes, 0, p.meshes.length > 1 ? pieceRows(p) : null);
      continue;
    }
    row(body, title, meshes, 0, (parent, depth) => {
      for (const p of group) {
        const pm = p.meshes.map((m) => m.mesh);
        row(parent, PART_NAMES[p.name] ?? p.name, pm, depth, p.meshes.length > 1 ? pieceRows(p) : null);
      }
    });
  }
  // What the page kept from before a reload: the explode, what was hidden, the "only" row, the open rows.
  if (kept.explode) {
    slider.value = kept.explode;
    slider.dispatchEvent(new Event('input'));
  }
  const hidden = new Set(kept.hidden ?? []);
  for (const m of allMeshes) m.visible = !hidden.has(m.name);
  soloed = rows.find((r) => r.text === kept.solo) ?? null;
  if (kept.panelClosed) panel.classList.add('closed');
  for (const r of rows) {
    if (r.inner && kept.open?.includes(r.text)) {
      r.inner.classList.remove('closed');
      r.twist.textContent = '▾';
    }
  }
  keepers.push((state) => {
    state.explode = Number(slider.value);
    state.hidden = allMeshes.filter((m) => !m.visible).map((m) => m.name);
    state.solo = soloed?.text ?? null;
    state.panelClosed = panel.classList.contains('closed');
    state.open = rows.filter((r) => r.inner && !r.inner.classList.contains('closed')).map((r) => r.text);
  });
  refresh();
  showZoom();
  watchModels();
  return { explode, bar };
}

function el(tag, cls = '', text = '') {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text) e.textContent = text;
  return e;
}

function addStyle() {
  const css = `
  .inspect-bar {
    position: fixed; left: 50%; top: 8px; transform: translateX(-50%); z-index: 6;
    display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 5px 10px;
    max-width: var(--between, calc(100vw - 16px)); box-sizing: border-box;
    font: 12px system-ui, sans-serif; color: #dfe7ef;
    background: rgba(20, 23, 28, 0.88); border: 1px solid #2c333d; border-radius: 8px;
  }
  .inspect-row-top { display: flex; flex-wrap: wrap; justify-content: center; align-items: center; gap: 6px 12px; }
  .inspect-bar label { display: flex; align-items: center; gap: 8px; }
  .inspect-bar input[type=range] { width: 100px; accent-color: #5c7cfa; }
  .inspect-value { width: 34px; text-align: right; font-variant-numeric: tabular-nums; color: #9fb3c8; }
  .inspect-row-top button, .inspect-tools button {
    font: 12px system-ui, sans-serif; color: #dfe7ef; background: #2a313b;
    border: 1px solid #3a4452; border-radius: 5px; padding: 3px 9px; cursor: pointer;
  }
  .inspect-row-top button:hover, .inspect-tools button:hover { background: #36404c; }
  .inspect-tree {
    position: fixed; left: var(--beside-left, 8px); top: calc(var(--beside-top, 8px) + 132px); z-index: 6;
    width: 230px; max-height: calc(100% - 170px);
    display: flex; flex-direction: column;
    font: 12px system-ui, sans-serif; color: #dfe7ef;
    background: rgba(20, 23, 28, 0.92); border: 1px solid #2c333d; border-radius: 6px;
  }
  .inspect-title { padding: 5px 8px; font-weight: 600; cursor: pointer; border-bottom: 1px solid #2c333d; }
  .inspect-title::before { content: '▾ '; }
  .inspect-tree.closed .inspect-title::before { content: '▸ '; }
  .inspect-tree.closed .inspect-body { display: none; }
  .inspect-tree.closed { width: auto; }
  .inspect-tree.closed .inspect-title { border-bottom: 0; }
  .inspect-body { overflow-y: auto; padding: 4px 0 6px; }
  .inspect-tools { display: flex; gap: 6px; padding: 2px 8px 6px; }
  .inspect-row { display: flex; align-items: center; gap: 4px; height: 22px; padding-right: 6px; }
  .inspect-row:hover { background: rgba(92, 124, 250, 0.14); }
  .inspect-row input { margin: 0 2px; accent-color: #5c7cfa; }
  .inspect-twist { width: 12px; color: #8a97a8; cursor: pointer; text-align: center; }
  .inspect-name { flex: 1; cursor: pointer; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
  .inspect-only {
    visibility: hidden; font: 11px system-ui, sans-serif; color: #c5d0dc; background: #2a313b;
    border: 1px solid #3a4452; border-radius: 4px; padding: 0 6px; cursor: pointer;
  }
  .inspect-row:hover .inspect-only, .inspect-only.on { visibility: visible; }
  .inspect-only.on { color: #fff; background: #5c7cfa; border-color: #5c7cfa; }
  .inspect-children.closed { display: none; }
  `;
  const style = document.createElement('style');
  style.textContent = css;
  document.head.append(style);
}
