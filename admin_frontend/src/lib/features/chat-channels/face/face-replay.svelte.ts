// One of Hiro's messages shown again on its face (Hiro Row 1 - Body): the reaction to what it answers, then the message
// with its feeling, its sign, its action and its voice, or its words alone when it has none. The conversation asks for
// it here, the face's driver plays it and says which one is playing.
import type { ChatHistoryMessage } from '$lib/api/chat-channels';
import { answeredBy } from '$lib/features/chat-channels/state/chat-messages-live';
import { faceDock } from './face-dock.svelte';
import { actionOf, feelingIn, type FaceAction, type FaceFeeling } from './face-doing';

/** What was asked for: a message to play, or null to stop. A new object at each press, so the same one twice counts. */
type Asked = { id: string | null };

let asked = $state.raw<Asked | null>(null);
let playing = $state<string | null>(null);

export const faceReplay = {
  /** The message being shown again now, by its id. */
  get playing() {
    return playing;
  },
  set playing(id: string | null) {
    playing = id;
  },
  /** The driver's: what was asked for and not taken yet. */
  get asked() {
    return asked;
  },
  taken() {
    asked = null;
  },
  /** A press on a message: it plays, or stops when it is the one playing. A face made small comes out to be seen. */
  toggle(id: string) {
    if (playing === id) {
      asked = { id: null };
      return;
    }
    asked = { id };
    if (faceDock.mode === 'small') faceDock.dock();
  }
};

/** Hiro's reaction to the message this one answers, as it is kept there; nothing for a message Hiro sent by itself, or
 *  one whose question isn't in the conversation shown. */
export function reactionBefore(
  message: ChatHistoryMessage,
  messages: ChatHistoryMessage[],
  feelings: readonly string[],
  actions: readonly string[]
): { feeling: FaceFeeling | null; action: FaceAction | null } {
  const to = answeredBy(message);
  const { metadata } = messages.find((m) => m.id === to) ?? {};
  return { feeling: feelingIn(metadata, feelings, 'reaction'), action: actionOf(metadata, actions, 'reaction') };
}
