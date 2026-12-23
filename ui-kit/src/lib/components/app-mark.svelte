<script lang="ts">
	// The app's own small image, where the shell shows it: beside its name in the menu, and larger on the sign-in page.
	// The same file as in the browser's tab (app-facts.ts: the app names it once, as `APP.image`). It has its own size here,
	// larger than a line icon's: it is a drawn picture, and at 16 px its detail is lost.
	import { cn } from '$kit/utils';
	import { appImage } from './app-facts';

	let { class: className }: { class?: string } = $props();
</script>

<img src={appImage()} alt="" aria-hidden="true" class={cn('size-7 shrink-0 object-contain', className)} />
