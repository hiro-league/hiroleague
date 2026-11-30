// An app's setup sheet (Onboarding, phase 5): three steps in one sheet, the same for every app: approve what it asks
// (the Permissions tab's own approval), its settings (the setup items it answers, filled through the core: an AI pick
// of one of its uses is the core's to list and keep), who can use it (each role but the owner, its rights in the app,
// saved as People → Roles saves them).
import { Action } from '$kit/state/action.svelte';
import { Resource } from '$kit/state/resource.svelte';
import type { ExtensionRow } from '$lib/api/extensions';
import { listAccess, listPeople, setRoleRights, type AccessFeature } from '$lib/api/people';
import { fillItem, getSetup, type SetupItem, type SetupValues } from '$lib/api/setup';
import { valueOf } from '$lib/features/setup/fields';
import { reachedTo, toggled, type Reach } from '$lib/features/people/reach';
import { OWNER } from '$lib/features/people/state/roles-controller.svelte';
import { STEPS, toSend } from '../shared/app-setup';
import { createApprovalSheet } from './approval-sheet.svelte';

/** An AI pick of a use that has nothing to pick yet: a review needs Claude Code or Codex signed in first. */
export const needsPlanTool = (item: SetupItem) => item.fields.some((f) => f.kind === 'ai' && f.use && f.options.length === 0);

export class AppSetup {
  readonly steps = STEPS;
  at = $state(0);
  /** The values typed or picked, by item then field. */
  values = $state<Record<string, SetupValues>>({});
  /** What a check refused, by item then field (a refusal of the item itself is under ''). */
  errors = $state<Record<string, Record<string, string>>>({});
  /** Each role's keys in the app as the owner set them here, by role; a role not in it is as saved. */
  rights = $state<Record<string, string[]>>({});
  /** An upgrade's sheet: only these items, each new (its needed items not done once the new version ran). */
  only = $state<Set<string> | null>(null);
  readonly approval;
  readonly setup = new Resource((signal) => getSetup(signal));
  readonly access = new Resource(() => listAccess());
  readonly people = new Resource(() => listPeople());
  readonly saving = new Action();
  readonly #row: () => ExtensionRow;

  constructor(row: () => ExtensionRow, changed: () => Promise<void>) {
    this.#row = row;
    this.approval = createApprovalSheet(() => row().extension_id, changed);
  }

  get row() {
    return this.#row();
  }

  /** The app's items as the core lists them, or what went wrong asking it. */
  get source() {
    return this.setup.data?.sources.find((s) => s.name === this.row.name) ?? null;
  }

  get items(): SetupItem[] {
    const all = this.source?.items ?? [];
    return this.only ? all.filter((i) => this.only?.has(i.id)) : all;
  }

  /** Its features and rights, as it declares them (People → Roles' source). */
  get rightsSource() {
    return this.access.data?.sources.find((s) => s.id === this.row.name) ?? null;
  }

  /** Every role but the owner, who has every right: no other role is assumed. */
  get roles() {
    return (this.access.data?.roles ?? []).filter((r) => r.role_id !== OWNER);
  }

  holders = (roleId: string): string[] =>
    (this.people.data?.people ?? []).filter((p) => p.role_ids.includes(roleId)).map((p) => p.name);

  valuesOf = (item: SetupItem): SetupValues => this.values[item.id] ?? {};

  set = (item: SetupItem, key: string, value: string) => {
    this.values[item.id] = { ...this.valuesOf(item), [key]: value };
    if (this.errors[item.id]) delete this.errors[item.id][key];
  };

  next = () => {
    this.at = Math.min(this.at + 1, this.steps.length - 1);
  };

  back = () => {
    if (this.at > 1) this.at -= 1;
  };

  /** Each item with something to keep, filled in turn through the core: the app checks and saves its own fields, the
   * core keeps its picks. A refusal shows under its field and the step stays; all saved, on to who can use it. */
  checkAndSave = () =>
    this.saving.run(async () => {
      const errors: Record<string, Record<string, string>> = {};
      for (const item of this.items) {
        const values = toSend(item, this.valuesOf(item), valueOf);
        if (values === null) continue;
        const answer = await fillItem(this.row.name, item.id, values);
        if (!answer.saved) errors[item.id] = { [answer.field || '']: answer.fix };
      }
      this.errors = errors;
      await this.setup.reload();
      if (!Object.keys(errors).length) this.next();
    });

  // ── who can use it ─────────────────────────────────────────────────────

  #rightsOf(roleId: string): string[] {
    return this.rights[roleId] ?? this.access.data?.roles.find((r) => r.role_id === roleId)?.rights[this.row.name] ?? [];
  }

  granted = (roleId: string): Set<string> => new Set(this.#rightsOf(roleId));

  toggle = (roleId: string, feature: AccessFeature, right: string, on: boolean) => {
    this.rights[roleId] = toggled(this.#rightsOf(roleId), feature, right, on);
  };

  reach = (roleId: string, feature: AccessFeature, right: string, to: Reach) => {
    this.rights[roleId] = reachedTo(this.#rightsOf(roleId), feature, right, to);
  };

  /** Every right of the app, or none, for one role. */
  all = (roleId: string) => {
    this.rights[roleId] = (this.rightsSource?.features ?? []).flatMap((f) => f.rights.map((r) => `${f.id}.${r.id}`));
  };

  none = (roleId: string) => {
    this.rights[roleId] = [];
  };

  /** The roles changed here, saved one by one as People → Roles saves them (the app follows within seconds). */
  saveWho = () =>
    this.saving.run(async () => {
      for (const [roleId, keys] of Object.entries(this.rights)) await setRoleRights(roleId, this.row.name, keys);
      this.rights = {};
      await this.access.reload();
    });
}
