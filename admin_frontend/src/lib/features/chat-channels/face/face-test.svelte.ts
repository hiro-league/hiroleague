// The face test (Hiro Row 1 - Body), in the dev admin only: a test of the face with no AI. While it is on, a send
// from the chat page stays in the page: Hiro "thinks" a moment, then a made-up reply arrives carrying the feeling and
// strength picked in the strip (the mind's three, and three poses kept for trying). With voice, the reply comes as
// a real voice reply does, its words first and its voice a moment later: a clip of its words, made once with Windows' own speech voice (not Hiro's) and kept in ./test-voice/. Nothing is
// sent or kept; the rows go when the page reloads. Loaded only by the dev admin (the composer, the chat panel, the
// face import it there), so none of it reaches the live one. Removed at the plan's end, with FaceTestStrip.svelte,
// the clips, the extra poses and the hooks.
import type { ChatMessageContentItem } from '$lib/api/chat-channels';
import type { ChatMessagesEngine } from '$lib/features/chat-channels/state/chat-messages-engine.svelte';
import type { FaceFeeling, StripSign } from './face-doing';

/** How long Hiro "thinks" before the made-up reply arrives. */
const THINKING_MS = 2500;
/** With voice, how long after the words the voice lands, as a real voice is made after the words. */
const VOICE_MAKING_MS = 2500;

/** A made-up reply per feeling, long enough to read as a real one. */
const REPLIES: Record<FaceFeeling['name'], string> = {
  neutral: 'Sure. Tuesday is the 16th, and the next free evening on your calendar is Thursday after 6 PM.',
  happy: "That's wonderful news! You worked hard for this, and it shows. We should celebrate tonight.",
  concerned: "That sounds stressful. What's still left to cover? We can make a short plan for tonight.",
  surprised: 'No way! After all these years? What did she say when she saw you?',
  sad: "Oh, that's a shame. You were looking forward to that trip all month.",
  curious: "Really? Who were they from? I'd love to hear what's in them."
};

/** What you say when the box is empty, so a test needs no words. */
const PROMPTS: Record<FaceFeeling['name'], string> = {
  neutral: 'When is Tuesday?',
  happy: 'I got the job!',
  concerned: "I have a big exam tomorrow and I'm not ready.",
  surprised: 'I ran into my old teacher today!',
  sad: 'It rained all weekend and our trip got cancelled.',
  curious: 'I found a box of old letters in the attic.'
};

/** The clip of each feeling's made-up reply, as the dev server serves the source folder: a path, not an import, so a
 *  live build never takes the clips in. */
const clipUrl = (feeling: FaceFeeling['name']) => `/src/lib/features/chat-channels/face/test-voice/${feeling}.wav`;

class FaceTest {
  on = $state(true);
  feeling = $state<FaceFeeling['name']>('happy');
  strength = $state(1);
  voice = $state(false);
  /** The strip's sign the made-up reply carries, or none. */
  strip = $state<StripSign | 'none'>('none');
  /** How much of the screen's and the strip's glow and of the ears' light stays at rest (percent), tuned here
   *  (the defaults are Michel's, also the face's own). */
  restScreen = $state(40);
  restEars = $state(30);

  /** What you say when the box is empty. */
  get prompt(): string {
    return PROMPTS[this.feeling];
  }

  /** Your message shows, Hiro thinks, then its made-up reply arrives with the picked feeling. */
  send(engine: ChatMessagesEngine, channelId: number, text: string) {
    const sentAt = new Date().toISOString();
    const stamp = Date.now().toString(36);
    engine.addOptimisticMessage({
      id: `face-test-you-${stamp}`,
      message_pk: engine.nextOptimisticPk(),
      channel_id: channelId,
      sender_type: 'user',
      sender_id: 'admin',
      created_at: sentAt,
      content: [{ content_type: 'text', body: text }]
    });
    const feeling = this.feeling;
    const strength = this.strength;
    const voice = this.voice;
    const strip = this.strip === 'none' ? undefined : this.strip;
    // As a real reply comes: its words first; with voice, the voice lands on the same message a moment later.
    engine.markAgentReplyPending(sentAt, voice);
    const reply = {
      id: `face-test-hiro-${stamp}`,
      message_pk: engine.nextOptimisticPk(),
      channel_id: channelId,
      sender_type: 'agent',
      sender_id: 'hiro',
      created_at: new Date(Date.now() + THINKING_MS).toISOString(),
      metadata: { expression: { feeling, strength, strip, by: 'test' } }
    };
    const words: ChatMessageContentItem = { content_type: 'text', body: REPLIES[feeling] };
    setTimeout(() => {
      engine.addLocalReply({ ...reply, content: [words] });
      if (!voice) return;
      setTimeout(() => {
        const clip: ChatMessageContentItem = {
          content_type: 'audio',
          body: '',
          metadata: { optimistic_audio_url: clipUrl(feeling) }
        };
        engine.addLocalReply({ ...reply, content: [words, clip] });
      }, VOICE_MAKING_MS);
    }, THINKING_MS);
  }
}

export const faceTest = new FaceTest();
