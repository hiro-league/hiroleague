<script lang="ts">
  import { Download, Link2, PackagePlus } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import PageTabs from '$kit/ui/page-tabs.svelte';
  import { goto } from '$app/navigation';
  import { resolve } from '$app/paths';
  import { page } from '$app/state';
  import { who } from '$kit/state/who.svelte';
  import { shownTabWords } from '$lib/shell/page-tabs';
  import PageHeader from '$kit/ui/page-header.svelte';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import { toast } from '$kit/ui/toast.svelte';
  import ExtensionPairingDialog from './dialogs/ExtensionPairingDialog.svelte';
  import InstallChannelDialog from './dialogs/InstallChannelDialog.svelte';
  import { createExtensionsController } from './state/extensions-controller.svelte';
  import ExtensionAbout from './view/ExtensionAbout.svelte';
  import ExtensionsTable from './view/ExtensionsTable.svelte';
  import KindFilter from './view/KindFilter.svelte';
  import ListenAddressCard from './view/ListenAddressCard.svelte';
  import ChannelSettingsPanel from './view/settings/ChannelSettingsPanel.svelte';
  import CommandDialog from './dialogs/CommandDialog.svelte';
  import { createInstalls } from './state/installs.svelte';
  import AppSetupSheet from './view/setup/AppSetupSheet.svelte';
  import { setupHref } from './shared/installs';
  import AppUpgradeSheet from './view/upgrade/AppUpgradeSheet.svelte';

  // The one list of everything plugged into the core: its channel plugins and its apps (Unified communication).
  const ctrl = createExtensionsController(toast.show);
  // Installing apps: the installed apps' facts, what each app still needs set, start, stop, upgrade, and the
  // install and remove commands
  const inst = createInstalls(() => ctrl.installs, () => ctrl.load(), toast.show);
  const settingsRow = $derived(ctrl.panel === 'settings' ? ctrl.picked : null);
  // The critical bar's Open lands on the channel's settings (?settings=whatsapp), once per address; closing them takes
  // it out of the address, so Open works again
  let openedFor = '';
  $effect(() => {
    const name = page.url.searchParams.get('settings') ?? '';
    const row = ctrl.rows.find((r) => r.name === name);
    if (name === openedFor || (name && !row)) return;
    openedFor = name;
    if (row) ctrl.openSettings(row);
  });
  function closeSettings() {
    ctrl.closePanel();
    if (page.url.searchParams.has('settings')) void goto(resolve('/extensions'), { replaceState: true, keepFocus: true, noScroll: true });
  }
  // Onboarding, phase 5: an app's setup sheet (approve, its settings, who can use it)
  const setupRow = $derived(ctrl.panel === 'setup' && ctrl.picked?.kind === 'app' ? ctrl.picked : null);
  // mockup (Permissions phase 8)
  const views = $derived(
    shownTabWords<'all' | 'approval'>(who.me, '/extensions').map((t) =>
      t.id === 'approval' ? { ...t, count: ctrl.waitingCount, countTone: ctrl.waitingCount ? ('primary' as const) : ('neutral' as const) } : t
    )
  );
</script>

<section class={ADMIN_PAGE_MAX_W}>
  <!-- The page's actions and the list's filter sit in the sticky header, so they stay in reach down a long list. -->
  <PageHeader title="Extensions" description="Everything that plugs into Hiro: its channels (WhatsApp, phones) and its apps (HomeHiro…).">
    {#snippet actions()}
      <Button variant="outline" onclick={() => inst.openInstall()}>
        <PackagePlus size={15} /> Install an app
      </Button>
      <Button variant="outline" onclick={() => ctrl.openInstall()}>
        <Download size={15} /> Install a channel
      </Button>
      <Button disabled={ctrl.busy} onclick={() => void ctrl.generatePairingCode()}>
        <Link2 size={15} /> Add an app
      </Button>
    {/snippet}
    <!-- mockup (Permissions phase 8): All, or only the apps that wait for the owner's approval; the kind filter
         belongs to All alone, so the two never combine -->
    {#snippet tabs()}
      <PageTabs tabs={views} value={ctrl.attention ? 'approval' : 'all'} onchange={(v) => ctrl.setAttention(v === 'approval')} label="Which extensions" />
    {/snippet}
    {#if !ctrl.attention}
      <KindFilter picked={ctrl.kinds} counts={ctrl.counts} onchange={ctrl.setKinds} />
    {/if}
  </PageHeader>
  <!-- grid-cols-1 (minmax(0,1fr)): a wide table scrolls inside its card instead of widening the page on a phone. -->
  <section class="grid grid-cols-1 gap-4">
    <ExtensionsTable {ctrl} {inst} />
    <ListenAddressCard {ctrl} />
  </section>
</section>

<ExtensionPairingDialog {ctrl} />
<InstallChannelDialog {ctrl} />
<ExtensionAbout {ctrl} {inst} />
{#if inst.upgrade}
  <!-- Onboarding, phase 6: what's new, the upgrade, then what the new version adds -->
  {@const up = inst.upgrade}
  {#key up.offer.file}
    <AppUpgradeSheet
      row={up.row}
      offer={up.offer}
      from={up.from}
      step={() => inst.stepOf(up.row)}
      onclose={() => inst.closeUpgrade()}
      changed={() => inst.reloadAll()}
      titleOf={ctrl.titleOf}
      pageOf={(item) => setupHref(up.row, item.link)}
    />
  {/key}
{/if}
<CommandDialog {inst} />
{#if setupRow}
  {#key setupRow.extension_id}
    <AppSetupSheet
      row={setupRow}
      onclose={() => {
        ctrl.closePanel();
        void inst.reloadSetup();
      }}
      changed={() => ctrl.reload()}
      titleOf={ctrl.titleOf}
      pageOf={(item) => setupHref(setupRow, item.link)}
    />
  {/key}
{/if}
{#if settingsRow}
  {#key settingsRow.extension_id}
    <ChannelSettingsPanel name={settingsRow.name} label={settingsRow.label} enabled={settingsRow.enabled === true} notify={toast.show} onclose={closeSettings} />
  {/key}
{/if}
