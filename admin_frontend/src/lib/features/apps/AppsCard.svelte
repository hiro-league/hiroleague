<script lang="ts">
  import { errorMessage } from '$kit/api/client';
  /**
   * The dashboard's Apps card (Phase 8): each extension's own site, as it declared it when it connected
   * (title, picture, address, the roles that see it): its picture over its name, with a dot for whether it is online. A
   * tile opens the site in a new tab; the card's one link goes to the Extensions tab, for those who may open it. Nothing
   * shows when no extension declares a site.
   */
  import { onMount } from 'svelte';
  import { base } from '$app/paths';
  import AppPicture from '$kit/components/app-picture.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { can } from '$kit/state/pages';
  import { who } from '$kit/state/who.svelte';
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

{#snippet extensionsLink()}
  <Button variant="outline" size="sm" href={`${base}/server?tab=extensions`}>Extensions</Button>
{/snippet}

{#if error}
  <Notice message={error} class="text-xs" />
{:else if loaded && apps.length}
  <Panel title="Apps" actions={can(who.me, 'extensions') ? extensionsLink : undefined}>
    <div class="-mx-1.5 grid grid-cols-[repeat(auto-fill,minmax(7.5rem,1fr))] gap-1">
      {#each apps as app (app.extension)}
        <a
          href={app.url}
          target="_blank"
          rel="noopener"
          class="grid min-w-0 content-start justify-items-center gap-1.5 rounded-lg p-1.5 outline-hidden transition-colors hover:bg-foreground/10 focus-visible:ring-2 focus-visible:ring-ring"
          title={app.online ? `Online. Open ${app.title} in a new tab` : `Offline: ${app.title} isn't connected to HiroLeague right now`}
        >
          <AppPicture src={app.picture} class={app.online ? 'size-22' : 'size-22 opacity-50'} />
          <span class="flex max-w-full min-w-0 items-center gap-1.5">
            <StatusDot tone={app.online ? 'ok' : 'error'} label={app.online ? 'Online' : 'Offline'} />
            <strong class="truncate font-sans text-sm font-semibold">{app.title}</strong>
          </span>
        </a>
      {/each}
    </div>
  </Panel>
{/if}
