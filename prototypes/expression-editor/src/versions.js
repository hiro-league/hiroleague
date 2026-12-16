// The expressions and their versions, as Hiro's expressions file has them (admin_frontend's hiro-face/body/
// expressions.json, read and written through the page's server): Claude's versions, Michel's, the expressions he
// makes, and the version Hiro uses. Changes not kept yet stay in this browser (localStorage) until they are.
import { expressionsOf, sparse, usedVersion } from '../../../admin_frontend/src/lib/features/hiro-face/body/expression.js';

const DRAFTS = 'hiro-expression-editor-drafts';

export class Store {
  /** Reads the file: `await Store.open()`. */
  static async open(onError) {
    const res = await fetch('/__expressions');
    if (!res.ok) throw new Error(`The expressions file can't be read (${res.status}).`);
    return new Store(await res.json(), onError);
  }

  constructor(data, onError) {
    this.data = data;
    this.onError = onError;
    try {
      this.drafts = JSON.parse(localStorage.getItem(DRAFTS) || '{}');
    } catch {
      this.drafts = {};
    }
  }

  // Writes the whole file; a failure is said on the page.
  save() {
    fetch('/__expressions', { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(this.data) })
      .then(async (res) => {
        if (!res.ok) throw new Error(await res.text());
      })
      .catch((e) => this.onError?.(`Not saved: ${e.message ?? e}`));
  }

  saveDrafts() {
    localStorage.setItem(DRAFTS, JSON.stringify(this.drafts));
  }

  /** Every expression, in the file's order: { name, family, where, uses, versions }. */
  list() {
    return expressionsOf(this.data);
  }

  get(name) {
    return this.data[name] && !name.startsWith('_') ? { name, ...this.data[name] } : null;
  }

  version(name, id) {
    return this.data[name]?.versions.find((v) => v.id === id) ?? null;
  }

  /** The version Hiro uses for this expression. */
  usedId(name) {
    return usedVersion(this.data[name])?.id ?? null;
  }

  use(name, id) {
    this.data[name].uses = id;
    this.save();
  }

  draft(name) {
    return this.drafts[name] ?? null;
  }

  setDraft(name, from, values) {
    this.drafts[name] = { from, values: sparse(values) };
    this.saveDrafts();
  }

  clearDraft(name) {
    delete this.drafts[name];
    this.saveDrafts();
  }

  /** Keeps these values as a new version of Michel's; returns it. */
  keep(name, values, from) {
    const list = this.data[name].versions;
    const n = Math.max(0, ...list.filter((x) => x.by === 'Michel').map((x) => Number(x.label.split(' ')[1]) || 0)) + 1;
    const v = { id: `${name}:michel-${Date.now()}`, label: `Michel ${n}`, by: 'Michel', from, at: new Date().toISOString(), values: sparse(values) };
    list.push(v);
    delete this.drafts[name];
    this.saveDrafts();
    this.save();
    return v;
  }

  /** A name nobody has yet: the name itself, else with a number after it. */
  free(name) {
    if (!this.data[name]) return name;
    let n = 2;
    while (this.data[`${name} ${n}`]) n++;
    return `${name} ${n}`;
  }

  /** A new expression of Michel's, starting from these values; returns its name and first version. Hiro uses it
   *  from the start: it is the only version. */
  create(name, values, from = null) {
    const n = this.free(name);
    this.data[n] = { family: 'Yours', where: 'Yours', uses: null, versions: [] };
    const v = this.keep(n, values, from);
    this.data[n].uses = v.id;
    this.save();
    return { name: n, version: v };
  }

  /** Renames one of Michel's expressions, keeping its place in the file. */
  rename(old, name) {
    const n = name.trim();
    if (!n || this.data[old]?.where !== 'Yours' || n === old) return old;
    const to = this.free(n);
    const entry = this.data[old];
    for (const v of entry.versions) v.id = v.id.replace(`${old}:`, `${to}:`);
    if (entry.uses) entry.uses = entry.uses.replace(`${old}:`, `${to}:`);
    this.data = Object.fromEntries(Object.entries(this.data).map(([k, e]) => (k === old ? [to, entry] : [k, e])));
    if (this.drafts[old]) {
      this.drafts[to] = { ...this.drafts[old], from: this.drafts[old].from?.replace(`${old}:`, `${to}:`) };
      delete this.drafts[old];
      this.saveDrafts();
    }
    this.save();
    return to;
  }

  /** Removes one of Michel's versions (Claude's stay). An expression of his with no version left goes too. */
  remove(name, id) {
    const entry = this.data[name];
    entry.versions = entry.versions.filter((v) => v.id !== id || v.by !== 'Michel');
    if (entry.uses === id) entry.uses = usedVersion({ versions: entry.versions })?.id ?? null;
    if (entry.where === 'Yours' && entry.versions.length === 0) {
      delete this.data[name];
      delete this.drafts[name];
      this.saveDrafts();
    }
    this.save();
  }
}
