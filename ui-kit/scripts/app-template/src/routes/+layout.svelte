<script lang="ts">
	// The app's own layout: its colours, and the shared shell around every page
	// (lib/components/app-shell.svelte: sign-in, the menu, the page). UI kit, step 1c: the shell's logic moved
	// there, so an app's layout only says what is its own (a top bar, banners, another signed-out view).
	import './layout.css';
	import AppShell from '$kit/components/app-shell.svelte';

	let { children } = $props();
</script>

<AppShell>{@render children()}</AppShell>
