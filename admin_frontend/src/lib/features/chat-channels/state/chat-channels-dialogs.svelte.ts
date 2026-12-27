import type { ChatChannelRow } from '$lib/api/chat-channels';

/**
 * The delete question's target for chat channels.
 * Unsaved editor changes use the shared `createUnsavedGuard` in the page controller.
 */
export function createChatChannelsDialogs(opts: { isBusy: () => boolean }) {
  let deleteTarget = $state<ChatChannelRow | null>(null);

  return {
    get deleteTarget(): ChatChannelRow | null {
      return deleteTarget;
    },
    set deleteTarget(v: ChatChannelRow | null) {
      deleteTarget = v;
    },

    /** Backdrop / Cancel — respect in-flight ``busy`` (save/delete). */
    closeDeleteModal() {
      if (!opts.isBusy()) deleteTarget = null;
    },

    clearDeleteTarget() {
      deleteTarget = null;
    }
  };
}
