<script lang="ts">
  // The Memories page's "User data" tab (Hiro Row 1 - Mind B; Hiro Harness - What Hiro has in mind, phase 2): the lasting
  // facts Hiro knows about the person picked, a sub tab per skill, in that skill's groups, each with the days the person
  // and Hiro spoke of it. A fact opens in a side panel, where it is corrected, moved to another skill or group, or
  // removed. A group opens in one too, where it is renamed, moved to another skill or merged into another group.
  //
  // Built from: the UI kit's Subtabs, Panel, ResourceView, EmptyState, EditorSheet, Field and PickSelect; shadcn-svelte's
  // Badge, Button, Input and Textarea.
  import { Pencil } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import Subtabs from '$kit/ui/subtabs.svelte';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import Panel from '$kit/ui/panel.svelte';
  import EditorSheet from '$kit/ui/editor-sheet.svelte';
  import Field from '$kit/ui/field.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import { plural } from '$kit/format/number';
  import { day, dayOf } from '$kit/format/time';
  import { spokenLine } from './hiro-knows-model';
  import { factCount, factReady, groupReady, skillChoices, STATE_LABEL } from './skill-facts-model';
  import type { HiroKnowsTabs } from './hiro-knows-tabs.svelte';

  let { c }: { c: HiroKnowsTabs } = $props();
  const uid = $props.id();
  /** A stored day as the page says it ("Today", "Tue, Dec 8"). */
  const said = (d: string) => day(dayOf(d), c.now);
  const groupOptions = (skill: string) => c.groupsOf(skill).map((g) => ({ value: g.name, label: g.name }));
</script>

<ResourceView resource={c.known} errorTitle="Could not load what Hiro knows">
  {#snippet children(known)}
    {#if c.skill}
      {@const s = c.skill}
      <div class="grid gap-4">
        <Subtabs ariaLabel="Skills" tabs={c.skills.map((k) => ({ id: k.id, label: k.name, count: factCount(k) }))} active={s.id} onSelect={(id) => (c.pickedSkill = id)}>
          {#snippet toolbar()}
            {#if STATE_LABEL[s.state]}<Badge variant="outline" class="self-center">{STATE_LABEL[s.state]}</Badge>{/if}
          {/snippet}
        </Subtabs>
        {#if s.groups.length}
          <div class="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            {#each s.groups as g (g.id)}
              <Panel title={g.name} description={plural(g.facts.length, 'fact')}>
                {#snippet actions()}
                  <Button variant="outline" size="sm" aria-label="Edit group: {g.name}" onclick={() => c.editGroup(g)}>Edit group</Button>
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
        {:else}
          <EmptyState message="No facts yet" />
        {/if}
      </div>
    {/if}
  {/snippet}
</ResourceView>

<EditorSheet
  bind:open={c.factOpen}
  title="Fact"
  saveLabel="Save"
  canSave={c.fact.dirty && factReady(c.fact.value) && !c.fact.action.busy}
  dirty={c.fact.dirty}
  error={c.fact.action.error || c.removing.error}
  onsave={() => void c.saveFact()}
  remove={{ title: 'Delete this fact?', description: 'Hiro no longer knows it.', onconfirm: c.removeFact }}
>
  {#if c.fact.value}
    {@const moving = c.fact.value.skill !== c.fact.saved?.skill}
    <Field label="Fact" for="{uid}-fact">
      <Textarea id="{uid}-fact" rows={3} bind:value={c.fact.value.text} />
    </Field>
    <Field label="Skill">
      <PickSelect label="Skill" value={c.fact.value.skill} options={skillChoices(c.skills, c.fact.saved?.skill ?? '')} onchange={c.factToSkill} />
    </Field>
    <Field label="Group">
      <PickSelect
        label="Group"
        value={c.fact.value.group}
        options={[...groupOptions(c.fact.value.skill), ...(moving ? [{ value: '', label: 'New group' }] : [])]}
        onchange={(v) => {
          if (c.fact.value) c.fact.value.group = v;
        }}
      />
    </Field>
    {#if !c.fact.value.group}
      <Field label="New group's name" for="{uid}-new-group">
        <Input id="{uid}-new-group" bind:value={c.fact.value.newGroup} />
      </Field>
    {/if}
  {/if}
</EditorSheet>

<EditorSheet
  bind:open={c.groupOpen}
  title="Group"
  saveLabel="Save"
  canSave={c.group.dirty && groupReady(c.group.value) && !c.group.action.busy}
  dirty={c.group.dirty}
  error={c.group.action.error}
  onsave={() => void c.saveGroup()}
>
  {#if c.group.value}
    {@const id = c.group.value.id}
    <Field label="Name" for="{uid}-group">
      <Input id="{uid}-group" bind:value={c.group.value.name} disabled={!!c.group.value.into} />
    </Field>
    <Field label="Skill">
      <PickSelect label="Skill" value={c.group.value.skill} options={skillChoices(c.skills, c.group.saved?.skill ?? '')} onchange={c.groupToSkill} />
    </Field>
    <Field label="Merge into">
      <PickSelect
        label="Merge into"
        value={c.group.value.into}
        options={[{ value: '', label: 'No other group' }, ...c.groupsOf(c.group.value.skill).filter((g) => g.id !== id).map((g) => ({ value: String(g.id), label: g.name }))]}
        onchange={(v) => {
          if (c.group.value) c.group.value.into = v;
        }}
      />
    </Field>
  {/if}
</EditorSheet>
