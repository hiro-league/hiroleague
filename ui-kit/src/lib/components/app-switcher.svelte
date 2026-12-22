<script lang="ts">
	// The app switcher: a grid button in the menu's head that opens every app this person may open (Hiro Core, when
	// their role opens its settings, then the apps in the core's order), to move between them. A tile is the app's own
	// picture, shipped in its build (app-picture.svelte: one without has the "Unknown" one), with its name under it. The app it is shown
	// in is marked; an app that should be running but isn't connected to HiroLeague right now is faded (its site may
	// still open); one the owner switched off isn't here. A tile opens the app in this tab (a middle click or
	// Ctrl+click: a new tab). Under the tiles, for someone who may open it, the core's Extensions page, where apps are
	// switched on and off. The list is asked each time the grid opens, so a new app or a changed role shows without a
	// reload; the last list stays while the new one comes.
	// `load` stands in for the backend's /api/apps (the kit's gallery has no backend).
	import { Grip, Puzzle } from '@lucide/svelte';
	import { ApiError, errorMessage } from '$kit/api/client';
	import { listApps, type AppTile } from '$kit/api/apps';
	import { Button } from '$kit/components/ui/button/index.js';
	import * as Popover from '$kit/components/ui/popover/index.js';
	import Loading from '$kit/ui/loading.svelte';
	import Notice from '$kit/ui/notice.svelte';
	import { cn } from '$kit/utils';
	import AppPicture from './app-picture.svelte';

	interface Props {
		load?: () => Promise<AppTile[]>;
		class?: string;
	}
	let { load = listApps, class: className }: Props = $props();

	let open = $state(false);
	let apps = $state<AppTile[] | null>(null);
	let error = $state('');
	let asking = 0; // only the newest answer counts, when the grid is opened twice quickly

	async function ask() {
		const mine = ++asking;
		try {
			const got = await load();
			if (mine !== asking) return;
			apps = got;
			error = '';
		} catch (e) {
			// 404: a backend from before the app switcher (not redeployed yet)
			if (mine === asking) error = e instanceof ApiError && e.status === 404 ? "This app can't list your other apps yet: it needs an update." : errorMessage(e);
		}
	}

	$effect(() => {
		if (open) void ask();
	});

	// The tile's name, and what its look alone says (`here` is aria-current for a screen reader)
	const nameOf = (a: AppTile) => (a.online ? a.title : `${a.title}, not connected`);

	// The core's own tile carries it, only for someone who may open that page
	const extensionsUrl = $derived(apps?.find((a) => a.extensions_url)?.extensions_url ?? '');
</script>

<Popover.Root bind:open>
	<Popover.Trigger>
		{#snippet child({ props })}
			<Button {...props} variant="ghost" size="icon-sm" class={cn('shrink-0 text-muted-foreground', className)} title="Apps" aria-label="Apps">
				<Grip />
			</Button>
		{/snippet}
	</Popover.Trigger>
	<Popover.Content align="start" collisionPadding={8} class="w-88 max-w-[calc(100vw-1rem)] p-2">
		{#if apps?.length}
			<nav aria-label="Apps" class="grid grid-cols-3 gap-1">
				{#each apps as a (a.extension)}
					<a
						href={a.url}
						onclick={() => (open = false)}
						aria-label={nameOf(a)}
						aria-current={a.here ? 'page' : undefined}
						class={[
							'min-w-0 rounded-lg p-0.5 pb-1.5 text-center transition-colors hover:bg-foreground/10 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none',
							a.here && 'bg-primary/10 ring-1 ring-primary/40'
						]}
					>
						<span class="relative block aspect-square">
							<AppPicture src={a.picture} class={a.online ? 'size-full' : 'size-full opacity-50'} />
							{#if !a.online}
								<span class="absolute right-0.5 bottom-0.5 size-3 rounded-full bg-muted-foreground ring-2 ring-popover" aria-hidden="true"></span>
							{/if}
						</span>
						<span class={['mt-1 block truncate text-xs', a.here ? 'font-semibold' : 'text-muted-foreground']}>{a.title}</span>
					</a>
				{/each}
			</nav>
			{#if extensionsUrl}
				<div class="mt-2 border-t pt-2">
					<Button href={extensionsUrl} variant="ghost" size="sm" class="w-full justify-start text-muted-foreground" onclick={() => (open = false)}>
						<Puzzle /> Extensions
					</Button>
				</div>
			{/if}
		{:else if apps && !error}
			<p class="p-2 text-sm text-muted-foreground">No other apps yet.</p>
		{:else if !error}
			<Loading label="Asking HiroLeague…" class="p-2" />
		{/if}
		{#if error}
			<Notice size="sm" message={error} class={apps?.length ? 'mt-2' : ''} />
		{/if}
	</Popover.Content>
</Popover.Root>
