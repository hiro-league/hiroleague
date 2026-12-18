// The expression editor (Hiro Row 1 - Body, phase 4A): Hiro's own face in the middle (the admin's hiro-face/body,
// mounted as the chat page mounts it), its expressions file read and written by the page (versions.js), and the page
// around it (ui.js).
import { FACE_BACKGROUNDS, mountFace } from '../../../admin_frontend/src/lib/features/hiro-face/body/mount.js';
import { Store } from './versions.js';
import { buildEditor } from './ui.js';
import { buildStripTab } from './strip-ui.js';
import { SignStore } from './strip-store.js';
import { buildActionsTab } from './actions-ui.js';
import { Meanings } from './meanings.js';

const BODY_URL = '/characters/hiro/body/';
const host = document.getElementById('face');
const mounted = await mountFace(host, { bodyUrl: BODY_URL });

// The zoom: 100% is the face at half the size that fills the view (the proof's start); the wheel and the slider move
// it from 40% to ten times.
const ZOOM_RANGE = [0.4, 10];
let zoom = 1;
const zoomWatchers = [];
const viewControls = {
  backgrounds: FACE_BACKGROUNDS,
  setBackground: (name) => mounted.setBackground(name),
  zoomRange: ZOOM_RANGE,
  zoom: () => zoom,
  setZoom(z) {
    zoom = Math.min(ZOOM_RANGE[1], Math.max(ZOOM_RANGE[0], z));
    mounted.setFrame(0, zoom / 2);
    for (const run of zoomWatchers) run(zoom);
  },
  reset() {
    viewControls.setZoom(1);
  },
  onZoom: (run) => zoomWatchers.push(run),
};
viewControls.setZoom(1);
host.addEventListener(
  'wheel',
  (e) => {
    e.preventDefault();
    viewControls.setZoom(zoom * Math.exp(-e.deltaY * 0.0015));
  },
  { passive: false },
);

// What the page asks of the face. It looks at the mouse only while "Looks at the mouse" is on.
const face = {
  watchMouse: false,
  show: (values, strength, options) => mounted.show(values, strength, options),
  setDoing: (doing) => mounted.setDoing(doing),
  lookAway: () => mounted.look(null, null),
};
host.addEventListener('pointermove', (e) => {
  if (!face.watchMouse) return;
  const r = host.getBoundingClientRect();
  // The head's width on screen, as the chat page measures it: the face's own unit for where the mouse is.
  const w = Math.min(r.width, (r.height * 9.9) / 7.9) * (zoom / 2);
  mounted.look((e.clientX - (r.left + r.width / 2)) / w, (e.clientY - (r.top + r.height / 2)) / w);
});
host.addEventListener('pointerleave', () => mounted.look(null, null));

const store = await Store.open((message) => {
  document.getElementById('save-error').textContent = message;
});
// Each feeling's meaning, the core's own words, shown and changed on the expression's card (phase 10).
const meanings = await Meanings.open((message) => {
  document.getElementById('save-error').textContent = message;
});
buildEditor(face, viewControls, store, meanings);

// The tabs: the face's expressions, the top strip's signs (phase 6's prototype), the actions. On the strip's tab the face is
// framed as on the other, a little closer and a little higher so its strip shows well, with the same background and
// zoom above it; the strip says Hiro's name between two plays of the sign.
const TAB_KEY = 'hiro-expression-editor-tab';
const STRIP_ZOOM = 1.25;
const STRIP_LIFT = 0.35;
const signs = await SignStore.open((message) => {
  document.getElementById('save-error').textContent = message;
});
const stripTab = buildStripTab(
  {
    showSign: (values) => mounted.showStripSignValues(values),
    updateSign: (values) => mounted.updateStripSign(values),
  },
  signs,
);
// The actions (laughing, turning off...): its tab plays one over and over, alone or as a reply would on the chat page,
// and keeps their versions in actions.json as the other tabs keep theirs.
const actions = await SignStore.open(
  (message) => {
    document.getElementById('save-error').textContent = message;
  },
  { route: '/__actions', drafts: 'hiro-actions-editor-drafts' },
);
const actionTab = buildActionsTab(
  {
    act: (values, strength, options) => mounted.actValues(values, strength, options),
    setExpression: (name, strength, hold) => mounted.setExpression(name, strength, hold),
    setDoing: (doing) => mounted.setDoing(doing),
    say: (beats) => mounted.say(beats),
    setStripText: (text) => mounted.setStripText(text),
  },
  actions,
  document.getElementById('action-words'),
);
const TABS = ['expressions', 'strip', 'actions'];
let zoomBefore = 1;
let current = null;
function openTab(tab) {
  if (tab === current) return;
  const was = current;
  current = tab;
  document.body.dataset.tab = tab;
  for (const b of document.querySelectorAll('.tab')) {
    const on = b.dataset.tab === tab;
    b.classList.toggle('on', on);
    b.setAttribute('aria-selected', String(on));
  }
  sessionStorage.setItem(TAB_KEY, tab);
  // Leaving a tab.
  if (was === 'strip') {
    stripTab.close();
    mounted.setFocus(null);
    viewControls.setZoom(zoomBefore);
  }
  if (was === 'actions') actionTab.close();
  if (was && was !== 'expressions') mounted.setStripText('');
  // Opening one: the expressions' own page shows what it shows; the others play.
  if (tab === 'strip') {
    zoomBefore = zoom;
    mounted.setFocus('strip', STRIP_LIFT);
    mounted.setStripText('I am Hiro');
    viewControls.setZoom(STRIP_ZOOM);
    stripTab.open();
  } else if (tab === 'actions') {
    mounted.setStripText('I am Hiro');
    actionTab.open();
  }
}
for (const b of document.querySelectorAll('.tab')) b.addEventListener('click', () => openTab(b.dataset.tab));
const saved = sessionStorage.getItem(TAB_KEY);
openTab(TABS.includes(saved) ? saved : 'expressions');
window.hiro = { mounted, store, signs, actions }; // for looking inside from the console
