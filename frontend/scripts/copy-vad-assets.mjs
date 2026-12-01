// Copies Silero VAD model, its AudioWorklet and the onnxruntime-web WASM files into public/vad
// so everything is served locally (no CDN).
import { cpSync, mkdirSync, readdirSync } from "node:fs";
import { join } from "node:path";

const out = "public/vad";
mkdirSync(out, { recursive: true });
const vad = "node_modules/@ricky0123/vad-web/dist";
for (const f of ["silero_vad_v5.onnx", "vad.worklet.bundle.min.js"]) cpSync(join(vad, f), join(out, f));
const ort = "node_modules/onnxruntime-web/dist";
for (const f of readdirSync(ort)) {
  if (/^ort-wasm-simd-threaded\.(wasm|mjs)$/.test(f)) cpSync(join(ort, f), join(out, f));
}
console.log("VAD assets copied to", out);
