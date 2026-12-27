import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { ChatChannelRow } from '$lib/api/chat-channels';
import type { Person } from '$lib/api/people';

vi.mock('$lib/api/chat-channels', () => ({ clearChatMessages: vi.fn(), listChatChannels: vi.fn() }));
// The admin's tests run without a page, where a Resource never loads by itself
vi.mock('$kit/state/resource.svelte', () => ({
  Resource: class {
    data: unknown = null;
    constructor(fetcher: () => Promise<unknown>) {
      void fetcher().then((d) => (this.data = d));
    }
    reload = async () => {};
  }
}));

import * as api from '$lib/api/chat-channels';
import { PersonChats } from './person-chats.svelte';

const MIA = { person_id: 'p-mia', name: 'Mia' } as Person;
const rows = [
  { id: 4, person_id: 'p-mia' },
  { id: 5, person_id: 'p-sam' }
] as ChatChannelRow[];

async function make() {
  const notify = vi.fn();
  const emptied = vi.fn();
  const chats = new PersonChats(notify, emptied);
  await vi.waitFor(() => expect(chats.of(MIA)).toHaveLength(1));
  return { chats, notify, emptied };
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listChatChannels).mockResolvedValue(rows);
});

describe('PersonChats', () => {
  it("empties only the asked person's chat, and tells the open chat", async () => {
    const { chats, notify, emptied } = await make();
    chats.asked = MIA;
    await chats.remove();
    expect(vi.mocked(api.clearChatMessages).mock.calls).toEqual([[4]]);
    expect(notify).toHaveBeenCalledWith('success', "Removed all of Mia's messages.");
    expect(emptied).toHaveBeenCalledOnce();
    expect(chats.asked).toBeNull();
  });

  it('removes nothing when the question is cancelled', async () => {
    const { chats } = await make();
    chats.asked = MIA;
    chats.cancel();
    await chats.remove();
    expect(api.clearChatMessages).not.toHaveBeenCalled();
  });

  it("says why when the core won't", async () => {
    const { chats, notify } = await make();
    vi.mocked(api.clearChatMessages).mockRejectedValue(new Error('The chat is gone'));
    chats.asked = MIA;
    await chats.remove();
    expect(notify).toHaveBeenCalledWith('error', 'The chat is gone');
  });
});
