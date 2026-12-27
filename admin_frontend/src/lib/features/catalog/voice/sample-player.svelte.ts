// The samples of a list of voices: one plays at a time, and pressing the one that plays stops it.
import { onDestroy } from 'svelte';

export class SamplePlayer {
  /** The voice that plays, or is being fetched to. */
  playing = $state<string | null>(null);
  fetching = $state<string | null>(null);
  error = $state('');
  #audio: HTMLAudioElement | null = null;

  constructor() {
    onDestroy(() => this.#audio?.pause());
  }

  toggle = (id: string, src: string) => {
    this.#audio?.pause();
    this.error = '';
    if (this.playing === id) {
      this.playing = this.fetching = null;
      return;
    }
    const audio = (this.#audio = new Audio(src));
    this.playing = this.fetching = id;
    // One replaced meanwhile says nothing of the one that plays now
    const mine = (then: () => void) => () => {
      if (this.#audio === audio) then();
    };
    const stopped = () => (this.playing = this.fetching = null);
    audio.oncanplay = mine(() => (this.fetching = null));
    audio.onended = mine(stopped);
    audio.onerror = mine(() => {
      this.error = "That sample couldn't be played.";
      stopped();
    });
    void audio.play().catch(mine(stopped));
  };
}
