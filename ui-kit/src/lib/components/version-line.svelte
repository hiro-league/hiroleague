<script lang="ts">
	// The menu footer's last line: the app's name and version ("HomeHiro 0.1.7 · build 12", in an environment
	// "HomeHiro 0.1.8 dev · E2 · edited"), a small warning light when it is behind or needs a newer core. It opens
	// About (about-sheet.svelte). Collapsed to icons, the icon alone, its words in the tooltip.
	import { Info } from '@lucide/svelte';
	import { APP } from '$hiro-app/app';
	import * as Sidebar from '$kit/components/ui/sidebar/index.js';
	import StatusDot from '$kit/ui/status-dot.svelte';
	import AboutSheet from './about-sheet.svelte';
	import { environmentOf } from './environment';
	import { versionLine, type PieceVersion } from './version';

	let { version: v }: { version: PieceVersion } = $props();

	const env = typeof location === 'undefined' ? null : environmentOf(location.hostname, location.port);
	const line = $derived(`${APP.name} ${versionLine(v, env)}`);
	const mark = $derived(v.needs_core ? 'Needs a newer core' : v.behind ? 'Behind: the kits changed since it was built' : '');
	let open = $state(false);
</script>

<Sidebar.MenuItem>
	<Sidebar.MenuButton size="sm" class="text-muted-foreground" onclick={() => (open = true)} tooltipContent={mark ? `${line} · ${mark}` : line}>
		<Info />
		<span class="truncate tabular-nums">{line}</span>
		{#if mark}<StatusDot tone="warn" size="xs" label={mark} class="ml-auto group-data-[collapsible=icon]:hidden" />{/if}
	</Sidebar.MenuButton>
</Sidebar.MenuItem>

<AboutSheet bind:open version={v} {env} />
