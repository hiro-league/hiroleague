import { createActiveProvidersStore } from '$lib/catalog/active-providers/active-providers-store.svelte';
import { listGateways, listWorkspaces, type GatewayRow, type WorkspaceRow } from '$lib/api/server';
import { featureErrorFrom } from '$lib/runtime/feature-errors';
import { isFeatureActive } from '$lib/shell/features';
import { can } from '$kit/state/pages';
import { who } from '$kit/state/who.svelte';
import { activeProviderDisplayNames, activeProviderOverflowCount } from '../shared/dashboard-derive';
import { findGatewayLink, type GatewayLink } from '../shared/dashboard-gateway';

export type DashboardController = ReturnType<typeof createDashboardController>;

export function createDashboardController() {
  const activeProvidersStore = createActiveProvidersStore();

  let workspaces = $state<WorkspaceRow[]>([]);
  let gateways = $state<GatewayRow[]>([]);
  let loading = $state(true);
  let error = $state<string | null>(null);

  const activeProviderNames = $derived(activeProviderDisplayNames(activeProvidersStore.rows));

  const activeProviderOverflow = $derived(
    activeProviderOverflowCount(activeProvidersStore.rows.length)
  );

  const runningWorkspaces = $derived(workspaces.filter((workspace) => workspace.running));
  const runningGateways = $derived(gateways.filter((gateway) => gateway.running));
  const runningWorkspaceName = $derived(runningWorkspaces[0]?.name ?? 'None');
  const runningGatewayName = $derived(runningGateways[0]?.name ?? 'None');
  const gatewayLink = $derived(findGatewayLink(workspaces, gateways));

  // The gateway feature is remote-device connectivity only; when hidden its admin API is unmounted,
  // so skip the call (avoids a 404) and report no gateways. The panel hides the gateway cards to match.
  const gatewayActive = isFeatureActive('gateway');
  // Permissions phase 2: each card shows under its page's feature, and only its calls are made
  const showProviders = $derived(can(who.me, 'ai.providers'));
  const showServer = $derived(can(who.me, 'server'));

  /** `silent`: the page reading itself again, which keeps what it shows until the answer comes, and if it fails. */
  async function load({ silent = false } = {}) {
    if (!silent) {
      loading = true;
      error = null;
    }
    try {
      const [workspacePayload, gatewayRows] = await Promise.all([
        showServer ? listWorkspaces() : Promise.resolve({ workspaces: [] as WorkspaceRow[] }),
        gatewayActive && showServer ? listGateways().then((payload) => payload) : Promise.resolve([] as GatewayRow[])
      ]);
      if (showProviders) await activeProvidersStore.load({ silent: true });
      workspaces = workspacePayload.workspaces;
      gateways = gatewayRows;
      error = null;
    } catch (err) {
      error = featureErrorFrom(err, 'Unable to load dashboard status.');
      if (!silent) {
        workspaces = [];
        gateways = [];
      }
    } finally {
      loading = false;
    }
  }

  return {
    get showProviders() {
      return showProviders;
    },
    get showServer() {
      return showServer;
    },
    get activeProvidersStore() {
      return activeProvidersStore;
    },
    get workspaces() {
      return workspaces;
    },
    get gateways() {
      return gateways;
    },
    get loading() {
      return loading;
    },
    get error() {
      return error;
    },
    get activeProviderNames() {
      return activeProviderNames;
    },
    get activeProviderOverflow() {
      return activeProviderOverflow;
    },
    get runningWorkspaces() {
      return runningWorkspaces;
    },
    get runningGateways() {
      return runningGateways;
    },
    get runningWorkspaceName() {
      return runningWorkspaceName;
    },
    get runningGatewayName() {
      return runningGatewayName;
    },
    get gatewayLink() {
      return gatewayLink as GatewayLink | null;
    },
    get gatewayActive() {
      return gatewayActive;
    },
    load
  };
}
