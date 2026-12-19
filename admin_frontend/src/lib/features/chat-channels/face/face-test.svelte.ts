// The face test (Hiro Row 1 - Body), in the dev admin only: a test of the face with no AI. While it is on, a send
// from the chat page stays in the page: Hiro "thinks" a moment, then a made-up reply arrives carrying the feeling and
// strength picked in the strip (any of the body's feelings, each with a line of its own). With voice, the reply comes as
// a real voice reply does, its words first and its voice a moment later: a clip of its words, made once with Windows' own speech voice (not Hiro's) and kept in ./test-voice/. Nothing is
// sent or kept; the rows go when the page reloads. Loaded only by the dev admin (the composer, the chat panel, the
// face import it there), so none of it reaches the live one. Removed at the plan's end, with FaceTestStrip.svelte,
// the clips, the extra poses and the hooks.
import type { ChatMessageContentItem } from '$lib/api/chat-channels';
import type { ChatMessagesEngine } from '$lib/features/chat-channels/state/chat-messages-engine.svelte';
import type { FaceFeeling, FaceAction, StripSign } from './face-doing';

/** How long Hiro "thinks" before the made-up reply arrives. */
const THINKING_MS = 2500;
/** Phase 10: the reaction lands on your message about when the decision model answers; with one, Hiro thinks
 *  longer, so the reaction shows before the reply. */
const REACTION_MS = 900;
const THINKING_WITH_REACTION_MS = 5000;
/** With voice, how long after the words the voice lands, as a real voice is made after the words. */
const VOICE_MAKING_MS = 2500;

/** A made-up reply per feeling of the body's, long enough to read as a real one. */
const REPLIES: Record<string, string> = {
  neutral: 'Sure. Tuesday is the 16th, and the next free evening on your calendar is Thursday after 6 PM.',
  calm: 'A quiet evening sounds just right. Tea, a book, and nothing on the calendar until tomorrow.',
  happy: 'That\'s wonderful news! You worked hard for this, and it shows. We should celebrate tonight.',
  excited: 'Japan in two weeks! Cherry blossoms, ramen, the trains. Let\'s start a list of everything you want to see!',
  amused: 'Of course she did. Warm, soft, and smells like you. She\'s got better taste than most of us.',
  playful: 'Let me guess: pasta. It\'s always pasta on a Thursday. Prove me wrong!',
  proud: 'Four hours and ten minutes! Months of early runs, and you did it. I\'m so proud of you.',
  grateful: 'Thank you, that\'s really kind of you. It makes my mornings much smoother.',
  approving: 'That\'s the right call. No interest, and the phone will still be there next month.',
  affectionate: 'Good night. I liked today with you. Sleep well, and see you in the morning.',
  empathetic: 'I\'m sorry. That\'s hard, especially when it keeps happening. How is she doing tonight, and how are you?',
  hopeful: 'That\'s good to hear. Might is a real chance. Let\'s keep the next appointment in view.',
  interested: 'The oud! What made you pick it? I\'d love to hear how the first lessons went.',
  curious: 'Really? Who were they from? I\'d love to hear what\'s in them.',
  fascinated: 'Three hearts, and blue blood, and they taste with their arms. They\'re like visitors from another planet.',
  surprised: 'No way! After all these years? What did she say when she saw you?',
  amazed: 'A whole book, at five? That\'s remarkable. He must have been so proud of himself.',
  impressed: 'You fixed it yourself? That\'s impressive. You saved a call-out fee and learned something new.',
  confused: 'Wait, the day after the day before Friday is Friday again. Did you mean Thursday or Saturday?',
  doubtful: 'In an hour? The whole garage? I\'d put two on the calendar, just in case.',
  embarrassed: 'Oh no, I\'m so sorry. I mixed up the days. That\'s embarrassing, and I\'ll check twice from now on.',
  concerned: 'That sounds stressful. What\'s still left to cover? We can make a short plan for tonight.',
  worried: 'An hour late and no answer. Let\'s try her friend Mona, and check where her phone was last seen.',
  sorry: 'I\'m sorry. I let you down there. I\'ve moved it to Monday at 10 AM and set two reminders this time.',
  afraid: 'Stay upstairs for now and keep your phone with you. Can you hear it still? Let\'s check the cameras first.',
  scared: 'Get everyone out now, and call the fire department from outside. Don\'t stop for anything.',
  sad: 'Oh, that\'s a shame. You were looking forward to that trip all month.',
  heartbroken: 'Oh no. I\'m so sorry. Max was part of the family for twelve years. I\'m here, whenever you want to talk about him.',
  disappointed: 'That\'s a real letdown. You had those tickets for months. I hope they set a new date soon.',
  tired: 'It\'s late, and we\'re both running on empty. The emails will still be there in the morning.',
  bored: 'Again? All forty-two of them? All right. Setting one, the network name, still the same.',
  disagreeing: 'I see it differently. Breakfast keeps you going all morning. Ten minutes for it is time well spent.',
  annoyed: 'Third time this month is too much. I\'ll keep a note of each one, so you can ask for a refund.',
  angry: 'That\'s not fair to you at all. He made the mistake, and you shouldn\'t carry it. Let\'s write down what happened.',
  determined: 'Then let\'s do it. The pages first on Saturday, the pictures on Sunday. I\'ll keep you on track.'
};

