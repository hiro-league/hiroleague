import { describe, expect, it } from 'vitest';
import type { AppApproval, ApprovalItem } from '$lib/api/extensions';
import { approvedOptional, declinable, groups, itemKey, itemWords, networkName } from './approval-items';

const item = (permission: string, extra: Partial<ApprovalItem> = {}): ApprovalItem => ({
  permission,
  subject: '',
  words: permission,
  to: '',
  method_name: '',
  required: true,
  why: '',
  approved: true,
  waiting: false,
  understood: true,
  ...extra
});

const app = (items: ApprovalItem[], pending = false): AppApproval => ({
  extension_id: 'x',
  name: 'home',
  approved_for_everything: false,
  pending,
  waits: items.some((i) => i.waiting),
  items,
  claimed: []
});

describe('an app’s Permissions tab', () => {
  it('lists a new version’s extras first, then required and optional, without its address', () => {
    const a = app([
      item('people.see'),
      item('ai.search', { required: false, approved: false, waiting: true }),
      item('ai.use', { required: false }),
      item('site.address', { subject: 'http://home.hiro.local' })
    ]);
    const g = groups(a);
    expect(g.fresh.map((i) => i.permission)).toEqual(['ai.search']);
    expect(g.required.map((i) => i.permission)).toEqual(['people.see']);
    expect(g.optional.map((i) => i.permission)).toEqual(['ai.use']);
  });

  it('shows a new address waiting with the new items, and nothing new for a never-answered app', () => {
    const moved = app([item('site.address', { subject: 'http://house.hiro.local', approved: false, waiting: true })]);
    expect(groups(moved).fresh.map(itemKey)).toEqual(['site.address:http://house.hiro.local']);
    const fresh = app([item('people.see', { approved: false, waiting: true })], true);
    expect(groups(fresh).fresh).toEqual([]);
    expect(groups(fresh).required.map((i) => i.permission)).toEqual(['people.see']);
  });

  it('starts the switches as approved, and offers Decline only when it takes the app away', () => {
    const a = app([item('ai.use', { required: false }), item('ai.search', { required: false, approved: false })]);
    expect(approvedOptional(a)).toEqual(['ai.use']);
    expect(declinable(a)).toBe(false);
    expect(declinable(app([item('people.see', { waiting: true, approved: false })]))).toBe(true);
  });

  it('says the network name it holds', () => {
    expect(networkName(app([item('site.name', { subject: 'home.hiro.local:8100' })]))).toBe('home.hiro.local → port 8100');
    expect(networkName(null)).toBe('');
  });

  it('names an ask by the app and its method, the method’s key when the app gives no name', () => {
    const titleOf = (name: string) => ({ net: 'NetHiro' })[name] ?? name;
    const ask = item('apps.ask', { subject: 'net.usage', to: 'net', method_name: 'Internet use' });
    expect(itemWords(ask, titleOf)).toBe('Ask NetHiro: Internet use');
    expect(itemWords({ ...ask, method_name: '' }, titleOf)).toBe('Ask NetHiro: net.usage');
    expect(itemWords(item('site.address', { words: 'its address', subject: 'http://home.hiro.local' }), titleOf)).toBe(
      'Its address: http://home.hiro.local'
    );
  });

  it('gives each method of one app its own row and switch', () => {
    const a = app([
      item('apps.ask', { subject: 'net.usage', to: 'net', required: false }),
      item('apps.ask', { subject: 'net.devices', to: 'net', required: false, approved: false })
    ]);
    expect(groups(a).optional.map(itemKey)).toEqual(['apps.ask:net.usage', 'apps.ask:net.devices']);
    expect(approvedOptional(a)).toEqual(['apps.ask:net.usage']);
  });
});
