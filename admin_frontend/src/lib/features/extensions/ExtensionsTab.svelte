<script lang="ts">
  import { goto } from '$app/navigation';
  import { page } from '$app/state';
  import { toast } from '$kit/ui/toast.svelte';
  import ExtensionPairingDialog from './dialogs/ExtensionPairingDialog.svelte';
  import InstallChannelDialog from './dialogs/InstallChannelDialog.svelte';
  import { createExtensionsController } from './state/extensions-controller.svelte';
  import ExtensionAbout from './view/ExtensionAbout.svelte';
  import ExtensionsTable from './view/ExtensionsTable.svelte';
  import ListenAddressCard from './view/ListenAddressCard.svelte';
  import ChannelSettingsPanel from './view/settings/ChannelSettingsPanel.svelte';
  import CommandDialog from './dialogs/CommandDialog.svelte';
  import { createInstalls } from './state/installs.svelte';
  import AppSetupSheet from './view/setup/AppSetupSheet.svelte';
  import { setupHref } from './shared/installs';
  import AppUpgradeSheet from './view/upgrade/AppUpgradeSheet.svelte';

  // Server & Extensions' Extensions tab: the one list of everything plugged into the core: its channel plugins and its apps (Unified communication).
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
    const row = ctrl.rowNamed(name);
    if (name === openedFor || (name && !row)) return;
    openedFor = name;
    if (row) ctrl.openSettings(row);
  });
  function closeSettings() {
    ctrl.closePanel();
    if (!page.url.searchParams.has('settings')) return;
    const url = new URL(page.url);
    url.searchParams.delete('settings');
    void goto(url, { replaceState: true, keepFocus: true, noScroll: true });
  }
  // Onboarding, phase 5: an app's setup sheet (approve, its settings, who can use it)
  const setupRow = $derived(ctrl.panel === 'setup' && ctrl.picked?.kind === 'app' ? ctrl.picked : null);
</script>

<!-- grid-cols-1 (minmax(0,1fr)): a wide table scrolls inside its card instead of widening the page on a phone. -->
<div class="grid grid-cols-1 gap-4">
  <ExtensionsTable {ctrl} {inst} />
  <ListenAddressCard {ctrl} />
</div>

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
