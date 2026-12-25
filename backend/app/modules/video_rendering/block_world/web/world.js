// Draws a block-world video frame by frame from plan.json and sends each frame back to the local server.
// Everything here is our own design: own colours, own patterns, own characters and monsters.
import * as THREE from "./three.module.js";

const rand = (n) => { const x = Math.sin(n * 127.1 + 311.7) * 43758.5453; return x - Math.floor(x); };
const clamp = (v, a = 0, b = 1) => Math.max(a, Math.min(b, v));
const ease = (t) => { t = clamp(t); return t * t * (3 - 2 * t); };
const mix = (a, b, t) => a + (b - a) * t;
const span = (t, a, b) => clamp((t - a) / Math.max(0.001, b - a));

// ---------- patterns ----------
function pattern(base, spots, seed, draw) {
  const c = document.createElement("canvas"); c.width = c.height = 16; const g = c.getContext("2d");
  g.fillStyle = base; g.fillRect(0, 0, 16, 16);
  for (let i = 0; i < 70; i++) { g.fillStyle = spots[i % spots.length]; g.fillRect(Math.floor(rand(seed + i) * 16), Math.floor(rand(seed + i + 99) * 16), 1 + (i % 2), 1); }
  if (draw) draw(g);
  const t = new THREE.CanvasTexture(c); t.magFilter = THREE.NearestFilter; t.colorSpace = THREE.SRGBColorSpace; return t;
}
const mat = (o) => new THREE.MeshLambertMaterial(o);
const plain = (color, glow = 0) => mat({ color, emissive: glow ? color : "#000", emissiveIntensity: glow });
const grassTop = pattern("#63c46b", ["#74d17a", "#55b35f", "#8bdc86"], 1);
const dirt = pattern("#a9714b", ["#946040", "#ba8259", "#855436"], 2);
const grassSide = pattern("#a9714b", ["#946040", "#ba8259"], 3, (g) => { g.fillStyle = "#63c46b"; g.fillRect(0, 0, 16, 4); for (let i = 0; i < 16; i += 2) g.fillRect(i, 4, 1, 1 + (i % 3)); });
const plank = pattern("#d99a5b", ["#cd8d4f", "#e3a869"], 4, (g) => { g.fillStyle = "#a86f3c"; for (const y of [0, 5, 10, 15]) g.fillRect(0, y, 16, 1); });
const roof = pattern("#d8574f", ["#c94a43", "#e56a5f"], 5, (g) => { g.fillStyle = "#a83a35"; for (const y of [3, 7, 11, 15]) g.fillRect(0, y, 16, 1); });
const bark = pattern("#86583a", ["#74492f", "#966848"], 6, (g) => { g.fillStyle = "#63402a"; for (const x of [2, 7, 12]) g.fillRect(x, 0, 1, 16); });
const leaf = pattern("#3fa65a", ["#52bb6a", "#328c4b", "#6fcf7c"], 7);
const pink = pattern("#f49ac1", ["#ffb3d3", "#e681ad", "#ffd0e4"], 8);
const path = pattern("#e8cf9a", ["#dcc088", "#f2dcae", "#cfb27a"], 9);
const stone = pattern("#a7adb8", ["#979daa", "#b7bdc8"], 10, (g) => { g.fillStyle = "#828895"; g.fillRect(0, 7, 16, 1); g.fillRect(0, 15, 16, 1); g.fillRect(4, 0, 1, 7); g.fillRect(11, 8, 1, 7); });
const glass = pattern("#bfe9ff", ["#d9f4ff"], 11, (g) => { g.fillStyle = "#7a4f2c"; g.fillRect(0, 0, 16, 1); g.fillRect(0, 15, 16, 1); g.fillRect(0, 0, 1, 16); g.fillRect(15, 0, 1, 16); g.fillRect(7, 0, 2, 16); g.fillRect(0, 7, 16, 2); });

const CUBE = new THREE.BoxGeometry(1, 1, 1);
const side = (s, t, b) => [s, s, t, b, s, s].map((m) => mat({ map: m }));
const KINDS = {
  grass: side(grassSide, grassTop, dirt), path: side(dirt, path, dirt), dirt: mat({ map: dirt }), plank: mat({ map: plank }),
  roof: mat({ map: roof }), bark: mat({ map: bark }), leaf: mat({ map: leaf }), pink: mat({ map: pink }), stone: mat({ map: stone }), glass: mat({ map: glass }),
};

