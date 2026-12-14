"""Audio helpers for WAV softening and decoding OGG Vorbis into a Qt-playable WAV copy."""
from __future__ import annotations

import sys
import wave
from array import array
from pathlib import Path


def convert_ogg_to_wav(src, dst) -> bool:
    """Decode OGG Vorbis to a PCM WAV using SoundFile/libsndfile, returning False on failure."""
    try:
        import soundfile as sf
    except ImportError:
        return False

    dst = Path(dst)
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        with sf.SoundFile(str(src)) as reader:
            if reader.frames <= 0 or reader.channels <= 0 or reader.samplerate <= 0:
                return False
            with sf.SoundFile(str(dst), mode="w", samplerate=reader.samplerate,
                              channels=reader.channels, format="WAV", subtype="PCM_16") as writer:
                while True:
                    block = reader.read(65536, dtype="float32", always_2d=True)
                    if block.size == 0:
                        break
                    writer.write(block)
        return True
    except (RuntimeError, OSError, ValueError):
        dst.unlink(missing_ok=True)
        return False


def soften_wav(src, dst, in_ms: float = 6, out_ms: float = 40, tail_ms: float = 350) -> bool:
    """Writes dst = src with a short fade-in, a longer fade-out and a good stretch of silence at the end
    (so if the audio device trims or stops its buffer early, only silence is lost).
    Handles 16-bit PCM WAV (what virtually all hitsounds are). Returns False when it can't, so the caller
    can simply play the original file."""
    dst = Path(dst)
    try:
        with wave.open(str(src), "rb") as r:
            ch, width, rate, n = r.getnchannels(), r.getsampwidth(), r.getframerate(), r.getnframes()
            if width != 2 or n < 8 or ch < 1:
                return False
            raw = r.readframes(n)
        pcm = array("h")
        pcm.frombytes(raw)
        if sys.byteorder == "big":
            pcm.byteswap()
        n = len(pcm) // ch
        fin = max(1, min(int(rate * in_ms / 1000), n // 4))
        fout = max(1, min(int(rate * out_ms / 1000), n // 3))
        for i in range(min(fin, n)):                      # smoothstep ramp up
            t = i / fin
            g = t * t * (3 - 2 * t)
            for c in range(ch):
                pcm[i * ch + c] = int(pcm[i * ch + c] * g)
        for k in range(min(fout, n)):                     # smoothstep ramp down to silence
            i = n - 1 - k
            t = k / fout
            g = t * t * (3 - 2 * t)
            for c in range(ch):
                pcm[i * ch + c] = int(pcm[i * ch + c] * g)
        pcm.extend([0] * (int(rate * tail_ms / 1000) * ch))   # end in silence so the device never stops mid-wave
        if sys.byteorder == "big":
            pcm.byteswap()
        dst.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(dst), "wb") as w:
            w.setnchannels(ch)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(pcm.tobytes())
        return True
    except (wave.Error, EOFError, OSError, ValueError):
        dst.unlink(missing_ok=True)
        return False
