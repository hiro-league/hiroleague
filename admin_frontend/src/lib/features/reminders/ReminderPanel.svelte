<script lang="ts">
  // One reminder in a wide side panel, in tabs, each one column: Details (the title and its emoji, the prompt,
  // importance, status, a related person and place), Schedule (date, time, deadline, early alerts, repeat), Follow-up
  // (who added it, whether Hiro follows up, the next look), Aspects (the reminder agent's five judgments, each with
  // the setting that follows from it; read only) and History (when it was brought up, and what you said).
  // A changed setting marks the prompt for Hiro to rewrite.
  //
  // Built from: the UI kit's EditorSheet (wider, as HomeHiro's person panel), Field, Segmented, HelpTip, EmptyState
  // and TableShell; shadcn-svelte's Tabs, Input, Textarea, Badge and Table; this folder's ReminderSchedule and
  // SwitchBlock.
  import { Lightbulb } from '@lucide/svelte';
  import * as Tabs from '$kit/components/ui/tabs/index.js';
  import * as Table from '$kit/components/ui/table/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import { Textarea } from '$kit/components/ui/textarea/index.js';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import EditorSheet from '$kit/ui/editor-sheet.svelte';
  import Field from '$kit/ui/field.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import EmptyState from '$kit/ui/empty-state.svelte';
  import TableShell from '$kit/ui/table-shell.svelte';
  import { dateTime } from '$kit/format/time';
  import EmojiPopover from '$lib/components/emoji/EmojiPopover.svelte';
  import { NO_EMOJI } from './board/look';
  import ReminderSchedule from './ReminderSchedule.svelte';
  import SwitchBlock from './SwitchBlock.svelte';
  import { STANDING_LABEL, WEIGHT_LABEL, aspectRows, type Standing, type Weight } from './reminders-model';
  import type { RemindersPage } from './reminders-page.svelte';

  let { c }: { c: RemindersPage } = $props();

  type Tab = 'details' | 'schedule' | 'followup' | 'aspects' | 'history';
  let tab = $state<Tab>('details');
  $effect(() => {
    if (c.editing) tab = 'details';
  });

  const opts = <T extends string>(labels: Record<T, string>) => (Object.keys(labels) as T[]).map((value) => ({ value, label: labels[value] }));
  const uid = $props.id();

  const PROMPT_HELP =
    'The prompt Hiro reads each time it looks at this reminder: when to bring it up, what done looks like, and what time does to it. Hiro writes it, and rewrites it when a setting changes or you tell it something new. Change it with care.';
</script>

<EditorSheet
  bind:open={c.editing}
  wider
  title={c.form.value?.title ?? ''}
  saveLabel="Save"
  canSave={c.form.dirty && !c.form.action.busy}
  dirty={c.form.dirty}
  error={c.form.action.error}
  onsave={() => void c.save()}
