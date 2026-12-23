<script lang="ts">
  // The one list: every extension, channels and apps alike. A row's name opens About; Settings shows only where
  // the core keeps its settings or it links an account. Before the name: an app's own picture (the "Unknown" one while
  // the core keeps none), or a channel's icon, since a channel ships no picture.
  import { ArrowUpCircle, Download, Link2, Link2Off, Lock, MessageCircle, PackagePlus, RotateCcw, Settings2, ShieldCheck, Smartphone } from '@lucide/svelte';
  import { apiUrl } from '$kit/api/client';
  import AppPicture from '$kit/components/app-picture.svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import Panel from '$kit/ui/panel.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import StatusDot from '$kit/ui/status-dot.svelte';
  import TableShell from '$kit/ui/table-shell.svelte';
  import { TABLE_GRID_ROW } from '$kit/ui/table-grid';
  import { dateTime } from '$kit/format/time';
  import { numbersOf } from '$kit/components/version';
  import { canStartAgain, hasSettings, statusTime, versionWords } from '../shared/extension-rows';
  import { titleWhenCut } from '../shared/title-when-cut';
  import ExtensionFilters from './ExtensionFilters.svelte';
  import PowerButton from './PowerButton.svelte';
  import type { ExtensionsController } from '../state/extensions-controller.svelte';
  import type { Installs } from '../state/installs.svelte';

  let { ctrl, inst }: { ctrl: ExtensionsController; inst: Installs } = $props();

  // Installing apps: a To set column, and an installed app's state, its switch, upgrade. Versioning phase 2:
  // the Version column also says what an app is built with, and whether it is behind or needs a newer core.
  const GRID = '1.9fr 90px 150px 1.3fr 100px 230px';
  // ResourceView's shape: nothing to show yet reads as loading / failed; rows already held stay up while it reloads.
  const view = $derived({
    data: ctrl.rows.length || !(ctrl.loading || ctrl.error) ? ctrl.rows : null,
    error: ctrl.error ?? '',
    loading: ctrl.loading,
    reload: () => ctrl.load()
  });
</script>

