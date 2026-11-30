<script lang="ts">
  // Saying hi: what the models' save set, in the core's words, then one message to Hiro and its answer. It is a next
  // step, never needed: it can be skipped, and a failure only offers another try. Then the dashboard, whose Getting
  // started list holds what is left to set up.
  import { base } from '$app/paths';
  import { ArrowLeft, ArrowRight, Send } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import Feedback from '$kit/ui/feedback.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import type { WelcomeWizard } from '../state/welcome-wizard.svelte';

  // The dashboard's links load the page anew (data-sveltekit-reload): the shell asks who is signed in as it starts,
  // and the wizard's own page starts it signed out.
  let { wizard }: { wizard: WelcomeWizard } = $props();
  const hello = $derived(wizard.hello);
</script>

<div class="grid grid-cols-[minmax(0,1fr)] gap-4">
  {#if wizard.said}
    <Notice tone={wizard.memoryOff ? 'warning' : 'success'} message={wizard.said} />
  {/if}

  {#if hello.reply}
    <div class="grid gap-2 font-sans text-sm">
      <p class="ml-8 justify-self-end rounded-lg bg-primary/10 px-3 py-2">{hello.sent}</p>
      <p class="mr-8 justify-self-start rounded-lg bg-muted px-3 py-2 whitespace-pre-wrap">{hello.reply}</p>
    </div>
    <Button href="{base}/" data-sveltekit-reload>Go to the dashboard <ArrowRight size={15} /></Button>
  {:else}
    <form
      class="flex gap-2"
      onsubmit={(e) => {
        e.preventDefault();
        void hello.send();
      }}
    >
      <Input bind:value={hello.message} aria-label="Your message to Hiro" disabled={hello.sending.busy} />
      <Button type="submit" disabled={hello.sending.busy || !hello.message.trim()}>
        <Send size={15} />
        {hello.sending.busy ? 'Hiro is answering…' : hello.sending.error ? 'Try again' : 'Send'}
      </Button>
    </form>
    <Feedback action={hello.sending} />
    {#if hello.keyRefused}
      <Button variant="outline" class="justify-self-center" onclick={wizard.back}><ArrowLeft size={15} /> Back to the AI providers</Button>
    {/if}
    <Button variant="ghost" class="justify-self-center" href="{base}/" data-sveltekit-reload>Skip, go to the dashboard</Button>
  {/if}
</div>
