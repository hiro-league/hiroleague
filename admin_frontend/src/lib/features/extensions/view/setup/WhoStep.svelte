<script lang="ts">
  // Who can use an app: each role the core has but the owner (who has every right), who holds it, and its rights in
  // the app as the app declares them, with All and None to set it quickly. No role but the owner is assumed. The
  // rights are People → Roles' own rows (SourceRights); what is saved here is what that page shows after.
  import { Lock } from '@lucide/svelte';
  import { Badge } from '$kit/components/ui/badge/index.js';
  import { Button } from '$kit/components/ui/button/index.js';
  import ResourceView from '$kit/ui/resource-view.svelte';
  import Section from '$kit/ui/section.svelte';
  import SourceRights from '$lib/features/people/view/SourceRights.svelte';
  import { rightsWords } from '../../shared/app-setup';
  import type { AppSetup } from '../../state/app-setup.svelte';

  let { setup }: { setup: AppSetup } = $props();
</script>

<ResourceView resource={setup.access} loadingLabel="Reading the roles…" errorTitle="Could not read the roles" quiet>
  {#snippet children()}
    {@const source = setup.rightsSource}
    <div class="grid gap-3">
      <p class="flex items-center gap-2 text-xs text-muted-foreground"><Lock size={13} /> The owner has every right in every app.</p>
      {#if !source || !source.features.length}
        <p class="text-sm text-muted-foreground">{setup.row.label} has nothing to give other roles: only the owner uses it.</p>
      {:else if !setup.roles.length}
        <p class="text-sm text-muted-foreground">There is no other role yet. Add one on People → Roles.</p>
      {:else}
        {#each setup.roles as role (role.role_id)}
          <Section title={role.name} collapsible defaultExpanded={false} bodyId={`who-${role.role_id}`} indentBody class="p-3">
            {#snippet headerActions()}
              <span class="text-xs text-muted-foreground">{rightsWords(source, [...setup.granted(role.role_id)])}</span>
              <Button size="sm" variant="ghost" class="h-7 px-2 text-xs" disabled={setup.saving.busy} onclick={() => setup.all(role.role_id)}>All</Button>
              <Button size="sm" variant="ghost" class="h-7 px-2 text-xs" disabled={setup.saving.busy} onclick={() => setup.none(role.role_id)}>None</Button>
            {/snippet}
            <div class="flex flex-wrap items-center gap-1.5 text-sm">
              {#each setup.holders(role.role_id) as name (name)}<Badge variant="secondary">{name}</Badge>{:else}<span class="text-muted-foreground">Nobody has this role yet.</span>{/each}
            </div>
            <SourceRights
              {source}
              granted={setup.granted(role.role_id)}
              busy={setup.saving.busy}
              ontoggle={(f, r, on) => setup.toggle(role.role_id, f, r, on)}
              onreach={(f, r, to) => setup.reach(role.role_id, f, r, to)}
            />
          </Section>
        {/each}
      {/if}
    </div>
  {/snippet}
</ResourceView>
