import {
  askExtensionInfo,
  disableChannel,
  enableChannel,
  generateExtensionPairingCode,
  pairExtensionAgain,
  installChannel,
  listAvailableChannels,
  listExtensions,
  removeExtension,
  setExtensionAddress,
  startInstalled,
  stopInstalled,
  type ExtensionPairingData,
  type ExtensionRow
} from '$lib/api/extensions';
import { Action } from '$kit/state/action.svelte';
import { toClipboard } from '$kit/ui/copy';
import { Draft } from '$kit/state/draft.svelte';
import { KeyedAction } from '$kit/state/keyed-action.svelte';
import { Resource } from '$kit/state/resource.svelte';
import { ask } from '$kit/ui/confirm.svelte';
import type { Notify } from '$kit/ui/toast.svelte';
import { goto } from '$app/navigation';
import { page } from '$app/state';
import {
  countKinds,
  ofKind,
  sortExtensions,
  statusOf,
  type KindShown,
  type StatusLine
} from '../shared/extension-rows';
import { unpairedInstalls } from '../shared/installs';
export type ExtensionsController = ReturnType<typeof createExtensionsController>;

/**
 * The Extensions tab: the one list of every extension (channel plugins and apps) with live status, its
 * filters, each one's switch, removing one, installing a channel, adding an app, the test call and the listen
 * address. The row picked opens About or Settings (each its own panel).
 */
