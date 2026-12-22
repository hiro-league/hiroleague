<script lang="ts">
	// One icon button in the menu footer's row of them (app-sidebar.svelte): light/dark, and what an app adds through the
	// shell's `menuActions` (the core's admin: help). A link when it has an `href`, in a new tab. Its name is its tooltip.
	import type { Component } from 'svelte';
	import * as Sidebar from '$kit/components/ui/sidebar/index.js';

	interface Props {
		icon: Component;
		label: string;
		href?: string;
		onclick?: () => void;
	}
	let { icon: Icon, label, href, onclick }: Props = $props();

	const sidebar = Sidebar.useSidebar();
	const collapsed = $derived(sidebar.state === 'collapsed' && !sidebar.isMobile);
</script>

<Sidebar.MenuButton
	class="size-8 justify-center border border-sidebar-foreground/20 p-0 group-data-[collapsible=icon]:border-transparent group-data-[collapsible=icon]:p-0! [&_svg]:size-5"
	aria-label={label}
	{onclick}
	tooltipContent={label}
	tooltipContentProps={{ hidden: false, side: collapsed ? 'right' : 'top' }}
>
	{#snippet child({ props })}
		{#if href}
			<a {...props} type={undefined} {href} target="_blank" rel="noreferrer"><Icon /></a>
		{:else}
			<button {...props} type="button"><Icon /></button>
		{/if}
	{/snippet}
</Sidebar.MenuButton>
