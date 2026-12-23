import { apiRequest } from './client';
import type { ReleaseNotes } from './setup';

/** Something an app offers other apps or Hiro: one of its `knows` or `can_do` entries. */
export type ExtensionOffer = { name: string; says: string };

/**
 * One extension of the one list, a channel plugin or an app (the route's `ExtensionRow`), with its live
 * connection when the server runs here.
 */
export type ExtensionRow = {
  extension_id: string;
  name: string;
  /** The name people read: an app's site title, a channel's catalog label. */
  label: string;
  kind: 'channel' | 'app';
  version: string;
  /** Versioning: its build (null for a dev build), the Hiro League release it is built with ('' for a channel: it
   * carries the core's version), whether it is behind (null: not known), the release it needs when it is built with a
   * newer core than this one. */
  build: number | null;
  built_with: string;
  behind: boolean | null;
  needs_core: string | null;
  description: string;
  paired_at: string | null;
  last_seen: string | null;
  relays_chat: boolean;
  started_by_core: boolean;
  /** The switch of what the core starts and stops (a channel, an app it installed); null for any other app. */
  enabled: boolean | null;
  /** The channel phones' chat needs: it can't be switched off or removed. */
  mandatory: boolean;
  /** Its settings form, kept in the core. */
  has_settings: boolean;
  /** How its account is linked ("qr"), or "" when it has none. */
  pairing: string;
  site: string;
  offers: ExtensionOffer[];
  uses: string[];
  connected: boolean;
  connected_at: string | null;
  remote: string | null;
  /** A channel with an account: whether it is linked now (null when it has none, or the server isn't here). */
  linked: boolean | null;
  account: string;
  /** A channel's program as the core keeps it going (restarting, or stopped when it gave up); null while not run. */
  part?: PartHealth | null;
  /** A channel whose connection to its service is down: since when, and why in words; null while it is up. */
  down_since?: string | null;
  down_why?: string;
  /** Permissions phase 8: an app never answered (it gets nothing it asks for). */
  pending: boolean;
  /** An app with something that waits for the owner's yes, and how many items. */
  waits: boolean;
  waiting_count: number;
  /** An app's own picture, as the core keeps it: its address under /api/; '' when it has none, and for a channel. */
  picture: string;
};

/** Where extensions connect: the configured address plus what the running server does. */
export type ExtensionListen = {
  host: string;
  port: number;
  address: string;
  changed: boolean;
  restart_required: boolean;
  note: string;
  /** null when this workspace's server isn't the one running here. */
  listening: boolean | null;
  error: string | null;
  /** The address the running server listens on (differs from `host` until a restart). */
  live_host: string | null;
};

/** An app the core installed (the route's `InstallRow`), joined to its row by its key (the row's name). */
export type InstallRow = {
  key: string;
  title: string;
  version: string;
  port: number | null;
  /** approving, waiting (to pair), running, upgrading, failed, removing */
  state: string;
  /** What it does now (an upgrade's step), or why it failed. */
  step: string;
  service: string;
  /** Whether its service runs (null: the system doesn't know it). */
  running: boolean | null;
  folder: string;
  data: string;
  installed_at: string;
  approved: { permission: string; subject: string }[];
  /** The program its service runs. */
  command: string;
  /** The administrator command that puts its account in the layout an install makes today ("" when it is). */
  repair: string;
};

export type ExtensionListData = {
  listen: ExtensionListen;
  extensions: ExtensionRow[];
  installs: InstallRow[];
};

export type ExtensionPairingData = {
  code: string;
  expires_at: string;
  address: string;
  /** A code that pairs one paired app again: its name ("" = a code for a new app). */
  pairs_again: string;
};

export type ExtensionAddressData = Omit<ExtensionListen, 'listening' | 'error' | 'live_host'>;

export type ExtensionInfoData = {
  info: { name: string; version: string; description?: string };
  elapsed_ms: number;
};

export async function listExtensions(signal?: AbortSignal) {
  return apiRequest<ExtensionListData>('/extensions', { signal });
}

export async function generateExtensionPairingCode() {
  return apiRequest<ExtensionPairingData>('/extensions/pairing-code', { method: 'POST' });
}

