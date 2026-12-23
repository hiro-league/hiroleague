<script lang="ts">
	// What the browser's tab shows of the app: the open page's name with the app's, and the app's image. The shell draws
	// it for every page; an app that lays out a page without the shell draws it there. No page sets a <title> of its own.
	import { appImage } from './app-facts';
	import { tabTitle } from './page-name';

	let { name }: { name: string | null } = $props();
</script>

<svelte:head>
	<title>{tabTitle(name)}</title>
	<link rel="icon" href={appImage()} />
</svelte:head>
