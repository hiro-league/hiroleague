<script lang="ts">
  /**
   * Renders one `PrefFieldSpec` from the manifest into the matching widget. Recursive: grid / column /
   * panel / gated layout specs render their children through this same component. `custom` specs are
   * resolved against the field-component registry below (string key → component), so the manifest data
   * module never imports `.svelte` files.
   */
  import type { Component } from 'svelte';
  import { cn } from '$lib/utils';
  import type { WorkspacePreferences } from '$lib/api/preferences';
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { getPreferenceByPath } from '$lib/features/preferences/state/preferences-edits';
  import {
    preferenceFieldMeta,
    preferenceHint
  } from '$lib/features/preferences/shared/preferences-schema';
  import type { CustomFieldKey, PrefFieldSpec } from './manifest-types';
  import PrefFieldGrid from '$lib/features/preferences/widgets/PrefFieldGrid.svelte';
  import PrefNumberField from '$lib/features/preferences/widgets/PrefNumberField.svelte';
  import PrefTextField from '$lib/features/preferences/widgets/PrefTextField.svelte';
  import PrefToggleField from '$lib/features/preferences/widgets/PrefToggleField.svelte';
  import PrefTimeField from '$lib/features/preferences/widgets/PrefTimeField.svelte';
  import PrefTextareaField from '$lib/features/preferences/widgets/PrefTextareaField.svelte';
  import PrefSelectField from '$lib/features/preferences/widgets/PrefSelectField.svelte';
  import PrefModelPicker from '$lib/features/preferences/widgets/PrefModelPicker.svelte';
  import PrefProfileField from '$lib/features/preferences/widgets/PrefProfileField.svelte';
  import PrefPanel from '$lib/features/preferences/widgets/PrefPanel.svelte';
  import PromptField from '$lib/features/preferences/widgets/prompts/PromptField.svelte';
  import ActivePromptLibraryField from '$lib/features/preferences/widgets/prompts/ActivePromptLibraryField.svelte';
  import HelpTip from '$kit/ui/help-tip.svelte';
  import PrefFieldRenderer from './PrefFieldRenderer.svelte';
  import SpokenClipsStats from '$lib/features/preferences/sections/SpokenClipsStats.svelte';
  import FeatureSwitches from '$lib/features/preferences/sections/FeatureSwitches.svelte';
  import ToolSwitches from '$lib/features/preferences/sections/ToolSwitches.svelte';
  import SkillSwitches from '$lib/features/preferences/sections/SkillSwitches.svelte';
  import FaceRendererSetting from '$lib/features/preferences/sections/FaceRendererSetting.svelte';
  import WebSearchKey from '$lib/features/preferences/sections/WebSearchKey.svelte';
  import LangSmithSetting from '$lib/features/preferences/sections/LangSmithSetting.svelte';
  import VoiceHints from '$lib/features/preferences/sections/VoiceHints.svelte';
  import HttpsSetting from '$lib/features/https/HttpsSetting.svelte';
  import InitiationSettings from '$lib/features/preferences/sections/initiation/InitiationSettings.svelte';

  let { ctrl, spec }: { ctrl: PreferencesController; spec: PrefFieldSpec } = $props();

  // String key → bespoke field component. The typed record makes a missing/typo key a compile error.
  // The tools' two groups take a prop, so they are drawn by name below rather than from this record.
  type ToolGroupKey = 'alwaysTools' | 'agentTools';
  const CUSTOM_FIELDS: Record<Exclude<CustomFieldKey, ToolGroupKey>, Component<{ ctrl: PreferencesController }>> = {
    spokenClipsStats: SpokenClipsStats, // Phase 7b: what the spoken-clip cache holds and saved
    featureSwitches: FeatureSwitches, // the owner's switches for whole features (features.off)
    initiationSettings: InitiationSettings, // Hiro Row 1 - Mind B: the wake frequency
    faceRenderer: FaceRendererSetting, // mockup (Hiro Row 1 - Body): what draws Hiro's face
    webSearchKey: WebSearchKey, // the owner's own web search: its key, optional
    langSmith: LangSmithSetting, // AI traces sent to the owner's LangSmith account, optional
    skillSwitches: SkillSwitches, // the skills' switches, and each one's text to read
    voiceHints: VoiceHints, // what the voice message model is told to expect
    https: HttpsSetting
  };

  const HEADING_CLASS =
    'inline-flex items-center gap-1.5 font-sans text-base font-semibold leading-snug text-foreground';

  // The manifest renders under a `{#if ctrl.draft}` guard, so draft is present for predicates/options.
  const draft = $derived(ctrl.draft as WorkspacePreferences);
</script>

