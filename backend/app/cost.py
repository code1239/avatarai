"""OpenAI token usage -> USD / TRY."""

import json
import logging
import urllib.request

from .config import settings

log = logging.getLogger("cost")


class Rate:
    usd_try: float = settings.usd_try or settings.usd_try_fallback
    source: str = "env" if settings.usd_try else "fallback"


def load_rate() -> None:
    """Fetch today's USD/TRY once at startup (no key, no user data sent)."""
    if settings.usd_try:
        log.info("USD/TRY %.2f (from .env)", Rate.usd_try)
        return
    if settings.is_local:
        return  # local model costs nothing; stay offline
    try:
        with urllib.request.urlopen("https://open.er-api.com/v6/latest/USD", timeout=5) as r:
            Rate.usd_try = float(json.load(r)["rates"]["TRY"])
            Rate.source = "live"
        log.info("USD/TRY %.2f (live)", Rate.usd_try)
    except Exception as e:
        log.warning("USD/TRY fetch failed (%s); using fallback %.2f", e, Rate.usd_try)


def estimate_tokens(text: str) -> int:
    # rough estimate for Turkish text when the API did not report usage (interrupted turn)
    return max(1, round(len(text) / 3.2))


def price(input_tokens: int, cached_tokens: int, output_tokens: int, estimated: bool = False) -> dict:
    fresh = max(0, input_tokens - cached_tokens)
    usd = 0.0
    if not settings.is_local:  # a local model (Ollama) is free
        usd = (
            fresh * settings.price_input_per_m
            + cached_tokens * settings.price_cached_per_m
            + output_tokens * settings.price_output_per_m
        ) / 1_000_000
    return {
        "type": "usage",
        "model": settings.openai_model,
        "local": settings.is_local,
        "input": input_tokens,
        "cached": cached_tokens,
        "output": output_tokens,
        "usd": usd,
        "try": usd * Rate.usd_try,
        "usd_try": Rate.usd_try,
        "rate_source": Rate.source,
        "estimated": estimated,
    }