function buildWorld(scene) {
  const cells = Object.fromEntries(Object.keys(KINDS).map((k) => [k, []]));
  const put = (k, x, y, z) => cells[k].push([x, y, z]);
  const hill = (x, z) => { const d = Math.max(0, Math.hypot(x, z + 2) - 15); return Math.floor(Math.min(6, d * 0.34 * (0.6 + 0.8 * rand(Math.floor(x / 4) * 13 + Math.floor(z / 4) * 7)))); };
  for (let x = -26; x <= 26; x++) for (let z = -30; z <= 12; z++) {
    const h = z > 4 ? 0 : hill(x, z), road = Math.abs(x - Math.round(Math.sin(z * 0.3) * 1.6)) <= 1 && h === 0;
    put(road ? "path" : "grass", x, h - 0.5, z);
    for (let y = 0; y < h; y++) if (y > h - 4) put("dirt", x, y - 0.5, z);
  }
  const tree = (x, z, kind, tall = 3) => {
    const g = hill(x, z);
    for (let y = 0; y < tall; y++) put("bark", x, g + y + 0.5, z);
    for (let a = -2; a <= 2; a++) for (let b = -2; b <= 2; b++) for (let c = 0; c < 3; c++) {
      const r = Math.abs(a) + Math.abs(b) + c; if (r <= 4 - (c === 2 ? 1 : 0) && !(Math.abs(a) === 2 && Math.abs(b) === 2)) put(kind, x + a, g + tall + c + 0.5, z + b);
    }
  };
  [[-6, -6, "leaf", 3], [6, -5, "pink", 3], [-9, -12, "pink", 4], [9, -12, "leaf", 4], [-13, -7, "leaf", 4], [13, -8, "leaf", 3], [2, -17, "pink", 4], [-4, -19, "leaf", 5], [17, -15, "pink", 5], [-17, -16, "leaf", 5], [-8, 1, "leaf", 3], [9, 0, "pink", 3]].forEach((t) => tree(...t));
  const house = (x0, z0, w, d) => {
    for (let x = 0; x < w; x++) for (let z = 0; z < d; z++) for (let y = 0; y < 3; y++) {
      const edge = x === 0 || z === 0 || x === w - 1 || z === d - 1; if (!edge) continue;
      const front = z === d - 1, door = front && x === (w >> 1) && y < 2, win = y === 1 && ((front && (x === 1 || x === w - 2)) || (!front && z === (d >> 1)));
      if (!door) put(win ? "glass" : y === 0 ? "stone" : "plank", x0 + x, y + 0.5, z0 + z);
    }
    for (let r = 0; r <= Math.floor((w + 1) / 2); r++) for (let z = -1; z <= d; z++) for (let x = r - 1; x <= w - r; x++) if (x === r - 1 || x === w - r) put("roof", x0 + x, 3.5 + r, z0 + z); else if ((z === 0 || z === d - 1)) put("plank", x0 + x, 3.5 + r, z0 + z);
  };
  house(-6, -13, 5, 4); house(3, -12, 5, 4);
  const m = new THREE.Matrix4();
  for (const [k, list] of Object.entries(cells)) {
    const mesh = new THREE.InstancedMesh(CUBE, KINDS[k], list.length); mesh.castShadow = !["grass", "path", "dirt"].includes(k); mesh.receiveShadow = true;
    list.forEach((p, i) => mesh.setMatrixAt(i, m.makeTranslation(...p))); mesh.frustumCulled = false; scene.add(mesh);
  }
  const colours = ["#ff6b81", "#ffd54a", "#ffffff", "#b48cff"];
  for (let i = 0; i < 90; i++) {
    const x = Math.floor(rand(i + 500) * 26) - 13, z = Math.floor(rand(i + 700) * 14) - 11; if (Math.abs(x) < 3 || hill(x, z)) continue;
    const s = box(0.06, 0.3, 0.06, plain("#3f9a50")); s.position.set(x + 0.2, 0.15, z); const f = box(0.2, 0.16, 0.2, plain(colours[i % 4], 0.25)); f.position.set(x + 0.2, 0.36, z); scene.add(s, f);
  }
  const clouds = new THREE.Group();
  for (let i = 0; i < 12; i++) for (let j = 0; j < 4; j++) {
    const c = box(3 + rand(i * 9 + j) * 3, 0.9, 2 + rand(i * 5 + j) * 2, plain("#ffffff", 0.45)); c.castShadow = false;
    c.position.set((rand(i + 31) - 0.5) * 70 + j * 1.8, 15 + rand(i + 3) * 8 + (j % 2) * 0.6, -34 - rand(i + 77) * 16 + (j % 2)); clouds.add(c);
  }
  scene.add(clouds); return { clouds };
}
function box(w, h, d, material) { const m = new THREE.Mesh(new THREE.BoxGeometry(w, h, d), material); m.castShadow = true; m.receiveShadow = true; return m; }

