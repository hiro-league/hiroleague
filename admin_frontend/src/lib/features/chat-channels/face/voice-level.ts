// Hiro Row 1 - Body, phase 3: how loud Hiro's voice is, frame by frame, so the mouth opens with it. The browser's own
// audio tools listen to a copy of the playing clip (its captureStream), so the clip itself plays as before. A browser
// without captureStream, or audio not allowed to start yet, gives no level, and the mouth follows the words alone.

/** Below this, the voice is silent: the mouth closes. */
const GATE = 0.01;

/** How open the mouth is for a loudness (`rms`), against the loudest the clip has been lately (`peak`). */
export function loudness(rms: number, peak: number): number {
  if (rms <= GATE) return 0;
  return Math.min(1, (rms - GATE) / Math.max(0.01, peak - GATE));
}

let audio: AudioContext | null = null;

/** Listens to a playing clip: `level()` is how open the mouth is now (0 to 1), or null when it can't be heard. */
export function listenTo(el: HTMLAudioElement): { level: () => number | null; stop: () => void } {
  const capture = (el as HTMLAudioElement & { captureStream?: () => MediaStream }).captureStream;
  let source: MediaStreamAudioSourceNode | null = null;
  let analyser: AnalyserNode | null = null;
  let stream: MediaStream | null = null;
  let buffer = new Float32Array(0);
  let peak = 0.05;
  let failed = !capture;

  // The clip's copy has its sound only once it plays, so the listening starts on the first frame that has it.
  function start(): boolean {
    if (failed) return false;
    if (analyser) return true;
    try {
      audio ??= new AudioContext();
      if (audio.state !== 'running') void audio.resume();
      stream ??= capture!.call(el);
      if (!stream.getAudioTracks().length) return false;
      source = audio.createMediaStreamSource(stream);
      analyser = audio.createAnalyser();
      analyser.fftSize = 1024;
      buffer = new Float32Array(analyser.fftSize);
      source.connect(analyser);
      return true;
    } catch (e) {
      console.warn("Hiro's face can't hear the voice; the mouth follows the words", e);
      failed = true;
      return false;
    }
  }

  return {
    level() {
      if (!start() || !analyser || audio?.state !== 'running') return null;
      analyser.getFloatTimeDomainData(buffer);
      let sum = 0;
      for (const v of buffer) sum += v * v;
      const rms = Math.sqrt(sum / buffer.length);
      peak = Math.max(peak * 0.995, rms);
      return loudness(rms, peak);
    },
    stop() {
      source?.disconnect();
      source = null;
      analyser = null;
    }
  };
}