{#if spec.kind === 'number'}
  <PrefNumberField {ctrl} path={spec.path} disabled={spec.disabledWhen?.(draft) ?? false} />
{:else if spec.kind === 'text'}
  <PrefTextField
    {ctrl}
    path={spec.path}
    placeholder={spec.placeholder}
    maxlength={spec.maxlength}
    hint={spec.hint}
  />
{:else if spec.kind === 'toggle'}
  <PrefToggleField {ctrl} path={spec.path} hint={spec.hint} />
{:else if spec.kind === 'time'}
  <PrefTimeField {ctrl} path={spec.path} endPath={spec.endPath} label={spec.label} />
{:else if spec.kind === 'textarea'}
  <PrefTextareaField
    {ctrl}
    path={spec.path}
    rows={spec.rows}
    maxlength={spec.maxlength}
    placeholder={spec.placeholder}
  />
{:else if spec.kind === 'select'}
  <PrefSelectField
    {ctrl}
    path={spec.path}
    options={typeof spec.options === 'function' ? spec.options(draft) : spec.options}
    hint={spec.hintSuffix
      ? [preferenceHint(preferenceFieldMeta(ctrl.fieldSchema, spec.path)), spec.hintSuffix]
          .filter(Boolean)
          .join(' ')
      : undefined}
  />
{:else if spec.kind === 'model'}
  <PrefModelPicker
    {ctrl}
    kind={spec.modelKind}
    path={spec.path}
    embedded
    labelled={spec.labelled ?? false}
  />
{:else if spec.kind === 'searchProfile'}
  <PrefProfileField
    {ctrl}
    path={spec.path}
    kind={spec.profileKind}
    locked={spec.lockedPath ? Boolean(getPreferenceByPath(draft, spec.lockedPath)) : false}
  />
{:else if spec.kind === 'aiProfile'}
  <!-- Phase 7b step 5: a job's AI profile (was a model picker + a tuning profile). -->
  <PrefProfileField {ctrl} path={spec.path} kind="ai" />
{:else if spec.kind === 'voiceProfile'}
  <PrefProfileField {ctrl} path={spec.path} kind="voice" />
{:else if spec.kind === 'grid'}
  <PrefFieldGrid cols={spec.cols}>
    {#each spec.fields as field, i (i)}
      <PrefFieldRenderer {ctrl} spec={field} />
    {/each}
  </PrefFieldGrid>
{:else if spec.kind === 'column'}
  <div class="grid gap-3">
    {#each spec.fields as field, i (i)}
      <PrefFieldRenderer {ctrl} spec={field} />
    {/each}
  </div>
{:else if spec.kind === 'panel'}
  <PrefPanel {ctrl} title={spec.title} hint={spec.hint}>
    {#each spec.fields as field, i (i)}
      <PrefFieldRenderer {ctrl} spec={field} />
    {/each}
  </PrefPanel>
{:else if spec.kind === 'gated'}
  {@const disabled = spec.disabledWhen(draft)}
  {#if spec.banner && disabled}
    <p
      class="rounded-md border border-border/50 bg-card/45 px-3 py-2 font-sans text-xs text-muted-foreground"
    >
      {spec.banner}
    </p>
  {/if}
  <fieldset {disabled} class={cn('grid gap-4 border-0 p-0', disabled && 'opacity-50')}>
    {#each spec.fields as field, i (i)}
      <PrefFieldRenderer {ctrl} spec={field} />
    {/each}
  </fieldset>
{:else if spec.kind === 'prompt'}
  <div class="grid gap-2">
    {#if spec.heading}
      <h4 class={HEADING_CLASS}>
        {spec.heading}
        {#if spec.headingHelp}<HelpTip text={spec.headingHelp} label={spec.heading} />{/if}
      </h4>
    {/if}
    <PromptField
      {ctrl}
      path={spec.path}
      hint={spec.hint}
      ariaLabel={spec.ariaLabel}
      editorLabel={spec.editorLabel}
    />
  </div>
{:else if spec.kind === 'promptLibrary'}
  <div class="grid gap-2">
    {#if spec.heading}
      <h4 class={HEADING_CLASS}>
        {spec.heading}
        {#if spec.headingHelp}<HelpTip text={spec.headingHelp} label={spec.heading} />{/if}
      </h4>
    {/if}
    <ActivePromptLibraryField
      {ctrl}
      dictPath={spec.dictPath}
      activeIdPath={spec.activeIdPath}
      defaultId={spec.defaultId}
      hint={spec.hint}
      ariaLabel={spec.ariaLabel}
      editorLabel={spec.editorLabel}
    />
  </div>
{:else if spec.kind === 'custom'}
  {#if spec.component === 'alwaysTools'}
    <ToolSwitches {ctrl} group="always" />
  {:else if spec.component === 'agentTools'}
    <ToolSwitches {ctrl} group="with_tools" />
  {:else}
    {@const CustomField = CUSTOM_FIELDS[spec.component]}
    <CustomField {ctrl} />
  {/if}
{/if}
