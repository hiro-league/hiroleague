<script lang="ts">
  // The one list: every extension, channels and apps alike. A row's name opens About; Settings shows only where
  // the core keeps its settings or it links an account.
  import { ArrowUpCircle, Link2Off, Lock, RotateCcw, Settings2, ShieldCheck } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Switch } from '$kit/components/ui/switch/index.js';
  import Panel from '$kit/ui/panel.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import StatusDot from '$kit/ui/status-dot.svelte';
  import TableShell from '$kit/ui/table-shell.svelte';
  import { TABLE_GRID_ROW } from '$kit/ui/table-grid';
  import { dateTime } from '$kit/format/time';
  import { numbersOf } from '$kit/components/version';
  import { canStartAgain, hasSettings, statusTime, versionWords } from '../shared/extension-rows';
  import type { ExtensionsController } from '../state/extensions-controller.svelte';
  import type { Installs } from '../state/installs.svelte';

  let { ctrl, inst }: { ctrl: ExtensionsController; inst: Installs } = $props();

  // Installing apps: a To set column, and an installed app's state, start and stop, upgrade. Versioning phase 2:
  // the Version column also says what an app is built with, and whether it is behind or needs a newer core.
  const GRID = '1.6fr 90px 150px 1.3fr 100px 230px';
  // ResourceView's shape: nothing to show yet reads as loading / failed; rows already held stay up while it reloads.
  const view = $derived({
    data: ctrl.rows.length || !(ctrl.loading || ctrl.error) ? ctrl.rows : null,
    error: ctrl.error ?? '',
    loading: ctrl.loading,
    reload: () => ctrl.load()
  });
</script>

<Panel title={`${ctrl.rows.length} shown · ${ctrl.connectedCount} connected`} class="grid gap-4">
  <ResourceView
    resource={view}
    loadingLabel="Loading extensions…"
    errorTitle="Could not load extensions"
    empty={(d) => d.length === 0}
    emptyMessage={ctrl.kinds.length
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
              <button type="button" class="group grid min-w-0 text-left" onclick={() => ctrl.openAbout(row)} title="About {row.label}">
                <span class="truncate font-sans text-sm font-semibold group-hover:underline">{row.label}</span>
                <span class="truncate text-xs text-muted-foreground">{row.description}</span>
              </button>
              <span>
                <Badge variant={row.kind === 'channel' ? 'secondary' : 'outline'}>
                  {row.kind === 'channel' ? 'Channel' : 'App'}
                </Badge>
              </span>
              <!-- Versioning: its version and build; an app's built-with release, and whether it is behind or needs a
                   newer core (the core works them out) -->
              <span class="grid min-w-0 gap-1">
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
              <span class="grid min-w-0 gap-0.5">
                <span class="flex items-center gap-2 text-sm">
                  <StatusDot tone={status.tone} />
                  {status.text}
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
                {#if installed}
                  <Switch
                    checked={installed.running === true}
                    disabled={installed.state === 'upgrading' || installed.running === null || inst.isSwitching(row)}
                    onCheckedChange={() => inst.toggle(row)}
                    tone="success"
                    aria-label={installed.running ? `Stop ${row.label}` : `Start ${row.label}`}
                    title={installed.running ? 'Running: stop it' : 'Stopped: start it'}
                    class="mx-2"
                  />
                  {#if offer}
                    <Button size="sm" variant="outline" onclick={() => inst.openUpgrade(row, offer)} title="Upgrade {row.label} to {offer.version}">
                      <ArrowUpCircle size={13} /> {offer.version}
                    </Button>
                  {/if}
                {/if}
                {#if canStartAgain(row)}
                  <Button size="sm" variant="outline" disabled={ctrl.isSwitching(row)} onclick={() => void ctrl.startAgain(row)} title="Start {row.label} again now">
                    <RotateCcw size={13} /> Start again
                  </Button>
                {/if}
                {#if row.started_by_core}
                  {#if row.mandatory}
                    <span class="inline-flex size-8 items-center justify-center text-muted-foreground" title="Phones' chat needs it: it can't be switched off or removed">
                      <Lock size={14} />
                    </span>
                  {:else}
                    <Switch
                      checked={row.enabled === true}
                      disabled={ctrl.isSwitching(row)}
                      onCheckedChange={() => void ctrl.toggle(row)}
                      tone="success"
                      aria-label={row.enabled ? `Switch ${row.label} off` : `Switch ${row.label} on`}
                      title={row.enabled ? 'On: the core runs it' : 'Off: the core does not start it'}
                      class="mx-2"
                    />
                  {/if}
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
