# AvatarAI

Tarayıcıda Türkçe sesli sohbet edebileceğin bir 3D VRM avatar. Bulutta yalnızca LLM çalışır (OpenAI). Konuşma tanıma, ses sentezi, VAD ve avatar tamamen kendi bilgisayarında çalışır.

```
Tarayıcı: mikrofon → Silero VAD → 16 kHz WAV ──WebSocket──► FastAPI
                                                    ├─ faster-whisper large-v3-turbo (GPU)  → metin
                                                    ├─ OpenAI (stream)                       → cümle cümle
          VRM avatar + dudak senkronu ◄── WAV ──────┴─ Supertonic 3 TTS (CPU, Türkçe)
```

| Parça | Model | Nerede | Boyut |
|---|---|---|---|
| VAD | Silero v5 (`@ricky0123/vad-web`) | Tarayıcı | ~2 MB |
| STT | faster-whisper `large-v3-turbo` int8 | GPU (CUDA) | 1.6 GB disk, ~1 GB VRAM |
| LLM | OpenAI (`OPENAI_MODEL`) | Bulut | — |
| TTS | Supertonic 3, 10 ses (F1–F5, M1–M5) | CPU | ~385 MB |
| Avatar | three.js + `@pixiv/three-vrm` | Tarayıcı | — |

Bu makinede ölçülen süreler (RTX 5070, i7-12700F):
- STT: ~0.2 sn
- TTS: kısa cümle ~0.35 sn
- Toplam ilk ses gecikmesi: konuşman bittikten sonra ~0.8 sn (VAD sessizlik payı hariç) + LLM'in ilk cümleyi üretme süresi

## Kurulum ve çalıştırma

Gerekenler: Python 3.11+, Node 20+ ve NVIDIA sürücüsü. Sistem genelinde CUDA kurulumu gerekmez; cuBLAS ve cuDNN pip ile gelir.

```powershell
.\start.ps1
```

İlk çalıştırmada betik şunları yapar:
1. `.venv` ortamını kurar.
2. `.env` dosyasını oluşturur. Buraya `OPENAI_API_KEY` değerini yazıp betiği tekrar çalıştır.
3. Arayüzü derler.

Ardından http://localhost:8000 açılır. Modeller ilk açılışta `models/` klasörüne iner (~2 GB).

### Avatar modeli
Herhangi bir `.vrm` dosyasını pencereye sürükle bırak ya da **Model** düğmesini kullan. Son yüklenen model tarayıcıda hatırlanır.
- Kendi karakterini [VRoid Studio](https://vroid.com/en/studio) ile ücretsiz yapabilirsin.
- Hazır karakterleri [VRoid Hub](https://hub.vroid.com/)'dan indirebilirsin.

Varsayılan model istiyorsan bir `.vrm` dosyasını `frontend/public/models/default.vrm` yoluna koy ve `npm run build` çalıştır.

### Geliştirme
```powershell
.\.venv\Scripts\python -m uvicorn backend.app.main:app --port 8000 --reload
```
```powershell
cd frontend; npm run dev
```
Vite (5173), `/ws` ve `/api` isteklerini 8000 portuna yönlendirir.

## Ayarlar (`.env`)
- `OPENAI_MODEL`: Hızlı bir "mini" model önerilir. Akıl yürüten (reasoning) modellerde `OPENAI_REASONING_EFFORT=minimal` ile gecikme azalır.
- `WHISPER_DEVICE=cpu` ve `WHISPER_COMPUTE=int8`: GPU yoksa bunları kullan. CUDA başarısız olursa uygulama zaten otomatik olarak CPU'ya geçer.
- `TTS_VOICE`: Varsayılan ses. Arayüzden de değiştirilebilir.
- `TTS_STEPS`: Ses kalitesi ile hız arasındaki denge (5 iyi bir değer).
- `TTS_THREADS`: Hibrit Intel işlemcilerde 2–4 en hızlı sonucu verir.
- `SYSTEM_PROMPT`: Avatarın kişiliği. Varsayılan metin `backend/app/config.py` içinde.

## Kullanım ipuçları
- **Söz kesme** açıkken avatar konuşurken araya girersen avatar susar ve seni dinler. Hoparlör kullanıyorsan yankı yüzünden avatar kendi sözünü kesebilir. Bu durumda kulaklık kullan ya da bu ayarı kapat.
- Avatar, LLM'in seçtiği duyguya göre yüz ifadesi takınır (mutlu, üzgün, kızgın, şaşkın, rahat).
- Sağ alttaki sayılar her turun gecikme dökümünü (ms) gösterir.

## Klasörler
```
backend/app/   main.py (FastAPI + /ws), session.py (tur yönetimi), stt.py, llm.py, tts.py, config.py
frontend/src/  main.ts (arayüz), avatar.ts (VRM + lipsync), audio.ts (oynatma), vad.ts, ws.ts, store.ts
```
