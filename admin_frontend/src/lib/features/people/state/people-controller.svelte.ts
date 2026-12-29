import {
  addPerson,
  listPeople,
  personPhotoSrc,
  removePerson,
  removePersonPhoto,
  removeSignIn,
  setPersonPhoto,
  setSignIn,
  updatePerson,
  type Person,
  type PersonFields,
  type Role
} from '$lib/api/people';
import { Action } from '$kit/state/action.svelte';
import { Resource } from '$kit/state/resource.svelte';
import { LIST_EVERY_MS } from '$lib/state/refresh';
import type { Notify } from '$kit/ui/toast.svelte';
import { inRoleOrder } from '../reach';

export type PeopleController = ReturnType<typeof createPeopleController>;

/** A WhatsApp number as people read it: "+" and the digits. */
export function shownNumber(digits: string): string {
  return digits ? `+${digits}` : '';
}

/** The add/edit form: a person's fields, with every role they hold (Permissions, phase 1). */
export type PersonForm = PersonFields;

const EMPTY: PersonForm = { name: '', role_ids: ['adult'], calls_them: '', whatsapp: '', whatsapp_reminders: true, replies_with: '' };

/**
 * People page state (Phase 6): the family list, adding and editing a person, their
 * admin sign-in, and removing them. The server refuses what would lock everyone out
 * (the only Owner, the only sign-in) and says why.
 */
