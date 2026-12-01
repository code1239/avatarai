import * as THREE from "three";
import { GLTFLoader } from "three/examples/jsm/loaders/GLTFLoader.js";
import { OrbitControls } from "three/examples/jsm/controls/OrbitControls.js";
import { VRM, VRMLoaderPlugin, VRMUtils, VRMHumanBoneName } from "@pixiv/three-vrm";

export type Emotion = "neutral" | "happy" | "sad" | "angry" | "surprised" | "relaxed";
export type Mood = "idle" | "listening" | "thinking" | "speaking";
type Mouth = { level: number; low: number; mid: number; high: number };

const EMOTIONS: Emotion[] = ["happy", "sad", "angry", "surprised", "relaxed"];
const VOWELS = ["aa", "ih", "ou", "ee", "oh"] as const;

export class Avatar {
  private renderer: THREE.WebGLRenderer;
  private scene = new THREE.Scene();
  private camera: THREE.PerspectiveCamera;
  private controls: OrbitControls;
  private clock = new THREE.Clock();
  private loader = new GLTFLoader();
  private lookTarget = new THREE.Object3D();
  vrm: VRM | null = null;

  private emotion: Emotion = "neutral";
  private emotionWeights: Record<string, number> = {};
  private mouth: Record<string, number> = {};
  private blinkTimer = 2;
  private blinkPhase = -1;
  private t = 0;
  mood: Mood = "idle";
  getMouth: () => Mouth = () => ({ level: 0, low: 0, mid: 0, high: 0 });

