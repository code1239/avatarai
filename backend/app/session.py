"""One WebSocket conversation: audio/text in -> transcript, text deltas, emotion and audio out."""

import asyncio
import json
import logging
import struct
import time

from fastapi import WebSocket

from .config import settings
from .cost import estimate_tokens, price
from .llm import LLM
from .stt import STT
from .tts import TTS

log = logging.getLogger("session")


class Session:
    def __init__(self, ws: WebSocket, stt: STT, tts: TTS, llm: LLM) -> None:
        self.ws, self.stt, self.tts, self.llm = ws, stt, tts, llm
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
        await self.send_json(type="ready", voices=self.tts.voices, voice=self.voice, stt_device=self.stt.device)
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
            await self.cancel()

    async def cancel(self) -> None:
        if self.task and not self.task.done():
            self.task.cancel()
            try:
                await self.task
            except (asyncio.CancelledError, Exception):
                pass
        self.task = None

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
        self.history[:] = self.history[-settings.history_turns * 2 :]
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

        speak_task = asyncio.create_task(speaker())
        prompt_chars = len(settings.system_prompt) + sum(len(m["content"]) for m in self.history)
        billed = False  # whether the API's real usage for this turn was reported
        llm_started = False
        try:
            await self.send_json(type="start", turn=turn)
            llm_started = True
            async for kind, value in self.llm.stream(self.history):
                if kind == "usage":
                    billed = True
                    await self.send_json(turn=turn, **price(value["input"], value["cached"], value["output"]))
                elif kind == "emotion":
                    await self.send_json(type="emotion", turn=turn, name=value)
                elif kind == "delta":
                    mark("llm_first_token")
                    reply += value
                    await self.send_json(type="delta", turn=turn, text=value)
                elif kind == "sentence":
                    mark("first_sentence")
                    await sentences.put(value)
            mark("llm_done")
            await sentences.put(None)
            await speak_task
            mark("total")
            log.info("turn %d timings %s", turn, timings)
            await self.send_json(type="done", turn=turn, timings=timings)
        except asyncio.CancelledError:
            speak_task.cancel()
            if llm_started and not billed:
                # interrupted before the API reported usage: OpenAI still bills what was generated
                est = price(estimate_tokens("x" * prompt_chars), 0, estimate_tokens(reply), estimated=True)
                try:
                    await self.send_json(turn=turn, **est)
                except Exception:
                    pass
            if reply:
                reply += " …"
            raise
        except Exception as e:
            speak_task.cancel()
            log.exception("turn failed")
            await self.send_json(type="error", turn=turn, message=str(e))
        finally:
            if reply.strip():
                self.history.append({"role": "assistant", "content": reply.strip()})
