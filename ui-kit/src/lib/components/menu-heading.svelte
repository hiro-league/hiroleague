<script lang="ts">
	// A menu group's heading: its title, which folds the group away, with an arrow that says so. In a menu collapsed to
	// icons its two letters stand for the title (named in a tooltip) and fold the group just the same. The kit's own groups
	// use it (app-sidebar), and so does an app's own part of the menu (CodeHiro's projects).
	import { ChevronRight } from '@lucide/svelte';
	import * as Sidebar from '$kit/components/ui/sidebar/index.js';
	import * as Tooltip from '$kit/components/ui/tooltip/index.js';
	import { cn } from '$kit/utils';

	interface Props {
		title: string;
		/** Its two letters, for the collapsed menu. */
		short: string;
		/** Whether the group's rows show; without `ontoggle` the group never folds and the heading is quiet words. */
		open?: boolean;
		ontoggle?: () => void;
	}
	let { title, short, open = true, ontoggle }: Props = $props();

	const sidebar = Sidebar.useSidebar();
	const iconMenu = $derived(sidebar.state === 'collapsed' && !sidebar.isMobile);
</script>

{#if iconMenu}
	<Tooltip.Root>
		<Tooltip.Trigger>
			{#snippet child({ props })}
				{#if ontoggle}
					<button
						{...props}
						type="button"
						class="flex h-6 w-8 items-center justify-center gap-px rounded-md ring-sidebar-ring outline-hidden hover:bg-sidebar-accent focus-visible:ring-2"
						aria-expanded={open}
						aria-label={title}
						onclick={ontoggle}
					>
						<span class="accent-text-gradient text-[11px] leading-none font-bold">{short}</span>
						<ChevronRight class={['size-3 shrink-0 text-sidebar-foreground/70 transition-transform', open && 'rotate-90']} />
					</button>
				{:else}
					<span {...props} role="heading" aria-level="2" aria-label={title} class="flex h-6 w-8 items-center justify-center text-[11px] leading-none font-bold text-sidebar-foreground/70">{short}</span>
				{/if}
			{/snippet}
		</Tooltip.Trigger>
		<Tooltip.Content side="right">{title}</Tooltip.Content>
	</Tooltip.Root>
{:else if ontoggle}
	<Sidebar.GroupLabel>
		{#snippet child({ props })}
			<button {...props} type="button" class={cn(props.class as string, 'w-full uppercase tracking-wide hover:text-sidebar-foreground')} aria-expanded={open} onclick={ontoggle}>
				<span class="accent-text-gradient font-semibold">{title}</span>
				<ChevronRight class={['ml-auto transition-transform', open && 'rotate-90']} />
			</button>
		{/snippet}
	</Sidebar.GroupLabel>
{:else}
	<Sidebar.GroupLabel class="uppercase tracking-wide">{title}</Sidebar.GroupLabel>
{/if}
