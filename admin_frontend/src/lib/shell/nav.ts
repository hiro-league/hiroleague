import { isFeatureActive, type FeatureId } from './features';
import { ADMIN_FEATURES, type CoreFeature } from './core-access';
import type { PrefKey } from '$lib/app/prefs';
import { GALLERY_TABS } from '$kit/gallery/gallery-tabs';

/** One tab of a page. The page draws its tabs from here (page-tabs.ts) and so does the side menu, as icons on the page's
 * row (lib/app/menu.ts), so both follow the same rules. */
export type NavTab = {
  /** What the address names it (`?tab=`). */
  id: string;
  label: string;
  icon: string;
  /** The core feature that opens it, when it needs more than the page does; of several, any one. */
  feature?: CoreFeature | readonly CoreFeature[];
  /** Only while this ledger feature is on (in this build, and not switched off by the owner). */
  ledger?: FeatureId;
  /** Its own tabs: then the address names one of these, never the tab itself. */
  subs?: readonly NavTab[];
};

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
  /** Its tabs, in the order the page shows them. */
  tabs?: readonly NavTab[];
  /** Where the page remembers its tab, when it keeps it with the kit's UrlTab (the UI kit's gallery); the admin's own
   * pages always name their tab in the address (create-tab-preferences). */
  pref?: PrefKey;
};

/** Whether this build has the page: a page whose ledger feature is off is in nobody's menu. */
export const pageInBuild = (item: NavItem): boolean => !item.ledger || isFeatureActive(item.ledger);

