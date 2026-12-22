<script lang="ts">
	// The menu in two levels (menu.ts). A group's name folds it away (remembered in this browser), and a group with no
	// name is its pages alone, never folded; a folded
	// group still shows the page you are on. A page's tabs are the icons on its row, shown while the row is hovered
	// (menu-row.svelte); a group made of one page's tabs (`tabsOf`) has a row per tab instead. A page's link always opens
	// its first tab, and neither it nor a tab icon changes the tab a page remembers. Collapsed to icons, a page
	// with tabs opens a small menu of them instead. Its edge resizes it (dragged) or collapses it (clicked). A tab
	// with sub-tabs (Settings' groups) opens its first one; its tooltip names them, the small menu lists them.
	import type { Snippet } from 'svelte';
	import { page } from '$app/state';
	import { resolve } from '$app/paths';
	import * as Sidebar from '$kit/components/ui/sidebar/index.js';
	import * as DropdownMenu from '$kit/components/ui/dropdown-menu/index.js';
	import { ChevronRight, LogOut, Moon, Sun } from '@lucide/svelte';
	import { mode, toggleMode } from 'mode-watcher';
	import { cn } from '$kit/utils';
	import { APP } from '$hiro-app/app'; // UI kit, step 1: the app's name, icon and words come from lib/app/app.ts, so this file is the same in every Hiro app.
	import { who } from '$kit/state/who.svelte';
	import { load, isRecord } from '$kit/state/persist';
	import { persisted } from '$kit/state/persisted.svelte';
	import { tabLink } from '$kit/state/url-tab.svelte';
	import { firstLeaf, menuFor, rowKey, rowShown, tabShown, type MenuPage, type MenuTab } from './menu';
	import MenuAction from './menu-action.svelte';
	import MenuRow, { MENU_INDENT, MENU_ROW_HOVER } from './menu-row.svelte';
	import SidebarResize from './sidebar-resize.svelte';
	import AppSwitcher from './app-switcher.svelte';
	import EnvBadge from './env-badge.svelte';
	import VersionLine from './version-line.svelte';
	import type { PieceVersion } from './version';

	interface Props {
		width: number; // the menu's width in pixels
		onwidth: (px: number) => void;
		/** The app's own part of the menu, items that change (CodeHiro's projects): after the group `extraAfter`
		 * names, else after the last group. Kit pieces (Sidebar.Group and its menu), so it looks like the rest. */
		extra?: Snippet;
		extraAfter?: string;
		/** The app's own icon buttons in the footer, beside light/dark: `MenuAction`s (menu-action.svelte). */
		actions?: Snippet;
		/** What the footer's version line and About say (version.ts); null: not known yet, no line. */
		version: PieceVersion | null;
	}
	let { width, onwidth, extra, extraAfter, actions, version }: Props = $props();

	const sidebar = Sidebar.useSidebar();

	const menu = $derived(menuFor(who.me));
	const closed = persisted<Record<string, boolean>>('sidebar.closedGroups', {}, isRecord);
	const iconMenu = $derived(sidebar.state === 'collapsed' && !sidebar.isMobile);

	const path = (p: MenuPage) => resolve(p.route as '/');
	// A page's link opens its first tab, whatever tab it showed last; a tab's row opens its tab
	const href = (p: MenuPage) =>
		p.tab ? tabLink(path(p), firstLeaf(p.tab)) : p.tabs?.length ? tabLink(path(p), firstLeaf(p.tabs[0])) : path(p);
	const tip = (t: MenuTab) => (t.subs && (t.subs.length > 1 || t.subs[0].title !== t.title) ? `${t.title}: ${t.subs.map((s) => s.title).join(', ')}` : t.title);
	const remembered = (p: MenuPage) => (p.pref ? load(p.pref, null) : null);
	const shownTab = (p: MenuPage) => tabShown(p, page.url.searchParams.get('tab'), remembered(p));
	const isShown = (p: MenuPage) => rowShown(p, page.route.id, page.url.searchParams.get('tab'), remembered(p));
	const toggle = (id: string) => (closed.current = { ...closed.current, [id]: !closed.current[id] });
</script>

