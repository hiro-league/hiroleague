import { beforeEach, describe, expect, it, vi } from 'vitest';

vi.mock('./client', () => ({ apiRequest: vi.fn() }));

import { apiRequest } from './client';
import { setSignIn } from './people';

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(apiRequest).mockResolvedValue({ person: {} });
});

describe('setSignIn', () => {
  it('asks the core to sign them out elsewhere unless told not to', async () => {
    await setSignIn('p-mia', 'mia', 'a-new-password');
    expect(apiRequest).toHaveBeenCalledWith('/people/p-mia/sign-in', {
      method: 'PUT',
      body: { sign_in: 'mia', password: 'a-new-password', sign_out_others: true }
    });
  });

  it('sends sign_out_others false when the box is unticked', async () => {
    await setSignIn('p-mia', 'mia', 'a-new-password', false);
    expect(vi.mocked(apiRequest).mock.calls[0][1]).toMatchObject({ body: { sign_out_others: false } });
  });
});
