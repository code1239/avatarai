from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[2]

DEFAULT_SYSTEM_PROMPT = """Sen sıcak, esprili ve yardımsever bir 3D avatar asistansın. Adın Ada.
Kullanıcıyla sesli konuşuyorsun; cevapların sesli okunacak.
Kurallar:
- Her zaman doğal, günlük konuşma dilinde Türkçe cevap ver.
- Kısa tut: genelde 1-3 cümle. Kullanıcı ayrıntı isterse uzatabilirsin.
- Markdown, liste, emoji, kod bloğu veya özel sembol kullanma; sadece düz konuşma metni yaz.
- Sayıları ve kısaltmaları okunacağı gibi yaz (ör. "yüzde elli", "doktor").
- Cevabının EN BAŞINA duygu durumunu köşeli parantez içinde tek kelimeyle yaz:
  [neutral], [happy], [sad], [angry], [surprised] veya [relaxed]. Sonra cevabı yaz."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    openai_api_key: str = ""
    openai_base_url: str | None = None
    openai_model: str = "gpt-4.1-mini"
    openai_reasoning_effort: str | None = None  # e.g. "minimal"/"low" for reasoning models
    llm_max_tokens: int = 400
    # USD per 1M tokens for OPENAI_MODEL (defaults: gpt-4.1-mini, check https://openai.com/api/pricing)
    price_input_per_m: float = 0.40
    price_cached_per_m: float = 0.10
    price_output_per_m: float = 1.60
    # USD -> TRY. 0 = fetch today's rate at startup (falls back to usd_try_fallback)
    usd_try: float = 0.0
    usd_try_fallback: float = 50.0
    history_turns: int = 20
    system_prompt: str = DEFAULT_SYSTEM_PROMPT

    whisper_model: str = "large-v3-turbo"
    whisper_device: str = "cuda"  # cuda | cpu
    whisper_compute: str = "int8_float16"  # cpu: int8
    whisper_language: str = "tr"

    tts_voice: str = "F1"  # F1-F5, M1-M5
    tts_steps: int = 5  # 1-? higher = better quality, slower
    tts_speed: float = 1.05
    tts_threads: int = 4  # on hybrid P/E-core CPUs, 2-4 threads is usually fastest

    host: str = "127.0.0.1"
    port: int = 8000

    @property
    def models_dir(self) -> Path:
        return ROOT / "models"


settings = Settings()
