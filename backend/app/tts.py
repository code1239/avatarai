import io
import logging
import os
import re
import threading
import time
import unicodedata

import numpy as np
import soundfile as sf

from .config import settings

log = logging.getLogger("tts")


def clean_for_speech(text: str) -> str:
    # drop emoji and other pictographic symbols (category "So"), variation selectors and joiners
    text = "".join(ch for ch in text if unicodedata.category(ch) not in ("So", "Cs", "Co", "Cn") and ch not in "️‍")
    text = re.sub(r"[*_#`~>|]", "", text)
    text = re.sub(r"\[[a-z]+\]", "", text)
    text = re.sub(r"https?://\S+", "", text)
    return re.sub(r"\s+", " ", text).strip()


class TTS:
    def __init__(self) -> None:
        os.environ.setdefault("SUPERTONIC_CACHE_DIR", str(settings.models_dir / "supertonic"))
        from supertonic import TTS as Supertonic

        t = time.perf_counter()
        self.engine = Supertonic(intra_op_num_threads=settings.tts_threads, inter_op_num_threads=1)
        self.voices = self.engine.voice_style_names
        self._styles: dict = {}
        self._lock = threading.Lock()  # ONNX sessions: one synthesis at a time
        self.synthesize("Merhaba.")  # warm-up
        log.info("supertonic ok, voices=%s (%.1fs)", self.voices, time.perf_counter() - t)

    def _style(self, voice: str):
        if voice not in self.voices:
            voice = settings.tts_voice
        if voice not in self._styles:
            self._styles[voice] = self.engine.get_voice_style(voice)
        return self._styles[voice]

    def synthesize(self, text: str, voice: str | None = None) -> bytes | None:
        text = clean_for_speech(text)
        if not re.search(r"\w", text):
            return None
        with self._lock:
            wav, _ = self.engine.synthesize(
                text,
                voice_style=self._style(voice or settings.tts_voice),
                lang="tr",
                total_steps=settings.tts_steps,
                speed=settings.tts_speed,
                silence_duration=0.15,
            )
        audio = np.asarray(wav, dtype=np.float32).squeeze()
        buf = io.BytesIO()
        sf.write(buf, audio, self.engine.sample_rate, format="WAV", subtype="PCM_16")
        return buf.getvalue()
