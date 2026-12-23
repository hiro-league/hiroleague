<script lang="ts">
	// The kit's own icons: an arrow the way the menu will go (left folds it to icons, right opens it). On a phone the
	// button in the page's top bar opens the menu as a sheet, so it keeps the menu icon.
	import ArrowLeftIcon from '@lucide/svelte/icons/arrow-left';
	import ArrowRightIcon from '@lucide/svelte/icons/arrow-right';
	import PanelLeftIcon from '@lucide/svelte/icons/panel-left';
	import { Button } from "$kit/components/ui/button/index.js";
	import { cn } from "$kit/utils.js";
	import { useSidebar } from "./context.svelte.js";
	import type { ComponentProps } from "svelte";

	let {
		ref = $bindable(null),
		class: className,
		onclick,
		...restProps
	}: ComponentProps<typeof Button> & {
		onclick?: (e: MouseEvent) => void;
	} = $props();

	const sidebar = useSidebar();
	const Icon = $derived(sidebar.isMobile ? (sidebar.openMobile ? ArrowLeftIcon : PanelLeftIcon) : sidebar.open ? ArrowLeftIcon : ArrowRightIcon);
</script>

<Button
	bind:ref
	data-sidebar="trigger"
	data-slot="sidebar-trigger"
	variant="ghost"
	size="icon-sm"
	class={cn(className)}
	type="button"
	onclick={(e) => {
		onclick?.(e);
		sidebar.toggle();
	}}
	{...restProps}
>
	<Icon class="cn-rtl-flip" />
	<span class="sr-only">Toggle Sidebar</span>
</Button>