>
  {#if c.form.value}
    {@const r = c.form.value}
    <Tabs.Root bind:value={tab}>
      <Tabs.List class="w-full">
        <Tabs.Trigger value="details">Details</Tabs.Trigger>
        <Tabs.Trigger value="schedule">Schedule</Tabs.Trigger>
        <Tabs.Trigger value="followup">Follow-up</Tabs.Trigger>
        <Tabs.Trigger value="aspects">Aspects</Tabs.Trigger>
        <Tabs.Trigger value="history">History <span class="text-muted-foreground">{r.record.length}</span></Tabs.Trigger>
      </Tabs.List>

      <Tabs.Content value="details" class="grid gap-5 pt-3">
        <Field label="Title" for="{uid}-title">
          <div class="flex items-center gap-2">
            <EmojiPopover once side="bottom" onpick={(emoji) => (r.emoji = emoji)}>
              {#snippet trigger(props)}
                <Button {...props} variant="outline" size="icon" class="shrink-0 text-lg" aria-label="Change the emoji" title="Change the emoji">{r.emoji || NO_EMOJI}</Button>
              {/snippet}
            </EmojiPopover>
            <Input id="{uid}-title" bind:value={r.title} />
          </div>
        </Field>
        <Field label="Reminder prompt" for="{uid}-prompt" help={PROMPT_HELP}>
          {#if r.wordsBehind}<Badge variant="warning" class="w-fit self-start">Hiro will rewrite the prompt</Badge>{/if}
          <Textarea id="{uid}-prompt" rows={6} class="text-sm leading-relaxed" bind:value={r.words} />
        </Field>
        <Field label="Importance" help="How much it matters. Hiro judges it when it keeps the reminder; you can change it.">
          <Segmented label="Importance" size="sm" options={opts(WEIGHT_LABEL)} value={r.weight} onchange={(v: Weight) => (r.weight = v)} />
        </Field>
        <Field label="Status">
          <Segmented label="Status" size="sm" options={opts(STANDING_LABEL)} value={r.standing} onchange={(v: Standing) => (r.standing = v)} />
        </Field>
        <Field
          label="Related person"
          for="{uid}-person"
          help="Hiro brings the reminder up when you mention this person, such as Karim for the book he borrowed."
        >
          <Input id="{uid}-person" bind:value={r.person} placeholder="None" />
        </Field>
        <Field
          label="Related place"
          for="{uid}-place"
          help="Hiro brings the reminder up when you say you are going to this place, such as the supermarket for the milk."
        >
          <Input id="{uid}-place" bind:value={r.place} placeholder="None" />
        </Field>
      </Tabs.Content>

      <Tabs.Content value="schedule" class="pt-3">
        <ReminderSchedule {r} now={c.now} />
      </Tabs.Content>

      <Tabs.Content value="followup" class="grid gap-5 pt-3">
        <Field label="Added by">
          {#if r.keptBy === 'hiro'}
            <span class="flex items-center gap-1.5 text-sm"><Lightbulb class="size-4 text-primary" />Hiro, from something you mentioned (Hiro's idea)</span>
          {:else}
            <span class="text-sm">You</span>
          {/if}
        </Field>
        <SwitchBlock
          label="Hiro follows up"
          help="On: Hiro words the reminder, looks at it again on its own, and checks in with you when it is worth it. Off: a plain reminder, sent in plain words at the set times, with no follow-up."
          summary={r.followsUp ? 'On' : 'Off: a plain reminder'}
          on={r.followsUp}
          onswitch={(on) => (r.followsUp = on)}
        />
        <Field
          label="Next look"
          help="When Hiro reads the reminder again to decide whether to check in. Hiro sets it; it is not edited here."
        >
          <span class="text-sm">{!r.followsUp ? 'None' : r.nextLook === null ? 'When the person or place comes up' : dateTime(r.nextLook, { now: c.now })}</span>
        </Field>
      </Tabs.Content>

      <Tabs.Content value="aspects" class="grid gap-5 pt-3">
        {@const rows = aspectRows(r)}
        {#if rows.some((row) => row.words)}
          {#each rows as row (row.label)}
            <Field label={row.label}>
              <span class="text-sm">{row.words || '—'}</span>
              {#if row.setting}<span class="text-xs text-muted-foreground">{row.setting}</span>{/if}
            </Field>
          {/each}
        {:else}
          <EmptyState message="Hiro writes the aspects at its next look" />
        {/if}
      </Tabs.Content>

      <Tabs.Content value="history" class="pt-3">
        {#if r.record.length}
          <TableShell>
            <Table.Root>
              <Table.Header>
                <Table.Row>
                  <Table.Head class="w-48">Time</Table.Head>
                  <Table.Head>What happened</Table.Head>
                </Table.Row>
              </Table.Header>
              <Table.Body>
                {#each [...r.record].reverse() as line (line.at + line.text)}
                  <Table.Row>
                    <Table.Cell class="tabular-nums text-muted-foreground">{dateTime(line.at, { now: c.now })}</Table.Cell>
                    <Table.Cell class="whitespace-normal">{line.text}</Table.Cell>
                  </Table.Row>
                {/each}
              </Table.Body>
            </Table.Root>
          </TableShell>
        {:else}
          <EmptyState message="Not brought up yet" />
        {/if}
      </Tabs.Content>
    </Tabs.Root>
  {/if}
</EditorSheet>
