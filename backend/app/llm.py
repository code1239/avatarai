"""Streaming chat (OpenAI or local Ollama) -> emotion tag, speakable sentences, tool calls."""

import logging
import re
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx2 as httpx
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
    """OpenAI-compatible chat client. Works with OpenAI or a local Ollama server."""

    def __init__(self) -> None:
        if not settings.openai_api_key and not settings.is_local:
            log.warning("OPENAI_API_KEY is empty - set it in .env")
        self.client = AsyncOpenAI(api_key=settings.openai_api_key or "local", base_url=settings.openai_base_url)
        # name sent to the API; for Ollama this becomes an alias with a bigger context window
        self.model = settings.openai_model

    async def prepare(self) -> None:
        if settings.is_local:
            await self._prepare_ollama()
            return
        try:
            await self.client.models.retrieve(settings.openai_model)
            log.info("openai model %s ok", settings.openai_model)
        except Exception as e:
            log.error("OpenAI model check failed for %r: %s", settings.openai_model, e)

    async def _prepare_ollama(self) -> None:
        """Ollama ignores num_ctx on its OpenAI endpoint, so create a lightweight alias of the
        model with a larger context (shares the same weights, no extra disk), then warm it up."""
        root = settings.openai_base_url.rstrip("/").removesuffix("/v1")
        alias = "avatarai-" + re.sub(r"[^a-z0-9._-]+", "-", settings.openai_model.lower()) + f":ctx{settings.llm_context}"
        try:
            async with httpx.AsyncClient(timeout=120) as http:
                r = await http.post(
                    f"{root}/api/create",
                    json={"model": alias, "from": settings.openai_model, "parameters": {"num_ctx": settings.llm_context}, "stream": False},
                )
                r.raise_for_status()
            self.model = alias
        except Exception as e:
            log.error("could not prepare Ollama model %r (is Ollama running?): %s", settings.openai_model, e)
            return
        try:
            t = time.perf_counter()
            await self.client.chat.completions.create(
                model=self.model, messages=[{"role": "user", "content": "Merhaba"}], max_completion_tokens=1, extra_body=self._extra()
            )
            log.info("ollama model %s ok (ctx %d, warm-up %.1fs)", settings.openai_model, settings.llm_context, time.perf_counter() - t)
        except Exception as e:
            log.error("Ollama warm-up failed for %r: %s", self.model, e)

    def _extra(self) -> dict:
        extra: dict = {}
        if settings.openai_reasoning_effort:
            extra["reasoning_effort"] = settings.openai_reasoning_effort
        if settings.is_local:
            extra["keep_alive"] = settings.ollama_keep_alive
        return extra

    async def stream(self, messages: list[dict], tools: list[dict] | None = None) -> AsyncIterator[tuple[str, Any]]:
        """Yields ("emotion", name), ("delta", text), ("sentence", text), ("usage", dict) and,
        when the model wants to use tools, a final ("tool_calls", [{"id", "name", "arguments"}])."""
        resp = await self.client.chat.completions.create(
            model=self.model,
            messages=messages,
            stream=True,
            stream_options={"include_usage": True},
            max_completion_tokens=settings.llm_max_tokens,
            **({"tools": tools} if tools else {}),
            extra_body=self._extra(),
        )
        splitter = SentenceSplitter()
        head, head_done = "", False
        calls: dict[int, dict] = {}  # tool calls arrive in pieces, keyed by index
        try:
            async for chunk in resp:
                if getattr(chunk, "usage", None):
                    u = chunk.usage
                    details = getattr(u, "prompt_tokens_details", None)
                    cached = getattr(details, "cached_tokens", 0) or 0
                    yield "usage", {"input": u.prompt_tokens, "cached": cached, "output": u.completion_tokens}
                if not chunk.choices:
                    continue
                delta = chunk.choices[0].delta
                for tc in delta.tool_calls or []:
                    c = calls.setdefault(tc.index if tc.index is not None else len(calls), {"id": "", "name": "", "arguments": ""})
                    if tc.id:
                        c["id"] = tc.id
                    if tc.function and tc.function.name:
                        c["name"] += tc.function.name
                    if tc.function and tc.function.arguments:
                        c["arguments"] += tc.function.arguments
                piece = delta.content or ""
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
        if calls:
            out = []
            for i, c in sorted(calls.items()):
                if c["name"]:
                    out.append({"id": c["id"] or f"call_{i}", "name": c["name"], "arguments": c["arguments"] or "{}"})
            if out:
                yield "tool_calls", out