<Panel title={`${ctrl.rows.length} shown · ${ctrl.connectedCount} connected`} contentClass="grid grid-cols-1 gap-4">
  <!-- The actions share the filters' line rather than the title's: on a phone they go under them, not beside a squeezed title -->
  <div class="flex flex-wrap items-center gap-x-4 gap-y-2">
    <ExtensionFilters {ctrl} />
    <div class="flex flex-wrap gap-2 md:ml-auto">
      <Button variant="outline" onclick={() => inst.openInstall()}>
        <PackagePlus size={15} /> Install an app
      </Button>
      <Button variant="outline" onclick={() => ctrl.openInstall()}>
        <Download size={15} /> Install a channel
      </Button>
      <Button disabled={ctrl.busy} onclick={() => void ctrl.generatePairingCode()}>
        <Link2 size={15} /> Add an app
      </Button>
    </div>
  </div>
  <ResourceView
    resource={view}
    loadingLabel="Loading extensions…"
    errorTitle="Could not load extensions"
    empty={(d) => d.length === 0}
    emptyMessage={ctrl.attention
      ? 'Nothing waits for approval.'
      : ctrl.kind !== 'all'
        ? 'No extension of this kind.'
        : 'Nothing is plugged in yet. Add an app with a pairing code, or install a channel.'}
    quiet
  >
    {#snippet children()}
      <TableShell layout="grid" minWidth={890} gridColumns={GRID} stickyHead>
        {#snippet headRow()}
          <span>Name</span>
          <span>Kind</span>
          <span>Version</span>
          <span>Status</span>
          <span>To set</span>
          <span class="text-right">Actions</span>
        {/snippet}
        {#snippet body()}
          {#each ctrl.rows as row (row.extension_id)}
            {@const installed = inst.installOf(row)}
            {@const status = inst.line(row) ?? ctrl.statusOf(row)}
            {@const time = statusTime(row)}
            {@const left = inst.setupLeft(row)}
            {@const offer = inst.upgradeOffer(row)}
            <div class={TABLE_GRID_ROW} style:grid-template-columns={GRID}>
              <button type="button" class="group flex min-w-0 items-center gap-3 text-left" onclick={() => ctrl.openAbout(row)}>
                {#if row.kind === 'channel'}
                  {@const ChannelIcon = row.name === 'devices' ? Smartphone : MessageCircle}
                  <span class="flex size-9 shrink-0 items-center justify-center rounded-lg bg-muted text-muted-foreground"><ChannelIcon class="size-5" aria-hidden="true" /></span>
                {:else}
                  <AppPicture src={row.picture ? apiUrl(row.picture) : ''} class="size-9 shrink-0" />
                {/if}
                <span class="grid min-w-0">
                  <span class="truncate font-sans text-sm font-semibold group-hover:underline" title="About {row.label}">{row.label}</span>
                  <span class="line-clamp-2 text-xs text-muted-foreground" {@attach titleWhenCut(row.description)}>{row.description}</span>
                </span>
              </button>
              <span>
                <Badge variant={row.kind === 'channel' ? 'secondary' : 'outline'}>
                  {row.kind === 'channel' ? 'Channel' : 'App'}
                </Badge>
              </span>
              <!-- Versioning: its version and build; an app's built-with release, and whether it is behind or needs a
                   newer core (the core works them out) -->
              <span class="grid min-w-0 content-start gap-1">
                <span class="truncate text-xs tabular-nums" title={row.version}>{versionWords(row)}</span>
                {#if row.built_with}
                  <span class="flex min-w-0 items-center gap-1.5 text-xs text-muted-foreground">
                    <span class="truncate tabular-nums" title="Built with Hiro League {numbersOf(row.built_with)}">with {numbersOf(row.built_with)}</span>
                    {#if row.needs_core}
                      <Badge variant="outline" class="border-destructive/50 text-destructive" title="Built with Hiro League {row.needs_core}, newer than this core">Needs {row.needs_core}</Badge>
                    {:else if row.behind}
                      <Badge variant="outline" class="border-warning/50 text-warning" title="Hiro League's kits changed after {numbersOf(row.built_with)}: it takes them at its next deploy">Behind</Badge>
                    {/if}
                  </span>
                {/if}
              </span>
              <span class="grid min-w-0 content-start gap-0.5">
                <span class="flex min-w-0 items-center gap-2 text-sm">
                  <StatusDot tone={status.tone} />
                  <span class="truncate" title={status.text}>{status.text}</span>
                </span>
                {#if installed}
                  <span class="truncate text-xs text-muted-foreground">Installed by the core, port {installed.port}</span>
                {:else if time}
                  <span class="truncate text-xs text-muted-foreground" title={row.remote ?? ''}>
                    {time.words} {dateTime(time.at)}
                  </span>
                {/if}
              </span>
              <span>
                {#if installed?.repair}
                  <button type="button" onclick={() => inst.openRepair(row)} title="It runs in the core's group: one administrator step gives it its own">
                    <Badge variant="outline" class="border-warning/50 text-warning">Repair</Badge>
                  </button>
                {:else if left.length}
                  <button type="button" onclick={() => ctrl.openSetup(row)} title={left.map((l) => l.title).join(', ')}>
                    <Badge variant="outline" class="border-warning/50 text-warning">{left.length} to set</Badge>
                  </button>
                {:else if inst.setupError(row)}
                  <span class="text-xs text-warning" title={inst.setupError(row)}>No answer</span>
                {:else if row.kind === 'app' && row.connected}
                  <span class="text-xs text-muted-foreground">Nothing</span>
                {:else}
                  <span class="text-xs text-muted-foreground">—</span>
                {/if}
              </span>
              <span class="flex items-center justify-end gap-1.5">
                {#if canStartAgain(row, installed)}
                  <Button size="sm" variant="outline" disabled={ctrl.isSwitching(row)} onclick={() => void ctrl.startAgain(row)} title="Start {row.label} again now">
                    <RotateCcw size={13} /> Start again
                  </Button>
                {/if}
                {#if offer}
                  <Button size="sm" variant="outline" onclick={() => inst.openUpgrade(row, offer)} title="Upgrade {row.label} to {offer.version}">
                    <ArrowUpCircle size={13} /> {offer.version}
                  </Button>
                {/if}
                <!-- One power button for all that the core starts and stops: a channel, an app it installed -->
                {#if row.mandatory}
                  <span class="inline-flex size-8 items-center justify-center text-muted-foreground" title="Phones' chat needs it: it can't be switched off or removed">
                    <Lock size={14} />
                  </span>
                {:else if row.started_by_core || installed}
                  <PowerButton
                    label={row.label}
                    on={row.enabled === true}
                    busy={ctrl.isSwitching(row)}
                    disabled={row.enabled === null || installed?.state === 'upgrading' || installed?.running === null}
                    onpress={() => void ctrl.toggle(row)}
                  />
                {/if}
                <!-- Onboarding, phase 5: an app that waits for the owner, or has needed settings left, opens its setup sheet -->
                {#if row.kind === 'app' && (row.waits || inst.setupLeft(row).some((l) => l.needed))}
                  <Button size="sm" onclick={() => ctrl.openSetup(row)} title="Approve {row.label}, set it up and say who can use it">
                    <ShieldCheck size={13} /> Set up
                  </Button>
                {/if}
                {#if hasSettings(row)}
                  <Button size="sm" variant="outline" onclick={() => ctrl.openSettings(row)} title="{row.label}'s settings">
                    <Settings2 size={13} /> Settings
                  </Button>
                {/if}
                <Button
                  size="icon"
                  variant="ghost"
                  disabled={row.mandatory || ctrl.busy}
                  onclick={() => void (installed ? inst.openRemove(row) : ctrl.remove(row))}
                  title={row.mandatory ? "Phones' chat needs it: it can't be removed" : `Remove ${row.label}`}
                  aria-label="Remove {row.label}"
                >
                  <Link2Off size={15} />
                </Button>
              </span>
            </div>
          {/each}
        {/snippet}
      </TableShell>
    {/snippet}
  </ResourceView>
</Panel>
