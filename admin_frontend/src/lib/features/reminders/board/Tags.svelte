<script lang="ts">
  // What a reminder has, as small marks on its line: how important (medium is the usual one, so it has none), its
  // repeat, its early alerts, its deadline, and the person and the place it is about. Each kind has its colour, on its
  // icon alone. One line, cut when there is no room.
  import { BellRing, CalendarClock, ChevronsDown, ChevronsUp, MapPin, Repeat, User } from '@lucide/svelte';
  import { dayOf, shortDate } from '$kit/format/time';
  import { CAT } from '$kit/ui/category';
  import { ABOUT_COLOR } from './look';
  import { dayText, earlyText, repeatText, type Reminder } from '../reminders-model';

  let { r, now, repeat = true }: { r: Reminder; now: number; /** Off where the repeat is already in words. */ repeat?: boolean } = $props();
</script>

{#if r.weight === 'strong'}<span title="Importance: strong" class="shrink-0"><ChevronsUp class="size-3.5 text-warning" /></span>{/if}
{#if r.weight === 'weak'}<span title="Importance: weak" class="shrink-0"><ChevronsDown class="size-3.5 opacity-60" /></span>{/if}
{#if repeat && r.repeat}<span title={repeatText(r.repeat, now)} class="shrink-0"><Repeat class="size-3.5 {CAT.text[2]}" /></span>{/if}
{#if r.early.length}<span title={earlyText(r.early)} class="shrink-0"><BellRing class="size-3.5 {CAT.text[3]}" /></span>{/if}
{#if r.deadline}<span title="Deadline: {dayText(r.deadline, now)}" class="flex shrink-0 items-center gap-1"><CalendarClock class="size-3.5 {CAT.text[4]}" />Due {shortDate(dayOf(r.deadline), false, now)}</span>{/if}
{#if r.person}<span title="About {r.person}" class="flex min-w-0 items-center gap-1"><User class="size-3.5 shrink-0 {ABOUT_COLOR.person}" /><span class="truncate">{r.person}</span></span>{/if}
{#if r.place}<span title="At {r.place}" class="flex min-w-0 items-center gap-1"><MapPin class="size-3.5 shrink-0 {ABOUT_COLOR.place}" /><span class="truncate">{r.place}</span></span>{/if}
