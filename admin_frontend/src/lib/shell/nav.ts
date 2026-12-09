import { isFeatureActive, type FeatureId } from './features';
import { ADMIN_FEATURES, type CoreFeature } from './core-access';

export type NavItem = {
  label: string;
  path: string;
  icon: string;
  group: 'Core' | 'Configuration' | 'Communication' | 'Operations';
  /** When set, the item is only shown while that ledger feature is active (see features.ts). A feature the owner
   * switches as a whole leaves the menu while switched off, and its page says so (lib/app/pages.ts). */
  ledger?: FeatureId;
  /** Permissions phase 2: the core features that open the page, any of them (core-access.ts). */
  features: readonly CoreFeature[];
  /** The owner's alone, whatever the person's permissions: People and roles. */
  ownerOnly?: boolean;
};

/** Whether this build has the page: a page whose ledger feature is off is in nobody's menu. */
export const pageInBuild = (item: NavItem): boolean => !item.ledger || isFeatureActive(item.ledger);

export const navItems: NavItem[] = [
  // The Dashboard is anyone's who opens the admin; each card shows under its page's feature.
  { group: 'Core', label: 'Dashboard', path: '/', icon: 'grid', features: ADMIN_FEATURES },
  { group: 'Core', label: 'Server', path: '/server', icon: 'server', features: ['server'] },
  { group: 'Core', label: 'Extensions', path: '/extensions', icon: 'puzzle', features: ['extensions'] },
  // Phase 6: the family list, its roles and admin sign-ins; people and roles are the owner's.
  { group: 'Core', label: 'People', path: '/people', icon: 'users', features: [], ownerOnly: true },
  // The family's devices; the channels they chat through are on Extensions (Unified communication, phase 2).
  { group: 'Communication', label: 'Devices', path: '/devices', icon: 'cpu', ledger: 'devices', features: ['devices'] },
  { group: 'Communication', label: 'Characters', path: '/characters', icon: 'user', features: ['assistant.characters'] },
  { group: 'Communication', label: 'Chat channels', path: '/chats', icon: 'message', features: ['conversations'] },
  { group: 'Operations', label: 'Knowledge', path: '/knowledge', icon: 'database', ledger: 'knowledge', features: ['knowledge'] },
  { group: 'Operations', label: 'Memories', path: '/memories', icon: 'brain', features: ['memories'] },
  // Hiro Row 1 - Mind A: the person's own reminders. In plan A they are the owner's alone.
  { group: 'Operations', label: 'Reminders', path: '/reminders', icon: 'bell', ledger: 'reminders', features: ['reminders'], ownerOnly: true },
  { group: 'Operations', label: 'Image Lab', path: '/image-lab', icon: 'image', ledger: 'image_lab', features: ['ai.images'] },
  { group: 'Configuration', label: 'Providers/Models', path: '/catalog', icon: 'book', features: ['ai.providers', 'ai.profiles'] },
  { group: 'Configuration', label: 'Settings', path: '/preferences', icon: 'settings', features: ['settings'] },
  { group: 'Configuration', label: 'Logs', path: '/logs', icon: 'list', features: ['logs', 'logs.runs', 'logs.usage'] },
  // Hiro Row 1 - Mind A: watching events go through the event hub and the gate, with the scheduler's wake-ups
  // and the reminder agent's looks, for debugging. Opened with the same feature as Graph runs.
  { group: 'Configuration', label: 'Conversation journeys', path: '/events', icon: 'workflow', features: ['logs.runs'] },
  // Hiro Row 1 - Ground B, phase 10: the work Hiro does on its own, as jobs in the job table. The Events page's wake-ups are these jobs.
  { group: 'Configuration', label: 'Background work', path: '/background-work', icon: 'jobs', features: ['logs.runs'] },
  { group: 'Configuration', label: 'UI kit', path: '/ui-kit', icon: 'palette', ledger: 'ui_kit', features: ['settings'] }
];
