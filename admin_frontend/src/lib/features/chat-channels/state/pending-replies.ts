import type { ReplyTo } from '$lib/api/chat-channels';

/** The message each chat's next one replies to, by the chat's id. Pure, tested in pending-replies.test.ts. */
export type PendingReplies = Readonly<Record<string, ReplyTo>>;

export function withReply(replies: PendingReplies, chat: string, to: ReplyTo): PendingReplies {
  return { ...replies, [chat]: to };
}

/** Without a chat's reply. `sent`: only when it is still that one, since another may be picked while the first goes. */
export function withoutReply(replies: PendingReplies, chat: string, sent?: ReplyTo): PendingReplies {
  if (!(chat in replies) || (sent && replies[chat] !== sent)) return replies;
  const { [chat]: _gone, ...rest } = replies;
  return rest;
}
