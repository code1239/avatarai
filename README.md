# AvatarAI

A talking 3D avatar you can have a real-time voice conversation with in your browser, in Turkish.

You speak, the avatar listens, thinks and answers out loud while its lips move in sync with its voice and its face shows emotions. Everything can run on your own machine: speech recognition, speech synthesis, voice activity detection, the avatar and, by default, the language model (Gemma 4 via [Ollama](https://ollama.com)). You can switch the language model to OpenAI with two lines in `.env`.

Connect your Notion account with one click and the avatar can search, read, create and update your Notion pages by voice.

![AvatarAI introducing itself in dark mode, with the usage card in the corner](docs/screenshot-dark.png)

![AvatarAI reacting happily to good news in light mode](docs/screenshot-light.png)

<sub>Avatar: VRM sample model by pixiv Inc. (redistribution allowed, see [VRM Public License](https://vrm.dev/licenses/1.0/)).</sub>

## Features

- **Hands-free voice chat.** Voice activity detection runs in the browser, so you just start talking. No push-to-talk needed.
- **Fast responses.** The reply is streamed and spoken sentence by sentence, so the avatar starts talking before the full answer is generated.
- **Interruptible.** Talk over the avatar and it stops to listen ("barge-in").
- **Expressive 3D avatar.** Lip-sync driven by the audio, blinking, breathing and idle head motion, plus emotions (happy, sad, angry, surprised, relaxed) chosen by the language model.
- **Bring your own character.** Drag and drop any `.vrm` model onto the page. The last one is remembered.
- **10 voices.** Five female and five male voices, switchable from the UI.
- **Microphone picker.** Choose which input device to use.
- **Fully local by default.** Runs Gemma 4 12B through Ollama: no API key, no per-token cost, works offline. OpenAI is one setting away.
- **Notion integration.** One-click login through Notion's official MCP server (OAuth). The login is saved locally, so you connect once. The avatar can search, read, create and update pages.
- **Usage tracker per model.** Tokens used by each model, with the cost in Turkish lira for OpenAI models (live USD/TRY rate) and "₺0 · local" for local ones.
- **Privacy-friendly.** Your voice never leaves your computer. With the local model, nothing leaves it at all (except Notion requests, if you connect it).

## How it works

```
 Browser                                        Python server (FastAPI)
┌──────────────────────────┐   WebSocket    ┌─────────────────────────────────────┐
│ Microphone               │                │                                     │
│   └─ Silero VAD ─────────┼── speech WAV ─►│ faster-whisper (GPU)  → text        │
│                          │                │        │                            │
│                          │                │        ▼                            │
│                          │                │ LLM: Ollama (local) or OpenAI       │
│                          │                │   ⇄ Notion MCP tools (optional)     │
│                          │                │        │ split into sentences       │
│                          │                │        ▼                            │
│ VRM avatar + lip-sync ◄──┼── audio clips ─│ Supertonic TTS (CPU) per sentence   │
└──────────────────────────┘                └─────────────────────────────────────┘
```

| Part | Technology | Runs on | Size |
|---|---|---|---|
| Voice activity detection | Silero VAD v5 via [`@ricky0123/vad-web`](https://github.com/ricky0123/vad) | Browser | ~2 MB |
| Speech-to-text | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) `large-v3-turbo`, int8 | Local GPU (CPU fallback) | ~1.6 GB |
| Language model | [Gemma 4 12B QAT](https://ollama.com/library/gemma4) via Ollama (default), or OpenAI | Local GPU / cloud | ~7.2 GB |
| Notion | Official [Notion MCP server](https://developers.notion.com/docs/mcp), OAuth | Cloud (optional) | — |
| Text-to-speech | [Supertonic 3](https://github.com/supertone-inc/supertonic) | Local CPU | ~385 MB |
| Avatar | [three.js](https://threejs.org/) + [`@pixiv/three-vrm`](https://github.com/pixiv/three-vrm) | Browser | — |

On a 12 GB NVIDIA GPU, speech-to-text takes about 0.2 s, the local model's first token arrives in about 0.15–0.3 s and a short sentence is synthesized in about 0.35 s, so the avatar starts speaking roughly half a second after you stop talking. Gemma 4 (8 GB with a 16K context) and Whisper (1 GB) fit on the GPU together.

Gemma 4 12B QAT was chosen after comparing it with Qwen 3.5 9B on Turkish replies, emotion tags, tool calling and VRAM: both called tools correctly, Gemma's Turkish was more natural and it never leaked emoji or markdown into speech.

## Getting started

### Requirements

- Windows (the launcher is a PowerShell script; the code itself is cross-platform)
- Python 3.11+
- Node.js 20+
- An NVIDIA GPU with 12 GB VRAM is recommended for the local model. A system-wide CUDA install is **not** needed because the CUDA libraries come from pip.
- [Ollama](https://ollama.com) for the local model, **or** an [OpenAI API key](https://platform.openai.com/api-keys)

### Run

```powershell
git clone https://github.com/code1239/avatarai.git
cd avatarai
.\start.ps1
```

On the first run the script:

1. creates a Python virtual environment and installs `requirements.txt`,
2. creates a `.env` file from `.env.example` and opens it. The local model is the default; for OpenAI, switch to Option B and add your key. Then run `start.ps1` again,
3. builds the web UI,
4. starts Ollama and downloads the model if needed.

Then open http://localhost:8000. The speech models (~2 GB) are downloaded into `models/` on first start.

### Avatar model

Drop any `.vrm` file onto the page or use the **Model** button. You can create a free character with [VRoid Studio](https://vroid.com/en/studio) or download one from [VRoid Hub](https://hub.vroid.com/) (check each model's license).

To ship a default model, place it at `frontend/public/models/default.vrm` and rebuild.

### Manual setup (any OS)

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt   # Windows: .venv\Scripts\pip
cp .env.example .env                        # local model by default; or set OpenAI
ollama pull gemma4:12b-it-qat              # for the local model
cd frontend && npm install && npm run build && cd ..
.venv/bin/python -m uvicorn backend.app.main:app --port 8000
```

For frontend development, run the backend as above and `npm run dev` in `frontend/`. Vite (port 5173) proxies `/ws` and `/api` to port 8000.

## Configuration

All settings live in `.env` (see `.env.example`). `.env` is git-ignored, so your API key is never committed.

| Variable | Default | Description |
|---|---|---|
| `OPENAI_BASE_URL` | `http://127.0.0.1:11434/v1` | Ollama's OpenAI-compatible endpoint. Remove it to use OpenAI. Use `127.0.0.1`: on Windows `localhost` adds ~2 s per request |
| `OPENAI_API_KEY` | `ollama` | Any value for Ollama; your real key for OpenAI |
| `OPENAI_MODEL` | `gemma4:12b-it-qat` | Chat model (`gpt-4.1-mini` etc. for OpenAI) |
| `OPENAI_REASONING_EFFORT` | `none` | `none` turns off "thinking" for local models, which otherwise adds seconds per reply |
| `LLM_CONTEXT` / `OLLAMA_KEEP_ALIVE` | `16384` / `30m` | Local model context window and how long it stays loaded |
| `LLM_MAX_TOKENS` | `400` | Maximum reply length |
| `SYSTEM_PROMPT` | built-in | Avatar personality (default in `backend/app/config.py`) |
| `WHISPER_MODEL` | `large-v3-turbo` | Speech-to-text model |
| `WHISPER_DEVICE` / `WHISPER_COMPUTE` | `cuda` / `int8_float16` | Use `cpu` / `int8` without a GPU |
| `TTS_VOICE` | `F1` | Default voice: `F1`–`F5` female, `M1`–`M5` male |
| `TTS_STEPS` | `5` | Higher sounds better but is slower |
| `TTS_THREADS` | `4` | CPU threads for speech synthesis |
| `PRICE_INPUT_PER_M` / `PRICE_CACHED_PER_M` / `PRICE_OUTPUT_PER_M` | `0.40` / `0.10` / `1.60` | OpenAI USD per 1M tokens for the cost display. Local models always count as ₺0. |
| `USD_TRY` | `0` | USD→TRY rate; `0` fetches today's rate at startup |

## Tips

- **Echo.** With speakers, the avatar may hear itself and interrupt its own reply. Use headphones or turn off **Barge-in** ("Söz kesme") in the top bar.
- **Cost.** The whole conversation history is sent with every message, so longer chats cost more per message (on OpenAI) and are slower. **Reset** ("Sıfırla") clears the history.
- **Notion.** Click **Notion'a bağlan**, approve access in the browser tab that opens, and you are connected. The registration and refresh token are stored in `data/notion.json` (git-ignored), so the app reconnects by itself on the next start. Click the button again to disconnect and delete the saved login. The avatar gets four small tools (search, read, create page, append to page) instead of Notion's ~40 large ones, which keeps each request about 700 tokens instead of 6,000. It creates and edits pages without asking for confirmation, and new pages are private drafts.
- **VRAM.** The local model needs most of a 12 GB GPU. Games or other GPU apps running at the same time will slow it down.

## Project structure

```
backend/app/
  main.py      FastAPI app, WebSocket endpoint, serves the built UI
  session.py   one conversation: turns, cancellation, timings, cost
  stt.py       faster-whisper wrapper (GPU, CPU fallback)
  llm.py       OpenAI-compatible streaming (Ollama/OpenAI), tool calls, sentence splitting, emotion tags
  notion.py    Notion MCP client: OAuth login, saved tokens, reconnects, tool calls
  tts.py       Supertonic text-to-speech
  cost.py      token pricing and USD/TRY rate
  config.py    settings loaded from .env
frontend/src/
  main.ts      UI and app state
  avatar.ts    VRM loading, lip-sync, blinking, idle motion, emotions
  audio.ts     ordered audio playback and level analysis
  vad.ts       in-browser voice activity detection
  dropdown.ts  styled select menus
  ws.ts        WebSocket client
  store.ts     browser storage helpers
```

## License

The code is released under the MIT License. Third-party models and libraries keep their own licenses.
