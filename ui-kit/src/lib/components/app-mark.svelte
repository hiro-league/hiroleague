<script lang="ts">
	// An app's own small icon, where the shell shows one (`APP.icon`: beside its name in the menu, and larger on the
	// sign-in page). Each app hands in its image from its own lib/app/app-icon.svelte; an app with none yet names this
	// component itself, which draws the "Unknown" one. It has its own size here, larger than a line icon's: it is a drawn
	// picture, and at 16 px its detail is lost.
	import { cn } from '$kit/utils';
	import unknown from './unknown-app.webp';

	let { src = unknown, class: className }: { src?: string; class?: string } = $props();
</script>

<img {src} alt="" aria-hidden="true" class={cn('size-7 shrink-0 object-contain', className)} />
