import io
import logging
import time

import numpy as np
import soundfile as sf

from .config import settings

log = logging.getLogger("stt")


class STT:
    def __init__(self) -> None:
        t = time.perf_counter()
        device, compute = settings.whisper_device, settings.whisper_compute
        try:
            self.model = self._load(device, compute)
            self._run(np.zeros(16000, dtype=np.float32))  # warm-up / CUDA check
        except Exception as e:  # CUDA problem -> CPU fallback
            if device == "cpu":
                raise
            log.warning("Whisper CUDA failed (%s); falling back to CPU int8", e)
            device, compute = "cpu", "int8"
            self.model = self._load(device, compute)
        self.device = device
        log.info("whisper %s ok on %s/%s (%.1fs)", settings.whisper_model, device, compute, time.perf_counter() - t)

    @staticmethod
    def _load(device: str, compute: str):
        from faster_whisper import WhisperModel

        kw = dict(device=device, compute_type=compute, download_root=str(settings.models_dir / "whisper"))
        try:  # fully offline once downloaded
            return WhisperModel(settings.whisper_model, local_files_only=True, **kw)
        except Exception:
            return WhisperModel(settings.whisper_model, **kw)

    def _run(self, audio: np.ndarray) -> str:
        segments, _ = self.model.transcribe(
            audio,
            language=settings.whisper_language,
            beam_size=1,
            condition_on_previous_text=False,
            vad_filter=False,  # VAD already ran in the browser
            without_timestamps=True,
        )
        return " ".join(s.text.strip() for s in segments).strip()

    def transcribe(self, wav_bytes: bytes) -> str:
        audio, sr = sf.read(io.BytesIO(wav_bytes), dtype="float32")
        if audio.ndim > 1:
            audio = audio.mean(axis=1)
        if sr != 16000:
            n = int(len(audio) * 16000 / sr)
            audio = np.interp(np.linspace(0, len(audio) - 1, n), np.arange(len(audio)), audio).astype(np.float32)
        if len(audio) < 16000 * 0.3:
            return ""
        return self._run(audio)
