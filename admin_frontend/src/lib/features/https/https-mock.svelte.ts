// mockup (Https for the house names, phase 1): the https switch and its certificate, with mock data. Kept in memory
// only, so a reload starts again from "never turned on"; the real build asks the core.
const YEARS = 10;

/** How long a mock step takes, so the switch shows that it is working. */
const WORK_MS = 900;

class HttpsMock {
  on = $state(false);
  /** When the certificate stops being valid; null = there is none (never turned on, or removed). */
  expires = $state<Date | null>(null);
  busy = $state(false);
  readonly https = 'https://hiro.local';
  readonly http = 'http://hiro.local';

  #work = async (then: () => void) => {
    this.busy = true;
    await new Promise((done) => setTimeout(done, WORK_MS));
    then();
    this.busy = false;
  };

  /** On makes a certificate only when there is none: one kept from before is used again. */
  set = (on: boolean) =>
    this.#work(() => {
      this.on = on;
      if (on && !this.expires) {
        const until = new Date();
        until.setFullYear(until.getFullYear() + YEARS);
        this.expires = until;
      }
    });

  remove = () =>
    this.#work(() => {
      this.on = false;
      this.expires = null;
    });
}

export const httpsMock = new HttpsMock();
