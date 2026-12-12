import { PREF_KEYS } from './keys';
import { readLocalBoolean, writeLocalBoolean } from './storage';

// UI kit step 1d: light/dark is no longer kept here; mode-watcher owns it (see routes/+layout.svelte
// and app.html).
export function createShellPreferences() {
  let sidebarCollapsed = $state(false);

  function initialize() {
    sidebarCollapsed = readLocalBoolean(PREF_KEYS.sidebarCollapsed, false);
  }

  function setSidebarCollapsed(nextCollapsed: boolean) {
    sidebarCollapsed = nextCollapsed;
    writeLocalBoolean(PREF_KEYS.sidebarCollapsed, nextCollapsed);
  }

  function toggleSidebar() {
    setSidebarCollapsed(!sidebarCollapsed);
  }

  return {
    get sidebarCollapsed() {
      return sidebarCollapsed;
    },
    initialize,
    setSidebarCollapsed,
    toggleSidebar
  };
}
