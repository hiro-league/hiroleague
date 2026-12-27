// The admin's side menu for the shared UI kit: its groups, their pages and each page's tabs, made from the one list of pages
// (lib/shell/nav.ts). How a menu works and who gets what of it: $kit/components/menu.
import type { Component } from 'svelte';
import type { MenuPage, MenuTab } from '$kit/components/menu';
import {
  Activity,
  AlarmClock,
  ArrowDownUp,
  AudioLines,
  Bell,
  BookOpen,
  Bot,
  Boxes,
  Brain,
  ChartColumn,
  Clock,
  Cloud,
  Columns3,
  Cpu,
  Database,
  FileText,
  FolderPlus,
  Gauge,
  Grid2X2,
  Hand,
  Hash,
  Image,
  KeyRound,
  Layers,
  Library,
  List,
  ListChecks,
  LogIn,
  MessageCircleQuestionMark,
  MessageSquare,
  MessagesSquare,
  Mic,
  Palette,
  Plug,
  Puzzle,
  Router,
  Server,
  Settings,
  Shapes,
  Share2,
  ShieldCheck,
  SlidersHorizontal,
  Sparkles,
  ToggleRight,
  Split,
  User,
  UserRound,
  Users,
  Waypoints,
  Workflow,
  Wrench,
  Zap
} from '@lucide/svelte';
import { can } from '$kit/state/pages';
import { isFeatureOn } from '$lib/shell/feature-switches.svelte';
import { navItems, tabIds, type NavItem, type NavTab } from '$lib/shell/nav';

// nav.ts names its icons in words (it is read by tests and other tools); here they become pictures.
const ICONS: Record<string, Component> = {
  activity: Activity,
  alarm: AlarmClock,
  bell: Bell,
  book: BookOpen,
  bot: Bot,
  boxes: Boxes,
  brain: Brain,
  chart: ChartColumn,
  clock: Clock,
  cloud: Cloud,
  columns: Columns3,
  cpu: Cpu,
  database: Database,
  'folder-plus': FolderPlus,
  gauge: Gauge,
  grid: Grid2X2,
  hand: Hand,
  hash: Hash,
  image: Image,
  jobs: ListChecks,
  key: KeyRound,
  layers: Layers,
  library: Library,
  list: List,
  message: MessageSquare,
  messages: MessagesSquare,
  mic: Mic,
  page: FileText,
  palette: Palette,
  person: UserRound,
  plug: Plug,
  puzzle: Puzzle,
  question: MessageCircleQuestionMark,
  router: Router,
  server: Server,
  settings: Settings,
  shapes: Shapes,
  share: Share2,
  shield: ShieldCheck,
  'sign-in': LogIn,
  sliders: SlidersHorizontal,
  sort: ArrowDownUp,
  sparkles: Sparkles,
  split: Split,
  user: User,
  users: Users,
  voice: AudioLines,
  waypoints: Waypoints,
  workflow: Workflow,
  toggle: ToggleRight,
  wrench: Wrench,
  zap: Zap
};

const icon = (name: string) => ICONS[name] ?? Grid2X2;

// A tab's icon shows by the rules of the page's own tab, since the page draws its tabs from here too
// (lib/shell/page-tabs.ts).
const menuTab = (t: NavTab): MenuTab => ({
  value: t.id,
  title: t.label,
  icon: icon(t.icon),
  shown: (me) => (!t.feature || [t.feature].flat().some((f) => can(me, f))) && (!t.ledger || isFeatureOn(t.ledger)),
  subs: t.subs?.map(menuTab)
});

// A page left with one tab in this build has nothing to pick: neither the menu nor the page shows a tab.
const menuTabs = (item: NavItem): MenuTab[] | undefined => (tabIds(item.path).length > 1 ? item.tabs?.map(menuTab) : undefined);

export const MENU_PAGES: Record<string, MenuPage> = Object.fromEntries(
  navItems.map((item) => [
    item.path,
    { route: item.path, title: item.label, icon: icon(item.icon), tabs: menuTabs(item), pref: item.pref }
  ])
);

// The groups in menu order, as nav.ts lists them.
const GROUP_ORDER = ['Core', 'Communication', 'Operations', 'Configuration'] as const;
// Each group's letters in a menu collapsed to icons: three of them start with "Co"
const SHORT = { Core: 'CR', Communication: 'CM', Operations: 'OP', Configuration: 'CF' } as const;

export const MENU_GROUPS: { id: string; title: string; short: string; pages: string[] }[] = GROUP_ORDER.map((group) => ({
  id: group.toLowerCase(),
  title: group,
  short: SHORT[group],
  pages: navItems.filter((item) => item.group === group).map((item) => item.path)
}));
