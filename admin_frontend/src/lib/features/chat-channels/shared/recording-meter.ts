/** How loud the microphone is now, for the recording's sound wave. It listens beside the recorder and never changes what
 * is recorded. A browser that can't measure it gives 0: the wave stays flat and the recording goes on. */
import { loudness } from '$lib/features/chat-channels/face/voice-level';

export type RecordingMeter = { level: () => number; stop: () => void };

export function createRecordingMeter(stream: MediaStream): RecordingMeter {
  try {
    const audio = new AudioContext();
    const source = audio.createMediaStreamSource(stream);
    const analyser = audio.createAnalyser();
    analyser.fftSize = 2048;
    source.connect(analyser);
    const buffer = new Float32Array(analyser.fftSize);
    let peak = 0.05;
    return {
      level() {
        analyser.getFloatTimeDomainData(buffer);
        let sum = 0;
        for (const v of buffer) sum += v * v;
        const rms = Math.sqrt(sum / buffer.length);
        peak = Math.max(peak * 0.995, rms);
        return loudness(rms, peak);
      },
      stop() {
        source.disconnect();
        void audio.close().catch((e: unknown) => console.warn("Chats: the microphone's meter didn't close", e));
      }
    };
  } catch (e) {
    console.warn("Chats: the microphone's loudness can't be measured; the wave stays flat", e);
    return { level: () => 0, stop: () => undefined };
  }
}
