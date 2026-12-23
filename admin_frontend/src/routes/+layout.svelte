<script lang="ts">
  // The admin's own layout: its colours, and the shared shell (@hiroleague/ui's app-shell: who is asking, the
  // menu, the page) with what is the admin's own passed in. UI kit step 2b: the shell was AdminShell, a sidebar
  // and frame of the admin's own; it is the same shell HomeHiro, NetHiro and TrainHiro use now, with
  //   - the admin's sign-in form where an app would send the browser to HiroLeague (signedOut),
  //   - its top bar (the page's name, workspace state, chat, Settings), and help in the menu's footer (menuActions),
  //   - its "server is starting" banner, and the bar while something critical is down (WhatsApp),
  //   - the chat overlay and what else runs on every page (overlays),
  //   - the apps-only view for a role that doesn't open HiroLeague's settings (noPages).
  import { goto } from '$app/navigation';
  import { base } from '$app/paths';
  import { page } from '$app/state';
  import type { Snippet } from 'svelte';
  import { QuestionMark } from '@lucide/svelte';
  import AppHead from '$kit/components/app-head.svelte';
  import AppShell from '$kit/components/app-shell.svelte';
  import MenuAction from '$kit/components/menu-action.svelte';
  import { errorName, pageName } from '$kit/components/page-name';
  import { Resource } from '$kit/state/resource.svelte';
  import { DEFAULT_ADMIN_CONFIG, docsUrl, getAdminConfig } from '$lib/api/config';
  import { who } from '$kit/state/who.svelte';
  import AppsOnlyView from '$lib/features/apps/AppsOnlyView.svelte';
  import CriticalBar from '$lib/features/problems/CriticalBar.svelte';
  import { can, firstPage } from '$kit/state/pages';
  import SignInPage from '$lib/features/sign-in/SignInPage.svelte';
  import { adminSession } from '$lib/runtime/admin-session.svelte';
  import ServerStartingBanner from '$lib/runtime/ServerStartingBanner.svelte';
  import { serverReadiness } from '$lib/runtime/server-readiness.svelte';
  import AdminRuntime from '$lib/shell/AdminRuntime.svelte';
  import AdminTopBar from '$lib/shell/AdminTopBar.svelte';
  import { menuPreview } from '$lib/shell/menu-preview.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { ADMIN_SHELL_CONTENT_PADDING, ADMIN_SHELL_HEADER_PADDING } from '$lib/styling/admin-tokens';
  import { cn } from '$kit/utils';
  import '../styles/app.css';

  let { children }: { children?: Snippet } = $props();
  // Versioning: the core's own version for the menu footer and About, and where its docs are for the footer's help
  // button; read once someone is signed in
  const coreConfig = new Resource(async () => (who.state === 'ok' ? await getAdminConfig() : null));
  const activePath = $derived(page.url.pathname.split('/').filter(Boolean)[0] ?? 'dashboard');
  // The pages keep the padding their sticky headers were written for. The chats page sizes its conversation
  // itself (fillHeight, from the window's real height): a 100vh height here missed the banners above the page
  // and let the whole page scroll, taking the tabs with it.
  const mainClass = ADMIN_SHELL_CONTENT_PADDING;

  // The admin's session (its sign-in form, a 401 from any call, Sign out in the apps-only view) and the
  // shell's "who is asking" are kept in step: when one learns someone signed in or out, the shell asks again.
  $effect(() => {
    const session = adminSession.state;
    if ((session === 'signed-in' && who.state === 'signin') || (session === 'signed-out' && who.state === 'ok')) void who.load();
  });

  // Onboarding, phase 4: nothing in the admin opens past the welcome wizard until the core's needed setup items are
  // done (the owner's); the wizard goes on where it stands.
  $effect(() => {
    if (adminSession.state === 'signed-in' && adminSession.setupLeft > 0 && activePath !== 'welcome') {
      void goto(`${base}/welcome`, { replaceState: true });
    }
  });
</script>

{#if activePath === 'sign-in' && who.state === 'ok'}
  <!-- Phase 8: signed in already; /sign-in sends the browser back to the app that asked. -->
  {@render children?.()}
{/if}

<!-- Permissions phase 2, People → Roles' "View as": the admin as that role's people see it, on every page and on the
     apps-only view a role with no page gets -->
{#snippet previewBar()}
  {#if menuPreview.current}
    <div class={cn('flex items-center gap-3 border-b border-primary/20 bg-primary/5 py-1.5 font-sans text-sm', ADMIN_SHELL_HEADER_PADDING)}>
      <span>Viewing as <span class="font-medium">{menuPreview.current.roleName}</span></span>
      <Button size="sm" variant="outline" class="ml-auto" onclick={() => menuPreview.stop()}>Stop</Button>
    </div>
  {/if}
{/snippet}

{#if activePath === 'face-bare' || activePath === 'set-up-device'}
  <!-- No shell around them: the face alone for the WhatsApp recorder (Hiro Row 1 - Body, phase 8), and Set up this
       device, which a phone opens before anyone signed in on it -->
  <AppHead name={page.error ? errorName(page.status) : pageName(page.route.id)} />
  {@render children?.()}
{:else}
<!-- pageName: someone whose role opens no page here sees their apps (noPages) -->
<AppShell {mainClass} pageName={who.state === 'ok' && firstPage(who.me) === null ? 'Apps' : undefined} version={coreConfig.data?.version ?? null}>
  {#snippet signedOut()}<SignInPage />{/snippet}
  {#snippet noPages()}{@render previewBar()}<AppsOnlyView />{/snippet}
  {#snippet topBar()}<AdminTopBar />{/snippet}
  {#snippet banners()}
    {#if can(who.me, 'extensions')}<CriticalBar />{/if}
    {@render previewBar()}
    {#if !serverReadiness.ready}
      <div class={cn('border-b border-warning/20 bg-warning/5', ADMIN_SHELL_HEADER_PADDING)}><ServerStartingBanner /></div>
    {/if}
  {/snippet}
  {#snippet menuActions()}
    <MenuAction icon={QuestionMark} label="Help: open the Hiro docs" href={docsUrl(coreConfig.data ?? DEFAULT_ADMIN_CONFIG, '/')} />
  {/snippet}
  {#snippet overlays()}<AdminRuntime />{/snippet}
  {#if activePath !== 'sign-in'}{@render children?.()}{/if}
</AppShell>
{/if}
