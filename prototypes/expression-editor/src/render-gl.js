import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { studioRoom } from './studio.js';
import { makeDotMaterial } from './dots-gl.js';

const BLOOM_GAIN = 3;

// The plain WebGL renderer, with its glow (bloom) as an EffectComposer pass. render-gpu.js is its twin.
export async function createView(stage, scene, camera, s) {
  const renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
  stage.appendChild(renderer.domElement);

  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(studioRoom(), 0.02).texture;
  pmrem.dispose();

  // The composer draws into its own target, where the renderer's antialias doesn't reach: it gets its own samples,
  // as many as the WebGPU renderer's scene pass uses, so edges look the same on both.
  const target = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples: 4 });
  const composer = new EffectComposer(renderer, target);
  composer.addPass(new RenderPass(scene, camera));
  const bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), s.bloomStrength / BLOOM_GAIN, s.bloomRadius, s.bloomThreshold);
  composer.addPass(bloom);
  composer.addPass(new OutputPass());

  const gl = renderer.getContext();
  const dbg = gl.getExtension('WEBGL_debug_renderer_info');

  return {
    name: 'WebGL',
    gpu: dbg ? gl.getParameter(dbg.UNMASKED_RENDERER_WEBGL) : 'unknown GPU',
    renderer,
    makeDotMaterial,
    setBloom(strength, radius, threshold) {
      // UnrealBloomPass multiplies its strength by 3 in its own shader; the WebGPU renderer's BloomNode doesn't.
      // Divided here, one Bloom value gives the same glow on both renderers.
      bloom.strength = strength / BLOOM_GAIN;
      bloom.radius = radius;
      bloom.threshold = threshold;
    },
    setSize(w, h, ratio) {
      renderer.setPixelRatio(ratio);
      renderer.setSize(w, h);
      composer.setPixelRatio(ratio);
      composer.setSize(w, h);
    },
    render(dt) {
      composer.render(dt);
    },
  };
}
