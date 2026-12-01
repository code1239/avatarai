import type { MicVAD } from "@ricky0123/vad-web";
import { Avatar, type Emotion, type Mood } from "./avatar";
import { Player, encodeWav } from "./audio";
import { Link, type ServerMsg } from "./ws";
import { createVad } from "./vad";
import { loadVrm, saveVrm, pref, setPref } from "./store";
import { enhanceSelect } from "./dropdown";

const $ = <T extends HTMLElement>(id: string) => document.getElementById(id) as T;
const ui = {
  canvas: $<HTMLCanvasElement>("scene"),
  dot: $("dot"),
  status: $("status"),
  voice: $<HTMLSelectElement>("voice"),
  micSelect: $<HTMLSelectElement>("micSelect"),
  barge: $<HTMLInputElement>("barge"),
  load: $("load"),
  pick: $("pick"),
  reset: $("reset"),
  file: $<HTMLInputElement>("file"),
  empty: $("empty"),
  userSub: $("userSub"),
  botSub: $("botSub"),
  timings: $("timings"),
  toast: $("toast"),
  mic: $("mic"),
  text: $<HTMLInputElement>("text"),
  send: $("send"),
};

const svg = (d: string) =>
  `<svg viewBox="0 0 24 24" width="15" height="15" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">${d}</svg>`;
enhanceSelect(ui.micSelect, svg('<rect x="9" y="2" width="6" height="12" rx="3"/><path d="M5 10a7 7 0 0 0 14 0M12 17v5"/>'));
enhanceSelect(ui.voice, svg('<path d="M11 5 6 9H2v6h4l5 4V5zM15.5 8.5a5 5 0 0 1 0 7M19 5a10 10 0 0 1 0 14"/>'));

const avatar = new Avatar(ui.canvas);
const link = new Link();
let player: Player | null = null;
let vad: MicVAD | null = null;
let micOn = false;
let connected = false;
let phase: Mood = "idle";
let currentTurn = 0; // newest turn the server announced
let minTurn = 0; // drop audio/text from turns older than this (after an interrupt)
let botText = "";
let neutralTimer = 0;

// ---------- status ----------
function setPhase(p: Mood) {
  phase = p;
  avatar.mood = p;
  const labels: Record<Mood, string> = {
    idle: micOn ? "Dinliyorum" : "Hazır",
    listening: "Seni duyuyorum…",
    thinking: "Düşünüyor…",
    speaking: "Konuşuyor",
  };
  ui.status.textContent = connected ? labels[p] : "Bağlantı yok";
  ui.dot.className = "dot " + (!connected ? "" : p === "listening" ? "live" : p === "idle" ? "ok" : "busy");
}

let toastTimer = 0;
function toast(msg: string) {
  ui.toast.textContent = msg;
  ui.toast.style.display = "block";
  clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => (ui.toast.style.display = "none"), 6000);
}

function ensurePlayer(): Player {
  if (!player) {
    player = new Player();
    avatar.getMouth = () => player!.analyse();
    player.onSpeakingChange = (s) => {
      if (s) setPhase("speaking");
      else if (phase === "speaking") {
        setPhase("idle");
        clearTimeout(neutralTimer);
        neutralTimer = window.setTimeout(() => avatar.setEmotion("neutral"), 2500);
      }
    };
  }
  player.resume();
  return player;
}

function interrupt() {
  player?.stop();
  link.send({ type: "interrupt" });
  minTurn = currentTurn + 1;
}

// ---------- server ----------
link.onStatus = (open) => {
  connected = open;
  setPhase(open ? "idle" : phase);
  if (open) link.send({ type: "config", voice: ui.voice.value || pref("voice", "F1") });
};

// ---------- OpenAI cost card ----------
type Tally = { tokens: number; try: number; usd: number };
const session: Tally = { tokens: 0, try: 0, usd: 0 };
let allTime: Tally = pref("cost", { tokens: 0, try: 0, usd: 0 });
const fmtTok = (n: number) => n.toLocaleString("tr-TR");
const fmtTry = (v: number) =>
  "₺" + v.toLocaleString("tr-TR", { minimumFractionDigits: v < 1 ? 4 : 2, maximumFractionDigits: v < 1 ? 4 : 2 });
const fmtUsd = (v: number) => "$" + v.toLocaleString("en-US", { maximumFractionDigits: 5 });

function renderCost() {
  $("sessTry").textContent = fmtTry(session.try);
  $("sessTok").textContent = fmtTok(session.tokens);
  $("sessTry").title = fmtUsd(session.usd);
  $("allTok").textContent = fmtTok(allTime.tokens);
  $("allTry").textContent = fmtTry(allTime.try);
  $("allTry").title = fmtUsd(allTime.usd);
}

