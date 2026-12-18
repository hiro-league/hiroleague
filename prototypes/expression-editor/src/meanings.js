// Each feeling's meaning (Hiro Row 1 - Body, phase 10): the core's own words for what counts as that feeling, read by
// Hiro's mind and by the decision model. They live in the core's feelings.json, read and written whole through
// /__meanings; a change reaches Hiro through a commit and a deploy, as a pose does.
export class Meanings {
  #file;
  #onError;

  constructor(file, onError) {
    this.#file = file;
    this.#onError = onError;
  }

  static async open(onError) {
    const res = await fetch('/__meanings');
    return new Meanings(await res.json(), onError);
  }

  /** The feeling's meaning, or null when it isn't one of the core's feelings (an expression of Michel's own). */
  get(name) {
    return Object.hasOwn(this.#file.feelings, name) ? this.#file.feelings[name] : null;
  }

  /** Keeps a new meaning; an empty one is refused, and the meaning stays as it was. */
  async set(name, text) {
    const words = text.trim();
    if (!words || this.get(name) === null || words === this.get(name)) return false;
    const next = { ...this.#file, feelings: { ...this.#file.feelings, [name]: words } };
    const res = await fetch('/__meanings', { method: 'PUT', body: JSON.stringify(next) });
    if (!res.ok) {
      this.#onError(`The meaning of ${name} wasn't saved: ${await res.text()}`);
      return false;
    }
    this.#file = next;
    this.#onError('');
    return true;
  }
}
