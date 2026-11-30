// Saying hi at the wizard's end: one message to Hiro through the admin's own chat (the Chats page's first channel,
// Hiro's), and its answer. The send is the Chats page's (the server's message_send, as the signed-in owner). The
// answer is read back from the channel's messages; the turn's record in the run ledger (graph-runs, `chat-<message
// id>`) says at once when it failed, so a key the provider refuses is said in seconds, not after the whole wait.
import { Action } from '$kit/state/action.svelte';
import { historyMessageText, listChatChannels, listChatMessages, sendChatMessage } from '$lib/api/chat-channels';
import { getGraphRun } from '$lib/api/graph-runs';
import { turnFailure } from '../shared/turn-failure';

/** How long a first answer may take: a cold model, a slow provider. */
const WAIT_MS = 60_000;
const EVERY_MS = 1_000;

const pause = (ms: number) => new Promise((done) => setTimeout(done, ms));

/** The turn's recorded outcome: its error code when it failed, '' while it runs or when it went well. */
async function failedWith(messageId: string): Promise<string | null> {
  try {
    const run = await getGraphRun(`chat-${messageId}`);
    return run.aggregate?.status === 'failed' ? run.aggregate.error_code || 'failed' : null;
  } catch {
    return null; // no record yet: the turn is still running
  }
}

export class HelloHiro {
  message = $state('Hi Hiro!');
  sent = $state('');
  reply = $state('');
  /** The turn failed because the provider refused the key: the AI providers screen is the place to fix it. */
  keyRefused = $state(false);
  readonly sending = new Action();

  send = async () => {
    const text = this.message.trim();
    if (!text) return;
    this.keyRefused = false;
    await this.sending.run(async () => {
      const channels = await listChatChannels();
      const channel = channels.find((c) => c.is_lowest_id_channel) ?? channels[0];
      if (!channel) throw new Error('Hiro has no chat yet: open the Chats page to start one.');
      const before = new Set((await listChatMessages(channel.id)).map((m) => m.message_pk));
      const sent = await sendChatMessage(channel.id, { text });
      this.sent = text;
      for (let waited = 0; waited < WAIT_MS; waited += EVERY_MS) {
        await pause(EVERY_MS);
        const answer = (await listChatMessages(channel.id)).find((m) => !before.has(m.message_pk) && m.sender_type !== 'user');
        if (answer) {
          this.reply = historyMessageText(answer) || 'Hiro answered.';
          return;
        }
        const failed = await failedWith(sent.message_id);
        if (failed) {
          const why = turnFailure(failed);
          this.keyRefused = why.keyRefused;
          throw new Error(why.words);
        }
      }
      throw new Error("Hiro hasn't answered yet. It may still be starting: try again, or open the Chats page.");
    });
  };
}
