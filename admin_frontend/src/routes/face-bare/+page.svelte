<script lang="ts">
  // Hiro Row 1 - Body, phase 8: Hiro's face alone, the same face the chat page shows, for the WhatsApp recorder (the
  // core's services/face/recorder.py) to open in a browser with no screen and step frame by frame. No shell, no
  // sign-in: it reads nothing of the family's, only the body's files. The address says how it is drawn:
  // ?renderer=WebGL|WebGPU&background=<one of FACE_BACKGROUNDS>&seed=<n>.
  import { onMount } from 'svelte';
  import { FACE_BACKGROUNDS, mountFace } from '$lib/features/hiro-face/body/mount.js';

  const BODY_URL = '/characters/hiro/body/';

  interface Bare {
    hiroFace?: Awaited<ReturnType<typeof mountFace>>;
    hiroFaceFailed?: string;
  }

  let host: HTMLDivElement;

  onMount(() => {
    const ask = new URL(window.location.href).searchParams;
    const background = ask.get('background') ?? 'Aurora';
    const bare = window as unknown as Bare;
    let face: Bare['hiroFace'] = undefined;
    mountFace(host, {
      bodyUrl: BODY_URL,
      renderer: ask.get('renderer') ?? 'WebGL',
      seed: Number(ask.get('seed') ?? 1) || 1,
      stepped: true,
    })
      .then((f) => {
        face = f;
        f.setBackground(FACE_BACKGROUNDS.includes(background) ? background : 'Aurora');
        bare.hiroFace = f;
      })
      .catch((e: unknown) => {
        // The recorder reads this and says why there is no picture.
        bare.hiroFaceFailed = e instanceof Error ? e.message : String(e);
      });
    return () => face?.dispose();
  });
</script>

<div bind:this={host} class="fixed inset-0 bg-black"></div>
