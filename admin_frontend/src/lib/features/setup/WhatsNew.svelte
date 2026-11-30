<script lang="ts">
  // What's new in an upgrade (Onboarding, phase 6): each release between the version running and the new one, newest
  // first, as its changelog says it: each kind of change (Added, Changed, Fixed…) and its lines. Shown by an app's
  // upgrade sheet, and after a core upgrade by the wizard or the dashboard.
  import SectionLabel from '$kit/ui/section-label.svelte';
  import type { ReleaseNotes } from '$lib/api/setup';
  import { carriedWords } from '$lib/features/extensions/shared/extension-rows';

  let { notes }: { notes: ReleaseNotes[] } = $props();
</script>

<div class="grid gap-5">
  {#each notes as release (release.version)}
    <section class="grid gap-2" aria-label="Version {carriedWords(release.version)}">
      <div class="flex items-baseline gap-2">
        <h3 class="font-sans text-sm font-semibold">{carriedWords(release.version)}</h3>
        <span class="font-sans text-xs text-muted-foreground">{release.when}</span>
      </div>
      {#each release.changes as change (change.kind)}
        <div class="grid gap-1">
          <SectionLabel>{change.kind}</SectionLabel>
          <ul class="grid list-disc gap-1 pl-5 font-sans text-sm">
            {#each change.items as line, i (i)}<li>{line}</li>{/each}
          </ul>
        </div>
      {/each}
    </section>
  {/each}
</div>