function addUsage(u: Extract<ServerMsg, { type: "usage" }>) {
  const tokens = u.input + u.output;
  for (const t of [session, allTime]) {
    t.tokens += tokens;
    t.try += u.try;
    t.usd += u.usd;
  }
  setPref("cost", allTime);
  const approx = u.estimated ? "~" : "";
  $("lastTok").textContent = `${approx}${fmtTok(tokens)} tk`;
  $("lastTok").title = `giriş ${fmtTok(u.input)} (önbellek ${fmtTok(u.cached)}) · çıkış ${fmtTok(u.output)}${u.estimated ? " · yarıda kesildi, tahmini" : ""}`;
  $("lastTry").textContent = approx + fmtTry(u.try);
  $("lastTry").title = fmtUsd(u.usd);
  $("lastTry").classList.toggle("est", u.estimated);
  $("costModel").textContent = u.model;
  $("costModel").title = `1 USD = ${u.usd_try.toFixed(2)} TL (${u.rate_source === "live" ? "bugünkü kur" : "sabit kur"})`;
  renderCost();
}

$("costReset").onclick = () => {
  allTime = { tokens: 0, try: 0, usd: 0 };
  setPref("cost", allTime);
  renderCost();
};
renderCost();

link.onMessage = (m) => {
  if (m.type === "usage") return addUsage(m); // billed even if the turn was interrupted
  if ("turn" in m && m.turn < minTurn) return;
  switch (m.type) {
    case "ready": {
      ui.voice.innerHTML = m.voices.map((v) => `<option value="${v}">${v.startsWith("F") ? "Kadın" : "Erkek"} ${v.slice(1)}</option>`).join("");
      const saved = pref("voice", m.voice);
      ui.voice.value = m.voices.includes(saved) ? saved : m.voice;
      link.send({ type: "config", voice: ui.voice.value });
      break;
    }
    case "transcript":
      if (m.turn > currentTurn) player?.stop();
      currentTurn = m.turn;
      ui.userSub.textContent = m.text;
      botText = "";
      ui.botSub.textContent = "";
      setPhase("thinking");
      break;
    case "emotion":
      clearTimeout(neutralTimer);
      avatar.setEmotion(m.name as Emotion);
      break;
    case "delta":
      botText += m.text;
      ui.botSub.textContent = botText.trim();
      break;
    case "done":
      ui.timings.textContent =
        `ilk ses ${m.timings.first_audio ?? "—"} ms · LLM ilk token ${m.timings.llm_first_token ?? "—"} ms` +
        (m.timings.stt ? ` · STT ${m.timings.stt} ms` : "");
      if (!player?.speaking) setPhase("idle");
      break;
    case "empty":
      if (phase !== "speaking") setPhase("idle");
      ui.userSub.textContent = "";
      break;
    case "error":
      toast("Hata: " + m.message);
      setPhase("idle");
      break;
  }
};

link.onAudio = (turn, _seq, wav) => {
  if (turn < minTurn) return;
  ensurePlayer().enqueue(wav);
};

link.connect();

// ---------- input ----------
function sendText() {
  const text = ui.text.value.trim();
  if (!text || !connected) return;
  ensurePlayer();
  if (player?.speaking || phase === "thinking") interrupt();
  link.send({ type: "text", text });
  ui.text.value = "";
  setPhase("thinking");
}
ui.send.onclick = sendText;
ui.text.onkeydown = (e) => {
  if (e.key === "Enter") sendText();
};

async function toggleMic() {
  ensurePlayer();
  if (!vad) {
    ui.mic.setAttribute("disabled", "");
    try {
      vad = await createVad(
        {
        onSpeechStart: () => {
          const busy = player?.speaking || phase === "thinking";
          if (busy && !ui.barge.checked) return;
          if (busy) interrupt();
          setPhase("listening");
        },
        onSpeechEnd: (audio) => {
          if (player?.speaking && !ui.barge.checked) return;
          link.sendAudio(encodeWav(audio, 16000));
          ui.userSub.textContent = "…";
          setPhase("thinking");
        },
        onMisfire: () => {
          if (phase === "listening") setPhase("idle");
        },
        },
        ui.micSelect.value || undefined,
      );
    } catch (e) {
      toast("Mikrofon açılamadı: " + (e as Error).message);
      return;
    } finally {
      ui.mic.removeAttribute("disabled");
    }
  }
  try {
    if (!micOn) await vad.start();
    else await vad.pause();
    micOn = !micOn;
    if (micOn) void refreshMics(); // device names become visible after permission
  } catch (e) {
    micOn = false;
    void vad.destroy().catch(() => {});
    vad = null;
    const denied = (e as Error).name === "NotAllowedError";
    toast(denied ? "Mikrofon izni verilmedi. Tarayıcının adres çubuğundan izin ver." : "Mikrofon açılamadı: " + (e as Error).message);
  }
  ui.mic.classList.toggle("on", micOn);
  setPhase(phase === "listening" ? "idle" : phase);
}
ui.mic.onclick = () => void toggleMic();

