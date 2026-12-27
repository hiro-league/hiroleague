import { errorMessage } from '$kit/api/client';
import { getCharacterResolved, type CharacterResolvedPayload } from '$lib/api/characters';
import type { ChatChannelRow } from '$lib/api/chat-channels';
import {
  characterResolvedCanSpeak,
  characterResolvedNoVoice
} from '$lib/features/characters/shared/character-resolved-voice';

type ChatCharacterResolvedOptions = {
  /** The currently selected channel (owned by the parent controller) — its character drives TTS. */
  getSelectedChannel: () => ChatChannelRow | null;
};

/**
 * Resolved TTS configuration for the selected channel's character (mirrors the
 * Characters page voice block). Owns its own fetch sequencing so stale responses
 * never clobber a newer channel selection; says whether Hiro has a voice here.
 */
export function createChatCharacterResolved(opts: ChatCharacterResolvedOptions) {
  const { getSelectedChannel } = opts;

  let payload = $state<CharacterResolvedPayload | null>(null);
  let loading = $state(false);
  let error = $state<string | null>(null);
  let fetchSeq = 0;

  function clear() {
    payload = null;
    error = null;
    loading = false;
  }

  /** Load resolved config for the selected channel's character; no-op (cleared) when none. */
  async function refresh() {
    const ch = getSelectedChannel();
    if (!ch?.character_id?.trim()) {
      clear();
      return;
    }
    const cid = ch.character_id.trim();
    const seq = ++fetchSeq;
    loading = true;
    error = null;
    try {
      const res = await getCharacterResolved(cid);
      if (seq !== fetchSeq) return;
      payload = res;
      error = null;
    } catch (e) {
      if (seq !== fetchSeq) return;
      payload = null;
      error = errorMessage(e);
    } finally {
      if (seq === fetchSeq) loading = false;
    }
  }

  return {
    clear,
    refresh,
    /** Hiro has a voice here: a reply can come with one. */
    get canSpeak(): boolean {
      return characterResolvedCanSpeak(payload);
    },
    /** Why no reply can come with a voice; '' when one can, or while it is being read. */
    get noVoice(): string {
      return loading ? '' : characterResolvedNoVoice(payload, error);
    }
  };
}
