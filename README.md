# AvatarAI

A talking 3D avatar you can have a real-time voice conversation with in your browser, in Turkish.

You speak, the avatar listens, thinks and answers out loud while its lips move in sync with its voice and its face shows emotions. The only part that runs in the cloud is the language model (OpenAI). Speech recognition, speech synthesis, voice activity detection and the avatar all run locally on your own machine.

![AvatarAI introducing itself in dark mode, with the OpenAI cost card in the corner](docs/screenshot-dark.png)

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
- **Cost tracker.** Shows the OpenAI tokens used and their cost in Turkish lira (live USD/TRY rate) for the last message, the session and all time.
- **Privacy-friendly.** Your voice never leaves your computer; only the transcribed text is sent to the language model.

## How it works

```
 Browser                                        Python server (FastAPI)
┌──────────────────────────┐   WebSocket    ┌─────────────────────────────────────┐
│ Microphone               │                │                                     │
│   └─ Silero VAD ─────────┼── speech WAV ─►│ faster-whisper (GPU)  → text        │
│                          │                │        │                            │
│                          │                │        ▼                            │
│                          │                │ OpenAI chat (streaming) ── cloud    │
│                          │                │        │ split into sentences       │
│                          │                │        ▼                            │
│ VRM avatar + lip-sync ◄──┼── audio clips ─│ Supertonic TTS (CPU) per sentence   │
└──────────────────────────┘                └─────────────────────────────────────┘
```

| Part | Technology | Runs on | Size |
|---|---|---|---|
| Voice activity detection | Silero VAD v5 via [`@ricky0123/vad-web`](https://github.com/ricky0123/vad) | Browser | ~2 MB |
| Speech-to-text | [faster-whisper](https://github.com/SYSTRAN/faster-whisper) `large-v3-turbo`, int8 | Local GPU (CPU fallback) | ~1.6 GB |
| Language model | OpenAI Chat Completions (default `gpt-4.1-mini`) | Cloud | — |
| Text-to-speech | [Supertonic 3](https://github.com/supertone-inc/supertonic) | Local CPU | ~385 MB |
| Avatar | [three.js](https://threejs.org/) + [`@pixiv/three-vrm`](https://github.com/pixiv/three-vrm) | Browser | — |

On a mid-range NVIDIA GPU, speech-to-text takes about 0.2 s and a short sentence is synthesized in about 0.35 s. Most of the remaining delay is the language model's first token.

## Getting started

### Requirements

- Windows (the launcher is a PowerShell script; the code itself is cross-platform)
- Python 3.11+
- Node.js 20+
- An NVIDIA GPU is recommended. A system-wide CUDA install is **not** needed because the CUDA libraries come from pip. Without a GPU, speech-to-text falls back to the CPU.
- An [OpenAI API key](https://platform.openai.com/api-keys)

### Run

```powershell
git clone https://github.com/code1239/avatarai.git
cd avatarai
.\start.ps1
```

On the first run the script:

1. creates a Python virtual environment and installs `requirements.txt`,
2. creates a `.env` file from `.env.example` and opens it. Put your `OPENAI_API_KEY` in it and run `start.ps1` again,
3. builds the web UI.

Then open http://localhost:8000. The speech models (~2 GB) are downloaded into `models/` on first start.

### Avatar model

Drop any `.vrm` file onto the page or use the **Model** button. You can create a free character with [VRoid Studio](https://vroid.com/en/studio) or download one from [VRoid Hub](https://hub.vroid.com/) (check each model's license).

To ship a default model, place it at `frontend/public/models/default.vrm` and rebuild.

### Manual setup (any OS)

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt   # Windows: .venv\Scripts\pip
cp .env.example .env                        # then add your OPENAI_API_KEY
cd frontend && npm install && npm run build && cd ..
.venv/bin/python -m uvicorn backend.app.main:app --port 8000
```

For frontend development, run the backend as above and `npm run dev` in `frontend/`. Vite (port 5173) proxies `/ws` and `/api` to port 8000.

## Configuration

All settings live in `.env` (see `.env.example`). `.env` is git-ignored, so your API key is never committed.

| Variable | Default | Description |
|---|---|---|
| `OPENAI_API_KEY` | — | Your OpenAI key (required) |
| `OPENAI_MODEL` | `gpt-4.1-mini` | Chat model. A small, fast model works best for voice. |
| `OPENAI_REASONING_EFFORT` | — | For reasoning models, e.g. `minimal`, to reduce latency |
| `LLM_MAX_TOKENS` | `400` | Maximum reply length |
| `SYSTEM_PROMPT` | built-in | Avatar personality (default in `backend/app/config.py`) |
| `WHISPER_MODEL` | `large-v3-turbo` | Speech-to-text model |
| `WHISPER_DEVICE` / `WHISPER_COMPUTE` | `cuda` / `int8_float16` | Use `cpu` / `int8` without a GPU |
| `TTS_VOICE` | `F1` | Default voice: `F1`–`F5` female, `M1`–`M5` male |
| `TTS_STEPS` | `5` | Higher sounds better but is slower |
| `TTS_THREADS` | `4` | CPU threads for speech synthesis |
| `PRICE_INPUT_PER_M` / `PRICE_CACHED_PER_M` / `PRICE_OUTPUT_PER_M` | `0.40` / `0.10` / `1.60` | USD per 1M tokens, used for the cost display. Update these if you change the model. |
| `USD_TRY` | `0` | USD→TRY rate; `0` fetches today's rate at startup |

## Tips

- **Echo.** With speakers, the avatar may hear itself and interrupt its own reply. Use headphones or turn off **Barge-in** ("Söz kesme") in the top bar.
- **Cost.** The whole conversation history is sent with every message, so longer chats cost more per message. **Reset** ("Sıfırla") clears the history.

## Project structure

```
backend/app/
  main.py      FastAPI app, WebSocket endpoint, serves the built UI
  session.py   one conversation: turns, cancellation, timings, cost
  stt.py       faster-whisper wrapper (GPU, CPU fallback)
  llm.py       OpenAI streaming, sentence splitting, emotion tags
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
