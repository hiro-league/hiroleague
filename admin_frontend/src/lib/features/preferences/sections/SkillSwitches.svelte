<script lang="ts">
  /**
   * Settings → Agent → Skills (Hiro Harness - What Hiro has in mind, phase 1): a switch per skill, for everyone, and the
   * skill itself (when it applies, its text) in a side panel, to read. A switch writes `chat.skills_off` (the ids
   * switched off) in the page's draft, saved with the page's Save; a skill switched off is out of Hiro's sight.
   *
   * Built from: the UI kit's CheckboxField, DetailSheet and SectionLabel; shadcn-svelte's Button.
   */
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { usePrefField } from '$lib/features/preferences/shared/preferences-field.svelte';
  import { getHiroSkills, type HiroSkill } from '$lib/api/preferences';
  import { Resource } from '$kit/state/resource.svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import CheckboxField from '$kit/ui/checkbox-field.svelte';
  import DetailSheet from '$kit/ui/detail-sheet.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import PrefFieldGrid from '$lib/features/preferences/widgets/PrefFieldGrid.svelte';

  let { ctrl }: { ctrl: PreferencesController } = $props();

  const list = new Resource(() => getHiroSkills());
  const off = usePrefField<string[]>(() => ctrl, () => 'chat.skills_off');
  // Hiro reads a skill with a tool of its own: with that tool switched off (the Tools card), no skill is used
  const toolsOff = usePrefField<string[]>(() => ctrl, () => 'chat.tools_off');
  const blocked = $derived((toolsOff.value ?? []).includes('skill_read'));

  const setOn = (id: string, on: boolean) => {
    const rest = (off.value ?? []).filter((o) => o !== id);
    off.value = on ? rest : [...rest, id];
  };

  let shown = $state<HiroSkill | null>(null);
  let open = $state(false);
  const read = (skill: HiroSkill) => {
    shown = skill;
    open = true;
  };
</script>

{#snippet needsTool()}Turn on the tool that reads a skill to use it{/snippet}

{#if list.error}<span class="text-xs text-destructive">{list.error}</span>{/if}
<PrefFieldGrid class="font-sans">
  {#each list.data ?? [] as skill (skill.id)}
    <div class="flex items-center gap-2">
      <CheckboxField
        label={skill.name}
        anchor="chat.skills_off.{skill.id}"
        disabled={blocked}
        class={blocked ? 'min-w-0 flex-1 opacity-60' : 'min-w-0 flex-1'}
        details={blocked ? needsTool : undefined}
        bind:checked={() => !(off.value ?? []).includes(skill.id), (v) => setOn(skill.id, v)}
      />
      <Button variant="outline" onclick={() => read(skill)} aria-label="Read {skill.name}">Read</Button>
    </div>
  {/each}
</PrefFieldGrid>

{#if shown}
  <DetailSheet bind:open title={shown.name} description="Skill" wide>
    <div class="grid gap-2">
      <SectionLabel level={3}>When it applies</SectionLabel>
      <p>{shown.when}</p>
    </div>
    <div class="grid gap-2">
      <SectionLabel level={3}>Text</SectionLabel>
      <p class="rounded-md border bg-muted/30 px-3 py-2.5 whitespace-pre-wrap">{shown.text}</p>
    </div>
  </DetailSheet>
{/if}
