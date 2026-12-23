<script lang="ts">
  // A provider's logo, by its id, or one neutral icon when it has none. It sits beside the provider's name, so it says
  // nothing to screen readers.
  import { Box } from '@lucide/svelte';
  import { cn } from '$lib/utils';
  import { providerLogo } from './provider-logos';

  type Props = { id: string; class?: string };
  let { id, class: className }: Props = $props();

  const logo = $derived(providerLogo(id));
  const box = $derived(cn('size-5 shrink-0', className));
</script>

{#if !logo}
  <Box class={cn(box, 'text-muted-foreground')} strokeWidth={1.75} aria-hidden="true" data-provider-logo="none" />
{:else if logo.mono}
  <span
    class={cn(box, 'inline-block bg-foreground')}
    style:mask={`url("${logo.src}") center / contain no-repeat`}
    aria-hidden="true"
    data-provider-logo={id}
  ></span>
{:else}
  <img src={logo.src} alt="" class={cn(box, 'object-contain')} data-provider-logo={id} />
{/if}
