import { Color, DataTexture, Vector2 } from 'three';
import { MeshBasicNodeMaterial } from 'three/webgpu';
import { Fn, uv, vec2, vec3, vec4, float, floor, fract, sin, length, smoothstep, step, mix, exp, dot, texture, uniform } from 'three/tsl';

// The dot screen's shader for the WebGPU renderer (TSL). Its twin for the WebGL renderer is dots-gl.js:
// keep the two drawing the same dots.

const hash = Fn(([p]) => {
  const q = fract(p.mul(vec2(123.34, 456.21))).toVar();
  q.addAssign(dot(q, q.add(45.32)));
  return fract(q.x.mul(q.y));
});

export function makeDotMaterial() {
  const u = {
    field: texture(new DataTexture(new Uint8Array(4), 1, 1)),
    grid: uniform(new Vector2(1, 1)),
    time: uniform(0),
    colourOn: uniform(new Color('#ffb01e')),
    colourOff: uniform(new Color(0.05, 0.05, 0.055)),
    glow: uniform(3),
    dotSize: uniform(0.72),
    // How wide a dot's edge is, in dots. The page widens it to about a pixel when the dots are small, so a dot's
    // edge never falls between pixels: sharp edges that small show as stripes that jump.
    edge: uniform(0.07),
    subGrid: uniform(0.5),
    breath: uniform(0.07),
    phaseSpread: uniform(1),
    halo: uniform(0.35),
    hotCore: uniform(0.35),
  };

  const colour = Fn(() => {
    // glTF's UVs run top-down; the dot image runs bottom-up.
    const g = vec2(uv().x, uv().y.oneMinus()).mul(u.grid);
    const cell = floor(g);
    const f = fract(g).sub(0.5);
    const texel = u.field.sample(cell.add(0.5).div(u.grid));
    const b = texel.r.add(texel.g); // green: the part brighter than full

    // Each dot breathes on its own phase and speed, so the screen feels organic.
    const h = hash(cell);
    const speed = float(1.4).add(hash(cell.add(17.0)).mul(0.5));
    const lit = b.mul(u.breath.mul(sin(u.time.mul(speed).add(h.mul(6.2831).mul(u.phaseSpread)))).add(1.0));

    const r = length(f);
    const rad = u.dotSize.mul(0.5).mul(sin(u.time.mul(0.9).add(h.mul(12.0))).mul(b).mul(0.04).add(1.0));
    const edgeIn = rad.sub(u.edge.mul(0.5)).sub(0.035);
    const body = smoothstep(edgeIn, edgeIn.add(u.edge), r).oneMinus();

    // A lit dot is itself a small grid of points, a few of them off.
    const sp = f.add(0.5).mul(3.0);
    const sid = floor(sp);
    const point = smoothstep(0.28, 0.46, length(fract(sp).sub(0.5))).oneMinus();
    const off = step(0.82, hash(cell.mul(3.0).add(sid).add(5.0)));
    const sub = mix(float(1.0), point.mul(0.65).add(0.35).mul(off.mul(0.75).oneMinus()), u.subGrid);

    const hot = mix(u.colourOn, vec3(1.0, 0.96, 0.85), u.hotCore.mul(smoothstep(0.5, 1.2, lit)));
    const unlit = u.colourOff.mul(body).mul(smoothstep(0.0, 0.4, lit).oneMinus());
    const core = hot.mul(lit).mul(u.glow).mul(body).mul(sub);
    const haloLight = u.colourOn.mul(lit).mul(u.glow).mul(u.halo).mul(exp(r.mul(r).mul(-9.0)));
    return vec4(unlit.add(core).add(haloLight), 1.0);
  });

  const material = new MeshBasicNodeMaterial();
  material.colorNode = colour();
  return { material, u };
}
