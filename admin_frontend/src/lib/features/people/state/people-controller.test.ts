import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { Person } from '$lib/api/people';

vi.mock('$lib/api/people', () => ({
  addPerson: vi.fn(),
  listPeople: vi.fn(),
  removePerson: vi.fn(),
  personPhotoSrc: vi.fn((id?: string, photo?: string) => (id && photo ? `/photo/${id}/${photo}` : null)),
  removePersonPhoto: vi.fn(),
  removeSignIn: vi.fn(),
  setPersonPhoto: vi.fn(),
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
  replies_with: '',
  role_id: 'adult',
  role_ids: ['adult'],
  sign_in: 'mia',
  has_sign_in: true,
  created_at: '2026-06-19T10:00:00Z',
  updated_at: '2026-06-19T10:00:00Z',
  photo: '',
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

describe('createPeopleController — a photo', () => {
  /** A picked file is read by the browser: here it answers at once with its name. */
  class Reader {
    result = '';
    onload = () => {};
    readAsDataURL(file: File) {
      this.result = `data:${file.name}`;
      this.onload();
    }
  }
  const pick = (ctrl: ReturnType<typeof createPeopleController>, name: string) => ctrl.pickPhoto([new File([], name)]);

  beforeEach(() => vi.stubGlobal('FileReader', Reader));
  afterEach(() => vi.unstubAllGlobals());

  it('shows the picked one, keeps it on Save, and says so', async () => {
    const changed = vi.fn();
    vi.mocked(api.updatePerson).mockResolvedValue({ person: person({ photo: 'v1' }) });
    const ctrl = createPeopleController(vi.fn(), changed);
    ctrl.openEdit(person({ photo: 'v1' }));
    expect(ctrl.formPhoto).toBe('/photo/p-mia/v1');
    pick(ctrl, 'new.jpg');
    expect(ctrl.formPhoto).toBe('data:new.jpg');
    expect(api.setPersonPhoto).not.toHaveBeenCalled();
    await ctrl.saveForm();
    expect(api.setPersonPhoto).toHaveBeenCalledWith('p-mia', 'data:new.jpg');
    expect(changed).toHaveBeenCalledOnce();
  });

  it('takes theirs away on Save, and leaves it alone when nothing was picked', async () => {
    vi.mocked(api.updatePerson).mockResolvedValue({ person: person({ photo: 'v1' }) });
    const ctrl = createPeopleController(vi.fn());
    ctrl.openEdit(person({ photo: 'v1' }));
    await ctrl.saveForm();
    expect(api.removePersonPhoto).not.toHaveBeenCalled();
    ctrl.openEdit(person({ photo: 'v1' }));
    ctrl.dropPhoto();
    expect(ctrl.formPhoto).toBeNull();
    await ctrl.saveForm();
    expect(api.removePersonPhoto).toHaveBeenCalledWith('p-mia');
    expect(api.setPersonPhoto).not.toHaveBeenCalled();
  });

  it('adds nobody twice when the photo of a new person is refused', async () => {
    vi.mocked(api.addPerson).mockResolvedValue({ person: person() });
    vi.mocked(api.updatePerson).mockResolvedValue({ person: person() });
    vi.mocked(api.setPersonPhoto).mockRejectedValueOnce(new Error('No photo.'));
    const ctrl = createPeopleController(vi.fn());
    ctrl.openAdd();
    pick(ctrl, 'broken.jpg');
    await ctrl.saveForm();
    expect(ctrl.formError).toBe('No photo.');
    pick(ctrl, 'good.jpg');
    await ctrl.saveForm();
    expect(api.addPerson).toHaveBeenCalledOnce();
    expect(api.setPersonPhoto).toHaveBeenLastCalledWith('p-mia', 'data:good.jpg');
  });
});
