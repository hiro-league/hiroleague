<script lang="ts">
  // The face test (Hiro Row 1 - Body), in the dev admin only: a test of the face with no AI, over the composer. Pick a feeling and a
  // strength, then Send (your words, or a line that fits the feeling when the box is empty): Hiro thinks a moment and
  // a made-up reply arrives with that feeling. With voice, it also plays a clip of those words (Windows' speech voice,
  // not Hiro's). Off, the composer sends for real again. Remove with face-test.svelte.ts and its two hooks (the
  // composer's send, the engine's addLocalReply).
  // Two sliders tune how much of the screen's and the top strip's glow and of the ears' light stays while Hiro rests;
  // the glow is also the dots' own light, so they stop at 20%, where the face still shows.
  // A sign for the top strip can ride with the reply too (phase 6's mockup); each sign's look, movement and timing are
  // the expression editor's Top strip tab. So can an action (laughing, turning off), before, during or after the
  // reply's words; it brings its own strip sign. How each moves is the editor's Actions tab.
  // Every feeling of the body's can be picked (a list with a search box, 35 of them); only the first six have a test
  // voice clip, so another feeling's reply comes without voice.
  // Phase 10: a reaction can land on your message first (a feeling, an action, or both), about a second after you send,
  // as the core writes it there while Hiro thinks; the reply then comes with its own feeling.
  // Built from: the kit's PickSelect, Segmented, Checkbox, SliderField and MockupBadge, shadcn's Button.
  import { Send } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Checkbox } from '$kit/components/ui/checkbox/index.js';
  import MockupBadge from '$kit/ui/mockup-badge.svelte';
  import Segmented from '$kit/ui/segmented.svelte';
  import SliderField from '$kit/ui/slider-field.svelte';
  import type { ChatChannelsPageController } from '$lib/features/chat-channels/state/chat-channels-controller.svelte';
  import type { StripSign } from './face-doing';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import { FAMILY, FEELINGS } from '$lib/features/hiro-face/body/feelings.js';
  import { STRIP_SIGNS } from '$lib/features/hiro-face/body/strip-signs.js';
  import { ACTIONS } from '$lib/features/hiro-face/body/actions.js';
  import type { FaceAction } from './face-doing';
  import { faceTest } from './face-test.svelte';

  type Props = { ctrl: ChatChannelsPageController };
  let { ctrl }: Props = $props();

  // Every feeling Hiro's body has, a new one from the expression editor included, with its family.
  const FEELING_CHOICES = FEELINGS.map((name: string) => ({
    value: name,
    label: `${name.charAt(0).toUpperCase() + name.slice(1)}${FAMILY[name] ? ` (${FAMILY[name]})` : ''}`
  }));
  // Every sign Hiro's body has, its new ones from the expression editor included.
  const SIGNS: { value: StripSign | 'none'; label: string }[] = [
    { value: 'none', label: 'None' },
    ...STRIP_SIGNS.map((key: string) => ({ value: key, label: key.charAt(0).toUpperCase() + key.slice(1) }))
  ];
  // Every action Hiro's body plays.
  const ACTION_CHIPS: { value: string; label: string }[] = [
    { value: 'none', label: 'No action' },
    ...ACTIONS.map((key: string) => ({ value: key, label: (key.charAt(0).toUpperCase() + key.slice(1)).replaceAll('-', ' ') }))
  ];
  const WHEN: { value: FaceAction['when']; label: string }[] = [
    { value: 'before', label: 'Before the words' },
    { value: 'during', label: 'During' },
    { value: 'after', label: 'After' }
  ];
  // Hiro's reaction to your message: none, or any feeling of the body's.
  const REACTION_CHOICES = [{ value: 'none', label: 'No reaction' }, ...FEELING_CHOICES];
  const STRENGTHS = [
    { value: 0.25, label: '25%' },
    { value: 0.5, label: '50%' },
    { value: 0.75, label: '75%' },
    { value: 1, label: '100%' }
  ];

  function send() {
    if (!ctrl.draftMessage.trim()) ctrl.draftMessage = faceTest.prompt;
    void ctrl.submitDraftText();
  }
</script>

<div class="flex flex-wrap items-center gap-2 border-t px-3 py-2 text-xs">
  <MockupBadge />
  <label class="flex items-center gap-1.5">
    <Checkbox checked={faceTest.on} onCheckedChange={(v) => (faceTest.on = v === true)} />
    Test replies (no AI)
  </label>
  {#if faceTest.on}
    <PickSelect
      class="h-7 w-40 text-xs"
      options={REACTION_CHOICES}
      value={faceTest.reaction}
      onchange={(v) => (faceTest.reaction = v)}
      label="Reaction"
    />
    <Segmented
      options={ACTION_CHIPS}
      value={faceTest.reactionAction}
      onchange={(v) => (faceTest.reactionAction = v)}
      label="Reaction's action"
    />
    <PickSelect
      class="h-7 w-48 text-xs"
      options={FEELING_CHOICES}
      value={faceTest.feeling}
      onchange={(v) => (faceTest.feeling = v)}
      label="Feeling"
    />
    <Segmented
      options={STRENGTHS}
      value={faceTest.strength}
      onchange={(v) => (faceTest.strength = v)}
      label="Strength"
    />
    <Segmented
      options={ACTION_CHIPS}
      value={faceTest.action}
      onchange={(v) => (faceTest.action = v)}
      label="Action"
    />
    {#if faceTest.action !== 'none'}
      <Segmented options={WHEN} value={faceTest.when} onchange={(v) => (faceTest.when = v)} label="When" />
    {:else}
      <Segmented options={SIGNS} value={faceTest.strip} onchange={(v) => (faceTest.strip = v)} label="Strip" />
    {/if}
    <label class="flex items-center gap-1.5" title="A clip of the reply's words, in Windows' speech voice (not Hiro's)">
      <Checkbox checked={faceTest.voice} onCheckedChange={(v) => (faceTest.voice = v === true)} />
      With voice
    </label>
    <Button size="sm" variant="secondary" class="h-7" disabled={ctrl.agentTyping} onclick={send}>
      <Send size={14} /> Send
    </Button>
    <div class="flex w-full flex-wrap gap-x-6 gap-y-1 pt-1">
      <SliderField
        class="w-56"
        label="Screen and strip glow at rest"
        value={faceTest.restScreen}
        onchange={(v) => (faceTest.restScreen = v)}
        min={20}
        step={5}
        reset={40}
        format={(v) => `${v}%`}
      />
      <SliderField
        class="w-56"
        label="Ears' light at rest"
        value={faceTest.restEars}
        onchange={(v) => (faceTest.restEars = v)}
        min={20}
        step={5}
        reset={30}
        format={(v) => `${v}%`}
      />
    </div>
  {/if}
</div>
