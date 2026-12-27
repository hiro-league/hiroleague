<script lang="ts">
  // One voice in a picker: its name and what is known of it, a sample to hear, Use or Used, and Delete for one of the
  // person's own (asked on the row: no second dialog over the editor).
  import { Check, Loader, Play, Square, Trash2 } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import { voiceSampleUrl, type ProviderVoice } from '$lib/api/voice';
  import { cn } from '$lib/utils';
  import type { SamplePlayer } from './sample-player.svelte';

  interface Props {
    voice: ProviderVoice;
    provider: string;
    detail: string;
    used: boolean;
    player: SamplePlayer;
    onuse: (v: ProviderVoice) => void;
    /** Deletes it where it is kept; none: it can't be deleted here. */
    ondelete?: (v: ProviderVoice) => Promise<unknown>;
    /** Asked before it is deleted. */
    deleteAsk?: string;
  }
  let { voice, provider, detail, used, player, onuse, ondelete, deleteAsk = '' }: Props = $props();

  let asking = $state(false);
  let deleting = $state(false);

  async function remove() {
    deleting = true;
    await ondelete?.(voice);
    deleting = asking = false;
  }
</script>

<div class={cn('flex items-center gap-2 rounded-md px-2 py-1.5', used && 'bg-muted')} title={voice.description ?? ''}>
  <span class="grid min-w-0 flex-1">
    <span class="truncate font-sans text-sm font-medium">
      {voice.name}{#if provider === 'google' && voice.source === 'library'}<span class="ml-1.5 font-mono text-xs font-normal text-muted-foreground">{voice.id}</span>{/if}
    </span>
    <span class="truncate text-xs text-muted-foreground">{detail}</span>
  </span>
  <Button
    size="sm"
    variant="ghost"
    title={player.playing === voice.id ? 'Stop' : 'Hear a sample'}
    onclick={() => player.toggle(voice.id, voiceSampleUrl(voice.id, provider))}
  >
    {#if player.fetching === voice.id}<Loader size={13} class="animate-spin" />{:else if player.playing === voice.id}<Square size={13} />{:else}<Play size={13} />{/if}
  </Button>
  {#if used}
    <Badge variant="outline"><Check size={12} /> Used</Badge>
  {:else}
    <Button size="sm" variant="outline" onclick={() => onuse(voice)}>Use</Button>
  {/if}
  {#if ondelete}
    <Button size="sm" variant="ghost" class="text-destructive" title="Delete this voice" onclick={() => (asking = true)}><Trash2 size={13} /></Button>
  {/if}
</div>
{#if asking}
  <div class="flex flex-wrap items-center gap-2 rounded-md border border-destructive/40 px-2 py-1.5 text-xs">
    <span class="flex-1">{deleteAsk}</span>
    <Button size="sm" variant="destructive" disabled={deleting} onclick={remove}>Delete</Button>
    <Button size="sm" variant="ghost" onclick={() => (asking = false)}>Cancel</Button>
  </div>
{/if}
