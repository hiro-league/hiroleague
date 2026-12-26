<script lang="ts">
  /**
   * Settings → Skills and tools: the key of the owner's own web search (Tavily), optional: without one Hiro searches with
   * the free services. It is a secret, kept with the AI providers' keys: saved and removed at once, not with the page's
   * Save, and never shown again.
   */
  import { KeyRound, Trash2 } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import { Action } from '$kit/state/action.svelte';
  import { Resource } from '$kit/state/resource.svelte';
  import { ask } from '$kit/ui/confirm.svelte';
  import Feedback from '$kit/ui/feedback.svelte';
  import HelpTip from '$kit/ui/help-tip.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import { guardUnsaved } from '$kit/ui/unsaved.svelte';
  import { getWebSearchKey, removeWebSearchKey, saveWebSearchKey } from '$lib/api/web-search';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';

  let { ctrl }: { ctrl: PreferencesController } = $props();
  const uid = $props.id();

  const now = new Resource(getWebSearchKey);
  const changing = new Action();
  let typed = $state('');
  guardUnsaved(() => typed.trim() !== '');

  // A key does nothing while Hiro's web search is off; one kept can still be removed
  const chat = $derived((ctrl.draft as { chat?: { tools_enabled?: boolean; tools_off?: string[] } }).chat);
  const searches = $derived(Boolean(chat?.tools_enabled) && !(chat?.tools_off ?? []).includes('web_search'));

  const save = () =>
    changing.run(async () => {
      now.set(await saveWebSearchKey(typed.trim()));
      typed = '';
      return 'Saved.';
    });

  async function remove() {
    const yes = await ask({
      title: 'Remove the Tavily key?',
      description: "Hiro goes on searching with the free services. A kid's searches may get no answer.",
      action: 'Remove key',
      danger: true
    });
    if (yes) await changing.run(async () => now.set(await removeWebSearchKey()));
  }
</script>

<ResourceView resource={now} quiet errorTitle="Could not read the web search key">
  {#snippet children(key)}
    <form
      class="grid max-w-xl gap-2 font-sans text-sm"
      onsubmit={(e) => {
        e.preventDefault();
        void save();
      }}
    >
      <div class="flex flex-wrap items-center gap-1.5">
        <label for="{uid}-key" class={['font-medium', !searches && 'opacity-60']}>Tavily key</label>
        <HelpTip label="Tavily key" text="Hiro searches the web with your own Tavily account first. Without a key it uses free searches, and a kid's searches may get no answer: they only use services with an adult filter." />
        <Badge variant="outline">Optional</Badge>
        {#if key.kept}<Badge variant="secondary">Saved</Badge>{/if}
      </div>
      <div class="flex flex-wrap items-center gap-2">
        <Input
          id="{uid}-key"
          type="password"
          autocomplete="off"
          class="min-w-48 flex-1"
          placeholder={key.kept ? 'Paste a new key to replace it' : 'Paste the key'}
          disabled={!searches || changing.busy}
          bind:value={typed}
        />
        <Button type="submit" size="sm" variant="outline" disabled={!searches || changing.busy || !typed.trim()}>
          <KeyRound size={14} /> Save key
        </Button>
        {#if key.kept}
          <Button size="sm" variant="outline" class="text-destructive" disabled={changing.busy} onclick={remove}>
            <Trash2 size={14} /> Remove key
          </Button>
        {/if}
      </div>
      {#if !searches}<span class="text-xs text-muted-foreground">Turn on agent tools and Web search to use it</span>{/if}
      <Feedback action={changing} />
    </form>
  {/snippet}
</ResourceView>
