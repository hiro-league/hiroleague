<script lang="ts">
  /**
   * mockup (Hiro Row 1 - Body, phase 2): Settings → General → Hiro's face: what draws the face. WebGPU falls back to
   * WebGL on a device without it. It applies at once and is kept in this browser; the real build keeps it in the
   * workspace's settings, saved with the page's Save.
   */
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { faceDock, type FaceRenderer } from '$lib/features/chat-channels/face/face-dock.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import HelpTip from '$kit/ui/help-tip.svelte';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';

  // The page hands every section its controller; this one keeps nothing in the workspace yet.
  let { ctrl: _ctrl }: { ctrl: PreferencesController } = $props();

  const OPTIONS: { value: FaceRenderer; label: string }[] = [
    { value: 'WebGPU', label: 'WebGPU' },
    { value: 'WebGL', label: 'WebGL' }
  ];
</script>

<div class="grid content-start gap-2 font-sans">
  <div class="flex items-center gap-1.5 text-sm font-medium">
    Renderer
    <HelpTip label="the renderer" text="WebGPU draws the face on newer graphics; a device without it uses WebGL." />
    <MockupBadge />
  </div>
  <Segmented
    options={OPTIONS}
    value={faceDock.renderer}
    onchange={(v) => faceDock.setRenderer(v)}
    size="sm"
    label="Renderer"
  />
</div>
