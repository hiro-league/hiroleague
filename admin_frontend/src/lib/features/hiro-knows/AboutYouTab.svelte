<script lang="ts">
  // mockup
  // The Memories page's "About you" tab (Hiro Row 1 - Mind B): the lasting facts Hiro knows about the person picked,
  // in their groups. A fact opens in a side panel, where it is corrected, moved to another group or removed.
  //
  // Built from: the UI kit's Panel, EmptyState, EditorSheet, Field and PickSelect; shadcn-svelte's Button and Textarea.
  import { Pencil } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import Panel from '$kit/ui/panel.svelte';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import EditorSheet from '$kit/ui/editor-sheet.svelte';
  import Field from '$kit/ui/field.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import { plural } from '$kit/format/number';
  import type { HiroKnowsTabs } from './hiro-knows-tabs.svelte';

  let { c }: { c: HiroKnowsTabs } = $props();
  const uid = $props.id();
</script>

{#if c.groups.length}
  <div class="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
    {#each c.groups as g (g.group)}
      <Panel title={g.group} description={plural(g.facts.length, 'fact')}>
        <ul class="grid gap-1">
          {#each g.facts as f (f.id)}
            <li class="flex items-start gap-2 text-sm">
              <span class="min-w-0 flex-1 py-1">{f.text}</span>
              <Button variant="ghost" size="icon-sm" title="Edit" aria-label="Edit: {f.text}" onclick={() => c.editFact(f)}><Pencil /></Button>
            </li>
          {/each}
        </ul>
      </Panel>
    {/each}
  </div>
{:else}
  <EmptyState message="No facts yet" />
{/if}

<EditorSheet
  bind:open={c.factOpen}
  title="Fact"
  saveLabel="Save"
  canSave={c.fact.dirty && !!c.fact.value?.text.trim()}
  dirty={c.fact.dirty}
  onsave={() => void c.fact.save()}
  remove={{ title: 'Delete this fact?', description: 'Hiro no longer knows it.', onconfirm: c.removeFact }}
>
  {#if c.fact.value}
    <Field label="Fact" for="{uid}-fact">
      <Textarea id="{uid}-fact" rows={3} bind:value={c.fact.value.text} />
    </Field>
    <Field label="Group">
      <PickSelect
        label="Group"
        value={c.fact.value.group}
        options={c.groupNames.map((g) => ({ value: g, label: g }))}
        onchange={(v) => {
          if (c.fact.value) c.fact.value.group = v;
        }}
      />
    </Field>
  {/if}
</EditorSheet>
