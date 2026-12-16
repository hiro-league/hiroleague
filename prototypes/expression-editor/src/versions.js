// mockup (Hiro Row 1 - Body, phase 4A): the expressions and their versions. Claude's come from claude.js and never
// change here; Michel's versions, the expressions he makes, his unsaved changes and which version Hiro uses are kept
// in this browser (localStorage) for the mockup.
import { claudeExpressions } from './claude.js';
import { sparse } from './model.js';

const KEY = 'hiro-expression-editor';

function read() {
  try {
    const s = JSON.parse(localStorage.getItem(KEY) || '{}');
    return { mine: s.mine ?? {}, versions: s.versions ?? {}, drafts: s.drafts ?? {}, uses: s.uses ?? {} };
  } catch {
    return { mine: {}, versions: {}, drafts: {}, uses: {} };
  }
}

export class Store {
  constructor() {
    this.s = read();
    this.claude = claudeExpressions();
  }

  save() {
    localStorage.setItem(KEY, JSON.stringify(this.s));
  }

  /** Every expression, Claude's then Michel's, each with all its versions (Claude's first, then his). */
  list() {
    const out = this.claude.map((e) => ({ ...e, versions: [...e.versions, ...(this.s.versions[e.name] ?? [])] }));
    for (const [name, e] of Object.entries(this.s.mine)) {
      out.push({ name, family: e.family, where: 'Yours', from: e.from, versions: this.s.versions[name] ?? [] });
    }
    return out;
  }

  get(name) {
    return this.list().find((e) => e.name === name) ?? null;
  }

  version(name, id) {
    return this.get(name)?.versions.find((v) => v.id === id) ?? null;
  }

  /** The version Hiro uses for this expression: the one picked, else Claude's latest. */
  usedId(name) {
    const e = this.get(name);
    if (!e) return null;
    const picked = this.s.uses[name];
    if (picked && e.versions.some((v) => v.id === picked)) return picked;
    return [...e.versions].reverse().find((v) => v.by === 'Claude')?.id ?? e.versions[0]?.id ?? null;
  }

  use(name, id) {
    this.s.uses[name] = id;
    this.save();
  }

  draft(name) {
    return this.s.drafts[name] ?? null;
  }

  setDraft(name, from, values) {
    this.s.drafts[name] = { from, values: sparse(values) };
    this.save();
  }

  clearDraft(name) {
    delete this.s.drafts[name];
    this.save();
  }

  /** Keeps these values as a new version of Michel's; returns it. */
  keep(name, values, from) {
    const list = (this.s.versions[name] ??= []);
    const n = Math.max(0, ...list.map((x) => Number(x.label.split(' ')[1]) || 0)) + 1;
    const v = { id: `${name}:michel-${Date.now()}`, label: `Michel ${n}`, by: 'Michel', from, at: new Date().toISOString(), values: sparse(values) };
    list.push(v);
    delete this.s.drafts[name];
    this.save();
    return v;
  }

  /** A name nobody has yet: the name itself, else with a number after it. */
  free(name) {
    const taken = new Set(this.list().map((e) => e.name));
    if (!taken.has(name)) return name;
    let n = 2;
    while (taken.has(`${name} ${n}`)) n++;
    return `${name} ${n}`;
  }

  /** A new expression of Michel's, starting from these values; returns its name and first version. */
  create(name, family, values, from = null) {
    const n = this.free(name);
    this.s.mine[n] = { family, from };
    this.s.versions[n] = [];
    const v = this.keep(n, values, from);
    return { name: n, version: v };
  }

  rename(old, name) {
    const n = name.trim();
    if (!n || !this.s.mine[old] || n === old) return old;
    const to = this.free(n);
    this.s.mine[to] = this.s.mine[old];
    delete this.s.mine[old];
    for (const part of ['versions', 'drafts', 'uses']) {
      if (this.s[part][old] !== undefined) {
        this.s[part][to] = this.s[part][old];
        delete this.s[part][old];
      }
    }
    for (const v of this.s.versions[to] ?? []) v.id = v.id.replace(`${old}:`, `${to}:`);
    if (this.s.uses[to]) this.s.uses[to] = this.s.uses[to].replace(`${old}:`, `${to}:`);
    this.save();
    return to;
  }

  /** Removes one of Michel's versions (Claude's stay). An expression of his with no version left goes too. */
  remove(name, id) {
    const list = this.s.versions[name] ?? [];
    this.s.versions[name] = list.filter((v) => v.id !== id);
    if (this.s.uses[name] === id) delete this.s.uses[name];
    if (this.s.mine[name] && this.s.versions[name].length === 0) {
      delete this.s.mine[name];
      delete this.s.versions[name];
      delete this.s.drafts[name];
    }
    this.save();
  }
}
