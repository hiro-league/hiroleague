import { beforeEach, describe, expect, it, vi } from 'vitest';
import type { Person } from '$lib/api/people';

vi.mock('$lib/api/people', () => ({
  addPerson: vi.fn(),
  listPeople: vi.fn(),
  removePerson: vi.fn(),
  removeSignIn: vi.fn(),
  setSignIn: vi.fn(),
  updatePerson: vi.fn()
}));

import * as api from '$lib/api/people';
import { createPeopleController } from './people-controller.svelte';

const person = (over: Partial<Person> = {}): Person => ({
  person_id: 'p-mia',
  name: 'Mia Habib',
  calls_them: '',
  whatsapp: '',
  whatsapp_reminders: true,
  hiro_writes_first: false,
  role_id: 'adult',
  role_ids: ['adult'],
  sign_in: 'mia',
  has_sign_in: true,
  created_at: '2026-06-19T10:00:00Z',
  updated_at: '2026-06-19T10:00:00Z',
  ...over
});

function fillPasswords(ctrl: ReturnType<typeof createPeopleController>) {
  ctrl.password = 'a-new-password';
  ctrl.passwordAgain = 'a-new-password';
}

beforeEach(() => {
  vi.clearAllMocks();
  vi.mocked(api.listPeople).mockResolvedValue({ people: [], roles: [] });
  vi.mocked(api.setSignIn).mockResolvedValue({ person: person() });
});

describe('createPeopleController — sign-in dialog', () => {
  it('signs them out of their other sessions by default', async () => {
    const ctrl = createPeopleController(vi.fn());
    ctrl.openSignIn(person());
    expect(ctrl.signOutOthers).toBe(true);
    fillPasswords(ctrl);
    await ctrl.saveSignIn();
    expect(api.setSignIn).toHaveBeenCalledWith('p-mia', 'mia', 'a-new-password', true);
  });

  it('keeps their other sessions when the box is unticked', async () => {
    const ctrl = createPeopleController(vi.fn());
    ctrl.openSignIn(person());
    ctrl.signOutOthers = false;
    fillPasswords(ctrl);
    await ctrl.saveSignIn();
    expect(api.setSignIn).toHaveBeenCalledWith('p-mia', 'mia', 'a-new-password', false);
  });

  it('ticks the box again each time the dialog opens', () => {
    const ctrl = createPeopleController(vi.fn());
    ctrl.openSignIn(person());
    ctrl.signOutOthers = false;
    ctrl.closeSignIn();
    ctrl.openSignIn(person());
    expect(ctrl.signOutOthers).toBe(true);
  });
});