export const navItems: NavItem[] = [
  // The Dashboard is anyone's who opens the admin; each card shows under its page's feature.
  { group: 'Core', label: 'Dashboard', path: '/', icon: 'grid', features: ADMIN_FEATURES },
  {
    group: 'Core',
    label: 'Server & Extensions',
    path: '/server',
    icon: 'server',
    features: ['server', 'extensions'],
    // Two features on one page: each tab names the one that opens it
    tabs: [
      { id: 'workspaces', label: 'Server', icon: 'layers', feature: 'server' },
      { id: 'extensions', label: 'Extensions', icon: 'puzzle', feature: 'extensions' },
      { id: 'gateways', label: 'Gateways', icon: 'router', feature: 'server', ledger: 'gateway' },
      { id: 'metrics', label: 'Metrics', icon: 'gauge', feature: 'server', ledger: 'metrics' }
    ]
  },
  // Phase 6: the family list, its roles and admin sign-ins; people and roles are the owner's.
  {
    group: 'Core',
    label: 'People',
    path: '/people',
    icon: 'users',
    features: [],
    ownerOnly: true,
    tabs: [
      { id: 'people', label: 'People', icon: 'users' },
      { id: 'roles', label: 'Roles', icon: 'shield' },
      { id: 'compare', label: 'Compare', icon: 'columns' },
      { id: 'sign-in', label: 'Sign-in', icon: 'sign-in' }
    ]
  },
  // The family's devices; the channels they chat through are on Extensions (Unified communication, phase 2).
  { group: 'Communication', label: 'Devices', path: '/devices', icon: 'cpu', ledger: 'devices', features: ['devices'] },
  // Characters shows one tab, Browse, beside the character that is open: nothing to pick in the menu. While it is hidden,
  // Hiro is the only character, edited in Settings, Hiro, where its address leads (routes/characters/+page.ts).
  { group: 'Communication', label: 'Characters', path: '/characters', icon: 'user', ledger: 'characters', features: ['assistant.characters'] },
  {
    group: 'Communication',
    // While the Channels tab is hidden, the page is its messages alone, with no tabs (menu.ts).
    label: 'Chats',
    path: '/chats',
    icon: 'message',
    features: ['conversations'],
    tabs: [
      { id: 'channels', label: 'Channels', icon: 'hash', ledger: 'chat_channels' },
      { id: 'messages', label: 'Messages', icon: 'messages' }
    ]
  },
  {
    group: 'Operations',
    label: 'Knowledge',
    path: '/knowledge',
    icon: 'database',
    ledger: 'knowledge',
    features: ['knowledge'],
    tabs: [
      { id: 'browse', label: 'Browse', icon: 'library' },
      { id: 'ingest', label: 'Add', icon: 'folder-plus' },
      { id: 'ask', label: 'Ask', icon: 'question' }
    ]
  },
  {
    group: 'Operations',
    label: 'Memories',
    path: '/memories',
    icon: 'brain',
    features: ['memories'],
    tabs: [
      { id: 'memories', label: 'Memories', icon: 'brain' },
      { id: 'graph', label: 'Graph', icon: 'share' },
      { id: 'about', label: 'User data', icon: 'person' },
      { id: 'short-term', label: 'Short-term', icon: 'clock' },
      { id: 'skills', label: 'Skills', icon: 'sparkles' }
    ]
  },
  // Hiro Row 1 - Mind A: the person's own reminders. In plan A they are the owner's alone.
  { group: 'Operations', label: 'Reminders', path: '/reminders', icon: 'bell', ledger: 'reminders', features: ['reminders'], ownerOnly: true },
  { group: 'Operations', label: 'Image Lab', path: '/image-lab', icon: 'image', ledger: 'image_lab', features: ['ai.images'] },
  {
    group: 'Configuration',
    label: 'AI Models & Profiles',
    path: '/catalog',
    icon: 'book',
    features: ['ai.providers', 'ai.profiles'],
    // Permissions phase 2: Providers and Models need ai.providers (keys and costs), Profiles ai.profiles
    tabs: [
      {
        id: 'providers',
        label: 'Providers',
        icon: 'plug',
        feature: 'ai.providers',
        subs: [
          { id: 'providers', label: 'Cloud', icon: 'cloud' },
          { id: 'providers-plan', label: 'Plan', icon: 'person' },
          { id: 'providers-local', label: 'Local', icon: 'server' }
        ]
      },
      { id: 'models', label: 'Models', icon: 'boxes', feature: 'ai.providers' },
      {
        id: 'profiles',
        label: 'Profiles',
        icon: 'sliders',
        feature: 'ai.profiles',
        subs: [
          { id: 'profiles', label: 'AI profiles', icon: 'sparkles' },
          { id: 'voices', label: 'Voice profiles', icon: 'voice' },
          { id: 'transcription', label: 'Transcription profiles', icon: 'mic' },
          { id: 'embedders', label: 'Embedding profiles', icon: 'layers' },
          { id: 'rerankers', label: 'Reranker profiles', icon: 'sort' },
          { id: 'decisions', label: 'Decision profiles', icon: 'split' },
          { id: 'uses', label: 'Uses', icon: 'jobs' }
        ]
      }
    ]
  },
  {
    group: 'Configuration',
    label: 'Settings',
    path: '/preferences',
    icon: 'settings',
    features: ['settings', 'assistant.characters'],
    // Each tab's fields: features/preferences/shared/preferences-tabs.ts. Two features on one page: Hiro holds
    // its character (photo, name and texts) and two settings (its chat and voice), and shows each person what is theirs
    tabs: [
      { id: 'models', label: 'General', icon: 'sliders', feature: 'settings' },
      { id: 'agent', label: 'Agent', icon: 'bot', feature: 'settings' },
      { id: 'graph-engine', label: 'Memory', icon: 'brain', feature: 'settings' },
      { id: 'hiro', label: 'Hiro', icon: 'user', feature: ['assistant.characters', 'settings'] },
      // What the owner switches on or off as a whole: initiation and reminders, and the limits on what they send
      { id: 'features', label: 'Features', icon: 'toggle', feature: 'settings' },
      { id: 'skills-tools', label: 'Skills and tools', icon: 'wrench', feature: 'settings' },
      { id: 'knowledge', label: 'Knowledge', icon: 'database', feature: 'settings', ledger: 'knowledge' }
    ]
  },
  {
    group: 'Configuration',
    label: 'Logs',
    path: '/logs',
    icon: 'list',
    features: ['logs', 'logs.runs', 'logs.usage'],
    // Permissions phase 2: Graph runs show what Hiro recalled about people, and AI usage each person's cost, so
    // neither comes with the logs
    tabs: [
      { id: 'logs', label: 'Logs', icon: 'list', feature: 'logs' },
      // Logging and tracing plan, phase 6b: the list of stories, each drawn by its kind
      { id: 'stories', label: 'Stories', icon: 'waypoints', feature: 'logs' },
      { id: 'runs', label: 'Graph runs', icon: 'workflow', feature: 'logs.runs' },
      // Phase 7b: what every paid AI call adds up to (extensions' asks + Hiro's own jobs)
      { id: 'usage', label: 'AI usage', icon: 'chart', feature: 'logs.usage' }
    ]
  },
  // Hiro Row 1 - Mind A: watching events go through the event hub and the gate, with the scheduler's wake-ups
  // and the reminder agent's looks, for debugging. Opened with the same feature as Graph runs.
  {
    group: 'Configuration',
    label: 'Conversation journeys',
    path: '/events',
    icon: 'workflow',
    features: ['logs.runs'],
    tabs: [
      { id: 'events', label: 'Events', icon: 'zap' },
      { id: 'held', label: 'Held at the gate', icon: 'hand' },
      // The reminder agent's tab follows the reminders feature, the last two the initiation's: switched off, they hide
      { id: 'looks', label: 'Reminder looks', icon: 'bell', ledger: 'reminders' },
      { id: 'wakes', label: 'Initiation wakes', icon: 'alarm', ledger: 'initiation' },
      { id: 'runs', label: 'Memory extraction', icon: 'brain', ledger: 'initiation' }
    ]
  },
  // Hiro Row 1 - Ground B, phase 10: the work Hiro does on its own, as jobs in the job table. The Events page's wake-ups are these jobs.
  { group: 'Configuration', label: 'Background work', path: '/background-work', icon: 'jobs', features: ['logs.runs'] },
  {
    group: 'Configuration',
    label: 'UI kit',
    path: '/ui-kit',
    icon: 'palette',
    ledger: 'ui_kit',
    features: ['settings'],
    pref: 'gallery.tab',
    tabs: GALLERY_TABS.map((t) => ({ ...t, icon: { pieces: 'shapes', theme: 'palette', pages: 'page' }[t.id] }))
  }
];

/** Every tab a page's address can name in this build (a tab's own tabs in its place), whoever is asking. */
export const tabIds = <T extends string>(path: string): T[] =>
  (navItems.find((item) => item.path === path)?.tabs ?? [])
    .filter((t) => !t.ledger || isFeatureActive(t.ledger))
    .flatMap((t) => (t.subs ?? [t]).map((s) => s.id as T));
