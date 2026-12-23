// @ts-nocheck -- mockup (Hiro Row 1 - Body, phase 2): copied from the proof (now DesignHiro's brand pages), typed when the face becomes its package.
import * as THREE from 'three/webgpu';
import { pass, vec4 } from 'three/tsl';
import { bloom as bloomNode } from 'three/addons/tsl/display/BloomNode.js';
import { studioRoom } from './studio.js';
import { makeDotMaterial } from './dots-gpu.js';

// The WebGPU renderer, with its glow (bloom) as a node in a render pipeline. render-gl.js is its twin.
// Where the browser has no WebGPU, Three.js runs this renderer on WebGL 2 instead; the name says so.
export async function createView(stage, scene, camera, s) {
  // alpha: the face can be see-through, drawn straight over the page (mockup).
  const renderer = new THREE.WebGPURenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
  let transparent = false;
  await renderer.init();
  stage.appendChild(renderer.domElement);

  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(studioRoom(), 0.02).texture;
  pmrem.dispose();

  const pipeline = new THREE.RenderPipeline(renderer);
  const colour = pass(scene, camera).getTextureNode('output');
  const bloom = bloomNode(colour, s.bloomStrength, s.bloomRadius, s.bloomThreshold);
  const opaque = colour.add(bloom);
  // See-through: the glow's light is added, but the picture keeps the scene's own see-through edges, so the glow
  // brightens the page behind instead of painting the empty background.
  const seeThrough = vec4(colour.rgb.add(bloom.rgb), colour.a);
  pipeline.outputNode = opaque;

  const onWebGPU = renderer.backend.isWebGPUBackend === true;
  return {
    name: onWebGPU ? 'WebGPU' : 'WebGPU renderer on WebGL 2 (no WebGPU here)',
    gpu: await gpuName(renderer, onWebGPU),
    renderer,
    makeDotMaterial,
    setBloom(strength, radius, threshold) {
      bloom.strength.value = strength;
      bloom.radius.value = radius;
      bloom.threshold.value = threshold;
    },
    setSize(w, h, ratio) {
      renderer.setPixelRatio(ratio);
      renderer.setSize(w, h);
    },
    /** See-through: drawn over the page with nothing behind it, its glow added to the page. */
    setTransparent(on) {
      if (on === transparent) return;
      transparent = on;
      renderer.setClearColor(0x000000, on ? 0 : 1);
      pipeline.outputNode = on ? seeThrough : opaque;
      pipeline.needsUpdate = true;
    },
    render() {
      pipeline.render();
    },
  };
}

async function gpuName(renderer, onWebGPU) {
  try {
    if (onWebGPU) {
      const info = renderer.backend.device?.adapterInfo ?? (await navigator.gpu.requestAdapter())?.info;
      return [info?.vendor, info?.architecture, info?.description].filter(Boolean).join(' ') || 'unknown GPU';
    }
    const gl = renderer.backend.gl;
    const dbg = gl.getExtension('WEBGL_debug_renderer_info');
    return dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : 'unknown GPU';
  } catch {
    return 'unknown GPU';
  }
}
