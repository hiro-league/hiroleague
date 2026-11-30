<script lang="ts">
  /**
   * One role on People → Roles: its name and what it is for, who holds it, and its rights in each app the filter
   * shows. A right is ticked, or, for a right about people's things, granted for their own or for everyone's
   * (Permissions phase 1). Every change saves at once and the app follows.
   */
  import { Lock, Trash2 } from '@lucide/svelte';
  import DetailPanel from '$kit/ui/detail-panel.svelte';
  import SectionLabel from '$kit/ui/section-label.svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Input } from '$kit/components/ui/input/index.js';
  import type { AccessSource, RoleAccess } from '$lib/api/people';
  import { OWNER, type RolesController } from '../state/roles-controller.svelte';
  import SourceRights from './SourceRights.svelte';

  let { ctrl, role, holders }: { ctrl: RolesController; role: RoleAccess; holders: string[] } = $props();

  const locked = $derived(role.role_id === OWNER);
  const sourceLine = (s: AccessSource) =>
    s.kind === 'core' ? 'Set by HiroLeague itself' : `Declared by ${s.name} when it connects · ${s.connected ? 'connected' : 'not connected'}`;
</script>

<DetailPanel ariaLabel={`The role ${role.name}`} title={role.name} showCloseButton={false} onClose={() => {}} class="overflow-visible" bodyClass="overflow-visible grid gap-5 p-4">
  {#snippet headerActions()}
    {#if !role.built_in}
      <Button
        size="sm"
        variant="ghost"
        class="text-destructive"
        disabled={ctrl.busy}
        title={holders.length ? 'Give its people another role first.' : `Remove ${role.name}`}
        onclick={() => (ctrl.removeTarget = role)}
      >
        <Trash2 size={14} /> Remove
      </Button>
    {/if}
  {/snippet}

  <div class="grid gap-3 sm:grid-cols-[1fr_2fr]">
    <label class="grid gap-1">
      <span class="font-sans text-xs font-medium text-muted-foreground">Name</span>
      <Input
        class="font-sans"
        value={role.name}
        disabled={role.built_in || ctrl.busy}
        title={role.built_in ? `${role.name} is built in and keeps its name.` : ''}
        onchange={(e) => ctrl.rename(role, e.currentTarget.value)}
      />
    </label>
    <label class="grid gap-1">
      <span class="font-sans text-xs font-medium text-muted-foreground">What this role is for</span>
      <Input
        class="font-sans"
        value={role.says}
        maxlength={160}
        disabled={ctrl.busy}
        placeholder="One line, shown when you pick a role"
        onchange={(e) => ctrl.saveSays(role, e.currentTarget.value)}
      />
    </label>
  </div>

  <div class="grid gap-1.5">
    <SectionLabel level={4}>People with this role</SectionLabel>
    {#if holders.length}
      <div class="flex flex-wrap gap-1.5">
        {#each holders as name (name)}<Badge variant="secondary">{name}</Badge>{/each}
      </div>
    {:else}
      <p class="font-sans text-sm text-muted-foreground">Nobody yet. Give it to someone on People.</p>
    {/if}
  </div>

  {#if locked}
    <p class="flex items-center gap-2 font-sans text-xs text-muted-foreground">
      <Lock size={13} /> The owner has every right everywhere, except pages made for others (Home's My room), and can't be changed.
    </p>
  {/if}

  {#each ctrl.shown as s (s.id)}
    <section class="grid gap-1.5" aria-label={`${s.name}: rights`}>
      <SectionLabel level={4}>
        {s.name}
        {#snippet actions()}<span class="font-sans text-xs text-muted-foreground">{sourceLine(s)}</span>{/snippet}
      </SectionLabel>
      <SourceRights
        source={s}
        granted={ctrl.granted(role, s)}
        {locked}
        busy={ctrl.busy}
        ontoggle={(f, r, on) => ctrl.toggle(role, s, f, r, on)}
        onreach={(f, r, to) => ctrl.setRightReach(role, s, f, r, to)}
      />
    </section>
  {/each}

  <p class="font-sans text-xs text-muted-foreground">
    Each change saves at once; the app follows within seconds. Hiro's own tools get their rights here later (Phase 10).
  </p>
</DetailPanel>
