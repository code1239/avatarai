"""One WebSocket conversation: audio/text in -> transcript, text deltas, emotion, tool use and audio out."""

import asyncio
import json
import logging
import struct
import time

from fastapi import WebSocket

from .config import NOTION_PROMPT, settings
from .cost import estimate_tokens, price
from .llm import LLM
from .notion import Notion
from .stt import STT
from .tts import TTS

log = logging.getLogger("session")

HISTORY_TOOL_CHARS = 400  # how much of each tool result stays in the chat history


class Session:
    def __init__(self, ws: WebSocket, stt: STT, tts: TTS, llm: LLM, notion: Notion) -> None:
        self.ws, self.stt, self.tts, self.llm, self.notion = ws, stt, tts, llm, notion
        self.history: list[dict] = []
        self.voice = settings.tts_voice
        self.turn_id = 0
        self.task: asyncio.Task | None = None
        self._send_lock = asyncio.Lock()

    async def send_json(self, **msg) -> None:
        async with self._send_lock:
            await self.ws.send_text(json.dumps(msg, ensure_ascii=False))

    async def send_audio(self, turn: int, seq: int, wav: bytes) -> None:
        # 8-byte header: turn id + sentence index, then a complete WAV file
        async with self._send_lock:
            await self.ws.send_bytes(struct.pack("<II", turn, seq) + wav)

    async def run(self) -> None:
        await self.send_json(
            type="ready",
            voices=self.tts.voices,
            voice=self.voice,
            stt_device=self.stt.device,
            model=settings.openai_model,
            local=settings.is_local,
        )
        await self.send_json(**self.notion.status())
        unsubscribe = self.notion.subscribe(lambda m: self.send_json(**m))
        try:
            while True:
                msg = await self.ws.receive()
                if msg["type"] == "websocket.disconnect":
                    break
                if msg.get("bytes") is not None:
                    self.start_turn(audio=msg["bytes"])
                elif msg.get("text") is not None:
                    data = json.loads(msg["text"])
                    kind = data.get("type")
                    if kind == "text" and data.get("text", "").strip():
                        self.start_turn(text=data["text"].strip())
                    elif kind == "interrupt":
                        await self.cancel()
                    elif kind == "config":
                        if data.get("voice") in self.tts.voices:
                            self.voice = data["voice"]
                    elif kind == "reset":
                        await self.cancel()
                        self.history.clear()
        finally:
            unsubscribe()
            await self.cancel()

    async def cancel(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
        self.task = None

    def _trim_history(self) -> None:
        """Keep the most recent messages, always starting at a user message (never in the middle of a
        tool call / tool result pair)."""
        del self.history[: max(0, len(self.history) - settings.history_turns * 3)]
        while self.history and self.history[0]["role"] != "user":
            self.history.pop(0)

    def start_turn(self, audio: bytes | None = None, text: str | None = None) -> None:
        async def runner():
            await self.cancel()
            self.turn_id += 1
            self.task = asyncio.current_task()
            await self.turn(self.turn_id, audio, text)

        asyncio.create_task(runner())

    async def turn(self, turn: int, audio: bytes | None, text: str | None) -> None:
        t0 = time.perf_counter()
        timings: dict[str, int] = {}

        def mark(name: str) -> None:
            timings.setdefault(name, round((time.perf_counter() - t0) * 1000))

        if audio is not None:
            text = await asyncio.to_thread(self.stt.transcribe, audio)
            mark("stt")
            if not text:
                await self.send_json(type="empty", turn=turn)
                return
        await self.send_json(type="transcript", turn=turn, text=text)

        self.history.append({"role": "user", "content": text})
        self._trim_history()
        turn_msgs: list[dict] = []  # tool calls of this turn, added to the history when it ends
        reply = ""
        sentences: asyncio.Queue[str | None] = asyncio.Queue()

        async def speaker():
            seq = 0
            while (s := await sentences.get()) is not None:
                wav = await asyncio.to_thread(self.tts.synthesize, s, self.voice)
                if wav:
                    mark("first_audio")
                    await self.send_audio(turn, seq, wav)
                    seq += 1

        system = settings.system_prompt + (NOTION_PROMPT if self.notion.connected else "")
        # tool calls and their results live only inside this turn; history keeps the spoken text
        messages: list[dict] = [{"role": "system", "content": system}, *self.history]
        speak_task = asyncio.create_task(speaker())
        billed = True  # whether the API's usage for the current LLM call was reported
        used_tools = False
        try:
            await self.send_json(type="start", turn=turn)
            for round_no in range(settings.max_tool_rounds + 1):
                use_tools = self.notion.connected and round_no < settings.max_tool_rounds
                tools = self.notion.openai_tools() if use_tools else None
                prompt_chars = sum(len(json.dumps(m, ensure_ascii=False)) for m in messages) + len(json.dumps(tools or []))
                billed, round_text, calls = False, "", []
                try:
                    async for kind, value in self.llm.stream(messages, tools):
                        if kind == "usage":
                            billed = True
                            await self.send_json(turn=turn, **price(value["input"], value["cached"], value["output"]))
                        elif kind == "emotion":
                            await self.send_json(type="emotion", turn=turn, name=value)
                        elif kind == "delta":
                            mark("llm_first_token")
                            reply += value
                            round_text += value
                            await self.send_json(type="delta", turn=turn, text=value)
                        elif kind == "sentence":
                            mark("first_sentence")
                            await sentences.put(value)
                        elif kind == "tool_calls":
                            calls = value
                except asyncio.CancelledError:
                    if not billed:
                        # interrupted before usage was reported; the API still billed what it generated
                        est = price(estimate_tokens("x" * prompt_chars), 0, estimate_tokens(round_text), estimated=True)
                        try:
                            await self.send_json(turn=turn, **est)
                        except Exception:
                            pass
                    raise
                log.info("llm round %d: %d chars of text, %d tool call(s)", round_no, len(round_text), len(calls))
                if not calls:
                    break
                used_tools = True
                messages.append(
                    {
                        "role": "assistant",
                        "content": round_text or None,
                        "tool_calls": [
                            {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
                            for c in calls
                        ],
                    }
                )
                round_tool_msgs: list[dict] = []
                for c in calls:
                    await self.send_json(type="tool", turn=turn, name=c["name"])
                    t_tool = time.perf_counter()
                    result = await self.notion.call(c["name"], c["arguments"])
                    # short results (errors, confirmations) are logged in full; long ones are page content
                    preview = result[:300] if len(result) < 400 else ""
                    log.info("tool %s(%s) -> %d chars in %.1fs %s", c["name"], c["arguments"][:200], len(result), time.perf_counter() - t_tool, preview)
                    messages.append({"role": "tool", "tool_call_id": c["id"], "content": result})
                    round_tool_msgs.append({"role": "tool", "tool_call_id": c["id"], "content": result[:HISTORY_TOOL_CHARS]})
                # remembered only once every call of the round has an answer (the API rejects dangling calls)
                turn_msgs.append({"role": "assistant", "content": None, "tool_calls": messages[-len(calls) - 1]["tool_calls"]})
                turn_msgs.extend(round_tool_msgs)
                if round_text and not round_text.endswith((" ", "\n")):
                    reply += " "
            if used_tools and not reply.strip():
                # the model finished its tool work without saying anything: don't leave the user in silence
                fallback = "Tamamdır, işlem bitti."
                log.warning("model gave no spoken reply after tool use; using fallback")
                reply += fallback
                await self.send_json(type="delta", turn=turn, text=fallback)
                await sentences.put(fallback)
            mark("llm_done")
            await sentences.put(None)
            await speak_task
            mark("total")
            log.info("turn %d timings %s", turn, timings)
            await self.send_json(type="done", turn=turn, timings=timings)
        except asyncio.CancelledError:
            speak_task.cancel()
            if reply:
                reply += " …"
            raise
        except Exception as e:
            speak_task.cancel()
            log.exception("turn failed")
            await self.send_json(type="error", turn=turn, message=str(e))
        finally:
            # keep completed tool calls (with shortened results) so the model keeps seeing that it
            # does such work by calling tools, instead of imitating earlier "done!" replies
            self.history.extend(turn_msgs)
            if reply.strip():
                self.history.append({"role": "assistant", "content": reply.strip()})
            self._trim_history()
