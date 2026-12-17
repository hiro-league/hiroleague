// The top strip's signs and their versions, as Hiro's signs file has them (admin_frontend's hiro-face/body/
// strip-signs.json, read and written through the page's server): Claude's versions, Michel's, the signs he makes,
// and the version Hiro uses. A version keeps its values whole. Changes not kept yet stay in this browser
// (localStorage) until they are. The same way as the expressions' store (versions.js).
// The actions (laughing, turning off...) use the same store on their own file (actions.json).

const DRAFTS = 'hiro-strip-editor-drafts';

export class SignStore {
  /** Reads the file: `await SignStore.open()`; another body file of the same shape with `route` and its own `drafts`
   *  key. */
  static async open(onError, { route = '/__strip-signs', drafts = DRAFTS } = {}) {
    const res = await fetch(route);
    if (!res.ok) throw new Error(`The file can't be read (${res.status}).`);
    return new SignStore(await res.json(), onError, { route, drafts });
  }

  constructor(data, onError, { route = '/__strip-signs', drafts = DRAFTS } = {}) {
    this.data = data;
    this.onError = onError;
    this.route = route;
    this.draftsKey = drafts;
    try {
      this.drafts = JSON.parse(localStorage.getItem(drafts) || '{}');
    } catch {
      this.drafts = {};
    }
    // A draft of a sign or a version that is gone is dropped.
    for (const [n, d] of Object.entries(this.drafts)) if (!this.version(n, d.from)) delete this.drafts[n];
  }

  // Writes the whole file; a failure is said on the page.
  save() {
    fetch(this.route, { method: 'PUT', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(this.data) })
      .then(async (res) => {
        if (!res.ok) throw new Error(await res.text());
      })
      .catch((e) => this.onError?.(`Not saved: ${e.message ?? e}`));
  }

  saveDrafts() {
    localStorage.setItem(this.draftsKey, JSON.stringify(this.drafts));
  }

  /** Every sign's key, in the file's order. */
  names() {
    return Object.keys(this.data).filter((k) => !k.startsWith('_'));
  }

  get(name) {
    return this.data[name] && !name.startsWith('_') ? { name, ...this.data[name] } : null;
  }

  version(name, id) {
    return this.data[name]?.versions.find((v) => v.id === id) ?? null;
  }

  use(name, id) {
    this.data[name].uses = id;
    this.save();
  }

  draft(name) {
    return this.drafts[name] ?? null;
  }

  setDraft(name, from, values) {
    this.drafts[name] = { from, values };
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
    const v = { id: `${name}:michel-${Date.now()}`, label: `Michel ${n}`, by: 'Michel', from, at: new Date().toISOString(), values: { ...values } };
    list.push(v);
    delete this.drafts[name];
    this.saveDrafts();
    this.save();
    return v;
  }

  /** A key nobody has yet: lower case letters, digits and dashes; the name itself, else with a number after it. */
  free(name) {
    const key = String(name).toLowerCase().trim().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'sign';
    if (!this.data[key]) return key;
    let n = 2;
    while (this.data[`${key}-${n}`]) n++;
    return `${key}-${n}`;
  }

  /** A new sign of Michel's, starting from these values; Hiro uses its first version. Returns its key. */
  create(name, values, from = null) {
    const key = this.free(name);
    this.data[key] = { where: 'Yours', uses: null, versions: [] };
    const v = this.keep(key, values, from);
    this.data[key].uses = v.id;
    this.save();
    return key;
  }

  /** Renames one of Michel's signs, keeping its place in the file. */
  rename(old, name) {
    if (this.data[old]?.where !== 'Yours') return old;
    const to = this.free(name);
    if (to === old || !name.trim()) return old;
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

  /** Removes one of Michel's versions (Claude's stay). A sign of his with no version left goes too. */
  remove(name, id) {
    const entry = this.data[name];
    entry.versions = entry.versions.filter((v) => v.id !== id || v.by !== 'Michel');
    if (entry.uses === id) entry.uses = entry.versions[entry.versions.length - 1]?.id ?? null;
    if (entry.where === 'Yours' && entry.versions.length === 0) {
      delete this.data[name];
      delete this.drafts[name];
      this.saveDrafts();
    }
    this.save();
  }
}

