// mockup (Hiro Row 1 - Body, phase 2): where Hiro's one face is. It floats where it was dragged, at the size it was
// given; docked, it sits at the top of the chat window when that is open, else in the chat page's card; made small,
// it is a live icon in the top bar. The places it docks into are spots that report their element here, and the face
// lies over the spot it is in: one face, drawn once, moved between them.
import { load, save } from '$kit/state/persist';
import type { FaceFloat } from './face-float';
import { FACE_BACKGROUNDS } from '$lib/features/hiro-face/body/mount.js';

export type FaceMode = 'float' | 'dock' | 'small';
export type FaceSpot = 'window' | 'page' | 'small';
/** What draws the face: WebGPU (WebGL on a device without it), or WebGL. */
export type FaceRenderer = 'WebGPU' | 'WebGL';

const MODES = ['float', 'dock', 'small'] as const;
const isMode = (v: unknown): v is FaceMode => MODES.includes(v as FaceMode);
const isRenderer = (v: unknown): v is FaceRenderer => v === 'WebGPU' || v === 'WebGL';
/** How big the head is drawn inside its frame: from its smallest that still reads, to filling it. */
export const FACE_ZOOM_MIN = 0.6;
const isZoom = (v: unknown): v is number => typeof v === 'number' && v >= FACE_ZOOM_MIN && v <= 1;
const isFloat = (v: unknown): v is FaceFloat =>
  v === null ||
  (typeof v === 'object' &&
    ['x', 'y', 'w'].every((k) => typeof (v as Record<string, unknown>)[k] === 'number'));

let mode = $state<FaceMode>(load('face.mode', 'float', isMode));
let float = $state<FaceFloat>(load('face.float', null, isFloat));
let zoom = $state<number>(load('face.zoom', 1, isZoom));
let renderer = $state<FaceRenderer>(load('face.renderer', 'WebGPU', isRenderer));
// The backgrounds the button cycles through: the proof's moving ones first (Aurora, in Hiro's own colours, to start),
// then plain black.
const BACKGROUNDS: string[] = [...FACE_BACKGROUNDS.filter((b: string) => b !== 'Black'), 'Black'];
const isBackground = (v: unknown): v is string => typeof v === 'string' && BACKGROUNDS.includes(v);
let background = $state<string>(load('face.background', 'Aurora', isBackground));
let seeThrough = $state<boolean>(load('face.seeThrough', false, (v): v is boolean => typeof v === 'boolean'));
const spots = $state<Record<FaceSpot, HTMLElement | null>>({ window: null, page: null, small: null });

function setMode(next: FaceMode) {
  mode = next;
  save('face.mode', next);
}

export const faceDock = {
  get mode() {
    return mode;
  },
  get float() {
    return float;
  },
  get zoom() {
    return zoom;
  },
  /** mockup: kept in this browser; the real build keeps it in the workspace's settings. */
  get renderer() {
    return renderer;
  },
  setRenderer(next: FaceRenderer) {
    renderer = next;
    save('face.renderer', next);
  },
  get background() {
    return background;
  },
  /** The next background, round and round. From see-through, it brings the background back first. */
  nextBackground() {
    if (seeThrough) return this.toggleSeeThrough();
    background = BACKGROUNDS[(BACKGROUNDS.indexOf(background) + 1) % BACKGROUNDS.length];
    save('face.background', background);
  },
  get seeThrough() {
    return seeThrough;
  },
  toggleSeeThrough() {
    seeThrough = !seeThrough;
    save('face.seeThrough', seeThrough);
  },
  /** The mouse wheel: the head a step smaller (or back bigger) inside its frame, within its range. */
  zoomBy(factor: number) {
    zoom = Math.min(1, Math.max(FACE_ZOOM_MIN, zoom * factor));
    save('face.zoom', zoom);
  },
  /** The spot the face lies over now, or null to float (also while docked with no chat open). */
  get spotKind(): FaceSpot | null {
    if (mode === 'small') return spots.small ? 'small' : null;
    if (mode === 'dock') return spots.window ? 'window' : spots.page ? 'page' : null;
    return null;
  },
  get spot(): HTMLElement | null {
    const kind = this.spotKind;
    return kind ? spots[kind] : null;
  },
  /** A chat it can dock into is on screen: the chat window, or a conversation on the chat page. */
  get canDock() {
    return !!(spots.window ?? spots.page);
  },
  dock: () => setMode('dock'),
  undock: () => setMode('float'),
  makeSmall: () => setMode('small'),
  /** From the small icon: back to a floating face. */
  popUp: () => setMode('float'),
  /** The default size and place, floating. */
  reset() {
    float = null;
    save('face.float', null);
    setMode('float');
  },
  moveTo(next: NonNullable<FaceFloat>) {
    float = next;
  },
  /** Kept at the end of a drag or a resize, not on every move. */
  keep() {
    save('face.float', $state.snapshot(float));
  },
  /** `{@attach faceDock.spotOf('page')}`: an element the docked (or small) face lies over while it is on the page. */
  spotOf(kind: FaceSpot) {
    return (el: HTMLElement) => {
      spots[kind] = el;
      return () => {
        if (spots[kind] === el) spots[kind] = null;
      };
    };
  }
};