/** A code for one paired app that lost its key: it pairs again keeping its rights, AI picks and LAN name. */
export async function pairExtensionAgain(extensionId: string) {
  return apiRequest<ExtensionPairingData>(`/extensions/${encodeURIComponent(extensionId)}/pair-again`, {
    method: 'POST'
  });
}

/** Remove one extension: an app is forgotten; a channel loses its settings and its program is uninstalled. */
export async function removeExtension(extensionId: string) {
  return apiRequest<{ message: string }>(`/extensions/${encodeURIComponent(extensionId)}`, {
    method: 'DELETE',
    timeoutMs: 120000
  });
}

export async function setExtensionAddress(host: string) {
  return apiRequest<ExtensionAddressData>('/extensions/address', {
    method: 'PUT',
    body: { host }
  });
}

/** The core's test call: ask a connected extension for its name and version. */
export async function askExtensionInfo(extensionId: string) {
  return apiRequest<ExtensionInfoData>(`/extensions/${encodeURIComponent(extensionId)}/info`, {
    method: 'POST'
  });
}

// --- Permissions phase 8: what an app is approved for (the route's AppApproval) ---

/**
 * One thing an app asks: a permission, its subject (an ask's method "net.usage", the address, "name:port"), in the
 * owner's words.
 */
export type ApprovalItem = {
  permission: string;
  subject: string;
  words: string;
  /** For `apps.ask`: the asked app's core name ("net"); "" for other permissions. */
  to: string;
  /** For `apps.ask`: the method's name as the asked app offers it ("Internet use"); "" when unknown. */
  method_name: string;
  required: boolean;
  why: string;
  approved: boolean;
  waiting: boolean;
  understood: boolean;
};

export type AppApproval = {
  extension_id: string;
  name: string;
  approved_for_everything: boolean;
  pending: boolean;
  waits: boolean;
  items: ApprovalItem[];
  claimed: string[];
};

export async function getExtensionApproval(extensionId: string, signal?: AbortSignal) {
  return apiRequest<AppApproval>(`/extensions/${encodeURIComponent(extensionId)}/approval`, { signal });
}

/** The owner's yes: every required item, and the optional ones switched on ("permission" or "permission:subject"). */
export async function approveExtension(extensionId: string, optional: string[]) {
  return apiRequest<AppApproval>(`/extensions/${encodeURIComponent(extensionId)}/approval`, {
    method: 'PUT',
    body: { optional }
  });
}

// --- What only a channel has, by name: its switch, its settings, its account, installing one ---

export type AvailableChannel = {
  name: string;
  label: string;
  description: string;
  package: string;
};

export type ChannelCapabilities = {
  pairing?: string;
  actions?: string[];
  live_status?: boolean;
  state_machine?: string[];
};

/** A part of the core that can stop on its own, as the core keeps it going (runtime/part_health.py). */
export type PartHealth = {
  state: 'running' | 'restarting' | 'down' | 'stopped';
  since: string;
  reason: string;
  restarts: number;
  restarts_allowed: number;
  next_at: string | null;
  exit_code: number | null;
};

export type ChannelStatus = {
  state: string;
  account: string;
  has_qr: boolean;
  enabled: boolean;
  state_at: string | null;
  detail?: Record<string, unknown>;
  capabilities?: ChannelCapabilities | null;
  part?: PartHealth | null;
};

export type ChannelPairing = { kind: string; qr_svg: string; qr_at: string | null };

export type ChannelDescriptorData = {
  config_schema: Record<string, unknown> | null;
  capabilities: ChannelCapabilities | null;
  version: string;
};

export type ChannelConfigData = {
  config: Record<string, unknown>;
  /** True when the change was applied live to the running channel. */
  applied?: boolean;
};

/** The channels not installed yet, for Install a channel. */
export async function listAvailableChannels() {
  return apiRequest<{ channels: AvailableChannel[] }>('/channels/available');
}

/**
 * Install a channel in one step: `uv tool install hiro-channel-<name>` (isolated env, may pull
 * large native deps like neonize's Go lib + ffmpeg), then write its config so it joins the
 * list (switched off). Long timeout: an install can run for minutes.
 */
export async function installChannel(name: string) {
  return apiRequest<{ package: string; name: string; enabled: boolean }>(
    `/channels/${encodeURIComponent(name)}/install`,
    { method: 'POST', body: {}, timeoutMs: 600000 }
  );
}

