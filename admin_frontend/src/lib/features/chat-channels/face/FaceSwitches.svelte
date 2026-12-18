<script lang="ts">
  // The four switches of Hiro's reaction and its reply (Hiro Row 1 - Body, phase 10), an experiment tried in
  // day-to-day use: the reaction to the person's message and the reply's own feeling, each with its action. They are
  // the core's settings (`feelings.react_feeling`...), so they count everywhere, WhatsApp too; read when the menu
  // opens and saved at each click. They switch what the core picks, never what the face shows. Their one home is the
  // composer's options, beside voice reply and knowledge (Michel, Dec 18, 2026).
  // Built from: the kit's dropdown menu with checkbox items and shadcn's Button.
  import { ChevronDown, Smile } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import * as DropdownMenu from '$kit/components/ui/dropdown-menu/index.js';
  import { toast } from '$kit/ui/toast.svelte';
  import { getPreferences, patchPreferences } from '$lib/api/preferences';

  const SWITCHES = [
    { key: 'react_feeling', label: 'Feeling', group: 'reaction' },
    { key: 'react_action', label: 'Action', group: 'reaction' },
    { key: 'reply_feeling', label: 'Feeling', group: 'reply' },
    { key: 'reply_action', label: 'Action', group: 'reply' }
  ] as const;
  type Key = (typeof SWITCHES)[number]['key'];

  let on = $state<Record<Key, boolean> | null>(null);

  async function load(open: boolean) {
    if (!open) return;
    try {
      const { preferences } = await getPreferences();
      const f = preferences.feelings;
      on = {
        react_feeling: f.react_feeling,
        react_action: f.react_action,
        reply_feeling: f.reply_feeling,
        reply_action: f.reply_action
      };
    } catch (e) {
      console.warn("Hiro's face: the feelings switches didn't load", e);
      toast.error("The feelings switches couldn't be read.");
    }
  }

  async function flip(key: Key, value: boolean) {
    if (!on) return;
    const was = on[key];
    on = { ...on, [key]: value };
    try {
      await patchPreferences({ [`feelings.${key}`]: value });
    } catch (e) {
      console.warn("Hiro's face: a feelings switch wasn't saved", e);
      on = { ...on, [key]: was };
      toast.error("The switch wasn't saved.");
    }
  }
</script>

<DropdownMenu.Root onOpenChange={load}>
  <DropdownMenu.Trigger>
    {#snippet child({ props })}
      <Button {...props} variant="outline" size="sm" class="h-7 gap-1.5 text-xs text-muted-foreground">
        <Smile size={14} /> Feelings and actions <ChevronDown size={14} />
      </Button>
    {/snippet}
  </DropdownMenu.Trigger>
  <DropdownMenu.Content align="start" class="w-72">
    {#each [['reaction', 'Reaction to your message (before the reply)'], ['reply', 'Reply']] as [group, title] (group)}
      <DropdownMenu.Label>{title}</DropdownMenu.Label>
      {#each SWITCHES.filter((s) => s.group === group) as s (s.key)}
        <DropdownMenu.CheckboxItem
          checked={on?.[s.key] ?? false}
          disabled={!on}
          onCheckedChange={(v) => void flip(s.key, v)}
        >
          {s.label}
        </DropdownMenu.CheckboxItem>
      {/each}
    {/each}
  </DropdownMenu.Content>
</DropdownMenu.Root>
