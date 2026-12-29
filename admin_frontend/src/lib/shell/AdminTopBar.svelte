<script lang="ts">
  // The admin's own bar across the top of every page, inside the shared shell (@hiroleague/ui's app-shell, its
  // `topBar`): the open page's name, the workspace's state, the chat and Settings. UI kit step 2b: this was the header of
  // AdminShell; the menu's collapse button, light/dark and Sign out are the shared menu's now.
  import { base } from '$app/paths';
  import { page } from '$app/state';
  import { MessagesSquare, Puzzle, Settings } from '@lucide/svelte';
  import { listExtensions } from '$lib/api/extensions';
  import { Resource } from '$kit/state/resource.svelte';
  import { onMount } from 'svelte';
  import { DEFAULT_ADMIN_CONFIG, getAdminConfig, type AdminConfig } from '$lib/api/config';
  import { chatOverlay } from '$lib/features/chat-channels/overlay/chat-overlay-store.svelte';
  import { getChatEngine } from '$lib/features/chat-channels/state/chat-engine-singleton.svelte';
  import FaceSpot from '$lib/features/chat-channels/face/FaceSpot.svelte';
  import VoiceStop from '$lib/features/chat-channels/face/VoiceStop.svelte';
  import { faceDock } from '$lib/features/chat-channels/face/face-dock.svelte';
  import { knowledgeEventStream } from '$lib/features/knowledge/shared/knowledge-event-stream.svelte';
  import { liveStatus, type WorkspaceStatusState } from '$lib/live/status.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { cn } from '$kit/utils';
  import StatusDot, { type DotTone } from '$kit/ui/status-dot.svelte';
  import { pageAllowed } from '$kit/state/pages';
  import { who } from '$kit/state/who.svelte';
  import { APP } from '$lib/app/app';
  import { pageName } from '$kit/components/page-name';

  const chatEngine = getChatEngine();
  // Permissions phase 2: writing to Hiro from the admin stays the owner's until a turn is its writer's (phase 3);
  // Settings needs one of its features (its tabs' own rights)
  const showChat = $derived(!!who.me?.owner);
  const showSettings = $derived(pageAllowed(who.me, '/preferences'));
  // Permissions phase 8: how many apps wait for the owner's approval (the owner's alone), read every 30 s
  const waiting = new Resource(
    async (signal) =>
      who.me?.owner ? (await listExtensions(signal)).extensions.filter((e) => e.kind === 'app' && e.waits).length : 0,
    { every: 30000 }
  );
  const waitingCount = $derived(waiting.data ?? 0);
  let adminConfig = $state<AdminConfig>(DEFAULT_ADMIN_CONFIG);
  const status = $derived<WorkspaceStatusState>(liveStatus.payload?.workspace_status ?? 'stopped');
  const statusLabel = $derived(liveStatus.payload?.workspace_status_label ?? 'Workspace status unavailable');
  const liveDegraded = $derived(liveStatus.degraded || knowledgeEventStream.degraded);
  const dotLabel = $derived(
    liveDegraded ? 'Live updates disconnected — close extra Hiro Core tabs or wait for reconnect.' : statusLabel
  );
  const DOT: Record<WorkspaceStatusState, DotTone> = {
    connected: 'ok',
    running_disconnected: 'warn',
    stopped: 'error'
  };

  onMount(() => {
    getAdminConfig()
      .then((payload) => (adminConfig = payload ?? DEFAULT_ADMIN_CONFIG))
      .catch(() => (adminConfig = DEFAULT_ADMIN_CONFIG));
  });
</script>

<!-- The page's name is shown once: here from the width that has the menu beside the page, where the page's own title
     hides (styles/app.css); on a phone the bar has no room for it, so the page's own title stays. -->
<h1 class="accent-text-gradient hidden min-w-0 truncate text-lg font-semibold md:block">{pageName(page.route.id) ?? APP.name}</h1>
<StatusDot
  size="md"
  tone={DOT[status]}
  pulse={liveDegraded}
  label={dotLabel}
  class={cn(liveDegraded && 'rounded-full ring-2 ring-warning ring-offset-1 ring-offset-background')}
/>
<span class="hidden truncate text-xs text-muted-foreground lg:inline" title="Hiro {adminConfig.hiro_package_version}">
  {adminConfig.workspace_name ?? ''}
</span>
<!-- min-h-16: the admin's pages pin their sticky headers 4rem from the top (`top-16`), the height this bar had
     in AdminShell; it keeps that height here so they still meet it. -->
<div class="flex min-h-16 flex-1 items-center justify-end gap-2">
  <VoiceStop faceShown={chatEngine.selectedCharacterId === 'hiro'} />
  {#if faceDock.mode === 'small' && chatEngine.selectedCharacterId === 'hiro'}
    <!-- mockup (Hiro Row 1 - Body): Hiro's face made small, still live; a click pops it back up, floating. -->
    <button
      type="button"
      class="relative h-9 w-11 overflow-hidden rounded-md border bg-black"
      title="Show Hiro's face"
      aria-label="Show Hiro's face"
      onclick={() => faceDock.popUp()}
    >
      <FaceSpot kind="small" class="absolute inset-0" />
    </button>
  {/if}
  {#if showChat}
  <Button
    variant={chatOverlay.open ? 'default' : 'secondary'}
    size="icon-lg"
    class="relative"
    aria-pressed={chatOverlay.open}
    aria-label={chatOverlay.open ? 'Close chat overlay' : 'Open chat overlay'}
    title="Chat"
    onclick={() => chatOverlay.toggle()}
  >
    <MessagesSquare />
    <!-- Pulse when the agent is replying and the overlay is closed (unread affordance). -->
    {#if chatEngine.agentTyping && !chatOverlay.open}
      <StatusDot size="md" pulse class="absolute -top-0.5 -right-0.5 rounded-full ring-2 ring-background" />
    {/if}
  </Button>
  {/if}
  <!-- Permissions phase 8: apps wait for the owner's approval; it opens the Extensions tab showing only those. -->
  {#if showChat && waitingCount > 0}
    <Button
      variant="outline"
      size="icon-lg"
      class="relative"
      href={`${base}/server?tab=extensions&show=approval`}
      aria-label="{waitingCount} {waitingCount === 1 ? 'app waits' : 'apps wait'} for your approval"
      title="{waitingCount} {waitingCount === 1 ? 'app waits' : 'apps wait'} for your approval"
    >
      <Puzzle />
      <span class="absolute -top-1 -right-1 grid size-4 place-items-center rounded-full bg-primary text-[10px] font-semibold text-primary-foreground">
        {waitingCount}
      </span>
    </Button>
  {/if}
  <!-- Quick access to workspace Settings, mirroring the menu's entry. -->
  {#if showSettings}
    <Button variant="outline" size="icon-lg" href={`${base}/preferences`} aria-label="Settings" title="Settings"><Settings /></Button>
  {/if}
</div>