  constructor(private canvas: HTMLCanvasElement) {
    this.renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true, powerPreference: "low-power" });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.outputColorSpace = THREE.SRGBColorSpace;
    this.camera = new THREE.PerspectiveCamera(28, 1, 0.1, 50);
    this.camera.position.set(0, 1.35, 1.6);
    this.controls = new OrbitControls(this.camera, canvas);
    this.controls.target.set(0, 1.3, 0);
    this.controls.enableDamping = true;
    this.controls.minDistance = 0.5;
    this.controls.maxDistance = 5;
    this.controls.enablePan = false;

    const key = new THREE.DirectionalLight(0xffffff, 2.2);
    key.position.set(0.6, 1.6, 1.4);
    const rim = new THREE.DirectionalLight(0xbfd4ff, 1.2);
    rim.position.set(-1, 1.8, -1.5);
    this.scene.add(key, rim, new THREE.AmbientLight(0xffffff, 0.9));
    this.camera.add(this.lookTarget);
    this.scene.add(this.camera);

    this.loader.register((parser) => new VRMLoaderPlugin(parser));
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
    this.renderer.setAnimationLoop(() => this.tick());
  }

  private resize() {
    const { clientWidth: w, clientHeight: h } = this.canvas;
    if (!w || !h) return;
    this.renderer.setSize(w, h, false);
    this.camera.aspect = w / h;
    this.camera.updateProjectionMatrix();
  }

  async load(source: string | ArrayBuffer) {
    const gltf =
      typeof source === "string"
        ? await this.loader.loadAsync(source)
        : await this.loader.parseAsync(source, "");
    const vrm: VRM | undefined = gltf.userData.vrm;
    if (!vrm) throw new Error("Bu dosya bir VRM modeli değil.");
    VRMUtils.removeUnnecessaryVertices(gltf.scene);
    VRMUtils.combineSkeletons(gltf.scene);
    VRMUtils.rotateVRM0(vrm);
    vrm.scene.traverse((o) => (o.frustumCulled = false));

    if (this.vrm) {
      this.scene.remove(this.vrm.scene);
      VRMUtils.deepDispose(this.vrm.scene);
    }
    this.vrm = vrm;
    this.scene.add(vrm.scene);
    if (vrm.lookAt) vrm.lookAt.target = this.lookTarget;
    this.emotionWeights = {};
    this.mouth = {};
    this.restPose();
    this.frame();
  }

  /** Arms down from T-pose, relaxed. */
  private restPose() {
    const set = (name: VRMHumanBoneName, x: number, y: number, z: number) => {
      const b = this.vrm?.humanoid.getNormalizedBoneNode(name);
      if (b) b.rotation.set(x, y, z);
    };
    set("leftUpperArm", 0, 0, -1.2);
    set("rightUpperArm", 0, 0, 1.2);
    set("leftLowerArm", 0, -0.25, 0);
    set("rightLowerArm", 0, 0.25, 0);
    set("leftHand", 0, 0, -0.1);
    set("rightHand", 0, 0, 0.1);
  }

  /** Frame head + shoulders. */
  private frame() {
    if (!this.vrm) return;
    this.vrm.update(0);
    const head = this.vrm.humanoid.getNormalizedBoneNode("head");
    const p = new THREE.Vector3();
    (head ?? this.vrm.scene).getWorldPosition(p);
    const y = p.y - 0.14;
    this.controls.target.set(0, y, 0);
    this.camera.position.set(0, y + 0.04, 1.75);
    this.controls.update();
  }

  setEmotion(e: Emotion) {
    this.emotion = e;
  }

  private tick() {
    const dt = Math.min(this.clock.getDelta(), 0.1);
    this.t += dt;
    this.controls.update();
    const vrm = this.vrm;
    if (vrm) {
      this.animateBody(vrm);
      this.animateFace(vrm, dt);
      vrm.update(dt);
    }
    this.renderer.render(this.scene, this.camera);
  }

  private animateBody(vrm: VRM) {
    const t = this.t;
    const bone = (n: VRMHumanBoneName) => vrm.humanoid.getNormalizedBoneNode(n);
    const breath = Math.sin(t * 1.6) * 0.5 + 0.5;
    const spine = bone("spine"), chest = bone("chest") ?? bone("upperChest"), neck = bone("neck"), head = bone("head");
    if (spine) spine.rotation.x = 0.02 * breath;
    if (chest) chest.rotation.x = -0.015 * breath;
    const talk = this.mood === "speaking" ? 1 : 0;
    const think = this.mood === "thinking" ? 1 : 0;
    if (neck) {
      neck.rotation.y = Math.sin(t * 0.5) * 0.05 + talk * Math.sin(t * 2.1) * 0.04;
      neck.rotation.z = Math.sin(t * 0.37) * 0.025 + think * 0.08;
    }
    if (head) {
      head.rotation.x = talk * Math.sin(t * 3.3) * 0.03 + think * -0.06 + (this.mood === "listening" ? 0.03 : 0);
    }
    const lu = bone("leftUpperArm"), ru = bone("rightUpperArm");
    if (lu) lu.rotation.z = -1.2 + Math.sin(t * 1.6) * 0.015;
    if (ru) ru.rotation.z = 1.2 - Math.sin(t * 1.6) * 0.015;
  }

  private animateFace(vrm: VRM, dt: number) {
    const em = vrm.expressionManager;
    if (!em) return;
    const lerp = (a: number, b: number, k: number) => a + (b - a) * Math.min(1, k * dt);

    // emotions (fade in/out)
    for (const e of EMOTIONS) {
      const target = e === this.emotion ? (e === "surprised" ? 0.6 : 0.7) : 0;
      const w = (this.emotionWeights[e] = lerp(this.emotionWeights[e] ?? 0, target, 4));
      em.setValue(e, w);
    }

    // blink
    this.blinkTimer -= dt;
    if (this.blinkTimer <= 0 && this.blinkPhase < 0) {
      this.blinkPhase = 0;
      this.blinkTimer = 2 + Math.random() * 4;
    }
    let blink = 0;
    if (this.blinkPhase >= 0) {
      this.blinkPhase += dt / 0.16;
      blink = Math.sin(Math.min(1, this.blinkPhase) * Math.PI);
      if (this.blinkPhase >= 1) this.blinkPhase = -1;
    }
    const smile = this.emotionWeights["happy"] ?? 0;
    em.setValue("blink", blink * (1 - smile * 0.8));

    // lip-sync: loudness opens the mouth, spectral balance picks the vowel shape
    const m = this.getMouth();
    const open = m.level < 0.04 ? 0 : Math.min(1, (m.level - 0.04) * 2.4);
    const target: Record<string, number> = {
      aa: open * (0.35 + m.mid * 0.9),
      oh: open * m.low * 0.9,
      ou: open * Math.max(0, m.low - 0.4) * 0.8,
      ih: open * m.high * 0.8,
      ee: open * Math.max(0, m.high - 0.3) * 0.7,
    };
    for (const v of VOWELS) {
      const w = (this.mouth[v] = lerp(this.mouth[v] ?? 0, Math.min(1, target[v]), 22));
      em.setValue(v, w);
    }
  }
}
