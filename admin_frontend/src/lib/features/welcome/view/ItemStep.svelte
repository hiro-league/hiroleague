<script lang="ts">
  // An item of the wizard drawn from its fields (about you): each asked when it applies, a secret being set typed
  // twice, and the button that checks and saves them.
  // A refusal shows under the field at fault, in the words of whoever checked it; nothing is saved then.
  // The owner's sign-in name isn't asked: it is taken from their name and shown, and can be changed there.
  import { ArrowRight } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import Feedback from '$kit/ui/feedback.svelte';
  import type { SetupItem } from '$lib/api/setup';
  import SetupFieldInput from '$lib/features/setup/SetupFieldInput.svelte';
  import { againKey, type WelcomeWizard } from '../state/welcome-wizard.svelte';

  let { wizard, item }: { wizard: WelcomeWizard; item: SetupItem } = $props();

  const values = $derived(wizard.values);
  const owner = $derived(item.id === 'owner');
  const NAME_HELP = 'Hiro keeps what it remembers of you under this name.';
</script>

<form
  class="grid grid-cols-[minmax(0,1fr)] gap-4"
  onsubmit={(e) => {
    e.preventDefault();
    if (wizard.canFill && !wizard.filling.busy) void wizard.fill();
  }}
>
  {#each item.fields as field (field.key)}
    {#if owner && field.key === 'sign_in' && !wizard.signInOwn}
      {#if wizard.signIn}
        <p class="-mt-2 flex flex-wrap items-center gap-x-2 font-sans text-xs text-muted-foreground">
          <span>This is also your sign-in name: <span class="font-medium text-foreground">{wizard.signIn}</span></span>
          <Button type="button" variant="link" size="sm" class="h-auto p-0 text-xs" onclick={wizard.changeSignIn}>Change it</Button>
        </p>
      {/if}
    {:else if wizard.asks(field.key)}
      <SetupFieldInput
        {field}
        {values}
        onchange={(v) => wizard.set(field.key, v)}
        error={wizard.errorOf(field.key)}
        help={owner && field.key === 'name' ? NAME_HELP : undefined}
        autocomplete={field.key === 'name' ? 'name' : field.key === 'sign_in' ? 'username' : field.key === 'password' ? 'new-password' : 'off'}
        disabled={wizard.filling.busy}
      />
      {#if field.confirm}
        <!-- A secret being set is typed twice, as `hiro people owner` asks it -->
        <SetupFieldInput
          field={{ ...field, key: againKey(field.key), label: `${field.label} again`, placeholder: 'Type it again', hint: '' }}
          values={{ [againKey(field.key)]: wizard.again[field.key] ?? '' }}
          onchange={(v) => wizard.setAgain(field.key, v)}
          error={wizard.errorOf(againKey(field.key))}
          autocomplete="new-password"
          disabled={wizard.filling.busy}
        />
      {/if}
    {/if}
  {/each}

  <!-- A refusal that names no field shown here, or a call that got no answer -->
  <Feedback action={wizard.filling} error={wizard.refusal && !wizard.refusal.field ? wizard.refusal.fix : ''} />

  <Button type="submit" disabled={!wizard.canFill || wizard.filling.busy}>
    {#if wizard.filling.busy}
      {owner ? 'Saving…' : 'Checking…'}
    {:else}
      {owner ? 'Continue' : 'Check and save'} <ArrowRight size={15} />
    {/if}
  </Button>
</form>
