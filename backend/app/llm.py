"""OpenAI streaming chat -> emotion tag + speakable sentences."""

import logging
import re
from collections.abc import AsyncIterator
from typing import Any

from openai import AsyncOpenAI

from .config import settings

log = logging.getLogger("llm")

EMOTIONS = {"neutral", "happy", "sad", "angry", "surprised", "relaxed"}
_TAG = re.compile(r"^\s*\[([a-zA-Z]+)\]\s*")
# sentence end: . ! ? … (optionally followed by a closing quote/paren) then whitespace
_SENT_END = re.compile(r"[.!?…]+[\"'”’)\]]?\s+|\n+")
_SOFT_BREAK = re.compile(r"[,;:]\s+")
SOFT_LIMIT = 140  # split long run-on sentences at a comma so TTS can start earlier


class SentenceSplitter:
    def __init__(self) -> None:
        self.buf = ""

    def feed(self, text: str) -> list[str]:
        self.buf += text
        out: list[str] = []
        while True:
            m = _SENT_END.search(self.buf)
            if m and m.end() >= 4:
                out.append(self.buf[: m.end()].strip())
                self.buf = self.buf[m.end() :]
                continue
            if len(self.buf) > SOFT_LIMIT:
                cuts = list(_SOFT_BREAK.finditer(self.buf))
                if cuts:
                    c = cuts[-1]
                    out.append(self.buf[: c.end()].strip())
                    self.buf = self.buf[c.end() :]
                    continue
            break
        return [s for s in out if s]

    def flush(self) -> list[str]:
        rest, self.buf = self.buf.strip(), ""
        return [rest] if rest else []


class LLM:
    def __init__(self) -> None:
        if not settings.openai_api_key:
            log.warning("OPENAI_API_KEY is empty - set it in .env")
        self.client = AsyncOpenAI(api_key=settings.openai_api_key or "missing", base_url=settings.openai_base_url)

    async def check(self) -> None:
        try:
            await self.client.models.retrieve(settings.openai_model)
            log.info("openai model %s ok", settings.openai_model)
        except Exception as e:
            log.error("OpenAI model check failed for %r: %s", settings.openai_model, e)

    async def stream(self, history: list[dict]) -> AsyncIterator[tuple[str, Any]]:
        """Yields ("emotion", name), ("delta", text), ("sentence", text) and ("usage", dict)."""
        kwargs: dict = {}
        if settings.openai_reasoning_effort:
            kwargs["reasoning_effort"] = settings.openai_reasoning_effort
        resp = await self.client.chat.completions.create(
            model=settings.openai_model,
            messages=[{"role": "system", "content": settings.system_prompt}, *history],
            stream=True,
            stream_options={"include_usage": True},
            max_completion_tokens=settings.llm_max_tokens,
            **kwargs,
        )
        splitter = SentenceSplitter()
        head, head_done = "", False
        try:
            async for chunk in resp:
                if getattr(chunk, "usage", None):
                    u = chunk.usage
                    details = getattr(u, "prompt_tokens_details", None)
                    cached = getattr(details, "cached_tokens", 0) or 0
                    yield "usage", {"input": u.prompt_tokens, "cached": cached, "output": u.completion_tokens}
                if not chunk.choices:
                    continue
                piece = chunk.choices[0].delta.content or ""
                if not piece:
                    continue
                if not head_done:
                    # hold back the first few chars until we know whether there is an [emotion] tag
                    head += piece
                    s = head.lstrip()
                    if not s or (s.startswith("[") and "]" not in s and len(s) < 14):
                        continue
                    head_done = True
                    m = _TAG.match(head)
                    if m:
                        name = m.group(1).lower()
                        if name in EMOTIONS:
                            yield "emotion", name
                        head = head[m.end() :]
                    piece, head = head, ""
                    if not piece:
                        continue
                yield "delta", piece
                for s in splitter.feed(piece):
                    yield "sentence", s
        finally:
            await resp.close()
        if not head_done and head:
            m = _TAG.match(head)
            piece = head[m.end() :] if m else head
            if piece:
                yield "delta", piece
                splitter.feed(piece)
        for s in splitter.flush():
            yield "sentence", s
