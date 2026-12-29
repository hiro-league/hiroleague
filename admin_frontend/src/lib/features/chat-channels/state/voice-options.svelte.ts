// The two voice choices of the Chats options: how Hiro replies to the person signed in (their own, on People) and what
// becomes of an emoji in its voice (the house's, Settings › Hiro). Read when the panel opens, saved at each pick.
import { Action } from '$kit/state/action.svelte';
import { Resource } from '$kit/state/resource.svelte';
import { listPeople, updatePerson } from '$lib/api/people';
import { getPreferences, patchPreferences } from '$lib/api/preferences';
import type { EmojiWay, ReplyWay } from '$lib/format/reply-ways';

export interface VoiceChoices {
  /** Theirs; '' = as the house. */
  replies: ReplyWay | '';
  house: ReplyWay;
  emoji: EmojiWay;
}

export class VoiceOptions {
  readonly #me: () => string;
  readonly saving = new Action();
  readonly read = new Resource<VoiceChoices>(async () => {
    const id = this.#me();
    const [{ preferences }, { people }] = await Promise.all([getPreferences(), listPeople()]);
    const { replies_with: house, emoji } = preferences.voice;
    return { replies: people.find((p) => p.person_id === id)?.replies_with ?? '', house, emoji };
  });

  constructor(me: () => string) {
    this.#me = me;
  }

  pickReplies = (way: string) =>
    this.#keep(async () => ({ replies: (await updatePerson(this.#me(), { replies_with: way as ReplyWay | '' })).person.replies_with }));

  pickEmoji = (way: string) =>
    this.#keep(async () => ({ emoji: (await patchPreferences({ 'voice.emoji': way })).preferences.voice.emoji }));

  /** Shows what the core kept; a refused pick leaves the one before. */
  #keep = (save: () => Promise<Partial<VoiceChoices>>) =>
    this.saving.run(async () => {
      const kept = await save();
      if (this.read.data) this.read.set({ ...this.read.data, ...kept });
    });
}
