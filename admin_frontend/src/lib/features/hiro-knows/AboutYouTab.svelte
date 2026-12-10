<script lang="ts">
  // The Memories page's "About you" tab (Hiro Row 1 - Mind B): the lasting facts Hiro knows about the person picked,
  // in their groups, from the core, each with the days the person and Hiro spoke of it. A fact opens in a side panel, where it is corrected, moved to another group or
  // removed. A group opens in one too, where it is renamed or merged into another.
  //
  // Built from: the UI kit's ResourceView, Panel, EditorSheet, Field and PickSelect; shadcn-svelte's Button, Input
  // and Textarea.
  import { Pencil } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import Panel from '$kit/ui/panel.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import EditorSheet from '$kit/ui/editor-sheet.svelte';
  import Field from '$kit/ui/field.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import { plural } from '$kit/format/number';
  import { day, dayOf } from '$kit/format/time';
  import { spokenLine } from './hiro-knows-model';
  import type { HiroKnowsTabs } from './hiro-knows-tabs.svelte';

  let { c }: { c: HiroKnowsTabs } = $props();
  const uid = $props.id();
  /** A stored day as the page says it ("Today", "Tue, Dec 8"), told from the house's day. */
  const said = (d: string) => day(dayOf(d), c.now);
</script>

<ResourceView resource={c.known} empty={(d) => !d?.groups.length} emptyMessage="No facts yet" errorTitle="Could not load what Hiro knows">
  {#snippet children(known)}
    <div class="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
      {#each c.groups as g (g.id)}
        <Panel title={g.name} description={plural(g.facts.length, 'fact')}>
          {#snippet actions()}
            <Button variant="outline" size="sm" onclick={() => c.editGroup(g)}>Rename or merge</Button>
          {/snippet}
          <ul class="grid gap-1">
            {#each g.facts as f (f.id)}
              <li class="flex items-start gap-2 text-sm">
                <span class="grid min-w-0 flex-1 gap-0.5 py-1">
                  <span>{f.fact}</span>
                  <span class="text-xs text-muted-foreground">{spokenLine(f, known?.name || 'Person', said)}</span>
                </span>
                <Button variant="ghost" size="icon-sm" title="Edit" aria-label="Edit: {f.fact}" onclick={() => c.editFact(f, g)}><Pencil /></Button>
              </li>
            {/each}
          </ul>
        </Panel>
      {/each}
    </div>
  {/snippet}
</ResourceView>

<EditorSheet
  bind:open={c.factOpen}
  title="Fact"
  saveLabel="Save"
  canSave={c.fact.dirty && !!c.fact.value?.text.trim() && !c.fact.action.busy}
  dirty={c.fact.dirty}
  error={c.fact.action.error || c.removing.error}
  onsave={() => void c.saveFact()}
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
        options={c.groups.map((g) => ({ value: g.name, label: g.name }))}
        onchange={(v) => {
          if (c.fact.value) c.fact.value.group = v;
        }}
      />
    </Field>
  {/if}
</EditorSheet>

<EditorSheet
  bind:open={c.groupOpen}
  title="Group"
  saveLabel="Save"
  canSave={c.group.dirty && !!(c.group.value?.into || c.group.value?.name.trim()) && !c.group.action.busy}
  dirty={c.group.dirty}
  error={c.group.action.error}
  onsave={() => void c.saveGroup()}
>
  {#if c.group.value}
    {@const id = c.group.value.id}
    <Field label="Name" for="{uid}-group">
      <Input id="{uid}-group" bind:value={c.group.value.name} disabled={!!c.group.value.into} />
    </Field>
    <Field label="Merge into">
      <PickSelect
        label="Merge into"
        value={c.group.value.into}
        options={[{ value: '', label: 'No other group' }, ...c.groups.filter((g) => g.id !== id).map((g) => ({ value: String(g.id), label: g.name }))]}
        onchange={(v) => {
          if (c.group.value) c.group.value.into = v;
        }}
      />
    </Field>
  {/if}
</EditorSheet>
