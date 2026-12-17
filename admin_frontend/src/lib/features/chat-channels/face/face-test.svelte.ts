// The face test (Hiro Row 1 - Body), in the dev admin only: a test of the face with no AI. While it is on, a send
// from the chat page stays in the page: Hiro "thinks" a moment, then a made-up reply arrives carrying the feeling and
// strength picked in the strip (the mind's three, and three poses kept for trying). With voice, the reply comes as
// a real voice reply does, its words first and its voice a moment later: a clip of its words, made once with Windows' own speech voice (not Hiro's) and kept in ./test-voice/. Nothing is
// sent or kept; the rows go when the page reloads. Loaded only by the dev admin (the composer, the chat panel, the
// face import it there), so none of it reaches the live one. Removed at the plan's end, with FaceTestStrip.svelte,
// the clips, the extra poses and the hooks.
import type { ChatMessageContentItem } from '$lib/api/chat-channels';
import type { ChatMessagesEngine } from '$lib/features/chat-channels/state/chat-messages-engine.svelte';
import type { FaceFeeling, FaceAction, StripSign } from './face-doing';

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

/** What you say and Hiro's answer, for a test reply that carries an action (actions on the face, mockup); an action
 *  with none here says the feeling's. Each answer's clip is test-voice/<action>.wav. */
const ACTION_LINES: Record<string, { prompt: string; reply: string }> = {
  laughing: {
    prompt: 'Why did the scarecrow win an award? Because he was outstanding in his field!',
    reply: "Outstanding in his field! That's a good one. I'm keeping it for the next time you need cheering up."
  },
  'turns-off': { prompt: "Good night, Hiro. I'm off to bed.", reply: 'Good night! Sleep well, and see you in the morning.' }
};

/** The clip of each feeling's made-up reply, as the dev server serves the source folder: a path, not an import, so a
 *  live build never takes the clips in. */
const clipUrl = (name: string) => `/src/lib/features/chat-channels/face/test-voice/${name}.wav`;

class FaceTest {
  on = $state(true);
  feeling = $state<FaceFeeling['name']>('happy');
  strength = $state(1);
  voice = $state(false);
  /** The strip's sign the made-up reply carries, or none. */
  strip = $state<StripSign | 'none'>('none');
  /** An action the made-up reply carries (laughing, turning off), or none, and when it plays. */
  action = $state<string>('none');
  when = $state<FaceAction['when']>('before');
  /** How much of the screen's and the strip's glow and of the ears' light stays at rest (percent), tuned here
   *  (the defaults are Michel's, also the face's own). */
  restScreen = $state(40);
  restEars = $state(30);

  /** What you say when the box is empty. */
  get prompt(): string {
    return ACTION_LINES[this.action]?.prompt ?? PROMPTS[this.feeling];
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
    // An action brings its own strip sign: a reply that acts carries no other.
    const acts = this.action !== 'none';
    const strip = this.strip === 'none' || acts ? undefined : this.strip;
    const action = acts ? { name: this.action, when: this.when } : undefined;
    const lines = ACTION_LINES[this.action];
    // As a real reply comes: its words first; with voice, the voice lands on the same message a moment later.
    engine.markAgentReplyPending(sentAt, voice);
    const reply = {
      id: `face-test-hiro-${stamp}`,
      message_pk: engine.nextOptimisticPk(),
      channel_id: channelId,
      sender_type: 'agent',
      sender_id: 'hiro',
      created_at: new Date(Date.now() + THINKING_MS).toISOString(),
      metadata: { expression: { feeling, strength, strip, action, by: 'test' } }
    };
    const words: ChatMessageContentItem = { content_type: 'text', body: lines?.reply ?? REPLIES[feeling] };
    setTimeout(() => {
      engine.addLocalReply({ ...reply, content: [words] });
      if (!voice) return;
      setTimeout(() => {
        const clip: ChatMessageContentItem = {
          content_type: 'audio',
          body: '',
          metadata: { optimistic_audio_url: clipUrl(lines ? this.action : feeling) }
        };
        engine.addLocalReply({ ...reply, content: [words, clip] });
      }, VOICE_MAKING_MS);
    }, THINKING_MS);
  }
}

export const faceTest = new FaceTest();
