<script lang="ts">
  /**
   * Settings → Skills and tools: the switches of one group of Hiro's tools. `with_tools` draws the main switch
   * (`chat.tools_enabled`), dimmed with the reason while no tool needs it, then its tools, dimmed with the reason while
   * it is off; `always` is the group used with agent tools on or off: the built-in ones, which can't be switched
   * off, and App status. A switch writes `chat.tools_off` (the names switched off) in the page's draft, saved with the
   * page's Save; a tool switched off is in no turn.
   */
  import type { PreferencesController } from '$lib/features/preferences/state/preferences-controller.svelte';
  import { usePrefField } from '$lib/features/preferences/shared/preferences-field.svelte';
  import { getHiroTools, type HiroTool } from '$lib/api/preferences';
  import { Resource } from '$kit/state/resource.svelte';
  import CheckboxField from '$kit/ui/checkbox-field.svelte';
  import PrefToggleField from '$lib/features/preferences/widgets/PrefToggleField.svelte';
  import { featureLabel } from '$lib/shell/features';

  let { ctrl, group }: { ctrl: PreferencesController; group: HiroTool['available'] } = $props();

  const list = new Resource(() => getHiroTools());
  const off = usePrefField<string[]>(() => ctrl, () => 'chat.tools_off');
  // A tool of a feature the owner switches as a whole is on with the feature (Settings → Features), from the draft
  const featuresOff = usePrefField<string[]>(() => ctrl, () => 'features.off');

  const tools = $derived((list.data ?? []).filter((t) => t.available === group));
  const toolsOn = $derived(Boolean((ctrl.draft as { chat?: { tools_enabled?: boolean } }).chat?.tools_enabled));
  const blocked = $derived(group === 'with_tools' && !toolsOn);
  // The main switch has nothing to turn on until a command is available to Hiro with tools (Michel's review)
  const noTools = $derived(group === 'with_tools' && list.data !== null && !tools.length);

  const isOn = (tool: HiroTool) =>
    tool.follows ? !(featuresOff.value ?? []).includes(tool.follows) : tool.built_in || !(off.value ?? []).includes(tool.name);
  const setOn = (name: string, on: boolean) => {
    const rest = (off.value ?? []).filter((n) => n !== name);
    off.value = on ? rest : [...rest, name];
  };
</script>

{#snippet noToolsHint()}No agent tools yet{/snippet}

{#snippet switches()}
  <div class={['grid content-start gap-2 font-sans', group === 'with_tools' && 'border-l border-border/60 pl-4']}>
    {#if group === 'always'}
      <span class="text-sm font-medium">Always available</span>
      {#if list.error}<span class="text-xs text-destructive">{list.error}</span>{/if}
    {/if}
    {#each tools as tool (tool.name)}
      <CheckboxField
        label={tool.label}
        anchor="chat.tools_off.{tool.name}"
        help={tool.help}
        disabled={blocked || tool.built_in || !!tool.follows}
        class={blocked ? 'opacity-60' : ''}
        bind:checked={() => isOn(tool), (v) => setOn(tool.name, v)}
      >
        {#snippet details()}
          {#if tool.follows}On with {featureLabel(tool.follows)} in Features{:else if tool.built_in}Built in{:else if group === 'always'}Hiro
            uses it with agent tools on or off{:else if blocked}Turn on agent tools to use it{:else}On with agent
            tools{/if}
        {/snippet}
      </CheckboxField>
    {/each}
  </div>
{/snippet}

{#if group === 'with_tools'}
  <!-- the column the manifest's grid places: the main switch, then the tools it turns on -->
  <div class="grid content-start gap-3">
    <PrefToggleField
      {ctrl}
      path="chat.tools_enabled"
      disabled={noTools}
      class={noTools ? 'opacity-60' : ''}
      details={noTools ? noToolsHint : undefined}
    />
    {#if tools.length}{@render switches()}{/if}
  </div>
{:else if tools.length || list.error}
  {@render switches()}
{/if}
