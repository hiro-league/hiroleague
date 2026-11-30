<script lang="ts">
  /**
   * One role's rights in one source (HiroLeague itself, or an app): its features, grouped by area, each right ticked,
   * or, for a right about people's things, granted for their own or for everyone's. People → Roles draws one per
   * source; an app's setup sheet ("Who can use it") one per role. The owner's are shown, not changed.
   */
  import { UserRound } from '@lucide/svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import { Checkbox } from '$kit/components/ui/checkbox/index.js';
  import { cn } from '$lib/utils';
  import type { AccessFeature, AccessSource } from '$lib/api/people';
  import { groupByArea } from '../areas';
  import { reachOf, type Reach } from '../reach';

  interface Props {
    source: AccessSource;
    /** The role's keys in this source. */
    granted: ReadonlySet<string>;
    /** The owner: every right shown as given, none changed. */
    locked?: boolean;
    busy?: boolean;
    ontoggle: (feature: AccessFeature, right: string, on: boolean) => void;
    onreach: (feature: AccessFeature, right: string, to: Reach) => void;
  }
  let { source, granted, locked = false, busy = false, ontoggle, onreach }: Props = $props();

  const REACH_OPTIONS: { value: Reach; label: string; title: string }[] = [
    { value: 'no', label: 'No', title: 'Not granted' },
    { value: 'own', label: 'Their own', title: "Only the person's own things" },
    { value: 'all', label: "Everyone's", title: "Everyone's things" }
  ];

  const personal = (f: AccessFeature, right: string) => f.rights.some((r) => r.id === right && r.personal);
  const personalFeature = (f: AccessFeature) => f.rights.some((r) => r.personal);
</script>

{#if source.features.length === 0}
  <p class="font-sans text-sm text-muted-foreground">Nothing to give here yet.</p>
{:else}
  <div class="grid divide-y rounded-lg border">
    {#each groupByArea(source.features, source.areas ?? {}) as group (group.area ?? group.features[0].id)}
      {#if group.area !== null}
        <!-- an area over its features (a permission is area.feature.action) -->
        <div class="bg-muted/40 px-3 py-1.5 font-sans text-xs font-semibold text-muted-foreground">{group.name}</div>
      {/if}
      {#each group.features as f (f.id)}
        <div class="grid gap-2 px-3 py-2.5 lg:grid-cols-[220px_1fr] lg:items-center">
          <span class={cn('flex items-center gap-2 font-sans text-sm font-medium', group.area !== null && 'pl-3')}>
            {f.name}
            {#if personalFeature(f)}
              <span class="text-muted-foreground" title="About people's things: granted for their own or for everyone's">
                <UserRound size={13} aria-label="About people's things" />
              </span>
            {/if}
          </span>
          <div class="flex flex-wrap gap-x-4 gap-y-1.5">
            {#each f.rights as r (r.id)}
              {#if personal(f, r.id)}
                <!-- a right about people's things: no, their own, or everyone's -->
                <span class={cn('flex items-center gap-1.5 font-sans text-sm', locked && 'text-muted-foreground')} title={r.says}>
                  {r.name}
                  {#if locked}
                    <span class="text-xs">{f.not_for_owner ? '—' : "Everyone's"}</span>
                  {:else}
                    <Segmented
                      label={`${r.name}: whose`}
                      options={REACH_OPTIONS}
                      value={reachOf(granted, `${f.id}.${r.id}`)}
                      onchange={(v) => onreach(f, r.id, v)}
                    />
                  {/if}
                </span>
              {:else}
                <label class={cn('flex items-center gap-1.5 font-sans text-sm', locked && 'text-muted-foreground')} title={r.says}>
                  <Checkbox
                    checked={granted.has(`${f.id}.${r.id}`)}
                    disabled={locked || busy}
                    onCheckedChange={(v) => ontoggle(f, r.id, v)}
                  />
                  {r.name}
                </label>
              {/if}
            {/each}
          </div>
        </div>
      {/each}
    {/each}
  </div>
{/if}
