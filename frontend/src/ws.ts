export type ServerMsg =
  | { type: "ready"; voices: string[]; voice: string; stt_device: string; model: string; local: boolean }
  | { type: "notion"; connected: boolean; error: string | null; tools: string[] }
  | { type: "tool"; turn: number; name: string }
  | { type: "transcript"; turn: number; text: string }
  | { type: "start"; turn: number }
  | { type: "emotion"; turn: number; name: string }
  | { type: "delta"; turn: number; text: string }
  | { type: "done"; turn: number; timings: Record<string, number> }
  | { type: "empty"; turn: number }
  | {
      type: "usage";
      turn: number;
      model: string;
      local: boolean;
      input: number;
      cached: number;
      output: number;
      usd: number;
      try: number;
      usd_try: number;
      rate_source: string;
      estimated: boolean;
    }
  | { type: "error"; turn: number; message: string };

/** WebSocket with auto-reconnect. Binary frames = [u32 turn][u32 seq][WAV]. */
export class Link {
  private ws: WebSocket | null = null;
  onMessage: (m: ServerMsg) => void = () => {};
  onAudio: (turn: number, seq: number, wav: ArrayBuffer) => void = () => {};
  onStatus: (open: boolean) => void = () => {};

  connect() {
    const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws`;
    const ws = new WebSocket(url);
    ws.binaryType = "arraybuffer";
    ws.onopen = () => this.onStatus(true);
    ws.onclose = () => {
      this.onStatus(false);
      setTimeout(() => this.connect(), 1500);
    };
    ws.onmessage = (ev) => {
      if (typeof ev.data === "string") {
        this.onMessage(JSON.parse(ev.data));
      } else {
        const buf = ev.data as ArrayBuffer;
        const h = new DataView(buf, 0, 8);
        this.onAudio(h.getUint32(0, true), h.getUint32(4, true), buf.slice(8));
      }
    };
    this.ws = ws;
  }

  get open() {
    return this.ws?.readyState === WebSocket.OPEN;
  }

  send(msg: object) {
    if (this.open) this.ws!.send(JSON.stringify(msg));
  }

  sendAudio(wav: ArrayBuffer) {
    if (this.open) this.ws!.send(wav);
  }
}