export function createPeopleController(notify: Notify, onPhotoChange: () => void = () => {}) {
  const list = new Resource(listPeople, { every: LIST_EVERY_MS });
  const people = $derived(list.data?.people ?? []);
  const roles = $derived(list.data?.roles ?? []);
  /** One action per kind of change; `busy` is any of them, so one button waits for all. */
  const saveFormAction = new Action();
  const saveSignInAction = new Action();
  const removeAction = new Action();
  const removeSignInAction = new Action();
  const busy = $derived(
    saveFormAction.busy || saveSignInAction.busy || removeAction.busy || removeSignInAction.busy
  );

  /** The add/edit dialog: null = closed; editing = null for a new person. */
  let form = $state<PersonForm | null>(null);
  let editing = $state<Person | null>(null);
  /** The photo picked in the dialog (a data URL), kept on Save; '' = take theirs away; null = as it is. */
  let newPhoto = $state<string | null>(null);

  /** The sign-in dialog. */
  let signInFor = $state<Person | null>(null);
  let signInName = $state('');
  let password = $state('');
  let passwordAgain = $state('');
  /** Ticked each time the dialog opens: a new password ends their other sessions unless unticked. */
  let signOutOthers = $state(true);

  let removeTarget = $state<Person | null>(null);
  let removeSignInTarget = $state<Person | null>(null);

  function roleName(roleId: string): string {
    return roles.find((r) => r.role_id === roleId)?.name ?? roleId;
  }

  const order = $derived(roles.map((r) => r.role_id));

  /** A person's roles, in the roles' order (Owner first), as the core keeps them. */
  function rolesOf(person: Person): string[] {
    return person.role_ids;
  }

  /** Tick or untick one role in the form; a person keeps at least one. */
  function toggleRole(roleId: string, on: boolean) {
    if (!form) return;
    const next = on ? [...form.role_ids, roleId] : form.role_ids.filter((id) => id !== roleId);
    if (next.length === 0) return;
    form.role_ids = inRoleOrder(next, order);
  }

  function openAdd() {
    editing = null;
    form = { ...EMPTY };
    newPhoto = null;
    saveFormAction.clear();
  }

  function openEdit(person: Person) {
    editing = person;
    form = {
      name: person.name,
      role_ids: [...person.role_ids],
      calls_them: person.calls_them,
      whatsapp: shownNumber(person.whatsapp),
      whatsapp_reminders: person.whatsapp_reminders,
      replies_with: person.replies_with
    };
    newPhoto = null;
    saveFormAction.clear();
  }

  function pickPhoto(files: File[]) {
    const reader = new FileReader();
    reader.onload = () => (newPhoto = String(reader.result));
    reader.onerror = () => notify('error', "That file can't be read.");
    reader.readAsDataURL(files[0]);
  }

  function closeForm() {
    if (busy) return;
    form = null;
    editing = null;
  }

  async function saveForm() {
    if (!form) return;
    const fields = form;
    const person = editing;
    const photo = newPhoto;
    await saveFormAction.run(async () => {
      const saved = (person ? await updatePerson(person.person_id, fields) : await addPerson(fields)).person;
      // They are in the list from here: if their photo is refused, Save tries again on them, and adds nobody twice
      editing = saved;
      if (!person) void list.reload();
      if (photo) await setPersonPhoto(saved.person_id, photo);
      else if (photo === '') await removePersonPhoto(saved.person_id);
      if (photo !== null) onPhotoChange();
      notify('success', `${person ? 'Saved' : 'Added'} ${fields.name}.`);
      form = null;
      editing = null;
      await list.reload();
    });
  }

  function openSignIn(person: Person) {
    signInFor = person;
    signInName = person.sign_in ?? person.name.split(' ')[0].toLowerCase();
    password = '';
    passwordAgain = '';
    signOutOthers = true;
    saveSignInAction.clear();
  }

  function closeSignIn() {
    if (busy) return;
    signInFor = null;
  }

  async function saveSignIn() {
    if (!signInFor) return;
    const person = signInFor;
    const same = password === passwordAgain;
    const others = signOutOthers;
    await saveSignInAction.run(async () => {
      if (!same) throw new Error("The two passwords aren't the same.");
      await setSignIn(person.person_id, signInName.trim(), password, others);
      notify('success', `${person.name} signs in as ${signInName.trim()}.`);
      signInFor = null;
      await list.reload();
    });
    if (same) {
      password = '';
      passwordAgain = '';
    }
  }

  async function submitRemoveSignIn() {
    if (!removeSignInTarget) return;
    const person = removeSignInTarget;
    await removeSignInAction.run(async () => {
      await removeSignIn(person.person_id);
      notify('success', `${person.name} no longer signs in to the admin.`);
      removeSignInTarget = null;
      await list.reload();
    });
    if (removeSignInAction.error) notify('error', removeSignInAction.error);
  }

  async function submitRemove() {
    if (!removeTarget) return;
    const person = removeTarget;
    await removeAction.run(async () => {
      await removePerson(person.person_id);
      notify('success', `Removed ${person.name}.`);
      removeTarget = null;
      await list.reload();
    });
    if (removeAction.error) notify('error', removeAction.error);
  }

  return {
    get people() {
      return people;
    },
    get roles() {
      return roles;
    },
    get loading() {
      return list.data === null && !list.error;
    },
    get busy() {
      return busy;
    },
    get error() {
      return list.error || null;
    },
    get form() {
      return form;
    },
    get editing() {
      return editing;
    },
    /** Their photo as the dialog shows it: the one picked, else the one they have. */
    get formPhoto(): string | null {
      return newPhoto === null ? personPhotoSrc(editing?.person_id, editing?.photo) : newPhoto || null;
    },
    get formError() {
      return saveFormAction.error || null;
    },
    get signInFor() {
      return signInFor;
    },
    get signInName() {
      return signInName;
    },
    set signInName(value: string) {
      signInName = value;
    },
    get password() {
      return password;
    },
    set password(value: string) {
      password = value;
    },
    get passwordAgain() {
      return passwordAgain;
    },
    set passwordAgain(value: string) {
      passwordAgain = value;
    },
    get signOutOthers() {
      return signOutOthers;
    },
    set signOutOthers(value: boolean) {
      signOutOthers = value;
    },
    get signInError() {
      return saveSignInAction.error || null;
    },
    get removeTarget() {
      return removeTarget;
    },
    set removeTarget(value: Person | null) {
      if (!busy) removeTarget = value;
    },
    get removeSignInTarget() {
      return removeSignInTarget;
    },
    set removeSignInTarget(value: Person | null) {
      if (!busy) removeSignInTarget = value;
    },
    load: list.reload,
    roleName,
    rolesOf,
    toggleRole,
    openAdd,
    openEdit,
    closeForm,
    pickPhoto,
    dropPhoto: () => {
      newPhoto = '';
    },
    saveForm,
    openSignIn,
    closeSignIn,
    saveSignIn,
    submitRemove,
    submitRemoveSignIn
  };
}
