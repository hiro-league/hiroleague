<script lang="ts">
  // Hiro Core's own small icon (app-icon.webp), beside its name in the menu. Its large picture, for the grid of apps, is
  // the core's package's (hirocli/core-picture.webp).
  import AppMark from '$kit/components/app-mark.svelte';
  import icon from './app-icon.webp';

  let { class: className }: { class?: string } = $props();
</script>

<AppMark src={icon} class={className} />
