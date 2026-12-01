import asyncio
import logging
from contextlib import asynccontextmanager

from . import cuda_dlls

cuda_dlls.register()

from fastapi import FastAPI, WebSocket  # noqa: E402
from fastapi.responses import HTMLResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from . import cost  # noqa: E402
from .config import ROOT, settings  # noqa: E402
from .llm import LLM  # noqa: E402
from .session import Session  # noqa: E402
from .stt import STT  # noqa: E402
from .tts import TTS  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
log = logging.getLogger("avatarai")

state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    stt, tts = await asyncio.gather(asyncio.to_thread(STT), asyncio.to_thread(TTS))
    llm = LLM()
    await asyncio.gather(llm.check(), asyncio.to_thread(cost.load_rate))
    state.update(stt=stt, tts=tts, llm=llm)
    log.info("ready -> http://%s:%d", settings.host, settings.port)
    yield


app = FastAPI(title="AvatarAI", lifespan=lifespan)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    await Session(ws, state["stt"], state["tts"], state["llm"]).run()


@app.get("/api/health")
async def health():
    return {"ok": True, "stt_device": state["stt"].device, "voices": state["tts"].voices, "model": settings.openai_model}


dist = ROOT / "frontend" / "dist"
if dist.exists():
    app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
else:

    @app.get("/")
    async def no_frontend():
        return HTMLResponse("<p>Frontend not built. Run <code>npm run build</code> in <code>frontend/</code>.</p>")