// ---------- faces ----------
const FACES = {};
function face(skin, look, mood, open, blink) {
  const key = [skin, look, mood, open, blink].join(); if (FACES[key]) return FACES[key];
  const c = document.createElement("canvas"); c.width = c.height = 128; const g = c.getContext("2d");
  g.fillStyle = skin; g.fillRect(0, 0, 128, 128);
  const big = mood === "shocked" || mood === "scared", monster = look === "monster";
  const eye = (x) => {
    if (blink || mood === "laugh") { g.fillStyle = "#1d1a22"; g.fillRect(x - 13, 58, 26, 6); if (mood === "laugh") { g.fillRect(x - 13, 62, 6, 6); g.fillRect(x + 7, 62, 6, 6); } return; }
    const h = big ? 40 : 32; g.fillStyle = "#fff"; g.fillRect(x - 14, 62 - h / 2, 28, h);
    g.fillStyle = monster ? "#ff8a1f" : "#1d1a22"; const p = big ? 10 : 16; g.fillRect(x - p / 2, 62 - p / 2, p, p + 4); g.fillStyle = "#fff"; g.fillRect(x - p / 2 + 1, 62 - p / 2 + 1, 5, 5);
  };
  eye(36); eye(92);
  g.fillStyle = monster ? "#3b1f5c" : "#2a211e"; const by = big ? 28 : 36;
  if (mood === "angry" || mood === "proud") { for (let i = 0; i < 5; i++) { g.fillRect(20 + i * 6, by - 2 + i * 2, 7, 6); g.fillRect(102 - i * 6, by - 2 + i * 2, 7, 6); } }
  else if (mood === "scared" || mood === "sad") { for (let i = 0; i < 5; i++) { g.fillRect(20 + i * 6, by + 8 - i * 2, 7, 6); g.fillRect(102 - i * 6, by + 8 - i * 2, 7, 6); } }
  else { g.fillRect(21, by, 30, 6); g.fillRect(77, by, 30, 6); }
  if (look === "glasses") { g.strokeStyle = "#22222c"; g.lineWidth = 6; g.strokeRect(16, 42, 40, 40); g.strokeRect(72, 42, 40, 40); g.fillStyle = "#22222c"; g.fillRect(56, 58, 16, 6); }
  if (look === "lashes" && !blink) { g.fillStyle = "#1d1a22"; for (const [x, s] of [[36, -1], [92, 1]]) { g.fillRect(x - 15, 62 - (big ? 24 : 20), 30, 5); g.fillRect(x + s * 14 - 4, 62 - (big ? 30 : 26), 7, 9); } }
  if (!monster) { g.fillStyle = "rgba(255,110,110,.35)"; g.fillRect(12, 84, 18, 9); g.fillRect(98, 84, 18, 9); }
  const w = monster ? 84 : 44, H = open * (monster ? 34 : 26);
  g.fillStyle = "#5a1622";
  if (H > 2) { g.fillRect(64 - w / 2, 90, w, H + 5); g.fillStyle = "#ff7d8c"; g.fillRect(64 - w / 4, 90 + H - 2, w / 2, 6); g.fillStyle = "#fff"; g.fillRect(64 - w / 2 + 3, 90, w - 6, 6); if (monster) for (const x of [28, 52, 72, 94]) g.fillRect(x, 90, 8, 14); }
  else if (mood === "scared" || mood === "sad") { g.fillRect(50, 98, 28, 5); g.fillRect(45, 102, 6, 6); g.fillRect(77, 102, 6, 6); }
  else { g.fillRect(50, 102, 28, 5); g.fillRect(44, 96, 7, 7); g.fillRect(77, 96, 7, 7); if (monster) { g.fillStyle = "#fff"; g.fillRect(40, 100, 9, 12); g.fillRect(79, 100, 9, 12); } }
  const t = new THREE.CanvasTexture(c); t.magFilter = THREE.NearestFilter; t.colorSpace = THREE.SRGBColorSpace; return (FACES[key] = mat({ map: t }));
}

