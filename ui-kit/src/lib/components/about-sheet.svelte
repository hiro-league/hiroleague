<script lang="ts">
	// About this app, opened from the menu footer's version line (version-line.svelte): its version and build, the
	// Hiro League release it is built with, the core it runs on, and whether it is behind (the kits changed after the
	// release it is built with: it takes them at its next deploy). For the core itself (no `built_with`), the release
	// in which its kits last changed, when a release says it.
	import { APP } from '$hiro-app/app';
	import DetailSheet from '$kit/ui/detail-sheet.svelte';
	import Notice from '$kit/ui/notice.svelte';
	import StatusDot from '$kit/ui/status-dot.svelte';
	import type { Environment } from './environment';
	import { numbersOf, releaseWords, type PieceVersion } from './version';

	interface Props {
		open: boolean;
		version: PieceVersion;
		env: Environment | null;
	}
	let { open = $bindable(), version: v, env }: Props = $props();

	const ROW = 'grid grid-cols-[140px_1fr] items-start gap-3 px-3 py-2 text-sm';
	const where = $derived(env?.kind === 'live' ? 'Live' : env?.kind === 'dev' ? `Environment ${env.n}` : 'Here');
	const needs = $derived(v.needs_core);
</script>

<DetailSheet bind:open title={APP.name} description="About">
	{#if needs && v.core}
		<Notice tone="warning" title="Needs a newer core">
			Built with Hiro League {needs}; the core it runs on is {numbersOf(v.core.version)}.
		</Notice>
	{/if}

	<dl class="divide-y rounded-md border">
		<div class={ROW}>
			<dt class="text-muted-foreground">Version</dt>
			<dd>{numbersOf(v.version)}{#if v.dev}<span class="ml-1 text-muted-foreground">dev</span>{/if}</dd>
		</div>
		<div class={ROW}>
			<dt class="text-muted-foreground">Build</dt>
			<dd>{v.build ?? 'None: a dev build'}</dd>
		</div>
		<div class={ROW}>
			<dt class="text-muted-foreground">Where</dt>
			<dd>{where}{#if v.edited}<span class="ml-1 text-muted-foreground">· uncommitted edits</span>{/if}</dd>
		</div>
		{#if v.dev}
			<div class={ROW}>
				<dt class="text-muted-foreground">Full version</dt>
				<dd class="min-w-0 truncate font-mono text-xs" title={v.version}>{v.version}</dd>
			</div>
		{/if}
		{#if v.built_with}
			<div class={ROW}>
				<dt class="text-muted-foreground">Built with</dt>
				<dd>Hiro League {numbersOf(v.built_with)}</dd>
			</div>
			<div class={ROW}>
				<dt class="text-muted-foreground">Runs on</dt>
				<dd>{v.core ? `Hiro League ${releaseWords(v.core)}${v.core.build === null ? ' dev' : ''}` : 'Not connected to the core'}</dd>
			</div>
			{#if v.behind !== null}
				<div class={ROW}>
					<dt class="text-muted-foreground">Behind</dt>
					<dd class="grid gap-0.5">
						{#if v.behind}
							<span class="flex items-center gap-2"><StatusDot tone="warn" />Yes</span>
							<span class="text-xs text-muted-foreground">Hiro League's kits changed after {numbersOf(v.built_with)}. It takes them at its next deploy.</span>
						{:else}
							<span class="flex items-center gap-2"><StatusDot tone="ok" />No</span>
						{/if}
					</dd>
				</div>
			{/if}
		{:else if v.kits}
			<div class={ROW}>
				<dt class="text-muted-foreground">Kits changed in</dt>
				<dd>{numbersOf(v.kits)}</dd>
			</div>
		{/if}
	</dl>
</DetailSheet>
