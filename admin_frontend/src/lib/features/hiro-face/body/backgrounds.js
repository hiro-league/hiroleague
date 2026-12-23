// @ts-nocheck -- mockup (Hiro Row 1 - Body, phase 2): copied from the proof (now DesignHiro's brand pages), typed when the face becomes its package.
import * as THREE from 'three';

// What is behind Hiro's head: black, or a moving picture drawn on a small 2D canvas and shown as the scene's
// background. Drawn once here, it is the same on both renderers.

const TAU = Math.PI * 2;
const mod = (a, n) => ((a % n) + n) % n;

// The same picture on every visit: a seeded random.
function seeded(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) | 0;
    let t = Math.imul(a ^ (a >>> 15), 1 | a);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function glow(ctx, x, y, radius, rgb, alpha) {
  const g = ctx.createRadialGradient(x, y, 0, x, y, radius);
  g.addColorStop(0, `rgba(${rgb},${alpha})`);
  g.addColorStop(1, `rgba(${rgb},0)`);
  ctx.fillStyle = g;
  ctx.fillRect(x - radius, y - radius, radius * 2, radius * 2);
}

const KINDS = {
  // Deep space: slow stars that twinkle, in front of faint coloured clouds.
  Space: {
    init(W, H) {
      const r = seeded(7);
      return Array.from({ length: 260 }, () => ({
        x: r() * W, y: r() * H, size: 0.4 + r() * 1.2, phase: r() * TAU, rate: 0.5 + r() * 2, depth: 0.3 + r(),
      }));
    },
    paint(ctx, W, H, t, stars) {
      ctx.fillStyle = '#02030a';
      ctx.fillRect(0, 0, W, H);
      glow(ctx, W * (0.24 + 0.04 * Math.sin(t * 0.05)), H * 0.3, W * 0.5, '70,40,140', 0.3);
      glow(ctx, W * 0.78, H * (0.7 + 0.05 * Math.sin(t * 0.04)), W * 0.45, '20,90,140', 0.26);
      glow(ctx, W * 0.56, H * 0.12, W * 0.35, '140,40,90', 0.14);
      for (const s of stars) {
        ctx.globalAlpha = 0.45 + 0.55 * Math.sin(t * s.rate + s.phase);
        ctx.fillStyle = '#dfe9ff';
        ctx.beginPath();
        ctx.arc(mod(s.x - t * s.depth * 3, W), s.y, s.size, 0, TAU);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    },
  },

  // Aurora: big soft lights in Hiro's own colours, drifting slowly.
  Aurora: {
    init: () => ['22,157,240', '15,165,122', '246,180,0', '226,31,43', '122,77,255'],
    paint(ctx, W, H, t, colours) {
      ctx.fillStyle = '#04060c';
      ctx.fillRect(0, 0, W, H);
      ctx.globalCompositeOperation = 'lighter';
      colours.forEach((rgb, i) => {
        const x = W * (0.5 + 0.42 * Math.sin(t * (0.07 + i * 0.013) + i * 1.9));
        const y = H * (0.5 + 0.4 * Math.cos(t * (0.05 + i * 0.017) + i * 2.6));
        glow(ctx, x, y, W * 0.42, rgb, 0.2);
      });
      ctx.globalCompositeOperation = 'source-over';
    },
  },

  // Grid: a floor of light lines running to a horizon.
  Grid: {
    init: () => null,
    paint(ctx, W, H, t) {
      const horizon = H * 0.56;
      const sky = ctx.createLinearGradient(0, 0, 0, horizon);
      sky.addColorStop(0, '#04030c');
      sky.addColorStop(1, '#190a2c');
      ctx.fillStyle = sky;
      ctx.fillRect(0, 0, W, horizon);
      ctx.fillStyle = '#03040b';
      ctx.fillRect(0, horizon, W, H - horizon);
      ctx.lineWidth = 1;
      ctx.strokeStyle = 'rgba(40,200,255,0.3)';
      ctx.beginPath();
      for (let i = -16; i <= 16; i++) {
        ctx.moveTo(W / 2 + i * W * 0.004, horizon);
        ctx.lineTo(W / 2 + i * W * 0.1, H);
      }
      ctx.stroke();
      for (let k = 0; k < 14; k++) {
        const z = (k + mod(t * 0.4, 1)) / 14;
        ctx.strokeStyle = `rgba(40,200,255,${0.05 + 0.4 * z})`;
        ctx.beginPath();
        ctx.moveTo(0, horizon + (H - horizon) * z * z);
        ctx.lineTo(W, horizon + (H - horizon) * z * z);
        ctx.stroke();
      }
      glow(ctx, W / 2, horizon, W * 0.5, '255,60,180', 0.22);
      ctx.strokeStyle = 'rgba(255,90,200,0.55)';
      ctx.beginPath();
      ctx.moveTo(0, horizon);
      ctx.lineTo(W, horizon);
      ctx.stroke();
    },
  },

  // Circuit: a board's traces, with signals running along them.
  Circuit: {
    init(W, H) {
      const r = seeded(11);
      const step = 22;
      const turns = [[1, 0], [1, 1], [0, 1], [-1, 1], [-1, 0], [-1, -1], [0, -1], [1, -1]];
      const paths = Array.from({ length: 46 }, () => {
        let x = Math.round((r() * W) / step) * step;
        let y = Math.round((r() * H) / step) * step;
        let dir = Math.floor(r() * 4) * 2;
        const points = [[x, y]];
        let length = 0;
        for (let seg = 3 + Math.floor(r() * 5); seg > 0; seg--) {
          const n = 2 + Math.floor(r() * 6);
          x += turns[dir][0] * n * step;
          y += turns[dir][1] * n * step;
          length += Math.hypot(turns[dir][0], turns[dir][1]) * n * step;
          points.push([x, y]);
          dir = mod(dir + (r() < 0.5 ? 1 : -1), 8);
        }
        return { points, length, speed: 30 + r() * 50, phase: r() * 600 };
      });
      const board = document.createElement('canvas');
      board.width = W;
      board.height = H;
      const b = board.getContext('2d');
      b.fillStyle = '#030807';
      b.fillRect(0, 0, W, H);
      b.lineWidth = 1.5;
      b.lineJoin = 'round';
      for (const p of paths) {
        b.strokeStyle = 'rgba(20,150,120,0.38)';
        b.beginPath();
        p.points.forEach(([x, y], i) => (i ? b.lineTo(x, y) : b.moveTo(x, y)));
        b.stroke();
        b.fillStyle = 'rgba(30,200,160,0.55)';
        for (const [x, y] of [p.points[0], p.points[p.points.length - 1]]) {
          b.beginPath();
          b.arc(x, y, 2.6, 0, TAU);
          b.fill();
        }
      }
      return { board, paths };
    },
    paint(ctx, W, H, t, { board, paths }) {
      ctx.drawImage(board, 0, 0);
      for (const p of paths) {
        let at = mod(t * p.speed + p.phase, p.length + 240);
        if (at > p.length) continue;
        for (let i = 1; i < p.points.length; i++) {
          const [x0, y0] = p.points[i - 1];
          const [x1, y1] = p.points[i];
          const seg = Math.hypot(x1 - x0, y1 - y0);
          if (at <= seg) {
            const x = x0 + ((x1 - x0) * at) / seg;
            const y = y0 + ((y1 - y0) * at) / seg;
            glow(ctx, x, y, 9, '125,255,217', 0.55);
            ctx.fillStyle = '#d9fff4';
            ctx.beginPath();
            ctx.arc(x, y, 1.7, 0, TAU);
            ctx.fill();
            break;
          }
          at -= seg;
        }
      }
    },
  },

  // Neural: drifting points, joined by a line while they are near each other.
  Neural: {
    init(W, H) {
      const r = seeded(23);
      return Array.from({ length: 56 }, () => ({
        x: r() * W, y: r() * H, vx: (r() - 0.5) * 16, vy: (r() - 0.5) * 16, phase: r() * TAU,
      }));
    },
    paint(ctx, W, H, t, nodes) {
      ctx.fillStyle = '#04050b';
      ctx.fillRect(0, 0, W, H);
      const at = nodes.map((n) => [mod(n.x + n.vx * t, W), mod(n.y + n.vy * t, H)]);
      const reach = W * 0.16;
      ctx.lineWidth = 1;
      for (let i = 0; i < at.length; i++) {
        for (let j = i + 1; j < at.length; j++) {
          const d = Math.hypot(at[i][0] - at[j][0], at[i][1] - at[j][1]);
          if (d > reach) continue;
          ctx.strokeStyle = `rgba(90,170,255,${(1 - d / reach) * 0.5})`;
          ctx.beginPath();
          ctx.moveTo(at[i][0], at[i][1]);
          ctx.lineTo(at[j][0], at[j][1]);
          ctx.stroke();
        }
      }
      at.forEach(([x, y], i) => {
        ctx.fillStyle = `rgba(160,215,255,${0.55 + 0.35 * Math.sin(t * 1.3 + nodes[i].phase)})`;
        ctx.beginPath();
        ctx.arc(x, y, 1.9, 0, TAU);
        ctx.fill();
      });
    },
  },

  // Dot rain: columns of falling dots in the screen's own colours, like Hiro's dots set loose.
  'Dot rain': {
    init(W, H) {
      const r = seeded(31);
      const step = 14;
      return Array.from({ length: Math.ceil(W / step) }, (_, i) => ({
        x: i * step + step / 2, step, speed: 20 + r() * 55, phase: r() * H * 2, length: 6 + Math.floor(r() * 12),
        rgb: r() < 0.5 ? '255,176,30' : '47,216,255', on: r() < 0.75,
      }));
    },
    paint(ctx, W, H, t, columns) {
      ctx.fillStyle = '#030406';
      ctx.fillRect(0, 0, W, H);
      for (const c of columns) {
        if (!c.on) continue;
        const head = mod(c.phase + t * c.speed, H + c.length * c.step);
        for (let k = 0; k < c.length; k++) {
          const y = Math.floor((head - k * c.step) / c.step) * c.step + c.step / 2;
          if (y < 0 || y > H) continue;
          ctx.fillStyle = `rgba(${c.rgb},${(1 - k / c.length) * 0.5})`;
          ctx.beginPath();
          ctx.arc(c.x, y, c.step * 0.27, 0, TAU);
          ctx.fill();
        }
      }
    },
  },
};

export const BACKGROUNDS = ['Black', ...Object.keys(KINDS)];

export class Backdrop {
  constructor(scene) {
    this.scene = scene;
    this.black = new THREE.Color(0x000000);
    this.canvas = document.createElement('canvas');
    this.kind = 'Black';
    this.frame = 0;
    this.resize(960, 540);
  }

  // The picture keeps the view's shape, at a size that is cheap to redraw and send to the GPU.
  resize(w, h) {
    const W = Math.min(960, Math.max(64, Math.round(w)));
    const H = Math.max(36, Math.round((W * h) / w));
    if (W === this.canvas.width && H === this.canvas.height && this.texture) return;
    this.canvas.width = W;
    this.canvas.height = H;
    this.ctx = this.canvas.getContext('2d');
    this.state = null;
    // A texture keeps its first size on the GPU: a new size gets a new texture.
    this.texture?.dispose();
    this.texture = new THREE.CanvasTexture(this.canvas);
    this.texture.colorSpace = THREE.SRGBColorSpace;
    this.set(this.kind);
  }

  set(kind) {
    if (kind !== this.kind) this.state = null;
    this.kind = KINDS[kind] ? kind : 'Black';
    this.scene.background = this.kind === 'Black' ? this.black : this.texture;
  }

  update(time) {
    if (this.kind === 'Black') return;
    if (this.frame++ % 2) return; // every second frame is plenty for a slow background
    const kind = KINDS[this.kind];
    const { width, height } = this.canvas;
    this.state ??= kind.init(width, height);
    kind.paint(this.ctx, width, height, time, this.state);
    this.texture.needsUpdate = true;
  }
}