// ---------- characters ----------
class Person {
  constructor(id, look) {
    this.id = id; this.look = look; const g = (this.root = new THREE.Group()), monster = look.kind === "monster";
    const skin = plain(look.skin), top = plain(look.top), leg = plain(look.legs || "#3a4468"), shoe = plain(look.shoes || "#f4f4f4"), hair = plain(look.hair || "#2a2028");
    const W = look.wide || 1;
    this.body = box(0.56 * W, 0.62, 0.34 * W, top); this.body.position.y = 0.86; g.add(this.body);
    this.pocket = box(0.32 * W, 0.16, 0.02, plain(look.trim || "#fff")); this.pocket.position.set(0, -0.14, 0.18 * W); this.body.add(this.pocket);
    this.head = new THREE.Group(); this.head.position.y = 1.17; g.add(this.head);
    const hs = 0.74 * (monster ? 1.15 : 1); this.skull = box(hs, hs * 0.94, hs * 0.94, skin); this.skull.position.y = hs * 0.47; this.head.add(this.skull); this.hs = hs;
    this.skull.material = [skin, skin, skin, skin, face(look.skin, look.face || "", "happy", 0, false), skin];
    const limb = (x, y, w, h, m, end) => { const p = new THREE.Group(); p.position.set(x, y, 0); const a = box(w, h, w, m); a.position.y = -h / 2 + 0.05; const e = box(w * 1.06, h * 0.26, w * 1.1, end); e.position.y = -h + 0.1; p.add(a, e); g.add(p); return p; };
    this.armL = limb(-0.39 * W, 1.1, 0.2, 0.6, top, skin); this.armR = limb(0.39 * W, 1.1, 0.2, 0.6, top, skin);
    this.legL = limb(-0.15 * W, 0.55, 0.23, 0.55, leg, shoe); this.legR = limb(0.15 * W, 0.55, 0.23, 0.55, leg, shoe);
    this.hand = new THREE.Group(); this.hand.position.set(0, -0.58, 0.16); this.armR.add(this.hand);
    const add = (w, h, d, m, x, y, z) => { const b = box(w, h, d, m); b.position.set(x, y, z); this.head.add(b); return b; };
    if (!monster) { add(hs + 0.06, 0.2, hs + 0.02, hair, 0, hs * 0.94, 0); add(hs + 0.06, hs * 0.6, 0.12, hair, 0, hs * 0.66, -hs * 0.46); add(0.07, 0.24, hs * 0.8, hair, -hs / 2 - 0.01, hs * 0.76, -0.06); add(0.07, 0.24, hs * 0.8, hair, hs / 2 + 0.01, hs * 0.76, -0.06); }
    if (look.style === "spikes") for (let i = 0; i < 9; i++) { const s = add(0.17, 0.26 + 0.1 * (i % 2), 0.17, hair, -0.27 + (i % 3) * 0.27, hs + 0.13, -0.24 + Math.floor(i / 3) * 0.24); s.rotation.z = (i % 3 - 1) * -0.25; }
    if (look.style === "cap") { const c = plain("#f0592a"); add(hs + 0.12, 0.24, hs + 0.1, c, 0, hs * 0.98, 0); add(hs * 0.8, 0.07, 0.36, c, 0, hs * 0.9, -hs * 0.68); }
    if (look.style === "ponytail") { add(0.16, 0.16, 0.14, plain("#ff7ab8"), 0, hs * 0.98, -hs * 0.56); this.tail = new THREE.Group(); this.tail.position.set(hs * 0.5, hs * 1.12, -0.05); this.head.add(this.tail);
      const strand = box(0.24, 0.66, 0.24, hair), tip = box(0.16, 0.18, 0.16, hair), band = box(0.28, 0.12, 0.28, plain("#ff5fae", 0.2)); strand.position.set(0.16, -0.3, 0); tip.position.set(0.16, -0.7, 0); band.position.set(0.1, 0.02, 0); this.tail.add(strand, tip, band);
      add(0.2, 0.2, 0.1, plain("#ff5fae", 0.2), -hs * 0.36, hs * 1.02, hs * 0.44); add(0.14, 0.34, 0.1, hair, -hs * 0.47, hs * 0.62, hs * 0.46); add(0.14, 0.34, 0.1, hair, hs * 0.47, hs * 0.62, hs * 0.46); add(hs + 0.07, 0.13, 0.1, hair, 0, hs * 0.86, hs * 0.46); }
    if (look.style === "flat") add(hs + 0.07, 0.14, 0.12, hair, 0, hs * 0.88, hs * 0.45);
    if (look.headphones) { const c = plain("#30343f"); const n = box(0.62, 0.12, 0.44, c); n.position.y = 1.18; g.add(n); for (const x of [-0.3, 0.3]) { const e = box(0.14, 0.2, 0.2, plain("#ffd23f")); e.position.set(x, 1.14, 0.18); g.add(e); } }
    if (monster) { for (const s of [-1, 1]) { const h = add(0.16, 0.36, 0.16, plain("#ffe2a8"), s * 0.3, hs + 0.12, 0); h.rotation.z = -s * 0.35; } add(0.3, 0.16, 0.3, plain(look.trim), 0, hs + 0.02, 0); const b = box(0.4 * W, 0.4, 0.03, plain("#c9a5f7")); b.position.set(0, -0.02, 0.18 * W); this.body.add(b); this.pocket.visible = false; for (let i = 0; i < 4; i++) { const f = box(0.12, 0.12, 0.05, plain(look.trim)); f.position.set((i - 1.5) * 0.18, 0.24, -0.18 * W); this.body.add(f); } }
    this.scale = look.scale || 1; g.scale.setScalar(this.scale); this.phase = rand(id.length * 7 + id.charCodeAt(0)) * 6;
  }
  at(t, plan) {
    const acts = plan.actions.filter((a) => a.who === this.id && a.start <= t), g = this.root;
    let pos = null, turn = 0; for (const a of acts) { if (a.to) { const k = a.hop ? span(t, a.start, a.end) : ease(span(t, a.start, a.end)), from = a.from || pos || a.to; pos = from.map((v, i) => mix(v, a.to[i], k)); if (a.hop) pos[1] += Math.abs(Math.sin(k * Math.PI * a.hop)) * 0.45; } if (a.turn !== undefined) turn = mix(turn, a.turn, ease(span(t, a.start, a.start + 0.25))); }
    g.visible = !!pos; if (!pos) return;
    const now = acts.filter((a) => t < a.end), act = [...now].reverse().find((a) => a.do) || {}, mood = ([...now].reverse().find((a) => a.mood) || {}).mood || "happy";
    const speech = plan.speech.find((s) => s.who === this.id && s.start <= t && t < s.end); let open = 0; if (speech) open = speech.level[Math.min(speech.level.length - 1, Math.floor((t - speech.start) * plan.fps))] || 0;
    const p = this.phase, breathe = Math.sin(t * 3 + p) * 0.015, local = t - (act.start || 0);
    let aL = [Math.sin(t * 2 + p) * 0.06, -0.06], aR = [-Math.sin(t * 2 + p) * 0.06, 0.06], legs = 0, y = 0, lean = 0, nod = speech ? Math.sin(t * 11) * 0.05 * (0.4 + open) : 0, tilt = Math.sin(t * 1.3 + p) * 0.03, sit = 0;
    if (speech) { aR = [-0.5 - Math.sin(t * 7) * 0.25, 0.2]; aL = [-0.15, -0.12]; }
    switch (act.do) {
      case "walk": case "run": { const f = act.do === "run" ? 15 : 9; legs = Math.sin(t * f + p) * (act.do === "run" ? 1 : 0.6); aL = [-legs, -0.08]; aR = [legs, 0.08]; y = Math.abs(Math.cos(t * f + p)) * 0.07; lean = act.do === "run" ? 0.18 : 0.04; break; }
      case "cheer": aL = [Math.PI - 0.3 + Math.sin(t * 13 + p) * 0.2, -0.3]; aR = [Math.PI - 0.3 - Math.sin(t * 13 + p) * 0.2, 0.3]; y = Math.abs(Math.sin(t * 8 + p)) * 0.28; break;
      case "power": { const k = ease(local / 0.3); aL = [-1.45 * k, -0.25 * k]; aR = [-1.45 * k, 0.25 * k]; lean = -0.12 * k; nod -= 0.1 * k; break; }
      case "fly": aL = [-2.6 + Math.sin(t * 6) * 0.1, -0.5]; aR = [-2.6 - Math.sin(t * 6) * 0.1, 0.5]; legs = Math.sin(t * 4) * 0.25; lean = 0.25; y = Math.sin(t * 3.2) * 0.12; break;
      case "point": aR = [-1.5, -0.1 + Math.sin(t * 9) * 0.06]; break;
      case "show": aR = [-1.75 + Math.sin(t * 5) * 0.06, -0.25]; aL = [-0.2, -0.3]; break;
      case "give": aR = [-1.5 * ease(local / 0.35), 0]; lean = 0.1 * ease(local / 0.35); break;
      case "scared": aL = [-2.3, 0.45]; aR = [-2.3, -0.45]; y = 0; tilt = Math.sin(t * 38) * 0.05; lean = -0.1; break;
      case "stomp": { legs = Math.sin(t * 6) * 0.5; aL = [-2.2 + Math.sin(t * 6) * 0.3, -0.35]; aR = [-2.2 - Math.sin(t * 6) * 0.3, 0.35]; y = Math.abs(Math.sin(t * 6)) * 0.12; tilt = Math.sin(t * 6) * 0.1; break; }
      case "eat": { const k = Math.sin(t * 14) * 0.12; aR = [-1.62 + k, -0.42]; aL = [-1.3 - k, 0.3]; nod = k * 0.6; sit = act.sit ? 1 : 0; break; }
      case "hold": aR = [-1.35 + Math.sin(t * 5) * 0.08, -0.15]; aL = [-0.5, -0.25]; break;
      case "touch": aR = [-1.35 * ease(local / 0.3), -0.1]; lean = 0.12; break;
    }
    sit = act.sit ? 1 : 0;
    g.position.set(pos[0], pos[1] + y * this.scale - sit * 0.42 * this.scale, pos[2]); g.rotation.set(lean, turn, 0);
    this.body.scale.y = 1 + breathe; this.head.rotation.set(nod, act.head || 0, tilt); this.head.position.y = 1.17 + breathe;
    this.armL.rotation.set(aL[0], 0, aL[1]); this.armR.rotation.set(aR[0], 0, aR[1]);
    if (sit) { this.legL.rotation.set(-1.45, 0, -0.18); this.legR.rotation.set(-1.45, 0, 0.18); } else { this.legL.rotation.set(-legs, 0, 0); this.legR.rotation.set(legs, 0, 0); }
    if (this.tail) this.tail.rotation.z = 0.22 + Math.sin(t * 5 + p) * 0.14;
    const level = Math.round(open * 4) / 4, blink = mood !== "shocked" && (t + p) % 3.1 < 0.11; const f = face(this.look.skin, this.look.face || (this.look.kind === "monster" ? "monster" : ""), mood, act.do === "eat" ? (Math.sin(t * 14) > 0 ? 0.75 : 0) : mood === "shocked" && !speech ? 0.75 : level, blink);
    if (this.skull.material[4] !== f) { const m = [...this.skull.material]; m[4] = f; this.skull.material = m; }
  }
}

