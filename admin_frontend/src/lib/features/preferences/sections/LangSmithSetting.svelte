<script lang="ts">
  /**
   * Settings → General → Logs: Hiro's AI traces sent to the owner's own LangSmith account, off at first.
   * Turning the switch on opens one dialog that says what leaves the house and asks for the key when there is none, so
   * nothing has to be prepared first. Turning it off keeps the key; a key is never shown again. It acts at once, not
   * with the page's Save, and the core asks LangSmith about a key before it keeps it.
   */
  import { ExternalLink } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import * as Dialog from '$kit/components/ui/dialog/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import { Switch } from '$kit/components/ui/switch/index.js';
  import { Action } from '$kit/state/action.svelte';
  import { Resource } from '$kit/state/resource.svelte';
  import { ask } from '$kit/ui/confirm.svelte';
  import Field from '$kit/ui/field.svelte';
  import Feedback from '$kit/ui/feedback.svelte';
  import HelpTip from '$kit/ui/help-tip.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import { getLangSmith, removeLangSmithKey, saveLangSmithKey, switchLangSmith } from '$lib/api/langsmith';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';

  // The page hands every section its controller; this one saves by its own route.
  let { ctrl: _ctrl }: { ctrl: PreferencesController } = $props();
  const uid = $props.id();

  const KEYS_PAGE = 'https://smith.langchain.com/settings';

  const traces = new Resource(getLangSmith);
  const saving = new Action(); // in the dialog
  const changing = new Action(); // turning off, removing the key
  let typed = $state('');
  /** What the open dialog is for: turning the traces on, or only another key. */
  let dialog = $state<'on' | 'key'>('on');
  // Both settled when it opens, so the dialog doesn't change while it closes
  let needsKey = $state(true);
  let opened = $state(false);

  function open(what: 'on' | 'key', kept: boolean) {
    saving.clear();
    changing.clear();
    typed = '';
    dialog = what;
    needsKey = what === 'key' || !kept;
    opened = true;
  }

  const submit = () =>
    saving.run(async () => {
      if (needsKey) {
        if (!typed.trim()) throw new Error('Paste your LangSmith key first.');
        traces.set(await saveLangSmithKey(typed.trim()));
        typed = '';
        needsKey = false; // kept: should turning on fail now, trying again doesn't ask for it
      }
      if (dialog === 'on') traces.set(await switchLangSmith(true));
      opened = false;
    });

  async function remove() {
    const yes = await ask({
      title: 'Remove the LangSmith key?',
      description: 'Hiro stops sending traces. Those already in LangSmith stay there.',
      action: 'Remove key',
      danger: true
    });
    if (!yes) return;
    await changing.run(async () => traces.set(await removeLangSmithKey()));
    if (changing.error) void traces.reload(); // the switch may be off already
  }
</script>

<ResourceView resource={traces} quiet errorTitle="Could not read the LangSmith setting">
  {#snippet children(now)}
    <div class="flex items-start gap-3 font-sans text-sm">
      <Switch
        id="{uid}-on"
        class="mt-0.5"
        disabled={changing.busy}
        bind:checked={
          () => now.on,
          (next) => (next ? open('on', now.kept) : void changing.run(async () => traces.set(await switchLangSmith(false))))
        }
      />
      <div class="grid min-w-0 flex-1 gap-1">
        <div class="flex flex-wrap items-center gap-1.5">
          <label for="{uid}-on" class="font-medium">Send AI traces to LangSmith</label>
          <HelpTip
            label="Send AI traces to LangSmith"
            text="Each AI call's prompt, answer and steps, to read in LangSmith. For tuning prompts and agents: Graph Runs shows what Hiro did without sending anything out."
          />
        </div>
        {#if now.kept}
          <div class="flex flex-wrap items-center gap-x-3 text-xs text-muted-foreground">
            <span>Key saved</span>
            <Button variant="link" size="sm" class="h-auto p-0 text-xs" onclick={() => open('key', true)}>Change key</Button>
            <Button
              variant="link"
              size="sm"
              class="h-auto p-0 text-xs text-destructive"
              disabled={changing.busy}
              onclick={remove}>Remove key</Button
            >
          </div>
        {/if}
        <Feedback action={changing} />
      </div>
    </div>
  {/snippet}
</ResourceView>

<Dialog.Root bind:open={opened}>
  <Dialog.Content class="sm:max-w-md">
    <form
      class="grid gap-4"
      onsubmit={(e) => {
        e.preventDefault();
        void submit();
      }}
    >
      <Dialog.Header>
        <Dialog.Title>{dialog === 'key' ? 'Change the LangSmith key' : 'Send AI traces to LangSmith'}</Dialog.Title>
        {#if dialog === 'on'}
          <Dialog.Description>
            Everyone's conversations with Hiro, and what Hiro remembers about them, will leave the house and be kept in your
            LangSmith account.
          </Dialog.Description>
        {/if}
      </Dialog.Header>
      {#if needsKey}
        <div class="grid gap-2">
          <Field label="LangSmith key" for="{uid}-key">
            <Input
              id="{uid}-key"
              type="password"
              autocomplete="off"
              placeholder="Paste the key"
              disabled={saving.busy}
              bind:value={typed}
            />
          </Field>
          <Button variant="link" size="sm" class="h-auto justify-self-start p-0" href={KEYS_PAGE} target="_blank" rel="noreferrer">
            Get a key from LangSmith <ExternalLink size={14} />
          </Button>
        </div>
      {/if}
      <Feedback action={saving} />
      <Dialog.Footer>
        <Button variant="outline" disabled={saving.busy} onclick={() => (opened = false)}>Cancel</Button>
        <Button type="submit" disabled={saving.busy}>
          {saving.busy && needsKey ? 'Checking the key…' : dialog === 'key' ? 'Save key' : 'Turn on'}
        </Button>
      </Dialog.Footer>
    </form>
  </Dialog.Content>
</Dialog.Root>