<Sidebar.Root collapsible="icon">
	<!-- The collapse button sits here, so pages start at the top of the window. Collapsed to icons, the
	     name makes way for it, and the app switcher goes under it. -->
	<Sidebar.Header>
		<Sidebar.Menu>
			<Sidebar.MenuItem class="flex items-center gap-1 group-data-[collapsible=icon]:flex-col">
				<!-- The name goes to the home page (someone without it is sent on to their first page). -->
				<Sidebar.MenuButton class="group-data-[collapsible=icon]:hidden">
					{#snippet child({ props })}
						<a href={resolve('/')} {...props}>
							<APP.icon />
							<span class="brand-text-gradient font-semibold">{APP.name}</span>
							<!-- Which environment this is: E0 to E5, or live (env-badge.svelte) -->
							<EnvBadge />
						</a>
					{/snippet}
				</Sidebar.MenuButton>
				<!-- Collapsed to icons the name is hidden: the badge stays, alone. -->
				<span class="hidden group-data-[collapsible=icon]:flex"><EnvBadge /></span>
				<!-- Every app the person may open, to move between them (app-switcher.svelte) -->
				<AppSwitcher />
				<Sidebar.Trigger
					class="shrink-0 text-muted-foreground"
					title={sidebar.state === 'collapsed' ? 'Expand menu' : 'Collapse menu'}
				/>
			</Sidebar.MenuItem>
		</Sidebar.Menu>
	</Sidebar.Header>
	<!-- On a phone the menu is a sheet over the page: a link closes it. -->
	<Sidebar.Content class="gap-0" onclick={(e) => sidebar.isMobile && e.target instanceof Element && e.target.closest('a') && sidebar.setOpenMobile(false)}>
		{#each menu as g, i (g.id)}
			<!-- A group with no title is its pages alone: no heading, never folded. -->
			{@const open = !g.title || !closed.current[g.id]}
			{#if iconMenu && i > 0}<Sidebar.Separator class="mx-3" />{/if}
			<Sidebar.Group class="py-1">
				<!-- Collapsed to icons, a group's name fades out and moves up over the page above it: it mustn't take that page's clicks. -->
				{#if g.title}<Sidebar.GroupLabel>
					{#snippet child({ props })}
						<button {...props} type="button" class={cn(props.class as string, 'w-full uppercase tracking-wide hover:text-sidebar-foreground group-data-[collapsible=icon]:pointer-events-none')} aria-expanded={open} onclick={() => toggle(g.id)}>
							<span class="accent-text-gradient font-semibold">{g.title}</span>
							<ChevronRight class={['ml-auto transition-transform', open && 'rotate-90']} />
						</button>
					{/snippet}
				</Sidebar.GroupLabel>{/if}
				<Sidebar.Menu class={g.title ? MENU_INDENT : undefined}>
					{#each g.pages.filter((p) => open || iconMenu || isShown(p)) as p (rowKey(p))}
						{@render pageItem(p)}
					{/each}
				</Sidebar.Menu>
			</Sidebar.Group>
			{#if extra && g.id === (extraAfter ?? menu[menu.length - 1].id)}{@render extra()}{/if}
		{/each}
		{#if extra && !menu.length}{@render extra()}{/if}
	</Sidebar.Content>
	<Sidebar.Footer>
		<Sidebar.Menu>
			{#if who.me?.way === 'web'}
				<Sidebar.MenuItem>
					<Sidebar.MenuButton onclick={() => void who.signOut()} tooltipContent="Sign out {who.me.name}">
						<LogOut />
						<span class="truncate">Sign out · {who.me.name}</span>
					</Sidebar.MenuButton>
				</Sidebar.MenuItem>
			{/if}
			<!-- The footer's icon buttons, side by side (one under the other when collapsed): light/dark, then the app's own -->
			<Sidebar.MenuItem class="flex gap-2 px-2 py-1 group-data-[collapsible=icon]:flex-col group-data-[collapsible=icon]:gap-0 group-data-[collapsible=icon]:p-0">
				{@const dark = mode.current === 'dark'}
				<MenuAction icon={dark ? Sun : Moon} label={dark ? 'Light mode' : 'Dark mode'} onclick={toggleMode} />
				{@render actions?.()}
			</Sidebar.MenuItem>
			<!-- The app's version, build and what it is built with; it opens About (version-line.svelte) -->
			{#if version}<VersionLine {version} />{/if}
		</Sidebar.Menu>
	</Sidebar.Footer>
	<SidebarResize {width} {onwidth} />
</Sidebar.Root>

<!-- One page: its name, and its tabs as icons at the row's end while it is hovered. -->
{#snippet pageItem(p: MenuPage)}
	{@const active = isShown(p)}
	{@const tabs = p.tabs ?? []}
	{@const current = active ? shownTab(p) : null}
	<Sidebar.MenuItem>
		{#if iconMenu && tabs.length > 1}
			<DropdownMenu.Root>
				<DropdownMenu.Trigger>
					{#snippet child({ props })}
						<Sidebar.MenuButton {...props} isActive={active} aria-label={p.title}>
							<p.icon />
							<span>{p.title}</span>
						</Sidebar.MenuButton>
					{/snippet}
				</DropdownMenu.Trigger>
				<DropdownMenu.Content side="right" align="start" class="w-48">
					<DropdownMenu.Item>
						{#snippet child({ props })}
							<a href={href(p)} {...props}><p.icon /><span class="font-medium">{p.title}</span></a>
						{/snippet}
					</DropdownMenu.Item>
					<DropdownMenu.Separator />
					{#each tabs as t (t.value)}
						{#if t.subs}
							<DropdownMenu.Label class={['flex items-center gap-2 text-xs font-normal text-muted-foreground [&_svg]:size-3.5', current === t.value && 'text-foreground']}
								><t.icon />{t.title}</DropdownMenu.Label
							>
							{#each t.subs as s (s.value)}
								<DropdownMenu.Item class="pl-6">
									{#snippet child({ props })}
										<a href={tabLink(path(p), s.value)} {...props}><s.icon />{s.title}</a>
									{/snippet}
								</DropdownMenu.Item>
							{/each}
						{:else}
							<DropdownMenu.Item class={[current === t.value && 'bg-accent text-accent-foreground']}>
								{#snippet child({ props })}
									<a href={tabLink(path(p), t.value)} {...props} aria-current={current === t.value ? 'page' : undefined}><t.icon />{t.title}</a>
								{/snippet}
							</DropdownMenu.Item>
						{/if}
					{/each}
				</DropdownMenu.Content>
			</DropdownMenu.Root>
		{:else}
			<MenuRow
				shortcuts={tabs.map((t) => ({
					href: tabLink(path(p), firstLeaf(t)),
					label: `${p.title} › ${t.title}`,
					tip: tip(t),
					icon: t.icon,
					on: current === t.value
				}))}
			>
				<Sidebar.MenuButton isActive={active} tooltipContent={p.title} class={tabs.length ? MENU_ROW_HOVER : undefined}>
					{#snippet child({ props })}
						<a href={href(p)} {...props}>
							<p.icon />
							<span>{p.title}</span>
						</a>
					{/snippet}
				</Sidebar.MenuButton>
			</MenuRow>
		{/if}
	</Sidebar.MenuItem>
{/snippet}
