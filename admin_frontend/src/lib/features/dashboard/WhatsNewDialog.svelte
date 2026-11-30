<script lang="ts">
  // After a core upgrade that adds no needed item (Onboarding, phase 6): its What's new, once, on the owner's next
  // open of the dashboard. One that adds a needed item shows it in the wizard instead, before that item. Closed, it
  // shows no more: the core keeps the version whose notes were seen.
  import { Button } from '$kit/components/ui/button/index.js';
  import * as Dialog from '$kit/components/ui/dialog/index.js';
  import { errorMessage } from '$kit/api/client';
  import { getWhatsNew, markWhatsNewSeen, type ReleaseNotes } from '$lib/api/setup';
  import WhatsNew from '$lib/features/setup/WhatsNew.svelte';
  import { adminSession } from '$lib/runtime/admin-session.svelte';

  let news = $state<{ version: string; notes: ReleaseNotes[] } | null>(null);
  let open = $state(false);
  let asked = false;

  // Asked once, as soon as the session says the owner is here (it may still be checking when the page opens)
  $effect(() => {
    if (!adminSession.owner || asked) return;
    asked = true;
    getWhatsNew()
      .then((answer) => {
        news = answer;
        open = answer.notes.length > 0;
      })
      // Only shown: a dashboard opens without it, and the console says why
      .catch((e: unknown) => console.warn(`What's new couldn't be read: ${errorMessage(e)}`));
  });

  function seen(next: boolean) {
    open = next;
    if (!next && news) void markWhatsNewSeen(news.version).catch((e: unknown) => console.warn(`What's new stays: ${errorMessage(e)}`));
  }
</script>

<Dialog.Root bind:open={() => open, seen}>
  <Dialog.Content class="max-h-[85vh] overflow-y-auto sm:max-w-lg">
    <Dialog.Header>
      <Dialog.Title>What's new in HiroLeague</Dialog.Title>
    </Dialog.Header>
    {#if news}<WhatsNew notes={news.notes} />{/if}
    <Dialog.Footer>
      <Button onclick={() => seen(false)}>Got it</Button>
    </Dialog.Footer>
  </Dialog.Content>
</Dialog.Root>