// ---------- microphone picker ----------
async function refreshMics() {
  let devices: MediaDeviceInfo[] = [];
  try {
    devices = (await navigator.mediaDevices.enumerateDevices()).filter(
      (d) => d.kind === "audioinput" && d.deviceId !== "default" && d.deviceId !== "communications",
    );
  } catch {
    return;
  }
  const wanted = pref("mic", "");
  const opts = [`<option value="">Varsayılan mikrofon</option>`];
  devices.forEach((d, i) => {
    const label = (d.label || `Mikrofon ${i + 1}`).replace(/[<>&"]/g, "");
    opts.push(`<option value="${d.deviceId}">${label}</option>`);
  });
  ui.micSelect.innerHTML = opts.join("");
  ui.micSelect.value = devices.some((d) => d.deviceId === wanted) ? wanted : "";
}

ui.micSelect.onchange = async () => {
  setPref("mic", ui.micSelect.value);
  if (!vad) return;
  // rebuild the VAD on the new device; keep listening if it was on
  const wasOn = micOn;
  micOn = false;
  ui.mic.classList.remove("on");
  await vad.destroy().catch(() => {});
  vad = null;
  if (wasOn) await toggleMic();
};

// Device names are hidden until the page has mic permission: ask once when the picker is opened.
let askedForLabels = false;
ui.micSelect.addEventListener("pointerdown", async () => {
  const unnamed = [...ui.micSelect.options].some((o) => o.value && o.text.startsWith("Mikrofon "));
  if (!unnamed || askedForLabels) return;
  askedForLabels = true;
  try {
    const s = await navigator.mediaDevices.getUserMedia({ audio: true });
    s.getTracks().forEach((t) => t.stop());
    await refreshMics();
  } catch {
    toast("Mikrofon adlarını görmek için mikrofon izni gerekiyor.");
  }
});

navigator.mediaDevices?.addEventListener("devicechange", () => void refreshMics());
void refreshMics();

ui.voice.onchange = () => {
  setPref("voice", ui.voice.value);
  link.send({ type: "config", voice: ui.voice.value });
};
ui.barge.checked = pref("barge", true);
ui.barge.onchange = () => setPref("barge", ui.barge.checked);
ui.reset.onclick = () => {
  interrupt();
  link.send({ type: "reset" });
  ui.userSub.textContent = ui.botSub.textContent = "";
  avatar.setEmotion("neutral");
  setPhase("idle");
};

// ---------- VRM loading ----------
async function useVrm(buf: ArrayBuffer, persist: boolean) {
  try {
    await avatar.load(buf);
    ui.empty.style.display = "none";
    if (persist) await saveVrm(buf);
  } catch (e) {
    toast("Model yüklenemedi: " + (e as Error).message);
  }
}
const openPicker = () => ui.file.click();
ui.load.onclick = openPicker;
ui.pick.onclick = openPicker;
ui.file.onchange = async () => {
  const f = ui.file.files?.[0];
  if (f) await useVrm(await f.arrayBuffer(), true);
  ui.file.value = "";
};
window.addEventListener("dragover", (e) => {
  e.preventDefault();
  document.body.classList.add("dragging");
});
window.addEventListener("dragleave", () => document.body.classList.remove("dragging"));
window.addEventListener("drop", async (e) => {
  e.preventDefault();
  document.body.classList.remove("dragging");
  const f = e.dataTransfer?.files?.[0];
  if (f && f.name.toLowerCase().endsWith(".vrm")) await useVrm(await f.arrayBuffer(), true);
  else if (f) toast("Lütfen .vrm uzantılı bir dosya bırak.");
});

(async () => {
  const saved = await loadVrm();
  if (saved) return useVrm(saved, false);
  // optional bundled model: put any .vrm at frontend/public/models/default.vrm
  const r = await fetch("/models/default.vrm").catch(() => null);
  if (r?.ok && !(r.headers.get("content-type") ?? "").includes("text/html")) return useVrm(await r.arrayBuffer(), false);
})();

setPhase("idle");
