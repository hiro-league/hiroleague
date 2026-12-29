<script lang="ts">
  // The face test (Hiro Row 1 - Body), in the dev admin only: a test of the face with no AI, a tab of the options panel. Pick a feeling and a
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
  // Built from: the kit's PanelSection, PanelRow, PickSelect and Slider, shadcn's Button.
  import { Send } from '@lucide/svelte';
  import { Button } from '$kit/components/ui/button/index.js';
  import { Slider } from '$kit/components/ui/slider/index.js';
  import PanelRow from '$kit/ui/panel-row.svelte';
  import PanelSection from '$kit/ui/panel-section.svelte';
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

{#snippet pick(title: string, options: { value: string; label: string }[], value: string, set: (v: string) => void, off = false)}
  <PanelRow label={title}>
    <PickSelect class="h-7 w-36 text-xs" {options} {value} text={options.find((o) => o.value === value)?.label.split(' (')[0]} onchange={set} label={title} disabled={off} />
  </PanelRow>
{/snippet}

{#snippet glow(title: string, value: number, set: (v: number) => void)}
  <PanelRow label={title} title="{title} while Hiro rests">
    <Slider type="single" min={20} max={100} step={5} {value} onValueChange={set} class="w-24" aria-label="{title} at rest" />
    <span class="w-9 text-right text-xs tabular-nums">{value}%</span>
  </PanelRow>
{/snippet}

<PanelRow label="Made-up replies, no AI" checked={faceTest.on} onchange={(v) => (faceTest.on = v)} />
{#if faceTest.on}
  <PanelSection title="Before the reply">
    {@render pick('Reaction', REACTION_CHOICES, faceTest.reaction, (v) => (faceTest.reaction = v))}
    {@render pick('Action', ACTION_CHOICES, faceTest.reactionAction, (v) => (faceTest.reactionAction = v))}
  </PanelSection>
  <PanelSection title="Reply">
    {@render pick('Feeling', FEELING_CHOICES, faceTest.feeling, (v) => (faceTest.feeling = v))}
    {@render pick('Strength', STRENGTHS, String(faceTest.strength), (v) => (faceTest.strength = Number(v)))}
    {@render pick('Action', ACTION_CHOICES, faceTest.action, (v) => (faceTest.action = v))}
    {@render pick('Plays', WHEN, faceTest.when, setWhen, faceTest.action === 'none')}
    <!-- An action brings its own sign -->
    {@render pick('Sign', SIGNS, faceTest.strip, setSign, faceTest.action !== 'none')}
    <PanelRow
      label="Voice"
      title="A clip of the reply's words, in Windows' speech voice (not Hiro's)"
      checked={faceTest.voice}
      onchange={(v) => (faceTest.voice = v)}
    />
    <Button size="sm" variant="secondary" disabled={ctrl.agentTyping} onclick={send}><Send size={14} /> Send</Button>
  </PanelSection>
  <PanelSection title="At rest">
    {@render glow('Screen and strip glow', faceTest.restScreen, (v) => (faceTest.restScreen = v))}
    {@render glow("Ears' light", faceTest.restEars, (v) => (faceTest.restEars = v))}
  </PanelSection>
{/if}
