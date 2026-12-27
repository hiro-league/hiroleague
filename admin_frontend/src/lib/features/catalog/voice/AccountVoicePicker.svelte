<script lang="ts">
  // Picks one of the voices the person has at a provider: ElevenLabs' (those of their account that its plan can use), or
  // the clips a speech server in the home copies, which are added and deleted here.
  import { ExternalLink, RefreshCw } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Action } from '$kit/state/action.svelte';
  import { Resource } from '$kit/state/resource.svelte';
  import Notice from '$kit/ui/notice.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import SearchInput from '$kit/ui/search-input.svelte';
  import { deleteVoiceClip, listVoices, type ProviderVoice } from '$lib/api/voice';
  import AddVoiceClip from './AddVoiceClip.svelte';
  import { SamplePlayer } from './sample-player.svelte';
  import { langName } from './voice-format';
  import VoiceRow from './VoiceRow.svelte';

  interface Props {
    provider: string;
    providerName: string;
    value: string;
    onpick: (v: { id: string; label: string }) => void;
  }
  let { provider, providerName, value, onpick }: Props = $props();

  const clips = $derived(provider === 'audio_cpp');
  const list = new Resource(() => listVoices({ provider, limit: 300 }));
  const again = new Action();
  const removing = new Action();
  const player = new SamplePlayer();
  let query = $state('');

  const words = $derived(query.trim().toLowerCase().split(/\s+/).filter(Boolean));
  const detailOf = (v: ProviderVoice) =>
    clips ? (v.description ?? '') : [v.language ? langName(v.language) : '', v.accent, v.gender, v.persona].filter(Boolean).join(' · ');
  const shown = $derived(
    (list.data?.voices ?? []).filter((v) => {
      const text = `${v.name} ${detailOf(v)} ${v.description ?? ''}`.toLowerCase();
      return words.every((w) => text.includes(w));
    })
  );
  const pick = (v: ProviderVoice) => onpick({ id: v.id, label: v.name });
</script>

<div class="grid gap-3 rounded-md border bg-background p-3">
  {#if (list.data?.voices.length ?? 0) > 8}
    <SearchInput bind:value={query} placeholder="Search: Arabic, warm, female…" />
  {/if}
  {#if player.error}<Notice message={player.error} />{/if}
  {#if removing.error}<Notice message={removing.error} />{/if}
  {#if again.error}<Notice message={again.error} />{/if}

  <ResourceView
    resource={list}
    empty={(d) => !d.voices.length}
    emptyMessage={clips ? 'No voices yet.' : `No voices in your ${providerName} account yet.`}
    errorTitle="Could not read the voices"
    loadingLabel="Reading the voices…"
    quiet
  >
    {#snippet children(_d)}
      <div class="grid max-h-72 gap-0.5 overflow-y-auto">
        {#each shown as v (v.id)}
          <VoiceRow
            voice={v}
            {provider}
            detail={detailOf(v)}
            used={v.id === value}
            {player}
            onuse={pick}
            ondelete={clips ? (gone) => removing.run(async () => { await deleteVoiceClip(gone.id); await list.reload(); }) : undefined}
            deleteAsk={`Delete "${v.name}"? This cannot be undone.`}
          />
        {:else}
          <p class="px-2 py-1.5 text-sm text-muted-foreground">No voices match.</p>
        {/each}
      </div>
    {/snippet}
  </ResourceView>

  {#if clips}
    <AddVoiceClip
      onadded={async (v) => {
        await list.reload();
        onpick(v);
      }}
    />
  {:else}
    <div class="flex flex-wrap items-center gap-2">
      <Button size="sm" variant="outline" href="https://elevenlabs.io/app/voice-lab" target="_blank" rel="noopener">
        <ExternalLink size={13} /> Make a voice at {providerName}
      </Button>
      <Button
        size="sm"
        variant="ghost"
        title="Reload from {providerName}"
        disabled={again.busy || list.loading}
        onclick={() => again.run(async () => list.set(await listVoices({ provider, limit: 300, refresh: true })))}
      >
        <RefreshCw size={13} />
      </Button>
    </div>
  {/if}
</div>
