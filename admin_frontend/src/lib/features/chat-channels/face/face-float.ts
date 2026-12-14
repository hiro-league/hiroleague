// mockup (Hiro Row 1 - Body, phase 2): the floating face's size and place, kept inside the window.

/** Where the floating face is and how wide (its height follows: square, room for the subtitles under the head); null
 *  until it is first moved. */
export type FaceFloat = { x: number; y: number; w: number } | null;

export const FACE_RATIO = 1;
export const FACE_MIN_W = 120;
const EDGE = 16;

/** The default size: smaller on a phone. */
export const defaultFaceWidth = (winW: number) => (winW < 640 ? 150 : 240);

/** Keeps a floating face inside the window; null means the default, bottom right. */
export function placeFloat(f: FaceFloat, winW: number, winH: number) {
  const maxW = Math.max(FACE_MIN_W, Math.min(640, winW - 2 * EDGE));
  const w = Math.min(Math.max(f?.w ?? defaultFaceWidth(winW), FACE_MIN_W), maxW);
  const h = w * FACE_RATIO;
  const x = f ? f.x : winW - w - EDGE;
  const y = f ? f.y : winH - h - EDGE;
  return {
    x: Math.min(Math.max(x, 0), Math.max(0, winW - w)),
    y: Math.min(Math.max(y, 0), Math.max(0, winH - h)),
    w,
    h
  };
}
