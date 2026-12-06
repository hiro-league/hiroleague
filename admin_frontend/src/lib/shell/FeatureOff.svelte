<script lang="ts">
  // The page of a feature the owner switched off as a whole (Settings → General → Features): says so, and leads to
  // the switch. The core refuses the feature's calls anyway (route_rules.py).
  import { resolve } from '$app/paths';
  import { Button } from '$kit/components/ui/button/index.js';
  import * as Card from '$kit/components/ui/card/index.js';
  import { PowerOff } from '@lucide/svelte';
  import { featureLabel } from './features';

  let { feature }: { feature: string } = $props();
</script>

<Card.Root class="mx-auto mt-10 max-w-sm text-center">
  <Card.Header class="items-center">
    <PowerOff class="mx-auto mb-2 size-10 text-muted-foreground" />
    <Card.Title class="text-lg">{featureLabel(feature)}: switched off</Card.Title>
    <Card.Description>Turn it on in Settings → General → Features.</Card.Description>
  </Card.Header>
  <Card.Content>
    <Button href={resolve('/preferences')}>Open Settings</Button>
  </Card.Content>
</Card.Root>
