// @ts-nocheck -- mockup (Hiro Row 1 - Body, phase 2): copied from the proof (now DesignHiro's brand pages), typed when the face becomes its package.
import * as THREE from 'three';
import { EffectComposer } from 'three/addons/postprocessing/EffectComposer.js';
import { RenderPass } from 'three/addons/postprocessing/RenderPass.js';
import { UnrealBloomPass } from 'three/addons/postprocessing/UnrealBloomPass.js';
import { OutputPass } from 'three/addons/postprocessing/OutputPass.js';
import { SavePass } from 'three/addons/postprocessing/SavePass.js';
import { ShaderPass } from 'three/addons/postprocessing/ShaderPass.js';
import { studioRoom } from './studio.js';
import { makeDotMaterial } from './dots-gl.js';

const BLOOM_GAIN = 3;

// The plain WebGL renderer, with its glow (bloom) as an EffectComposer pass. render-gpu.js is its twin.
export async function createView(stage, scene, camera, s) {
  // alpha: the face can be see-through, drawn straight over the page (mockup).
  const renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'high-performance' });
  stage.appendChild(renderer.domElement);

  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(studioRoom(), 0.02).texture;
  pmrem.dispose();

  // The composer draws into its own target, where the renderer's antialias doesn't reach: it gets its own samples,
  // as many as the WebGPU renderer's scene pass uses, so edges look the same on both.
  const target = new THREE.WebGLRenderTarget(1, 1, { type: THREE.HalfFloatType, samples: 4 });
  const composer = new EffectComposer(renderer, target);
  composer.addPass(new RenderPass(scene, camera));
  // See-through: the scene's own see-through edges are kept aside before the glow, which fills them, and put back
  // after it, so the glow brightens the page behind instead of painting the empty background.
  const keepEdges = new SavePass();
  keepEdges.enabled = false;
  composer.addPass(keepEdges);
  const bloom = new UnrealBloomPass(new THREE.Vector2(256, 256), s.bloomStrength / BLOOM_GAIN, s.bloomRadius, s.bloomThreshold);
  composer.addPass(bloom);
  const putEdgesBack = new ShaderPass({
    uniforms: { tDiffuse: { value: null }, tEdges: { value: null } },
    vertexShader: 'varying vec2 vUv; void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }',
    fragmentShader:
      'uniform sampler2D tDiffuse; uniform sampler2D tEdges; varying vec2 vUv;' +
      'void main() { gl_FragColor = vec4(texture2D(tDiffuse, vUv).rgb, texture2D(tEdges, vUv).a); }',
  });
  // The pass copies the textures it is given; it must read the saved edges themselves, refilled every frame.
  putEdgesBack.uniforms.tEdges.value = keepEdges.renderTarget.texture;
  putEdgesBack.enabled = false;
  composer.addPass(putEdgesBack);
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
    /** See-through: drawn over the page with nothing behind it, its glow added to the page. */
    setTransparent(on) {
      renderer.setClearColor(0x000000, on ? 0 : 1);
      keepEdges.enabled = on;
      putEdgesBack.enabled = on;
    },
    render(dt) {
      composer.render(dt);
    },
  };
}
