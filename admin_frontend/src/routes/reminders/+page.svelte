<script lang="ts">
  import RemindersPage from '$lib/features/reminders/RemindersPage.svelte';
  import FeatureOff from '$lib/shell/FeatureOff.svelte';
  import { isFeatureOn } from '$lib/shell/feature-switches.svelte';
</script>

{#if isFeatureOn('reminders')}
  <RemindersPage />
{:else}
  <FeatureOff feature="reminders" />
{/if}
