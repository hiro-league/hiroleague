// The top strip's text: a small picture of the text (one value per dot), and the ways it moves on the strip.
// The dot font is the classic 5x7 LED font: every letter stays whole however few dots the strip has.

// 95 letters (space to ~), 5 columns each, two hex digits a column, the lowest bit at the top.
const FONT =
  '000000000000005F00000007000700147F147F14242A7F2A12231308646236495522500005030000' +
  '001C2241000041221C0014083E081408083E08080050300000080808080800606000002010080402' +
  '3E5149453E00427F400042615149462141454B311814127F1027454545393C4A4949300171090503' +
  '3649494936064949291E003636000000563600000814224100141414141400412214080201510906' +
  '324979413E7E1111117E7F494949363E414141227F4141221C7F494949417F090909013E4149497A' +
  '7F0808087F00417F41002040413F017F081422417F404040407F020C027F7F0408107F3E4141413E' +
  '7F090909063E4151215E7F09192946464949493101017F01013F4040403F1F2040201F3F4038403F' +
  '631408146307087008076151494543007F41410002040810200041417F0004020102044040404040' +
  '000102040020545454787F484444383844444420384444487F3854545418087E0901020C5252523E' +
  '7F0804047800447D40002040443D007F1028440000417F40007C041804787C080404783844444438' +
  '7C14141408081414187C7C080404084854545420043F4440203C4040207C1C2040201C3C4030403C' +
  '44281028440C5050503C4464544C44000836410000007F0000004136080008082A1C08';

const GLYPH_W = 5;
const GLYPH_H = 7;

// Is this dot of the letter lit? gx 0..4 from the left, gy 0..6 from the top.
function glyphBit(code, gx, gy) {
  const index = code >= 32 && code <= 126 ? code - 32 : 31; // anything else shows as "?"
  const column = parseInt(FONT.substr(index * 10 + gx * 2, 2), 16);
  return (column >> gy) & 1;
}

export const STRIP_FONTS = ['Dot font', 'System font'];
export const STRIP_MOTIONS = [
  'Still',
  'Scroll left',
  'Scroll right',
  'Bounce',
  'Roll up',
  'Roll down',
  'Typewriter',
  'Wave',
  'Decode',
  'Sparkle',
  'Drop in',
];

// The text as a picture: w x h values (0..1), rows from the top. `cell` is one letter's step in dots.
export function buildStripText(text, font, rows) {
  if (font === 'System font') return fromSystemFont(text, rows);
  const scale = Math.max(1, Math.floor((rows - 2) / GLYPH_H));
  const codes = [...text].map((c) => c.charCodeAt(0));
  const cell = (GLYPH_W + 1) * scale;
  const w = Math.max(1, codes.length * cell - scale);
  const h = GLYPH_H * scale;
  const data = new Float32Array(w * h);
  codes.forEach((code, n) => {
    for (let y = 0; y < h; y++) {
      for (let x = 0; x < GLYPH_W * scale; x++) {
        if (glyphBit(code, Math.floor(x / scale), Math.floor(y / scale))) data[y * w + n * cell + x] = 1;
      }
    }
  });
  return { w, h, data, cell, count: codes.length, scale, dotFont: true };
}

// The browser's own font, drawn small: any language, but letters lose their shape on a strip of few dots.
function fromSystemFont(text, rows) {
  const font = `bold ${Math.max(6, rows - 1)}px "Consolas", "Courier New", monospace`;
  const canvas = document.createElement('canvas');
  let ctx = canvas.getContext('2d');
  ctx.font = font;
  const w = Math.max(1, Math.ceil(ctx.measureText(text).width) + 2);
  const cell = Math.max(1, ctx.measureText('M').width);
  canvas.width = w;
  canvas.height = rows;
  ctx = canvas.getContext('2d');
  ctx.fillStyle = '#000';
  ctx.fillRect(0, 0, w, rows);
  ctx.fillStyle = '#fff';
  ctx.textBaseline = 'middle';
  ctx.font = font;
  ctx.fillText(text, 1, rows / 2 + 0.5);
  const img = ctx.getImageData(0, 0, w, rows).data;
  const data = new Float32Array(w * rows);
  for (let i = 0; i < w * rows; i++) {
    const v = img[i * 4] / 255;
    data[i] = v > 0.32 ? Math.min(1, v * 1.4) : 0;
  }
  return { w, h: rows, data, cell, count: text.length, scale: 1, dotFont: false };
}

