import { MicVAD } from "@ricky0123/vad-web";

export type VadHandlers = {
  onSpeechStart: () => void;
  onSpeechEnd: (audio: Float32Array) => void;
  onMisfire: () => void;
};

/** Silero VAD running fully in the browser (assets served from /vad). */
export async function createVad(h: VadHandlers, deviceId?: string): Promise<MicVAD> {
  const openMic = () =>
    navigator.mediaDevices.getUserMedia({
      audio: {
        ...(deviceId ? { deviceId: { exact: deviceId } } : {}),
        channelCount: 1,
        echoCancellation: true,
        noiseSuppression: true,
        autoGainControl: true,
      },
    });
  return MicVAD.new({
    model: "v5",
    baseAssetPath: "/vad/",
    onnxWASMBasePath: "/vad/",
    positiveSpeechThreshold: 0.6,
    negativeSpeechThreshold: 0.4,
    redemptionMs: 600, // silence needed before the turn ends
    preSpeechPadMs: 300,
    minSpeechMs: 250,
    startOnLoad: false,
    getStream: openMic,
    // pause() stops the tracks; the library's default resumeStream reopens the *default* mic,
    // which ignores the chosen device. Reopen the same device instead.
    resumeStream: openMic,
    onSpeechRealStart: h.onSpeechStart,
    onSpeechEnd: h.onSpeechEnd,
    onVADMisfire: h.onMisfire,
  });
}
