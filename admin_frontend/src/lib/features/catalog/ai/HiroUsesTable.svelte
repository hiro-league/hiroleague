<script lang="ts">
  /**
   * Catalog → Profiles → Uses, Hiro's own group (Phase 7b step 5): each of the core's jobs (from
   * `GET /api/ai/profiles` `jobs`) points at ONE AI profile, like an extension's use does — picking one
   * PATCHes the job's preference field. Unset, a background job uses the default profile (its own row, beside
   * Hiro's chat) whole; chat and reading pictures are off.
   * Then "Speaking": Hiro's own voice → a voice profile (`voice.hiro_profile`). Same table as the
   * extensions' groups. A job can't use a plan tool's model (claude_code:* / codex:*), so those
   * profiles aren't offered.
   */
  import TableShell from '$kit/ui/table-shell.svelte';
  import { TABLE_GRID_ROW } from '$kit/ui/table-grid';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { isPlanModel, jobOffLine, profileNames, type HiroJobId } from '$lib/catalog/hiro-jobs';
  import Notice from '$kit/ui/notice.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import { Action } from '$kit/state/action.svelte';
  import { cn } from '$lib/utils';
  import type { VoiceController } from '$lib/features/catalog/voice/voice-controller.svelte';
  import type { AiController } from './ai-controller.svelte';
  import { isFeatureActive } from '$lib/shell/features';
  import { chainLabel, fallbackChain, findModel } from './ai-profile-rules';
  import type { AiJob } from './ai-types';

  let { ai, voice }: { ai: AiController; voice: VoiceController } = $props();

  const GRID = 'minmax(200px,1.1fr) minmax(170px,0.9fr) minmax(200px,1fr) minmax(240px,1.4fr)';
  // What a job's model must handle (from the jobs' own descriptions): a picture to read, or a reply in JSON.
  const NEEDS: Record<string, string[]> = {
    vision: ['a picture'],
    rewrite: ['JSON'],
    graph_extraction: ['JSON']
  };

  const jobProfiles = $derived(ai.profiles.filter((p) => !isPlanModel(p.model)));
  const pickHiroVoice = new Action();

  function modelWords(model: string | null): string {
    if (!model) return '';
    return findModel(ai.providers, model).model?.name ?? model;
  }

  function note(job: AiJob): { text: string; warn: boolean } {
    const profile = job.profileId ? ai.profiles.find((p) => p.id === job.profileId) : undefined;
    if (job.profileId && !profile) return { text: `No AI profile "${job.profileId}": pick another.`, warn: true };
    if (profile) {
      const { provider, model } = ai.modelOf(profile);
      const words = [profile.server?.providerLabel || provider?.label, model?.name ?? profile.model].filter(Boolean).join(' · ');
      const notReady = profile.server?.notReady ?? provider?.notReady;
      if (notReady) return { text: `${words}. ${notReady}`, warn: true };
      const chain = chainLabel(ai.profiles, fallbackChain(ai.profiles, profile.id));
      // chainLabel starts with "→ "; drop it after "falls back to".
      return { text: chain ? `${words} · falls back to ${chain.slice(2)}` : words, warn: false };
    }
    // Hiro's chat has nothing when unset: Hiro only answers with profiles of its own.
    if (job.whenEmpty === 'off') return { text: jobOffLine(job.id as HiroJobId), warn: job.id === 'chat' };
    return job.model
      ? { text: `Uses the default profile (${modelWords(job.model)}).`, warn: false }
      : { text: "Uses the default profile, which can't answer now.", warn: true };
  }

  // Profiles Hiro holds itself come before the picks here (Settings, Hiro says so too, and removes them)
  const ownAi = $derived(profileNames(ai.hiroOwn.ai, ai.profiles));
  const ownVoice = $derived(
    profileNames(ai.hiroOwn.voice, voice.profiles.map((p) => ({ id: p.id, name: p.label })))
  );

  const hiroVoice = $derived(voice.profiles.find((p) => p.id === voice.hiroProfile));

  async function pickVoice(id: string) {
    await pickHiroVoice.run(() => voice.setHiroProfile(id || null));
  }
</script>

