"""Audio formats (Phase 7b, ported from HomeHiro's ``tts/audio.py``).

The providers hand back raw PCM (16-bit mono); each output is encoded once from there. Opus is encoded
in-process with PyAV (its wheels bundle ffmpeg and libopus), so no ffmpeg binary is needed.
"""

from __future__ import annotations

import array
import io
import math
import wave

import av

PCM_RATE = 24000  # both providers' native rate
WAVEFORM_BARS = 64  # WhatsApp draws a voice note's bars from 64 values, 0..100
JOIN_PAUSE_S = 0.5  # between two joined pieces: about the pause a voice makes itself between two thoughts
_WINDOW_S = 0.01  # what is loud and what is silent is read in windows this long
_LOUDEST = 32767


def pcm_seconds(pcm: bytes, rate: int = PCM_RATE) -> float:
    return len(pcm) / 2 / rate


def wav_to_pcm(data: bytes) -> tuple[bytes, int]:
    """(16-bit mono PCM, sample rate) from a WAV file, e.g. Gemini's designed-voice sample."""
    with wave.open(io.BytesIO(data)) as w:
        if w.getsampwidth() != 2 or w.getnchannels() != 1:
            raise ValueError("expected 16-bit mono WAV")
        return w.readframes(w.getnframes()), w.getframerate()


def decoded(data: bytes) -> tuple[bytes, int]:
    """(16-bit mono PCM, sample rate) from a sound file of any kind PyAV reads (a provider's MP3 sample, a clip the
    owner gives). ValueError when it holds no sound."""
    out, rate = bytearray(), 0
    try:
        with av.open(io.BytesIO(data)) as file:
            stream = file.streams.audio[0]
            rate = stream.rate
            resampler = av.AudioResampler(format="s16", layout="mono", rate=rate)
            for frame in file.decode(stream):
                for part in resampler.resample(frame):
                    out += bytes(part.planes[0])[: part.samples * 2]
            for part in resampler.resample(None):
                out += bytes(part.planes[0])[: part.samples * 2]
    except (av.FFmpegError, IndexError) as exc:
        raise ValueError("not a sound file") from exc
    if not out:
        raise ValueError("no sound in the file")
    return bytes(out), rate


def to_ogg_opus(pcm: bytes, rate: int = PCM_RATE) -> bytes:
    """OGG/Opus as WhatsApp records voice notes: mono, 48 kHz, 32 kbps, tuned for speech."""
    frame = av.AudioFrame(format="s16", layout="mono", samples=len(pcm) // 2)
    frame.planes[0].update(pcm[: len(pcm) - len(pcm) % 2])
    frame.sample_rate = rate
    buf = io.BytesIO()
    with av.open(buf, "w", format="ogg") as out:
        stream = out.add_stream("libopus", rate=48000, layout="mono")
        stream.bit_rate = 32000
        stream.options = {"application": "voip"}
        resampler = av.AudioResampler(format="s16", layout="mono", rate=48000)
        for resampled in [*resampler.resample(frame), *resampler.resample(None)]:
            for packet in stream.encode(resampled):
                out.mux(packet)
        for packet in stream.encode(None):
            out.mux(packet)
    return buf.getvalue()


def waveform(pcm: bytes) -> bytes:
    """WhatsApp's 64-byte loudness envelope (RMS per slice, scaled to the loudest slice)."""
    samples = _samples(pcm)
    total = len(samples)
    if total == 0:
        return b""
    rms = []
    for i in range(WAVEFORM_BARS):
        chunk = samples[i * total // WAVEFORM_BARS : (i + 1) * total // WAVEFORM_BARS]
        rms.append(math.sqrt(sum(v * v for v in chunk) / len(chunk)) if chunk else 0.0)
    peak = max(rms) or 1.0
    return bytes(min(100, int(v / peak * 100)) for v in rms)


def _samples(pcm: bytes) -> array.array[int]:
    samples = array.array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    return samples


def _levels(samples: array.array[int], window: int) -> list[float]:
    """The loudness (RMS) of each window of ``samples``; a shorter last one counts."""
    out = []
    for at in range(0, len(samples), window):
        chunk = samples[at : at + window]
        out.append(math.sqrt(sum(v * v for v in chunk) / len(chunk)))
    return out


def join(pieces: list[bytes], rate: int = PCM_RATE) -> tuple[bytes, list[tuple[int, int, int]]]:
    """Clips of one voice said apart, as one: each without the silence at its ends (0.1 to 0.7 s of it, of a length
    that changes from clip to clip), all brought to their mean loudness (they came up to 5 dB apart), and
    ``JOIN_PAUSE_S`` between two. Answers the clip and, for each piece, where it starts and ends in it and how much
    was cut from its own start, in ms."""
    window = max(1, round(rate * _WINDOW_S))
    cut: list[array.array[int]] = []
    lead: list[int] = []  # the samples cut from each piece's start
    loud: list[float | None] = []  # each piece's loudness in dB, over its spoken windows; None for a silent one
    for pcm in pieces:
        samples = _samples(pcm)
        levels = _levels(samples, window)
        peak = max(levels, default=0.0)
        heard = [i for i, level in enumerate(levels) if level > max(peak * 0.02, 40.0)]
        lead.append(heard[0] * window if heard else 0)
        if heard:
            samples = samples[heard[0] * window : (heard[-1] + 1) * window]
        spoken = [level for level in levels if level > peak * 0.05]
        cut.append(samples)
        loud.append(20 * math.log10(math.sqrt(sum(v * v for v in spoken) / len(spoken))) if spoken else None)
    known = [level for level in loud if level is not None]
    mean = sum(known) / len(known) if known else 0.0
    pause = array.array("h", bytes(2 * round(rate * JOIN_PAUSE_S)))
    out, spans = array.array("h"), []
    for at, (samples, level, before) in enumerate(zip(cut, loud, lead, strict=True)):
        if at:
            out.extend(pause)
        start = len(out)
        gain = 1.0 if level is None else 10 ** ((mean - level) / 20)
        out.extend(array.array("h", (max(-_LOUDEST, min(_LOUDEST, round(v * gain))) for v in samples)))
        spans.append((round(start / rate * 1000), round(len(out) / rate * 1000), round(before / rate * 1000)))
    return out.tobytes(), spans


def to_mp3(pcm: bytes, rate: int = PCM_RATE) -> bytes:
    """MP3 (mono, 64 kbps) for Hiro's voice replies to the app (Phase 7b step 5).

    iPhones can't play OGG/Opus, so the app gets MP3 (the WhatsApp plugin turns it into a voice note
    itself). Moved here from the old ``services/tts/gemini_provider.py``; lameenc bundles LAME, so no
    ffmpeg binary is needed.
    """
    import lameenc

    encoder = lameenc.Encoder()
    encoder.set_channels(1)
    encoder.set_in_sample_rate(rate)
    # 64 kbps: clear for speech, and half the size of the 128 it was, so a long reply stays well inside the gateway's
    # frame limit (Ground B phase 2: a reply past the limit closed the core's link to the gateway).
    encoder.set_bit_rate(64)
    encoder.set_quality(2)
    return encoder.encode(pcm[: len(pcm) - len(pcm) % 2]) + encoder.flush()
