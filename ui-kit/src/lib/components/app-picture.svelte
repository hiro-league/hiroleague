<script lang="ts">
	// An app's large picture, wherever apps are shown side by side (the app switcher, the core's Apps card): its own,
	// which it ships in its build, or the "Unknown" one when it has none or its own doesn't load. The size is the
	// caller's (`class`).
	import { cn } from '$kit/utils';
	import unknown from './unknown-app.webp';

	let { src, class: className }: { src?: string; class?: string } = $props();

	let broken = $state(''); // the address that didn't load: a new one is tried again
</script>

<img src={src && src !== broken ? src : unknown} onerror={() => (broken = src ?? '')} alt="" class={cn('object-contain', className)} />