/** What you say when the box is empty, so a test needs no words. */
const PROMPTS: Record<string, string> = {
  neutral: 'When is Tuesday?',
  calm: 'Nothing much today, just a quiet evening at home.',
  happy: 'I got the job!',
  excited: 'We\'re going to Japan in two weeks!',
  amused: 'The cat just fell asleep in the laundry basket, on top of my clean shirts.',
  playful: 'Bet you can\'t guess what I made for dinner.',
  proud: 'I finished the marathon. Four hours and ten minutes.',
  grateful: 'I set up the reminders for your updates so you don\'t miss them.',
  approving: 'I think I\'ll pay the credit card off before buying the new phone.',
  affectionate: 'Good night, Hiro. Thanks for today.',
  empathetic: 'My grandmother is in the hospital again.',
  hopeful: 'The doctor said the new treatment might work.',
  interested: 'I started learning the oud last week.',
  curious: 'I found a box of old letters in the attic.',
  fascinated: 'Did you know octopuses have three hearts?',
  surprised: 'I ran into my old teacher today!',
  amazed: 'Sami read a whole book by himself. He\'s five.',
  impressed: 'I fixed the leaking tap myself, no plumber.',
  confused: 'Move the meeting to the day after the day before Friday.',
  doubtful: 'I\'ll get the whole garage cleaned in an hour.',
  embarrassed: 'You told me the party was on Saturday. It was Friday.',
  concerned: 'I have a big exam tomorrow and I\'m not ready.',
  worried: 'Layla isn\'t answering her phone and she was due home an hour ago.',
  sorry: 'You forgot to remind me about the dentist.',
  afraid: 'There\'s a strange noise coming from the basement.',
  scared: 'The smoke alarm is going off and I smell burning!',
  sad: 'It rained all weekend and our trip got cancelled.',
  heartbroken: 'Our dog Max died this morning.',
  disappointed: 'The concert got cancelled.',
  tired: 'It\'s past midnight and I\'m still answering emails.',
  bored: 'Can you read me the full list of the router\'s settings again?',
  disagreeing: 'I\'ll skip breakfast to save time this week.',
  annoyed: 'The delivery was late again. Third time this month.',
  angry: 'My manager blamed me in front of everyone for his own mistake.',
  determined: 'I\'m going to finish the website this weekend, whatever it takes.'
};

/** The feelings whose made-up reply has a clip in ./test-voice/; another one's reply comes without voice. */
const CLIPS: readonly string[] = ['neutral', 'happy', 'concerned', 'surprised', 'sad', 'curious'];

/** What you say and Hiro's answer, for a test reply that carries an action (actions on the face); an action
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
  /** Hiro's reaction to your message (phase 10): a feeling, or none; and an action it plays while it thinks. */
  reaction = $state<string>('none');
  reactionAction = $state<string>('none');
  /** How much of the screen's and the strip's glow and of the ears' light stays at rest (percent), tuned here
   *  (the defaults are Michel's, also the face's own). */
  restScreen = $state(40);
  restEars = $state(30);

  /** What you say when the box is empty. */
  get prompt(): string {
    return ACTION_LINES[this.action]?.prompt ?? PROMPTS[this.feeling] ?? PROMPTS.neutral;
  }

  /** Your message shows, Hiro thinks, then its made-up reply arrives with the picked feeling. */
  send(engine: ChatMessagesEngine, channelId: number, text: string) {
    const sentAt = new Date().toISOString();
    const stamp = Date.now().toString(36);
    const yours = {
      id: `face-test-you-${stamp}`,
      message_pk: engine.nextOptimisticPk(),
      channel_id: channelId,
      sender_type: 'user',
      sender_id: 'admin',
      created_at: sentAt,
      content: [{ content_type: 'text' as const, body: text }]
    };
    engine.addOptimisticMessage(yours);
    // The reaction lands on your message while Hiro thinks, as the core writes it there (phase 10)
    const reacts = this.reaction !== 'none' || this.reactionAction !== 'none';
    if (reacts) {
      const reaction = {
        ...(this.reaction !== 'none' ? { feeling: this.reaction, strength: 1 } : {}),
        ...(this.reactionAction !== 'none' ? { action: { name: this.reactionAction } } : {}),
        by: 'test'
      };
      setTimeout(() => engine.addLocalReply({ ...yours, metadata: { reaction } }), REACTION_MS);
    }
    const thinkingMs = reacts ? THINKING_WITH_REACTION_MS : THINKING_MS;
    const feeling = this.feeling;
    const strength = this.strength;
    const lines = ACTION_LINES[this.action];
    // A reply with no clip of its own comes without voice.
    const voice = this.voice && (lines ? true : CLIPS.includes(feeling));
    // An action brings its own strip sign: a reply that acts carries no other.
    const acts = this.action !== 'none';
    const strip = this.strip === 'none' || acts ? undefined : this.strip;
    const action = acts ? { name: this.action, when: this.when } : undefined;
    // As a real reply comes: its words first; with voice, the voice lands on the same message a moment later.
    engine.markAgentReplyPending(yours.id, voice);
    const reply = {
      id: `face-test-hiro-${stamp}`,
      message_pk: engine.nextOptimisticPk(),
      channel_id: channelId,
      sender_type: 'agent',
      sender_id: 'hiro',
      created_at: new Date(Date.now() + thinkingMs).toISOString(),
      metadata: { in_reply_to: yours.id, expression: { feeling, strength, strip, action, by: 'test' } }
    };
    const words: ChatMessageContentItem = { content_type: 'text', body: lines?.reply ?? REPLIES[feeling] ?? REPLIES.neutral };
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
    }, thinkingMs);
  }
}

export const faceTest = new FaceTest();