// ---------- things and effects ----------
function samosa() {
  const g = new THREE.Group(), crust = plain("#e9a23b", 0.18), c = new THREE.Mesh(new THREE.ConeGeometry(0.34, 0.5, 3), crust); c.castShadow = true; g.add(c);
  const rim = new THREE.Mesh(new THREE.ConeGeometry(0.4, 0.1, 3), plain("#c97f22", 0.1)); rim.position.y = -0.24; g.add(rim);
  for (let i = 0; i < 7; i++) { const d = box(0.05, 0.05, 0.03, plain("#b86f1c")); const a = rand(i) * 6.28, h = (rand(i + 9) - 0.55) * 0.34; d.position.set(Math.cos(a) * 0.15, h, Math.sin(a) * 0.15); g.add(d); }
  return g;
}
function sparks(scene, count) { const m = new THREE.InstancedMesh(CUBE, new THREE.MeshBasicMaterial({ toneMapped: false }), count); m.frustumCulled = false; m.count = 0; scene.add(m); return m; }
const M = new THREE.Matrix4(), Q = new THREE.Quaternion(), V = new THREE.Vector3(), SC = new THREE.Vector3(), E3 = new THREE.Euler(), COL = new THREE.Color();
const WARM = ["#fff3a0", "#ffc93c", "#ff8c1a", "#ff4d1a"], CONF = ["#ff5d73", "#ffd23f", "#4dd4ac", "#6fa8ff", "#c084fc"];