const clamp01 = (x) => Math.min(1, Math.max(0, x));
const ease = (x) => {
  const c = clamp01(x);
  return c * c * (3 - 2 * c);
};
function hash(a, b) {
  let h = (Math.imul(a | 0, 374761393) + Math.imul(b | 0, 668265263)) | 0;
  h = Math.imul(h ^ (h >>> 13), 1274126177);
  return ((h ^ (h >>> 16)) >>> 0) / 4294967296;
}

/** How long one text takes to roll away while the next rolls in, when the words change (as in Hiro's admin). */
export const STRIP_ROLL_SECONDS = 0.6;

/** One text rolling up and out while the next rolls up from below into its place; `e` goes 0 to 1 through it. */
export function drawStripRoll(screen, from, to, e) {
  const { cols, rows, values } = screen;
  values.fill(0);
  const at = (bmp, dy) => {
    const ox = Math.round((cols - bmp.w) / 2);
    const oy = Math.round((rows - bmp.h) / 2) + dy;
    for (let y = 0; y < bmp.h; y++) {
      const sy = oy + y;
      if (sy < 0 || sy >= rows) continue;
      for (let x = 0; x < bmp.w; x++) {
        const v = bmp.data[y * bmp.w + x];
        const sx = ox + x;
        if (v <= 0 || sx < 0 || sx >= cols) continue;
        const i = (rows - 1 - sy) * cols + sx; // the screen's image runs bottom-up
        if (v > values[i]) values[i] = v;
      }
    }
  };
  if (from) at(from, -Math.round(e * rows));
  at(to, Math.round((1 - e) * rows));
}