export function createExtensionsController(notify: Notify) {
  // A channel switched on connects a few seconds later: the list reads again every 5 s while the page is open.
  const list = new Resource(listExtensions, { every: 5000 });
  // Installing apps: an install with no extension behind it yet (not paired, or failed first) is a row too
  const all = $derived(sortExtensions([...(list.data?.extensions ?? []),
    ...unpairedInstalls(list.data?.installs ?? [], list.data?.extensions ?? [])]));
  let kind = $state<KindShown>('all');
  // Permissions phase 8: "Needs approval" leaves only the apps that wait for the owner's yes, of the kind shown;
  // kept in the address (?show=approval), so the top bar's mark and the apps' links open the list with it on
  const attention = $derived(page.url.searchParams.get('show') === 'approval');
  const waiting = $derived(all.filter((row) => row.kind === 'app' && row.waits));
  const rows = $derived(ofKind(attention ? waiting : all, kind));
  const counts = $derived(countKinds(all));
  const listen = $derived(list.data?.listen ?? null);

  /** The channels not installed yet; read when Install a channel opens. */
  const available = new Resource(async () => (await listAvailableChannels()).channels);
  let installOpen = $state(false);
  const installAction = new Action({ then: () => list.reload() });

  const pairingAction = new Action();
  const removeAction = new Action();
  const testAction = new Action();
  /** The switch of a channel or an installed app, one per row. */
  const switching = new KeyedAction();
  /** The listen address being edited; it follows what the server says until the person edits it. */
  const host = new Draft<string>('', {
    equal: (a, b) => a.trim() === b.trim(),
    save: async (draft) => {
      const result = await setExtensionAddress(draft.trim());
      notify(
        'success',
        result.restart_required
          ? 'Saved. Restart the server for the new address to take effect.'
          : 'No change.'
      );
      await list.reload();
      return draft.trim();
    }
  });
  const busy = $derived(pairingAction.busy || removeAction.busy || host.action.busy);
  $effect(() => {
    if (list.data) host.load(list.data.listen.host);
  });

  let pairing = $state<ExtensionPairingData | null>(null);
  let copied = $state(false);
  let copiedTimer: number | null = null;
  /** extension_id → the last test call's answer, shown in About. */
  let testResults = $state<Record<string, string>>({});

  /** The row picked, and which of its panels is open: About (read only) or Settings (edited in place). */
  let pickedId = $state<string | null>(null);
  // Onboarding, phase 5: an app's setup sheet (approve, its settings, who can use it) is a panel too.
  let panel = $state<'about' | 'settings' | 'setup'>('about');
  const picked = $derived(all.find((row) => row.extension_id === pickedId) ?? null);

  function openAbout(row: ExtensionRow) {
    pickedId = row.extension_id;
    panel = 'about';
  }

  function openSettings(row: ExtensionRow) {
    pickedId = row.extension_id;
    panel = 'settings';
  }

  function openSetup(row: ExtensionRow) {
    pickedId = row.extension_id;
    panel = 'setup';
  }

  function closePanel() {
    pickedId = null;
  }

  function clearCopyFeedback() {
    copied = false;
    if (copiedTimer) {
      window.clearTimeout(copiedTimer);
      copiedTimer = null;
    }
  }

  async function generatePairingCode() {
    await pairingAction.run(async () => {
      pairing = await generateExtensionPairingCode();
    });
    if (pairingAction.error) notify('error', pairingAction.error);
  }

  /** Pair one app again (it lost its key): a code only that app takes, keeping its rights, AI picks and name. */
  async function pairAgain(row: ExtensionRow) {
    await pairingAction.run(async () => {
      const code = await pairExtensionAgain(row.extension_id);
      // The code's dialog takes the app's panel's place: a dialog opened over the open panel closes at once.
      pickedId = null;
      pairing = code;
    });
    if (pairingAction.error) notify('error', pairingAction.error);
  }

  function closePairing() {
    pairing = null;
    clearCopyFeedback();
    // The app may have paired while the dialog was open.
    void list.reload();
  }

  async function copyPairing() {
    if (!pairing) return;
    try {
      await toClipboard(`${pairing.address}\n${pairing.code}`);
      if (copiedTimer) window.clearTimeout(copiedTimer);
      copied = true;
      copiedTimer = window.setTimeout(clearCopyFeedback, 1800);
    } catch {
      notify('error', 'Copy failed.');
    }
  }

  /** Switch one extension on or off: a channel's plugin, or an installed app's service. Off keeps its settings, and
   * stays through a restart. */
  async function setOn(row: ExtensionRow, on: boolean) {
    const calls =
      row.kind === 'channel' ? { on: enableChannel, off: disableChannel } : { on: startInstalled, off: stopInstalled };
    await switching.run(row.extension_id, async () => {
      await (on ? calls.on : calls.off)(row.name);
      await list.reload();
    });
    const error = switching.error(row.extension_id);
    if (error) notify('error', error);
  }

  const toggle = (row: ExtensionRow) => setOn(row, !row.enabled);

  /** Ground B, phase 6: one that is on and down, started again now (its switch's own route; a channel's count is
   * fresh). */
  const startAgain = (row: ExtensionRow) => setOn(row, true);

  async function remove(row: ExtensionRow) {
    const yes = await ask({
      title: `Remove ${row.label}?`,
      description:
        row.kind === 'app'
          ? `The core forgets ${row.label}: its key, its LAN name, its rights in every role and its AI and voice picks. It pairs again with a new code, and starts with no rights or picks. The app itself and its data stay.`
          : `The core stops ${row.label}, deletes its settings and uninstalls its program. You can install it again later.`,
      action: 'Remove',
      danger: true
    });
    if (!yes) return;
    await removeAction.run(async () => {
      const { message } = await removeExtension(row.extension_id);
      notify('success', message);
      if (pickedId === row.extension_id) pickedId = null;
      await list.reload();
    });
    if (removeAction.error) notify('error', removeAction.error);
  }

  /** Permissions phase 8: declining takes the app away (a new app isn't paired; a new version's required ask can't
   * be left off). The app's own data stays. */
  async function decline(row: ExtensionRow) {
    const yes = await ask({
      title: `Decline ${row.label}?`,
      description: row.pending
        ? `${row.label} isn't paired: it gets nothing from HiroLeague. To use it later, pair it again with a new code.`
        : `${row.label} can't work without what it asks: declining removes it. The app itself and its data stay.`,
      action: 'Decline',
      danger: true
    });
    if (!yes) return;
    await removeAction.run(async () => {
      await removeExtension(row.extension_id);
      notify('success', `${row.label} declined: it is no longer paired.`);
      if (pickedId === row.extension_id) pickedId = null;
      await list.reload();
    });
    if (removeAction.error) notify('error', removeAction.error);
  }

  function openInstall() {
    installAction.clear();
    installOpen = true;
    void available.reload();
  }

  async function install(name: string) {
    await installAction.run(async () => {
      await installChannel(name);
      installOpen = false;
      notify('success', 'Installed. Switch it on, then open its Settings.');
    });
  }

  async function testCall(row: ExtensionRow) {
    const answer = await testAction.run(async () => {
      const { info, elapsed_ms } = await askExtensionInfo(row.extension_id);
      return `${info.name} ${info.version} answered in ${elapsed_ms} ms`;
    });
    testResults = {
      ...testResults,
      [row.extension_id]: testAction.error ? `No answer: ${testAction.error}` : (answer ?? '')
    };
  }

  async function saveAddress() {
    await host.save();
    if (host.action.error) notify('error', host.action.error);
  }

  return {
    /** The apps the core installed (Installing apps): joined to their rows by key. */
    get installs() {
      return list.data?.installs ?? [];
    },
    /** The rows the filters let through. */
    get rows() {
      return rows;
    },
    get counts() {
      return counts;
    },
    /** One extension by its name, whatever the filters hide. */
    rowNamed: (name: string) => all.find((row) => row.name === name),
    get kind() {
      return kind;
    },
    setKind: (next: KindShown) => {
      kind = next;
    },
    get connectedCount() {
      return rows.filter((row) => row.connected).length;
    },
    /** Permissions phase 8: whether Needs approval is on, and how many apps wait. */
    get attention() {
      return attention;
    },
    get waitingCount() {
      return waiting.length;
    },
    decline,
    /** After the owner's answer: the list reads again (the row's mark and status follow). */
    reload: () => list.reload(),
    setAttention: (on: boolean) => {
      const url = new URL(page.url);
      if (on) url.searchParams.set('show', 'approval');
      else url.searchParams.delete('show');
      void goto(url, { replaceState: true, keepFocus: true, noScroll: true });
    },
    /** What the Status column says; an app never approved isn't working yet, whatever its link (phase 8). */
    statusOf: (row: ExtensionRow): StatusLine =>
      row.kind === 'app' && row.pending ? { tone: 'warn', text: 'Waits for approval' } : statusOf(row),
    /** An app's title by its name ("Ask HomeHiro"), else the name. */
    titleOf: (name: string) => all.find((row) => row.name === name)?.label ?? name,
    get listen() {
      return listen;
    },
    get loading() {
      return list.data === null && !list.error;
    },
    get error() {
      return list.error || null;
    },
    get busy() {
      return busy;
    },
    isSwitching: (row: ExtensionRow) => switching.busy(row.extension_id),
    get picked() {
      return picked;
    },
    get panel() {
      return panel;
    },
    get pairing() {
      return pairing;
    },
    get copied() {
      return copied;
    },
    get testing() {
      return testAction.busy;
    },
    testResult: (row: ExtensionRow) => testResults[row.extension_id] ?? '',
    /** The listen address being edited (bind to `host.value`; `host.dirty` says it differs from what is saved). */
    get host() {
      return host;
    },
    get installOpen() {
      return installOpen;
    },
    closeInstall: () => {
      if (!installAction.busy) installOpen = false;
    },
    get available() {
      return available;
    },
    get installAction() {
      return installAction;
    },
    load: list.reload,
    openAbout,
    openSetup,
    openSettings,
    closePanel,
    generatePairingCode,
    pairAgain,
    closePairing,
    copyPairing,
    toggle,
    startAgain,
    remove,
    openInstall,
    install,
    testCall,
    saveAddress
  };
}