async function main() {
  const plan = await (await fetch("plan.json")).json(), { width: W, height: H, fps } = plan; plan.actions.sort((a, b) => a.start - b.start); // a later action wins
  const renderer = new THREE.WebGLRenderer({ antialias: true, preserveDrawingBuffer: true, powerPreference: "high-performance" });
  renderer.setSize(W, H, false); renderer.shadowMap.enabled = true; renderer.shadowMap.type = THREE.PCFShadowMap;
  const scene = new THREE.Scene(); scene.background = new THREE.Color("#8fd6ff"); scene.fog = new THREE.Fog("#c4ecff", 24, 62);
  const sky = new THREE.HemisphereLight("#e8f6ff", "#a9bd8f", 2.3), sun = new THREE.DirectionalLight("#fff1d0", 2.6); sun.position.set(5, 10, 13); sun.castShadow = true; sun.shadow.mapSize.set(2048, 2048);
  Object.assign(sun.shadow.camera, { left: -13, right: 13, top: 13, bottom: -13, near: 1, far: 45 }); sun.shadow.bias = -0.0006; sun.shadow.normalBias = 0.03; scene.add(sky, sun);
  const glow = new THREE.PointLight("#ffb347", 0, 9, 1.6); scene.add(glow);
  const world = buildWorld(scene), cam = new THREE.PerspectiveCamera(50, W / H, 0.1, 120);
  const people = Object.entries(plan.characters).map(([id, look]) => { const p = new Person(id, look); scene.add(p.root); return p; }), by = Object.fromEntries(people.map((p) => [p.id, p]));
  const magic = new THREE.Group(), core = box(0.8, 0.8, 0.8, mat({ map: pattern("#7b5cff", ["#9a82ff", "#6547ea"], 21, (g) => { g.fillStyle = "#ffe566"; g.fillRect(6, 3, 4, 10); g.fillRect(3, 6, 10, 4); g.fillRect(5, 5, 6, 6); }), emissive: "#7b5cff", emissiveIntensity: 0.55 })); magic.add(core); scene.add(magic);
  const food = samosa(); scene.add(food); const bits = sparks(scene, 900), out = document.createElement("canvas"); out.width = W; out.height = H; const g2 = out.getContext("2d");
  const info = renderer.getContext().getExtension("WEBGL_debug_renderer_info"); const gpu = info ? renderer.getContext().getParameter(info.UNMASKED_RENDERER_WEBGL) : "";

  const list = (kind, t) => plan.effects.filter((e) => e.kind === kind && e.start <= t && t < e.end);
  let n = 0; const spark = (x, y, z, s, colour, spin = 0) => { if (n >= 900) return; Q.setFromEuler(E3.set(spin, spin * 1.3, 0)); bits.setMatrixAt(n, M.compose(V.set(x, y, z), Q, SC.setScalar(s))); bits.setColorAt(n, COL.set(colour)); n++; };
  const spot = (e, up = 1) => { if (e.at) return e.at; const p = by[e.who]; return [p.root.position.x, p.root.position.y + up * p.scale, p.root.position.z]; };

  function draw(t) {
    for (const p of people) p.at(t, plan);
    world.clouds.position.x = t * 0.35; n = 0; glow.intensity = 0;
    const mg = plan.effects.find((e) => e.kind === "magic" && t < e.end); magic.visible = !!mg; if (mg) { magic.position.set(mg.at[0], mg.at[1] + Math.sin(t * 3) * 0.1, mg.at[2]); magic.rotation.y = t * 1.6; const k = mg.pop && t > mg.pop ? 1 + Math.sin((t - mg.pop) * 40) * 0.12 : 1; magic.scale.setScalar(k); for (let i = 0; i < 26; i++) { const a = i * 2.4 + t * 1.5, u = (rand(i) + t * 0.5) % 1; spark(mg.at[0] + Math.cos(a) * 0.85, mg.at[1] - 0.6 + u * 1.7, mg.at[2] + Math.sin(a) * 0.85, 0.07 * (1 - u) + 0.02, i % 2 ? "#ffe566" : "#c7b6ff", a); } glow.color.set("#a48bff"); glow.intensity = 3; glow.position.set(...mg.at); }
    for (const e of list("fire", t)) { const p = by[e.who]; for (const arm of [p.armL, p.armR]) { const h = arm.localToWorld(new THREE.Vector3(0, -0.6, 0)); for (let i = 0; i < 60; i++) { const u = (rand(i) + t * (1.4 + rand(i + 5))) % 1, a = rand(i + 50) * 6.28 + t * 2; spark(h.x + Math.cos(a) * 0.17 * (1 - u), h.y - 0.05 + u * 0.95, h.z + Math.sin(a) * 0.17 * (1 - u), 0.17 * (1 - u) + 0.03, WARM[Math.min(3, Math.floor(u * 4))], a); } glow.position.copy(h); } glow.color.set("#ff9a3c"); glow.intensity = 5 + Math.sin(t * 31) * 1.2; }
    for (const e of list("wind", t)) { const s = spot(e, 0); for (let i = 0; i < 46; i++) { const u = (rand(i) + t * 1.5) % 1, a = i * 2.1 + t * 7; spark(s[0] + Math.cos(a) * (0.2 + u * 0.5), s[1] + 0.15 - u * 1.3, s[2] + Math.sin(a) * (0.2 + u * 0.5), 0.15 * (1 - u) + 0.03, i % 3 ? "#ffffff" : "#bdeaff", a); } }
    for (const e of list("lightning", t)) { const p = by[e.who], step = Math.floor(t * 14); for (const [k, arm] of [p.armL, p.armR].entries()) { const h = arm.localToWorld(new THREE.Vector3(0, -0.6, 0)); for (let b = 0; b < 3; b++) { let x = h.x, y = h.y, z = h.z; for (let i = 0; i < 16; i++) { x += (rand(step * 3 + i + b * 40 + k * 90) - 0.5) * 0.26 + (k ? 0.05 : -0.05) * (b - 0.4); y += 0.13; z += (rand(step + i * 5 + b * 17) - 0.5) * 0.14; spark(x, y, z, 0.085 - i * 0.003, i % 3 ? "#8ff4ff" : "#ffffff", 0); } } glow.position.copy(h); } glow.color.set("#7fe9ff"); glow.position.z += 0.5; glow.intensity = 1.6 + (step % 3) * 1.2; }
    for (const e of list("burst", t)) { const u = (t - e.start) / (e.end - e.start), s = spot(e, e.up ?? 1); for (let i = 0; i < 70; i++) { const a = rand(i) * 6.28, b = rand(i + 20) * 2.4 - 0.7, r = (0.5 + rand(i + 40)) * 2 * (1 - (1 - u) ** 3); spark(s[0] + Math.cos(a) * r, s[1] + b * r * 0.8 - u * u * 1.2, s[2] + Math.sin(a) * r, 0.16 * (1 - u), (e.colours || CONF)[i % (e.colours || CONF).length], a + t * 6); } }
    for (const e of list("dust", t)) { const u = (t - e.start) / (e.end - e.start), s = spot(e, 0); for (let i = 0; i < 40; i++) { const a = rand(i) * 6.28; spark(s[0] + Math.cos(a) * (0.6 + u * 2), s[1] + 0.1 + rand(i + 3) * u * 0.8, s[2] + Math.sin(a) * (0.6 + u * 2), 0.26 * (1 - u), i % 2 ? "#e8d9b5" : "#cdb88c", a); } }
    for (const e of list("hearts", t)) { const s = spot(e, 2.1); for (let i = 0; i < 5; i++) { const u = (i / 5 + (t - e.start) * 0.6) % 1, x = s[0] + (i - 2) * 0.42 + Math.sin(t * 3 + i) * 0.1, y = s[1] + u * 1.4, q = 0.085 * (1 - u * 0.5); for (const [a, b] of [[-1, 1], [1, 1], [-1.5, 0], [-0.5, 0], [0.5, 0], [1.5, 0], [-1, -1], [0, -1], [1, -1], [0, -2]]) spark(x + a * q, y + b * q, s[2] + 0.5, q, "#ff4d6d", 0); } }
    for (const e of list("confetti", t)) for (let i = 0; i < 170; i++) { const u = (rand(i) + (t - e.start) * 0.42) % 1; spark((rand(i + 60) - 0.5) * 7 + Math.sin(t * 2 + i) * 0.2, 5.2 - u * 6, (rand(i + 90) - 0.5) * 5, 0.075, CONF[i % 5], t * 5 + i); }
    bits.count = n; bits.instanceMatrix.needsUpdate = true; if (bits.instanceColor) bits.instanceColor.needsUpdate = true;
    const f = [...plan.effects].reverse().find((e) => e.kind === "food" && e.start <= t && t < e.end); food.visible = !!f; if (f) { const p = by[f.who], h = p.hand.localToWorld(new THREE.Vector3(0, 0.02, 0.12)); if (f.from) { const q = by[f.from].hand.localToWorld(new THREE.Vector3(0, 0.02, 0.12)), k = ease(span(t, f.start, f.start + 0.35)); h.lerpVectors(q, h, k); h.y += Math.sin(k * Math.PI) * 0.5; } food.position.copy(h); const k = (f.size || 1) * (f.pop === false ? 1 : 1 + 0.6 * Math.exp(-6 * (t - f.start)) * Math.cos(18 * (t - f.start))); food.scale.setScalar(k); food.rotation.y = t * 1.5; }
    const shot = plan.shots.find((s) => s.start <= t && t < s.end) || plan.shots.at(-1), k = ease(span(t, shot.start, shot.end)), pos = shot.from.map((v, i) => mix(v, (shot.to || shot.from)[i], k)), look = shot.look.map((v, i) => mix(v, (shot.lookTo || shot.look)[i], k));
    let shake = 0; for (const e of list("shake", t)) shake = Math.max(shake, (e.power || 0.12) * (1 - (t - e.start) / (e.end - e.start)));
    cam.position.set(pos[0] + Math.sin(t * 61) * shake + Math.sin(t * 0.9) * 0.03, pos[1] + Math.sin(t * 73) * shake + Math.sin(t * 1.1) * 0.03, pos[2]); cam.fov = shot.fov || 50; cam.updateProjectionMatrix(); cam.lookAt(...look);
    renderer.render(scene, cam); g2.drawImage(renderer.domElement, 0, 0);
    const flash = list("flash", t)[0]; if (flash) { g2.fillStyle = `rgba(255,255,255,${0.75 * (1 - (t - flash.start) / (flash.end - flash.start))})`; g2.fillRect(0, 0, W, H); }
    words(t);
  }
  function outlined(text, x, y, size, fill, line = 0.2) { g2.font = `900 ${size}px "Kohinoor Devanagari","Devanagari MT",sans-serif`; g2.lineJoin = "round"; g2.lineWidth = size * line; g2.strokeStyle = "#15121c"; g2.strokeText(text, x, y); g2.fillStyle = fill; g2.fillText(text, x, y); }
  function words(t) {
    const s = W / 1080; g2.textBaseline = "middle"; g2.textAlign = "left";
    const c = plan.captions.find((c) => c.start <= t && t < c.end);
    if (c) { let size = 92 * s; g2.font = `900 ${size}px "Kohinoor Devanagari"`; const gap = size * 0.3, wide = () => c.words.reduce((a, w) => a + g2.measureText(w.text).width, 0) + gap * (c.words.length - 1); if (wide() > W * 0.86) { size *= (W * 0.86) / wide(); g2.font = `900 ${size}px "Kohinoor Devanagari"`; } const widths = c.words.map((w) => g2.measureText(w.text).width); let x = (W - widths.reduce((a, b) => a + b, 0) - gap * (widths.length - 1)) / 2; const y = H * (plan.captionY || 0.2); c.words.forEach((w, i) => { const on = w.start <= t && t < w.end; outlined(w.text, x, y - (on ? 6 * s : 0), size, on ? "#ffd21f" : "#ffffff"); x += widths[i] + gap; }); }
    const b = plan.banners.find((b) => b.start <= t && t < b.end);
    if (b) { const k = 1 + 0.35 * Math.exp(-7 * (t - b.start)) * Math.cos(20 * (t - b.start)); g2.save(); g2.translate(W / 2, H * b.y); g2.rotate(-0.035); g2.scale(k, k); let size = 74 * s; g2.font = `900 ${size}px "Kohinoor Devanagari"`; let w = g2.measureText(b.text).width; if (w > W * 0.8) { size *= (W * 0.8) / w; g2.font = `900 ${size}px "Kohinoor Devanagari"`; w = g2.measureText(b.text).width; } g2.fillStyle = "#15121c"; g2.beginPath(); g2.roundRect(-w / 2 - 44 * s, -size * 0.85, w + 88 * s, size * 1.7, 22 * s); g2.fill(); g2.fillStyle = b.colour || "#e6394a"; g2.beginPath(); g2.roundRect(-w / 2 - 34 * s, -size * 0.75, w + 68 * s, size * 1.5, 16 * s); g2.fill(); g2.fillStyle = "#fff"; g2.fillText(b.text, -w / 2, size * 0.04); g2.restore(); }
  }
  const frames = plan.only || Array.from({ length: Math.round(plan.duration * fps) }, (_, i) => i);
  await document.fonts.ready; const begun = performance.now();
  for (const i of frames) { draw(i / fps); const blob = await new Promise((r) => out.toBlob(r, "image/jpeg", 0.95)); const reply = await fetch(`frame/${i}`, { method: "POST", body: blob }); if (!reply.ok) throw new Error("frame refused"); }
  await fetch("done", { method: "POST", body: JSON.stringify({ frames: frames.length, seconds: (performance.now() - begun) / 1000, gpu }) });
}
main().catch((e) => fetch("failed", { method: "POST", body: String(e && e.stack || e) }));
