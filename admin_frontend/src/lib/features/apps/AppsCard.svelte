<script lang="ts">
  import { errorMessage } from '$kit/api/client';
  /**
   * The dashboard's Apps card (Phase 8): each extension's own site, as it declared it when it connected
   * (title, picture, address, the roles that see it): its picture, its name, whether it is online. A tile opens the
   * site in a new tab. Nothing shows when no extension declares a site.
   */
  import { onMount } from 'svelte';
  import AppPicture from '$kit/components/app-picture.svelte';
  import Panel from '$kit/ui/panel.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import StatusDot from '$kit/ui/status-dot.svelte';
  import { listApps, type AppTile } from '$kit/api/apps';

  let apps = $state<AppTile[]>([]);
  let loaded = $state(false);
  let error = $state<string | null>(null);

  onMount(async () => {
    try {
      // The app switcher reads the same list: it starts with HiroLeague itself (`here`), not a tile here.
      apps = (await listApps()).filter((a) => !a.here);
    } catch (err) {
      error = errorMessage(err);
    } finally {
      loaded = true;
    }
  });
</script>

{#if error}
  <Notice message={error} class="text-xs" />
{:else if loaded && apps.length}
  <Panel title="Apps">
    <div class="-mx-1.5 grid grid-cols-[repeat(auto-fill,minmax(8.5rem,1fr))] gap-1">
      {#each apps as app (app.extension)}
        <a
          href={app.url}
          target="_blank"
          rel="noopener"
          class="flex min-w-0 items-center gap-2 rounded-lg p-1.5 outline-hidden transition-colors hover:bg-foreground/10 focus-visible:ring-2 focus-visible:ring-ring"
          title={app.online ? `Open ${app.title} in a new tab` : `${app.title} isn't connected to HiroLeague right now`}
        >
          <AppPicture src={app.picture} class={app.online ? 'size-11 shrink-0' : 'size-11 shrink-0 opacity-50'} />
          <span class="grid min-w-0 gap-0.5">
            <strong class="truncate font-sans text-sm font-semibold">{app.title}</strong>
            <span class="flex items-center gap-1.5 font-sans text-xs text-muted-foreground">
              <StatusDot tone={app.online ? 'ok' : 'off'} />
              {app.online ? 'Online' : 'Offline'}
            </span>
          </span>
        </a>
      {/each}
    </div>
  </Panel>
{/if}
