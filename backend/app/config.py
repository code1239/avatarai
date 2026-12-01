from pathlib import Path
from urllib.parse import urlparse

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

NOTION_PROMPT = """
Notion:
- Kullanıcının Notion çalışma alanına erişimin var: notion_search (ara), notion_read_page (oku), notion_create_page (yeni sayfa), notion_append_to_page (sayfanın sonuna ekle), notion_set_checkbox (yapılacaklar maddelerini işaretle veya işaretini kaldır), notion_edit_text (sayfadaki metni değiştir).
- Bir sayfayı değiştirmeden önce notion_search ile bul. Onay kutularında (yapıldı/yapılmadı) sayfayı okumana gerek yok, doğrudan notion_set_checkbox kullan.
- Sayfa oluşturma ve ekleme işlerini onay sormadan hemen yap. Başlığı kullanıcının söylediği gibi ver.
- Araç sonucunu kısaca, sesli okunacak şekilde özetle; sayfa kimliği, bağlantı veya uzun içerik okuma.
- ÖNEMLİ: Notion'da bir şey yaptığını söylemeden önce ilgili aracı mutlaka çağır. Aracı çağırmadan "işaretledim", "ekledim", "açtım" gibi şeyler söyleme; önceki cevapların da araç çağırarak verilmiştir.
- Araç hata verirse kısaca söyle ve bir kez daha dene."""


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", env_file_encoding="utf-8", extra="ignore")

    openai_api_key: str = ""
    openai_base_url: str | None = None
    openai_model: str = "gpt-4.1-mini"
    openai_reasoning_effort: str | None = None  # "none" turns thinking off (Ollama); "minimal"/"low" for OpenAI
    llm_max_tokens: int = 400
    # local (Ollama) only
    llm_context: int = 16384  # context window; Notion results need more than Ollama's 4K default
    ollama_keep_alive: str = "30m"  # keep the model in VRAM between turns
    # USD per 1M tokens for OPENAI_MODEL (defaults: gpt-4.1-mini, check https://openai.com/api/pricing)
    price_input_per_m: float = 0.40
    price_cached_per_m: float = 0.10
    price_output_per_m: float = 1.60
    # USD -> TRY. 0 = fetch today's rate at startup (falls back to usd_try_fallback)
    usd_try: float = 0.0
    usd_try_fallback: float = 50.0
    history_turns: int = 20
    system_prompt: str = DEFAULT_SYSTEM_PROMPT

    # Notion (official remote MCP server, OAuth); login is stored in data/notion.json
    notion_mcp_url: str = "https://mcp.notion.com/mcp"
    notion_result_chars: int = 12000  # cap tool output fed back to the LLM
    max_tool_rounds: int = 4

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

    @property
    def data_dir(self) -> Path:
        return ROOT / "data"

    @property
    def is_local(self) -> bool:
        """True when the LLM runs on this machine (e.g. Ollama), so it costs nothing."""
        host = urlparse(self.openai_base_url or "").hostname or ""
        return host in ("localhost", "127.0.0.1", "::1") or host.startswith("127.")


settings = Settings()
# On Windows "localhost" tries IPv6 first and adds ~2 s to every request to a server that
# only listens on IPv4 (Ollama does). Talk to 127.0.0.1 directly.
if settings.openai_base_url:
    settings.openai_base_url = settings.openai_base_url.replace("://localhost", "://127.0.0.1")