export async function enableChannel(name: string) {
  return apiRequest<{ enabled: boolean }>(`/channels/${encodeURIComponent(name)}/enable`, {
    method: 'POST'
  });
}

export async function disableChannel(name: string) {
  return apiRequest<{ enabled: boolean }>(`/channels/${encodeURIComponent(name)}/disable`, {
    method: 'POST'
  });
}

export async function getChannelStatus(name: string, signal?: AbortSignal) {
  return apiRequest<ChannelStatus>(`/channels/${encodeURIComponent(name)}/status`, { signal });
}

export async function getChannelPairing(name: string, signal?: AbortSignal) {
  return apiRequest<ChannelPairing>(`/channels/${encodeURIComponent(name)}/pairing`, { signal });
}

export async function getChannelDescriptor(name: string) {
  return apiRequest<ChannelDescriptorData>(`/channels/${encodeURIComponent(name)}/descriptor`);
}

export async function getChannelConfig(name: string) {
  return apiRequest<ChannelConfigData>(`/channels/${encodeURIComponent(name)}/config`);
}

/** Set a single config key (value: any JSON; null unsets). Secrets route to the keyring (§5.6). */
export async function setChannelConfig(name: string, key: string, value: unknown) {
  return apiRequest<ChannelConfigData>(`/channels/${encodeURIComponent(name)}/config`, {
    method: 'POST',
    body: { key, value }
  });
}

/** A declared admin action (logout, reconnect), forwarded as channel.<action>. */
export async function channelAction(name: string, action: string) {
  return apiRequest<{ requested: boolean; action: string }>(
    `/channels/${encodeURIComponent(name)}/action/${encodeURIComponent(action)}`,
    { method: 'POST' }
  );
}

// --- Installed apps (Installing apps, phase 5): what is left to set, packages, start, stop, upgrade ---

/** One thing an app still needs set: a page of the app's own site (`app`, its name), or of the admin (`app` null). */
/** One thing an app still needs set; `needed` false = optional (it never blocks). */
export type SetupLeft = { title: string; app: string | null; path: string; needed: boolean };

/** By extension id: what each connected app still needs set; an app that didn't answer has its words in `errors`. */
export type SetupAnswer = { left: Record<string, SetupLeft[]>; errors: Record<string, string> };

/** A package in the Hiro home's packages folder and what it offers: install, upgrade, or none. */
/** A package waiting in the Hiro home, and what it offers; an upgrade's `notes` are the releases since the installed
 * one, newest first (none for a package built before packages carried them). */
export type PackageOffer = {
  file: string;
  key: string;
  title: string;
  version: string;
  offer: 'install' | 'upgrade' | 'none';
  command: string;
  notes: ReleaseNotes[];
};

export type PackagesData = { folder: string; packages: PackageOffer[]; refused: Record<string, string> };

export type RemoveCommands = { remove: string; purge: string };

/** An upgrade the page started: running, then where it ended; `steps` are the core's own, in order. */
export type UpgradeState = {
  key: string;
  running: boolean;
  title: string;
  before: string;
  to: string;
  /** upgraded, stayed (never switched, or went back), failed, refused */
  outcome: string;
  words: string;
  new_asks: string[];
  steps: string[];
};

export async function getSetup(signal?: AbortSignal) {
  return apiRequest<SetupAnswer>('/extensions/setup', { signal });
}

export async function getPackages(signal?: AbortSignal) {
  return apiRequest<PackagesData>('/extensions/packages', { signal });
}

export async function getRemoveCommands(key: string) {
  return apiRequest<RemoveCommands>(`/extensions/installs/${encodeURIComponent(key)}/commands`);
}

export async function startInstalled(key: string) {
  return apiRequest<{ key: string; step: string }>(`/extensions/installs/${encodeURIComponent(key)}/start`, { method: 'POST' });
}

export async function stopInstalled(key: string) {
  return apiRequest<{ key: string; step: string }>(`/extensions/installs/${encodeURIComponent(key)}/stop`, { method: 'POST' });
}

export async function startUpgrade(key: string, file: string) {
  return apiRequest<UpgradeState>(`/extensions/installs/${encodeURIComponent(key)}/upgrade`, { method: 'POST', body: { file } });
}

export async function getUpgrade(key: string) {
  return apiRequest<UpgradeState>(`/extensions/installs/${encodeURIComponent(key)}/upgrade`);
}
