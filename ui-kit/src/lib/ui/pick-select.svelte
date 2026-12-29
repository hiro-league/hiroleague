<script lang="ts">
	// A dropdown that picks one of a list. A short list is the plain select; a long one (SEARCH_FROM choices or
	// more) opens with a search box on top: type to narrow it, arrow keys and Enter pick, Escape closes.
	// UI kit, step 7c: the long list is shadcn-svelte's Combobox (Popover + Command: its search box, its keys, its
	// "nothing matches"), with the kit's search rule (`commandFilter`); the short one stays shadcn's Select.
	import * as Command from '$kit/components/ui/command/index.js';
	import * as Popover from '$kit/components/ui/popover/index.js';
	import * as Select from '$kit/components/ui/select/index.js';
	import { ChevronDown } from '@lucide/svelte';
	import type { Snippet } from 'svelte';
	import { SEARCH_FROM, commandFilter, type PickOption } from './pick';

	interface Props {
		value: string;
		options: readonly PickOption[];
		onchange: (v: string) => void;
		placeholder?: string; // shown while nothing is picked
		text?: string; // what the closed box says for the picked one, when not its label in the list
		class?: string; // the closed box
		label?: string; // what it picks, for screen readers and the search box
		disabled?: boolean;
		id?: string;
		title?: string; // a tooltip on the closed box
		mark?: Snippet<[string]>; // a small picture before each choice's words, and the picked one's, by its value
	}
	let { value, options, onchange, placeholder = '…', text, class: cls = 'h-8 w-full text-xs', label, disabled = false, id, title, mark }: Props = $props();
	// Select and Command treat "" as nothing picked or highlighted, so a choice with the empty value goes through as
	// this (a NUL first, so no real value can be it; written as an escape so the file stays plain text)
	const EMPTY = '\u0000empty';
	const inner = (v: string) => (v === '' ? EMPTY : v);
	const outer = (v: string) => (v === EMPTY ? '' : v);

	const picked = $derived(options.find((o) => o.value === value));
	const shown = $derived(text ?? picked?.label ?? value);
	const hasPick = $derived(!!picked || value !== '');
	const long = $derived(options.length >= SEARCH_FROM);
	let open = $state(false);
	let query = $state('');
	let highlighted = $state(''); // the choice the arrow keys are on: the picked one when the list opens

	function opened(v: boolean) {
		open = v;
		if (!v) return;
		query = '';
		highlighted = picked ? inner(picked.value) : '';
	}
	// The list is drawn before it is placed beside the box: whatever scrolls or focuses inside it then takes the whole
	// page along. So Command doesn't scroll at the start, the search box is focused without scrolling, and the picked
	// choice is brought into view by moving the list alone.
	let list = $state<HTMLElement | null>(null);
	let search = $state<HTMLInputElement | null>(null);
	function shownFirst(e: Event) {
		e.preventDefault();
		search?.focus({ preventScroll: true });
		const row = list?.querySelector<HTMLElement>('[data-checked="true"]');
		if (list && row) list.scrollTop += row.getBoundingClientRect().top - list.getBoundingClientRect().top - (list.clientHeight - row.offsetHeight) / 2;
	}
	function pick(v: string) {
		open = false;
		if (v !== value) onchange(v);
	}
</script>

{#snippet closed()}
	<span class={['flex min-w-0 items-center gap-2', !hasPick && 'text-muted-foreground']}>
		{#if hasPick}{@render mark?.(value)}{/if}
		<span class="truncate">{hasPick ? shown : placeholder}</span>
	</span>
{/snippet}

{#if long}
	<Popover.Root bind:open={() => open, opened}>
		<Popover.Trigger
			class={[
				'flex items-center justify-between gap-1.5 rounded-lg border border-input bg-transparent py-2 pr-2 pl-2.5 whitespace-nowrap outline-none select-none focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 dark:bg-input/30 dark:hover:bg-input/50',
				cls
			]}
			aria-label={label}
			{id}
			{title}
			{disabled}
			data-slot="pick-select"
		>
			{@render closed()}
			<ChevronDown class="size-4 shrink-0 text-muted-foreground" />
		</Popover.Trigger>
		<Popover.Content class="w-(--bits-popover-anchor-width) min-w-64 p-0" align="start" onOpenAutoFocus={shownFirst}>
			<Command.Root disableInitialScroll filter={commandFilter} bind:value={highlighted} label={label ?? 'Pick one'}>
				<Command.Input class="text-xs" placeholder="Search {options.length}…" aria-label="Search {label ?? 'the list'}" bind:ref={search} bind:value={query} />
				<Command.List class="max-h-64" bind:ref={list}>
					<Command.Empty class="px-2 py-1.5 text-left text-xs text-muted-foreground">Nothing matches “{query.trim()}”.</Command.Empty>
					{#each options as o (o.value)}
						<Command.Item
							value={inner(o.value)}
							keywords={[o.label]}
							disabled={o.disabled}
							title={o.title}
							data-checked={o.value === value}
							class="text-xs"
							onSelect={() => pick(o.value)}
						>
							{@render mark?.(o.value)}
							<span class="min-w-0 flex-1 break-words">{o.label}</span>
						</Command.Item>
					{/each}
				</Command.List>
			</Command.Root>
		</Popover.Content>
	</Popover.Root>
{:else}
	<Select.Root type="single" value={hasPick ? inner(value) : ''} {disabled} onValueChange={(v) => v !== undefined && v !== '' && outer(v) !== value && onchange(outer(v))}>
		<Select.Trigger class={cls} aria-label={label} {id} {title}>{#if mark}{@render closed()}{:else}{hasPick ? shown : placeholder}{/if}</Select.Trigger>
		<Select.Content>
			{#each options as o (o.value)}
				<Select.Item value={inner(o.value)} label={o.label} disabled={o.disabled} title={o.title}>{@render mark?.(o.value)}{o.label}</Select.Item>
			{/each}
		</Select.Content>
	</Select.Root>
{/if}
