<script lang="ts">
  // The face test (Hiro Row 1 - Body), in the dev admin only: a test of the face with no AI, over the composer. Pick a feeling and a
  // strength, then Send (your words, or a line that fits the feeling when the box is empty): Hiro thinks a moment and
  // a made-up reply arrives with that feeling. With voice, it also plays a clip of those words (Windows' speech voice,
  // not Hiro's). Off, the composer sends for real again. Remove with face-test.svelte.ts and its two hooks (the
  // composer's send, the engine's addLocalReply).
  // Two sliders tune how much of the screen's and the top strip's glow and of the ears' light stays while Hiro rests;
  // the glow is also the dots' own light, so they stop at 20%, where the face still shows.
  // A sign for the top strip can ride with the reply too (phase 6); each sign's look, movement and timing are
  // the expression editor's Top strip tab. So can an action (laughing, turning off), before, during or after the
  // reply's words; it brings its own strip sign. How each moves is the editor's Actions tab.
  // Every feeling of the body's can be picked (a list with a search box, 35 of them); only the first six have a test
  // voice clip, so another feeling's reply comes without voice.
  // Phase 10: a reaction can land on your message first (a feeling, an action, or both), about a second after you send,
  // as the core writes it there while Hiro thinks; the reply then comes with its own feeling.
  // Built from: the kit's PickSelect, Checkbox and Slider, shadcn's Button.
  import { Send } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Checkbox } from '$kit/components/ui/checkbox/index.js';
  import { Slider } from '$kit/components/ui/slider/index.js';
  import { CAT } from '$kit/ui/category';
  import { cn } from '$lib/utils';
  import type { ChatChannelsPageController } from '$lib/features/chat-channels/state/chat-channels-controller.svelte';
  import type { StripSign } from './face-doing';
  import PickSelect from '$kit/ui/pick-select.svelte';
  import { FAMILY, FEELINGS } from '$lib/features/hiro-face/body/feelings.js';
  import { STRIP_SIGNS } from '$lib/features/hiro-face/body/strip-signs.js';
  import { ACTIONS } from '$lib/features/hiro-face/body/actions.js';
  import type { FaceAction } from './face-doing';
  import { faceTest } from './face-test.svelte';

  type Props = {
    ctrl: ChatChannelsPageController;
    /** Only the on/off box: the floating window with its settings closed, where the messages need the room. */
    folded?: boolean;
  };
  let { ctrl, folded = false }: Props = $props();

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
  const ACTION_CHOICES: { value: string; label: string }[] = [
    { value: 'none', label: 'None' },
    ...ACTIONS.map((key: string) => ({ value: key, label: (key.charAt(0).toUpperCase() + key.slice(1)).replaceAll('-', ' ') }))
  ];
  const WHEN: { value: FaceAction['when']; label: string }[] = [
    { value: 'before', label: 'Before the words' },
    { value: 'during', label: 'During the words' },
    { value: 'after', label: 'After the words' }
  ];
  // Hiro's reaction to your message: none, or any feeling of the body's.
  const REACTION_CHOICES = [{ value: 'none', label: 'None' }, ...FEELING_CHOICES];
  const STRENGTHS = [
    { value: '0.25', label: '25%' },
    { value: '0.5', label: '50%' },
    { value: '0.75', label: '75%' },
    { value: '1', label: '100%' }
  ];

  const setWhen = (v: string) => (faceTest.when = WHEN.find((w) => w.value === v)?.value ?? 'during');
  const setSign = (v: string) => (faceTest.strip = SIGNS.find((x) => x.value === v)?.value ?? 'none');

  function send() {
    if (!ctrl.draftMessage.trim()) ctrl.draftMessage = faceTest.prompt;
    void ctrl.submitDraftText();
  }
</script>

{#snippet pick(title: string, options: { value: string; label: string }[], value: string, set: (v: string) => void, width: string, off = false)}
  <label class="flex items-center gap-1">
    <span class="text-muted-foreground">{title}</span>
    <PickSelect class={cn('h-7 text-xs', width)} {options} {value} text={options.find((o) => o.value === value)?.label.split(' (')[0]} onchange={set} label={title} disabled={off} />
  </label>
{/snippet}

{#snippet glow(title: string, value: number, set: (v: number) => void)}
  <span class="flex items-center gap-1.5" title="{title} while Hiro rests">
    <span class="text-muted-foreground">{title}</span>
    <Slider type="single" min={20} max={100} step={5} {value} onValueChange={set} class="w-14" aria-label="{title} at rest" />
    <span class="w-8 tabular-nums">{value}%</span>
  </span>
{/snippet}

<!-- Two lines: what Hiro does on your message, then what its reply carries. -->
<div class="grid gap-2 border-t pt-2 text-xs">
  <div class="flex flex-wrap items-center gap-x-2 gap-y-2">
    <label class="flex items-center gap-1.5" title="Made-up replies, with no AI">
      <Checkbox checked={faceTest.on} onCheckedChange={(v) => (faceTest.on = v === true)} />
      Test replies
    </label>
    {#if faceTest.on && !folded}
      <span class={cn('font-semibold', CAT.text[1])}>Before the reply</span>
      {@render pick('Reaction', REACTION_CHOICES, faceTest.reaction, (v) => (faceTest.reaction = v), 'w-28')}
      {@render pick('Action', ACTION_CHOICES, faceTest.reactionAction, (v) => (faceTest.reactionAction = v), 'w-24')}
      <span class={cn('font-semibold', CAT.text[2])}>At rest</span>
      {@render glow('Screen and strip glow', faceTest.restScreen, (v) => (faceTest.restScreen = v))}
      {@render glow("Ears' light", faceTest.restEars, (v) => (faceTest.restEars = v))}
    {/if}
  </div>
  {#if faceTest.on && !folded}
    <div class="flex flex-wrap items-center gap-x-2 gap-y-2">
      <span class={cn('font-semibold', CAT.text[3])}>Reply</span>
      {@render pick('Feeling', FEELING_CHOICES, faceTest.feeling, (v) => (faceTest.feeling = v), 'w-28')}
      {@render pick('Strength', STRENGTHS, String(faceTest.strength), (v) => (faceTest.strength = Number(v)), 'w-[4.5rem]')}
      {@render pick('Action', ACTION_CHOICES, faceTest.action, (v) => (faceTest.action = v), 'w-24')}
      {@render pick('Plays', WHEN, faceTest.when, setWhen, 'w-32', faceTest.action === 'none')}
      <!-- An action brings its own sign -->
      {@render pick('Sign', SIGNS, faceTest.strip, setSign, 'w-[4.75rem]', faceTest.action !== 'none')}
      <label class="flex items-center gap-1.5" title="A clip of the reply's words, in Windows' speech voice (not Hiro's)">
        <Checkbox checked={faceTest.voice} onCheckedChange={(v) => (faceTest.voice = v === true)} />
        Voice
      </label>
      <Button size="sm" variant="secondary" class="h-7" disabled={ctrl.agentTyping} onclick={send}>
        <Send size={14} /> Send
      </Button>
    </div>
  {/if}
</div>