{#snippet own(names: string)}
  <span class="block text-warning">Hiro's own come first: {names} (Settings → Hiro)</span>
{/snippet}

<div class="grid gap-2">
  <div>
    <h4 class="font-sans text-base font-semibold text-primary">
      Hiro <span class="text-sm font-normal text-muted-foreground">· {ai.jobs.length} jobs</span>
    </h4>
    <p class="text-xs text-muted-foreground">
      The core's own work. Each job asks with one AI profile; not set, a background job uses the default profile.
    </p>
  </div>
  <TableShell layout="grid" minWidth={900} gridColumns={GRID}>
    {#snippet headRow()}
      <span>Job</span>
      <span>Needs</span>
      <span>Profile</span>
      <span>Note</span>
    {/snippet}
    {#snippet body()}
      {#each ai.jobs as job (job.id)}
        {@const n = note(job)}
        {@const known = !job.profileId || jobProfiles.some((p) => p.id === job.profileId)}
        <div class={TABLE_GRID_ROW} style:grid-template-columns={GRID}>
          <span class="font-sans text-sm font-semibold">{job.label}</span>
          <span class="flex flex-wrap content-start gap-1">
            {#each NEEDS[job.id] ?? [] as need (need)}
              <Badge variant={need === 'JSON' ? 'outline' : 'secondary'}>{need}</Badge>
            {/each}
          </span>
          <span>
            <PickSelect
              class="h-9 w-full text-sm"
              label={`Profile for ${job.label}`}
              value={job.profileId ?? ''}
              disabled={ai.jobBusy(job.id)}
              options={[
                { value: '', label: 'Not set' },
                ...jobProfiles.map((p) => ({ value: p.id, label: p.name })),
                ...(!known && job.profileId ? [{ value: job.profileId, label: `${job.profileId} (missing)` }] : [])
              ]}
              onchange={(v) => void ai.setJobProfile(job.id, v)}
            />
          </span>
          <span class={cn('text-sm', n.warn ? 'text-warning' : 'text-muted-foreground')}>
            {n.text}
            {#if job.id === 'chat' && ownAi}{@render own(ownAi)}{/if}
          </span>
        </div>
      {/each}
    {/snippet}
  </TableShell>

  <div class="mt-3">
    <h4 class="font-sans text-base font-semibold text-primary">
      Speaking <span class="text-sm font-normal text-muted-foreground">· 1 use</span>
    </h4>
    <p class="text-xs text-muted-foreground">
      The voice profile Hiro speaks its voice replies with.{#if isFeatureActive('characters')}
        A character with voice profiles of its own speaks with those first.{/if}
    </p>
  </div>
  {#if pickHiroVoice.error}<Notice message={pickHiroVoice.error} />{/if}
  <TableShell layout="grid" minWidth={900} gridColumns={GRID}>
    {#snippet headRow()}
      <span>Use</span>
      <span>Needs</span>
      <span>Voice</span>
      <span>Note</span>
    {/snippet}
    {#snippet body()}
      <div class={TABLE_GRID_ROW} style:grid-template-columns={GRID}>
        <span class="font-sans text-sm font-semibold">Hiro's voice</span>
        <span><Badge variant="secondary">a voice clip</Badge></span>
        <span>
          <PickSelect
            class="h-9 w-full text-sm"
            label="Voice for Hiro's voice replies"
            value={voice.hiroProfile ?? ''}
            disabled={pickHiroVoice.busy}
            options={[
              { value: '', label: 'None' },
              ...voice.profiles.map((vp) => ({ value: vp.id, label: vp.label })),
              ...(voice.hiroProfile && !hiroVoice ? [{ value: voice.hiroProfile, label: `${voice.hiroProfile} (missing)` }] : [])
            ]}
            onchange={(v) => void pickVoice(v)}
          />
        </span>
        <span class="text-sm text-muted-foreground">
          {#if hiroVoice}{hiroVoice.line}{:else}Hiro doesn't speak its replies until a voice is picked.{/if}
          {#if ownVoice}{@render own(ownVoice)}{/if}
        </span>
      </div>
    {/snippet}
  </TableShell>
</div>
