import asyncio
import html
import logging
from contextlib import asynccontextmanager

from . import cuda_dlls

cuda_dlls.register()

from fastapi import FastAPI, Request, WebSocket  # noqa: E402
from fastapi.responses import HTMLResponse, JSONResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from . import cost  # noqa: E402
from .config import ROOT, settings  # noqa: E402
from .llm import LLM  # noqa: E402
from .notion import Notion  # noqa: E402
from .session import Session  # noqa: E402
from .stt import STT  # noqa: E402
from .tts import TTS  # noqa: E402

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s", datefmt="%H:%M:%S")
logging.getLogger("httpx2").setLevel(logging.WARNING)
log = logging.getLogger("avatarai")

state: dict = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    notion = Notion(redirect_uri=f"http://localhost:{settings.port}/api/notion/callback")
    llm = LLM()
    stt, tts, *_ = await asyncio.gather(
        asyncio.to_thread(STT), asyncio.to_thread(TTS), llm.prepare(), asyncio.to_thread(cost.load_rate)
    )
    await notion.start()
    state.update(stt=stt, tts=tts, llm=llm, notion=notion)
    log.info("ready -> http://localhost:%d (LLM: %s, %s)", settings.port, settings.openai_model, "local" if settings.is_local else "cloud")
    yield
    await notion.stop()


app = FastAPI(title="AvatarAI", lifespan=lifespan)


@app.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await ws.accept()
    await Session(ws, state["stt"], state["tts"], state["llm"], state["notion"]).run()


@app.get("/api/health")
async def health():
    return {
        "ok": True,
        "stt_device": state["stt"].device,
        "voices": state["tts"].voices,
        "model": settings.openai_model,
        "local": settings.is_local,
        "notion": state["notion"].status(),
    }


# ---------- Notion ----------
@app.get("/api/notion/status")
async def notion_status():
    return state["notion"].status()


@app.post("/api/notion/connect")
async def notion_connect():
    try:
        url = await state["notion"].connect()
    except Exception as e:
        return JSONResponse({"error": str(e)}, status_code=502)
    return {"url": url, **state["notion"].status()}


@app.get("/api/notion/callback")
async def notion_callback(request: Request):
    q = request.query_params
    code, error = q.get("code"), q.get("error_description") or q.get("error")
    if code and not error:
        if not state["notion"].deliver_code(code, q.get("state"), q.get("iss")):
            error = "bağlantı isteği zaman aşımına uğradı, uygulamada tekrar 'Notion'a bağlan'a bas"
    return HTMLResponse(_callback_page(code, error))


@app.post("/api/notion/disconnect")
async def notion_disconnect():
    await state["notion"].disconnect()
    return state["notion"].status()


def _callback_page(code: str | None, error: str | None) -> str:
    ok = code is not None and error is None
    title = "Notion bağlandı" if ok else "Notion bağlanamadı"
    body = "Bu sekmeyi kapatabilirsin, avatar artık Notion'u kullanabilir." if ok else f"Hata: {html.escape(error or 'kod gelmedi')}"
    return f"""<!doctype html><meta charset="utf-8"><title>{title}</title>
<style>body{{font:16px system-ui;display:grid;place-items:center;height:100vh;margin:0;background:#15162a;color:#ecedf7}}
div{{text-align:center}}h1{{font-size:22px}}</style>
<div><h1>{title}</h1><p>{body}</p></div><script>setTimeout(()=>window.close(),1500)</script>"""


dist = ROOT / "frontend" / "dist"
if dist.exists():
    app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
else:

    @app.get("/")
    async def no_frontend():
        return HTMLResponse("<p>Frontend not built. Run <code>npm run build</code> in <code>frontend/</code>.</p>")
