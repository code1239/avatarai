/** Sequential playback of per-sentence WAV clips + live level/band analysis for lip-sync. */
export class Player {
  readonly ctx: AudioContext;
  private analyser: AnalyserNode;
  private gain: GainNode;
  private chain: Promise<void> = Promise.resolve();
  private queue: AudioBuffer[] = [];
  private current: AudioBufferSourceNode | null = null;
  private generation = 0;
  private timeBuf: Float32Array<ArrayBuffer>;
  private freqBuf: Uint8Array<ArrayBuffer>;
  speaking = false;
  onSpeakingChange: (speaking: boolean) => void = () => {};

  constructor() {
    this.ctx = new AudioContext();
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 1024;
    this.analyser.smoothingTimeConstant = 0.5;
    this.gain = this.ctx.createGain();
    this.analyser.connect(this.gain).connect(this.ctx.destination);
    this.timeBuf = new Float32Array(this.analyser.fftSize);
    this.freqBuf = new Uint8Array(this.analyser.frequencyBinCount);
  }

  resume() {
    if (this.ctx.state !== "running") void this.ctx.resume();
  }

  /** Decode in arrival order (keeps sentence order) and play back-to-back. */
  enqueue(wav: ArrayBuffer) {
    const gen = this.generation;
    this.chain = this.chain.then(async () => {
      try {
        const buf = await this.ctx.decodeAudioData(wav);
        if (gen !== this.generation) return;
        this.queue.push(buf);
        if (!this.current) this.playNext();
      } catch (e) {
        console.warn("decode failed", e);
      }
    });
  }

  private playNext() {
    const buf = this.queue.shift();
    if (!buf) {
      this.current = null;
      this.setSpeaking(false);
      return;
    }
    const src = this.ctx.createBufferSource();
    src.buffer = buf;
    src.connect(this.analyser);
    src.onended = () => {
      if (this.current === src) this.playNext();
    };
    this.current = src;
    this.setSpeaking(true);
    src.start();
  }

  stop() {
    this.generation++;
    this.queue = [];
    const src = this.current;
    this.current = null;
    if (src) {
      src.onended = null;
      try {
        src.stop();
      } catch {
        /* already stopped */
      }
    }
    this.setSpeaking(false);
  }

  private setSpeaking(v: boolean) {
    if (v !== this.speaking) {
      this.speaking = v;
      this.onSpeakingChange(v);
    }
  }

  /** RMS loudness 0..1 and rough low/mid/high band balance for vowel shapes. */
  analyse(): { level: number; low: number; mid: number; high: number } {
    if (!this.current) return { level: 0, low: 0, mid: 0, high: 0 };
    this.analyser.getFloatTimeDomainData(this.timeBuf);
    let sum = 0;
    for (const v of this.timeBuf) sum += v * v;
    const rms = Math.sqrt(sum / this.timeBuf.length);
    this.analyser.getByteFrequencyData(this.freqBuf);
    const hz = this.ctx.sampleRate / this.analyser.fftSize;
    const band = (a: number, b: number) => {
      let s = 0;
      const i0 = Math.floor(a / hz), i1 = Math.floor(b / hz);
      for (let i = i0; i < i1; i++) s += this.freqBuf[i];
      return s / Math.max(1, i1 - i0) / 255;
    };
    const low = band(150, 600), mid = band(600, 1800), high = band(1800, 5000);
    const total = low + mid + high + 1e-6;
    return { level: Math.min(1, rms * 6), low: low / total, mid: mid / total, high: high / total };
  }
}

export function encodeWav(samples: Float32Array, sampleRate = 16000): ArrayBuffer {
  const buf = new ArrayBuffer(44 + samples.length * 2);
  const v = new DataView(buf);
  const str = (o: number, s: string) => [...s].forEach((c, i) => v.setUint8(o + i, c.charCodeAt(0)));
  str(0, "RIFF");
  v.setUint32(4, 36 + samples.length * 2, true);
  str(8, "WAVE");
  str(12, "fmt ");
  v.setUint32(16, 16, true);
  v.setUint16(20, 1, true);
  v.setUint16(22, 1, true);
  v.setUint32(24, sampleRate, true);
  v.setUint32(28, sampleRate * 2, true);
  v.setUint16(32, 2, true);
  v.setUint16(34, 16, true);
  str(36, "data");
  v.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const s = Math.max(-1, Math.min(1, samples[i]));
    v.setInt16(44 + i * 2, s < 0 ? s * 0x8000 : s * 0x7fff, true);
  }
  return buf;
}
