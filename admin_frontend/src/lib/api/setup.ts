// The one setup item shape, for the core's own items and every app's (Onboarding): what the core's setup tools list
// (`setup_list`) and what filling one answers. Written by hand to match the SDK's models (hiro_channel_sdk/offers.py:
// SetupItem, SetupField, SetupChoice) and the admin's routes: admin_svelte/routes/setup.py (the owner's: the setup
// list, the AI providers, the models) and routes/auth.py (the setup link's, before anyone can sign in).
import { api } from '$kit/api/client';

export type SetupLevel = 'needed' | 'optional';
export type SetupFieldKind = 'text' | 'address' | 'secret' | 'choice' | 'folder' | 'ai';

/** One option of a choice or an AI pick. In a field that depends on another, `when` is that field's value it goes
 * with ('' = any), and `recommended` marks the one taken when the person picks none. */
export interface SetupChoice {
  value: string;
  label: string;
  when: string;
  recommended: boolean;
}

/** One value an item takes. A secret's `value` is never sent: null. */
export interface SetupField {
  key: string;
  label: string;
  kind: SetupFieldKind;
  required: boolean;
  value: string | null;
  options: SetupChoice[];
  /** The field whose value says which options apply ('' = none). */
  depends_on: string;
  /** A secret being set, not pasted (a password): typed twice. */
  confirm: boolean;
  /** Shown faintly inside the empty box: a rule or an example. */
  placeholder: string;
  /** One line under the field: what it is for. */
  hint: string;
  /** An app's AI pick: the use it picks the profile of; the core lists the options and keeps the pick. */
  use: string;
}

/** A page of the core's admin (`app` null) or of an app. */
export interface SetupPageLink {
  app: string | null;
  path: string;
}

export interface SetupItem {
  id: string;
  title: string;
  level: SetupLevel;
  /** What the person gets from it, in words ("Get Hiro talking"). */
  group: string;
  done: boolean;
  /** Empty: the item is set on its page (`link`). */
  fields: SetupField[];
  link: SetupPageLink;
  /** What to try once it is done ("Say hi to Hiro"). */
  next: { words: string; link: SetupPageLink } | null;
}

/** The values typed or picked for one item, by field key. */
export type SetupValues = Record<string, string>;

/** Every item, by who owns it: the core first, then each connected app. */
export interface SetupList {
  sources: { name: string; title: string; items: SetupItem[]; error: string }[];
  needed_left: number;
  note: string;
}

export const getSetup = (signal?: AbortSignal) => api<SetupList>('setup', { signal });

/** What filling one item answered: saved and done, or the field at fault and what to fix. */
export interface SetupFilled {
  saved: boolean;
  done: boolean;
  field: string;
  fix: string;
  said: string;
}

/** Fill one item of the core (`app` '') or of a connected app: checked, saved only when every check passes. */
export const fillItem = (app: string, item: string, values: SetupValues) =>
  api<SetupFilled>('setup/fill', { method: 'POST', body: { app, item, values } });

// --- What's new (Onboarding, phase 6): an upgrade's release notes ---

/** One release's notes, as its changelog says them: each kind of change (Added, Changed, Fixed…) with its lines. */
export interface ReleaseNotes {
  version: string;
  /** When it was released, as the changelog says it (already for people). */
  when: string;
  changes: { kind: string; items: string[] }[];
}

/** What's new in the core since the owner last saw it, newest first (none the first time it is asked). */
export const getWhatsNew = () => api<{ version: string; notes: ReleaseNotes[] }>('setup/whats-new');

/** The owner saw the core's notes up to `version`: they show no more. */
export const markWhatsNewSeen = (version: string) =>
  api<{ version: string }>('setup/whats-new/seen', { method: 'POST', body: { version } });

// --- the setup link (Onboarding, phase 4). Its code rides after # in the page's address: sent in a body only. ---

export type LinkState = 'good' | 'used' | 'owner';

export const checkLink = (code: string) =>
  api<{ state: LinkState; item: SetupItem | null }>('auth/welcome/check', { method: 'POST', body: { code } });

/** Saved: the opener is the owner and signed in (a session cookie). Not saved: the field at fault and what to fix. */
export const makeOwner = (code: string, values: { name: string; sign_in: string; password: string }) =>
  api<{ saved: boolean; field: string; fix: string }>('auth/welcome/owner', { method: 'POST', body: { code, ...values } });

// --- the AI providers and the models (the owner's) ---

/** A provider whose key the install found in its terminal (with the person's yes), held for setup to pick, and the
 * variable it was in (never the key). */
export interface FoundKey {
  provider_id: string;
  name: string;
  env: string;
}

/** What the install found, and the providers already kept. Nothing is scanned here: the install's scan is the one. */
export const getFoundKeys = () => api<{ found: FoundKey[]; kept: string[] }>('setup/found');

export interface AddedProvider {
  provider_id: string;
  api_key: string;
  account_id: string;
  base_url: string;
}

/** Kept once every one passed its check; else what is wrong with each, by provider, and nothing kept. The keys found
 * and not picked are dropped once the picks are kept. */
export const saveProviders = (found: string[], added: AddedProvider[]) =>
  api<{ saved: boolean; refused: Record<string, string>; kept: string[] }>('setup/providers', {
    method: 'POST',
    body: { found, added }
  });

/** The model for each thing Hiro does, as the core picks it from the providers kept (null: off for now). */
export interface ModelPicks {
  chat: string | null;
  memory: string | null;
  listen: string | null;
  /** Memory keeps what it learns with its model already: it can't change here. */
  memory_locked: boolean;
  /** The voice Hiro speaks with (null: off for now), and those the providers kept have (none: nothing to offer). */
  voice: string | null;
  voices: { value: string; label: string }[];
}

export const getModelPicks = () => api<ModelPicks>('setup/models');

/** Saved: what was set, in words. */
export const saveModelPicks = (picks: { chat: string; memory: string | null; listen: string | null; voice: string | null }) =>
  api<{ said: string }>('setup/models', { method: 'POST', body: picks });
