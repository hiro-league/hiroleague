<script lang="ts">
  import { Button } from '$kit/components/ui/button/index.js';
  import * as Dialog from '$kit/components/ui/dialog/index.js';
  import Avatar from '$kit/ui/avatar.svelte';
  import Field from '$kit/ui/field.svelte';
  import FileButton from '$kit/ui/file-button.svelte';
  import { Input } from '$kit/components/ui/input/index.js';
  import CheckboxField from '$kit/ui/checkbox-field.svelte';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import { Trash2 } from '@lucide/svelte';
  import { personReplyOptions, type ReplyWay } from '$lib/format/reply-ways';
  import type { PeopleController } from '../state/people-controller.svelte';
  import type { PersonChats } from '../state/person-chats.svelte';

  let { ctrl, chats }: { ctrl: PeopleController; chats: PersonChats } = $props();
  const uid = $props.id();

  function submit(event: SubmitEvent) {
    event.preventDefault();
    void ctrl.saveForm();
  }
</script>

<Dialog.Root
  open={ctrl.form !== null}
  onOpenChange={(next) => {
    if (!next) ctrl.closeForm();
  }}
>
  <Dialog.Content class="sm:max-w-md">
    <Dialog.Header>
      <Dialog.Title>{ctrl.editing ? `Edit ${ctrl.editing.name}` : 'Add a person'}</Dialog.Title>
    </Dialog.Header>
    {#if ctrl.form}
      <form id="person-form" class="grid gap-4" onsubmit={submit}>
        <div class="flex items-center gap-4">
          <!-- Made again for another photo: an avatar whose picture is taken away doesn't go back to its initials -->
          {#key ctrl.formPhoto}
            <Avatar name={ctrl.form.name || '?'} src={ctrl.formPhoto} class="size-20 text-2xl" />
          {/key}
          <span class="flex flex-wrap gap-2">
            <FileButton accept="image/jpeg,image/png,image/webp" disabled={ctrl.busy} onfiles={ctrl.pickPhoto}>
              {ctrl.formPhoto ? 'Change photo' : 'Add a photo'}
            </FileButton>
            {#if ctrl.formPhoto}
              <Button variant="ghost" size="sm" disabled={ctrl.busy} onclick={ctrl.dropPhoto}>Remove photo</Button>
            {/if}
          </span>
        </div>
        <Field label="Name" for="{uid}-name">
          <Input id="{uid}-name" bind:value={ctrl.form.name} required />
        </Field>
        <Field label="What Hiro calls them" for="{uid}-calls" hint="Leave empty to use their name.">
          <Input id="{uid}-calls" bind:value={ctrl.form.calls_them} placeholder={ctrl.form.name} />
        </Field>
        <!-- Permissions phase 1: several roles a person, their rights adding up -->
        <fieldset class="grid gap-1.5">
          <legend class="mb-1.5 font-sans text-sm font-medium">Roles</legend>
          {#each ctrl.roles as role (role.role_id)}
            {@const held = ctrl.form.role_ids.includes(role.role_id)}
            <CheckboxField
              label={role.name}
              checked={held}
              disabled={held && ctrl.form.role_ids.length === 1}
              help={role.says || undefined}
              onchange={() => ctrl.toggleRole(role.role_id, !held)}
            />
          {/each}
          <p class="font-sans text-xs text-muted-foreground">Their rights add up. What each role may do is on Roles.</p>
        </fieldset>
        <Field label="WhatsApp number" for="{uid}-whatsapp" hint="With the country code, e.g. +20 100 123 4567. Empty = none.">
          <Input id="{uid}-whatsapp" bind:value={ctrl.form.whatsapp} inputmode="tel" autocomplete="off" />
        </Field>
        <!-- Hiro Row 1 - Mind A: what reaches them on WhatsApp, their own choice (Hiro's chat always has it) -->
        {#if ctrl.form.whatsapp.trim()}
          <CheckboxField
            label="Reminders on WhatsApp"
            checked={ctrl.form.whatsapp_reminders}
            help="Hiro's reminders reach them here too. Hiro's chat always has them."
            onchange={() => {
              if (ctrl.form) ctrl.form.whatsapp_reminders = !ctrl.form.whatsapp_reminders;
            }}
          />
        {/if}
        <Field label="Hiro replies with" for="{uid}-replies">
          <PickSelect
            id="{uid}-replies"
            class="h-9 w-full"
            value={ctrl.form.replies_with}
            options={personReplyOptions()}
            disabled={ctrl.busy}
            onchange={(way) => {
              if (ctrl.form) ctrl.form.replies_with = way as ReplyWay | '';
            }}
          />
        </Field>
        {#if ctrl.editing && chats.of(ctrl.editing).length > 0}
          <Field label="Chat with Hiro">
            <Button variant="destructive" class="w-fit!" disabled={ctrl.busy} onclick={() => (chats.asked = ctrl.editing)}>
              <Trash2 size={14} /> Remove all messages
            </Button>
          </Field>
        {/if}
        {#if ctrl.formError}
          <p class="text-sm text-destructive" role="alert">{ctrl.formError}</p>
        {/if}
      </form>
    {/if}
    <Dialog.Footer>
      <Button variant="outline" disabled={ctrl.busy} onclick={() => ctrl.closeForm()}>Cancel</Button>
      <Button type="submit" form="person-form" disabled={ctrl.busy || !ctrl.form?.name.trim()}>
        {ctrl.editing ? 'Save' : 'Add'}
      </Button>
    </Dialog.Footer>
  </Dialog.Content>
</Dialog.Root>
