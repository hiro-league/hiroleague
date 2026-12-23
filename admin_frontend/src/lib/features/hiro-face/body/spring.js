// @ts-nocheck -- mockup (Hiro Row 1 - Body, phase 2): copied from the proof (now DesignHiro's brand pages), typed when the face becomes its package.
// A damped spring: every moving value on the face goes through one, so nothing jumps.
// freq is how fast it follows (Hz); damping 1 settles without overshoot, below 1 overshoots a little.
export class Spring {
  constructor(value = 0, freq = 3, damping = 1) {
    this.x = value;
    this.v = 0;
    this.target = value;
    this.freq = freq;
    this.damping = damping;
  }

  step(dt) {
    // Small steps keep it stable when a frame comes late.
    const n = Math.max(1, Math.ceil(dt / (1 / 120)));
    const h = dt / n;
    const w = 2 * Math.PI * this.freq;
    for (let i = 0; i < n; i++) {
      const a = w * w * (this.target - this.x) - 2 * this.damping * w * this.v;
      this.v += a * h;
      this.x += this.v * h;
    }
    return this.x;
  }
}
