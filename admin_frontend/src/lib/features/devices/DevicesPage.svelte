<script lang="ts">
  import { onMount } from 'svelte';
  import PageHeader from '$kit/ui/page-header.svelte';
  import { ADMIN_PAGE_MAX_W } from '$lib/styling/admin-tokens';
  import { toast } from '$kit/ui/toast.svelte';
  import { createDevicesController } from './state/devices-controller.svelte';
  import DevicesList from './view/DevicesList.svelte';
  import { DeviceOwners } from './state/device-owners.svelte';
  import { poll } from '$kit/state/poll.svelte';
  import { LIST_EVERY_MS } from '$lib/state/refresh';

  // The family's paired phones. The channels they chat through are on Server & Extensions.
  const ctrl = createDevicesController(toast.show);
  // Permissions phase 3: whose each device is, and whose the next one will be
  const owners = new DeviceOwners(() => ctrl.load());

  onMount(() => {
    void ctrl.load();
  });
  poll(() => ctrl.load({ silent: true }), LIST_EVERY_MS);
</script>

<section class={ADMIN_PAGE_MAX_W}>
  <PageHeader title="Devices" description="The family's phones paired with Hiro." />
  <DevicesList {ctrl} {owners} />
</section>
