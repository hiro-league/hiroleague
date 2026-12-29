<script lang="ts">
  /**
   * Settings → Skills and tools (Hiro Harness - What Hiro has in mind, phase 1): a switch per skill, for everyone, and the
   * skill itself (when it applies, its text) in the prompt editor, only to read. A switch writes `chat.skills_off` (the ids
   * switched off) in the page's draft, saved with the page's Save; a skill switched off is out of Hiro's sight.
   *
   * Built from: the UI kit's CheckboxField and Settings' own PromptRow.
   */
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { usePrefField } from '$lib/features/preferences/shared/preferences-field.svelte';
  import { getHiroSkills } from '$lib/api/preferences';
  import { Resource } from '$kit/state/resource.svelte';
  import CheckboxField from '$kit/ui/checkbox-field.svelte';
  import PrefFieldGrid from '$lib/features/preferences/widgets/PrefFieldGrid.svelte';
  import PromptRow from '$lib/features/preferences/widgets/prompts/PromptRow.svelte';

  let { ctrl }: { ctrl: PreferencesController } = $props();

  const list = new Resource(() => getHiroSkills());
  const off = usePrefField<string[]>(() => ctrl, () => 'chat.skills_off');

  const setOn = (id: string, on: boolean) => {
    const rest = (off.value ?? []).filter((o) => o !== id);
    off.value = on ? rest : [...rest, id];
  };
</script>

{#if list.error}<span class="text-xs text-destructive">{list.error}</span>{/if}
<PrefFieldGrid class="font-sans">
  {#each list.data ?? [] as skill (skill.id)}
    <PromptRow
      label={skill.name}
      description={skill.when}
      model={{ kind: 'single', initialValue: skill.text }}
      ariaLabel="{skill.name}, the skill's text"
      editorLabel="Text"
      readOnly
    >
      {#snippet lead()}
        <CheckboxField
          label={skill.name}
          anchor="chat.skills_off.{skill.id}"
          class="min-w-0 flex-1"
          bind:checked={() => !(off.value ?? []).includes(skill.id), (v) => setOn(skill.id, v)}
        />
      {/snippet}
    </PromptRow>
  {/each}
</PrefFieldGrid>