// Draw the text on the strip as it stands at `time`, moving the chosen way.
export function drawStripText(screen, bmp, motion, time, speed) {
  const { cols, rows, values } = screen;
  values.fill(0);
  const t = time * Math.max(0.05, speed);
  const cx = Math.round((cols - bmp.w) / 2); // the text's left edge when centred
  const cy = Math.round((rows - bmp.h) / 2); // its top edge when centred
  const HOLD = 3; // seconds the whole text stays readable in the ways that come and go

  // The screen's image runs bottom-up; the text's picture runs top-down.
  const put = (x, y, v) => {
    if (v <= 0 || x < 0 || x >= cols || y < 0 || y >= rows) return;
    const i = (rows - 1 - y) * cols + x;
    if (v > values[i]) values[i] = v;
  };
  const blit = (ox, oy, x0 = 0, x1 = bmp.w, keep = null) => {
    for (let y = 0; y < bmp.h; y++) {
      for (let x = Math.max(0, x0); x < Math.min(bmp.w, x1); x++) {
        const v = bmp.data[y * bmp.w + x];
        if (v && (!keep || keep(x, y))) put(ox + x, oy + y, v);
      }
    }
  };
  const cellStart = (n) => Math.round(n * bmp.cell);

  switch (motion) {
    case 'Scroll left':
    case 'Scroll right': {
      const travelled = (t * 14) % (bmp.w + cols);
      blit(Math.round(motion === 'Scroll left' ? cols - travelled : travelled - bmp.w), cy);
      break;
    }
    case 'Bounce': {
      // Side to side, slowing at each end: across the free room, or across the overflow of a long text.
      const room = cols - bmp.w;
      blit(Math.round(room * (0.5 - 0.5 * Math.cos(t * 1.2))), cy);
      break;
    }
    case 'Roll up':
    case 'Roll down': {
      const ph = t % (HOLD + 1.8);
      const dir = motion === 'Roll up' ? 1 : -1;
      const far = cy + bmp.h + 1;
      let y = cy;
      if (ph < 0.6) y = cy + dir * (1 - ease(ph / 0.6)) * far;
      else if (ph > 0.6 + HOLD) y = cy - dir * ease((ph - 0.6 - HOLD) / 0.6) * far;
      if (ph < 1.2 + HOLD) blit(cx, Math.round(y));
      break;
    }
    case 'Typewriter': {
      const step = 0.12;
      const ph = t % (bmp.count * step + HOLD + 0.5);
      if (ph > bmp.count * step + HOLD) break;
      const n = Math.min(bmp.count, Math.floor(ph / step));
      blit(cx, cy, 0, cellStart(n));
      // The cursor: solid while typing, blinking once the text is out.
      if (n < bmp.count || t % 0.7 < 0.35) {
        const width = Math.max(1, Math.round(bmp.cell * 0.8));
        for (let y = 0; y < bmp.h; y++) for (let x = 0; x < width; x++) put(cx + cellStart(n) + x, cy + y, 0.8);
      }
      break;
    }
    case 'Wave': {
      const amp = Math.max(1, cy);
      for (let x = 0; x < bmp.w; x++) {
        const dy = Math.round(amp * Math.sin(x * 0.22 - t * 4));
        blit(cx, cy + dy, x, x + 1);
      }
      break;
    }
    case 'Decode': {
      // Each letter flickers through random ones, then settles, from left to right.
      const settle = (n) => 0.3 + n * 0.09;
      const ph = t % (settle(bmp.count) + HOLD + 0.4);
      if (ph > settle(bmp.count) + HOLD) break;
      const tick = Math.floor(t * 16);
      for (let n = 0; n < bmp.count; n++) {
        const x0 = cellStart(n);
        if (ph >= settle(n)) {
          blit(cx, cy, x0, cellStart(n + 1));
        } else if (bmp.dotFont) {
          const code = 33 + Math.floor(hash(n, tick) * 94);
          const k = bmp.scale;
          for (let y = 0; y < bmp.h; y++) {
            for (let x = 0; x < GLYPH_W * k; x++) {
              if (glyphBit(code, Math.floor(x / k), Math.floor(y / k))) put(cx + x0 + x, cy + y, 0.75);
            }
          }
        } else {
          for (let y = 0; y < bmp.h; y++) {
            for (let x = x0; x < cellStart(n + 1) - 1; x++) if (hash(x + tick * 131, y) > 0.6) put(cx + x, cy + y, 0.75);
          }
        }
      }
      break;
    }
    case 'Sparkle': {
      // The dots come on one by one in no order, then go out the same way.
      const ph = t % (HOLD + 2.6);
      const coming = ph / 1.2;
      const going = (ph - 1.2 - HOLD) / 1.0;
      if (going < 1) blit(cx, cy, 0, bmp.w, (x, y) => hash(x, y) < coming && hash(y + 91, x + 17) >= going);
      break;
    }
    case 'Drop in': {
      // Each letter falls into place, one after the other; later they all fall out.
      const last = bmp.count * 0.07 + 0.35;
      const ph = t % (last + HOLD + 0.9);
      for (let n = 0; n < bmp.count; n++) {
        const fall = ease((ph - n * 0.07) / 0.35);
        const out = ease((ph - last - HOLD - n * 0.03) / 0.4);
        if (fall <= 0 || out >= 1) continue;
        const y = cy - (1 - fall) * (cy + bmp.h) + out * (rows - cy);
        blit(cx, Math.round(y), cellStart(n), cellStart(n + 1));
      }
      break;
    }
    default:
      blit(cx, cy);
  }
}
