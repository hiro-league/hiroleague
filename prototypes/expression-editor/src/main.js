// The expression editor (Hiro Row 1 - Body, phase 4A): Hiro's own face in the middle (the admin's hiro-face/body,
// mounted as the chat page mounts it), its expressions file read and written by the page (versions.js), and the page
// around it (ui.js).
import { FACE_BACKGROUNDS, mountFace } from '../../../admin_frontend/src/lib/features/hiro-face/body/mount.js';
import { Store } from './versions.js';
import { buildEditor } from './ui.js';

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
buildEditor(face, viewControls, store);
window.hiro = { mounted, store }; // for looking inside from the console
