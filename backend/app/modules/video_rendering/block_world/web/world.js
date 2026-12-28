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

const ice = pattern("#bfe8f7", ["#d6f3fd", "#a5d9ee", "#ffffff"], 31), snow = pattern("#f6fbff", ["#ffffff", "#e3eef7"], 32), pine = pattern("#2f7d63", ["#3b9174", "#276b54", "#f4fbff"], 33);
const rock = pattern("#4a3f4f", ["#574a5d", "#3d3442"], 34), ember = pattern("#ff6a1f", ["#ffb02e", "#ffd95a", "#f04a12"], 35), sand = pattern("#f1d28b", ["#e6c477", "#f8dfa3"], 36), brick = pattern("#e0b264", ["#d3a354", "#ebc27a"], 37, (g) => { g.fillStyle = "#b98a43"; for (const y of [3, 7, 11, 15]) g.fillRect(0, y, 16, 1); for (const y of [0, 8]) g.fillRect(4, y, 1, 3); for (const y of [4, 12]) g.fillRect(11, y, 1, 3); });
const cactus = pattern("#4faa58", ["#3f9449", "#8fd694"], 38), candy = pattern("#ffd0e6", ["#ffc0dc", "#ffe3f0"], 39), choco = pattern("#7b4a2e", ["#6b3e26", "#8f5a3a"], 40), mint = pattern("#8fe8cf", ["#aef3df", "#79d8bd"], 41), stripe = pattern("#ffffff", ["#ffffff"], 42, (g) => { g.fillStyle = "#ff5a7a"; for (let i = 0; i < 16; i++) for (let k = 0; k < 16; k++) if ((i + k) % 8 < 4) g.fillRect(i, k, 1, 1); });
const moon = pattern("#c3c6d6", ["#b2b6c9", "#d3d6e4"], 43), crater = pattern("#8f93aa", ["#8388a0", "#9da1b6"], 44), metal = pattern("#e8edf5", ["#dbe2ee", "#f5f8fc"], 45, (g) => { g.fillStyle = "#aab4c6"; for (const [x, y] of [[1, 1], [14, 1], [1, 14], [14, 14]]) g.fillRect(x, y, 1, 1); }), darkTop = pattern("#3f6b62", ["#4a7a70", "#345a52"], 46), web = pattern("#5b4a6b", ["#6a5779", "#4d3e5c"], 47);
const tile = (c) => pattern(c, [c], 48, (g) => { g.strokeStyle = "rgba(255,255,255,.55)"; g.strokeRect(0.5, 0.5, 15, 15); });
Object.assign(KINDS, { ice: mat({ map: ice }), snow: mat({ map: snow }), pine: mat({ map: pine }), rock: mat({ map: rock }), ember: new THREE.MeshBasicMaterial({ map: ember }), sand: mat({ map: sand }), brick: mat({ map: brick }), cactus: mat({ map: cactus }), candy: mat({ map: candy }), choco: mat({ map: choco }), mint: mat({ map: mint }), stripe: mat({ map: stripe }), moon: mat({ map: moon }), crater: mat({ map: crater }), metal: mat({ map: metal }), darkTop: mat({ map: darkTop }), web: mat({ map: web }), lamp: new THREE.MeshBasicMaterial({ color: "#ffd76a" }), red: mat({ map: tile("#ff5964") }), blue: mat({ map: tile("#4c8dff") }), yellow: mat({ map: tile("#ffd23f") }), green: mat({ map: tile("#3ecf8e") }), purple: mat({ map: tile("#9b6bff") }) });

// Every place of the show: its light, its ground, and what stands there.
const DOOR_Z = -14.42; // just before the castle wall
const PLACES = {
  village: {},
  night: { sky: "#1c1f4a", fog: "#2c2f63", light: 1.7, sun: 1.7, sunColour: "#9db4ff", ground: "darkTop", under: "dirt", road: "stone", trees: ["web", "web"], stars: 1, clouds: 0 },
  playground: { ground: "grass", road: "path", trees: ["leaf", "leaf"], clear: 1 },
  lava: { sky: "#4a1420", fog: "#6b2020", light: 2.1, sun: 2.2, sunColour: "#ffb08a", ground: "rock", under: "rock", road: "rock", clouds: 0 },
  snow: { sky: "#cfe9ff", fog: "#e8f5ff", light: 2, sun: 2.2, ground: "snow", under: "ice", road: "ice", trees: ["pine", "pine"] },
  candy: { sky: "#ffd9f0", fog: "#ffe9f6", light: 2.2, sun: 2.3, ground: "candy", under: "choco", road: "choco" },
  desert: { sky: "#ffdf9e", fog: "#ffebc2", light: 2, sun: 2.8, ground: "sand", under: "sand", road: "brick" },
  space: { sky: "#0d0b26", fog: "#15123a", light: 1.5, sun: 2.6, ground: "moon", under: "crater", road: "crater", stars: 1, clouds: 0 },
};

function furnish(name, put, hill, scene) {
  const solid = (k, x0, x1, y0, y1, z0, z1) => { for (let x = x0; x <= x1; x++) for (let y = y0; y <= y1; y++) for (let z = z0; z <= z1; z++) put(k, x, y + 0.5, z); };
  if (name === "night") {
    for (const [x, z] of [[-4, -3], [4, -4], [-5, -10], [5, -10]]) { solid("bark", x, x, 0, 2, z, z); put("lamp", x, 3.5, z); }
    solid("stone", -5, 5, 0, 5, -18, -15); for (const x of [-6, -5, 5, 6]) solid("stone", x, x, 0, 9, -17, -16); solid("web", -2, 2, 6, 8, -17, -16); for (const [x, y] of [[-3, 3], [3, 3], [0, 7], [-5, 7], [5, 7]]) put("lamp", x, y + 0.5, -14.9); solid("bark", -1, 1, 0, 2, -14.95, -14.95);
  }
  if (name === "playground") {
    for (let x = -7; x <= 7; x++) for (let z = -9; z <= -2; z++) put(["red", "yellow", "blue", "green"][(((x + z) % 4) + 4) % 4], x, -0.46, z);
    solid("purple", -6, -4, 0, 2, -8, -6); for (let i = 0; i < 4; i++) put("yellow", -3 + i, 2.5 - i * 0.8, -7); solid("red", -6, -4, 5, 5, -8, -6); for (const [x, z] of [[-6, -8], [-4, -8], [-6, -6], [-4, -6]]) solid("yellow", x, x, 3, 4, z, z);
    for (const x of [2, 7]) solid("blue", x, x, 0, 4, -7, -7); solid("blue", 2, 7, 5, 5, -7, -7); for (const x of [3.6, 5.6]) { for (const d of [-0.35, 0.35]) { const rope = box(0.05, 3.4, 0.05, plain("#f3f3f3")); rope.position.set(x + d, 3.4, -7); scene.add(rope); } const seat = box(0.95, 0.12, 0.45, plain("#ff5964")); seat.position.set(x, 1.7, -7); scene.add(seat); }
    for (const x of [-3, 3]) solid("stripe", x, x, 0, 3, -14, -14); solid("stripe", -3, 3, 4, 4, -14, -14);
  }
  if (name === "lava") {
    for (let z = -26; z <= 2; z++) for (const s of [-1, 1]) for (let k = 0; k < 2; k++) put("ember", s * (5 + k + Math.round(Math.sin(z * 0.5))), -0.42, z);
    for (let i = 0; i < 26; i++) { const x = Math.round((rand(i + 8) - 0.5) * 34), z = -5 - Math.floor(rand(i + 40) * 20), h = 2 + Math.floor(rand(i + 3) * 6); if (Math.abs(x) > 7) { solid("rock", x, x + 1, 0, h, z, z + 1); if (i % 3 === 0) put("ember", x, h + 1.5, z); } }
    for (let r = 0; r < 9; r++) { const w = 9 - r; for (let x = -w; x <= w; x++) for (let z = 0; z < 2; z++) put(r > 6 || (x === 0 && r > 1) ? "ember" : "rock", x, r + 0.5, -20 + r * 0.3 - z); }
  }
  if (name === "snow") {
    for (let x = -3; x <= 3; x++) for (let y = 0; y <= 3; y++) for (let z = -3; z <= 3; z++) { const d = Math.hypot(x, y * 1.05, z); if (d <= 3.4 && d > 2.4 && !(z > 1 && Math.abs(x) < 1 && y < 2)) put((x + y + z) % 2 ? "ice" : "snow", x + 5, y + 0.5, z - 9); }
    for (const [s, y] of [[1.5, 0.7], [1.1, 1.9], [0.8, 2.8]]) { const b = box(s, s, s, plain("#ffffff")); b.position.set(-4.4, y, -4); scene.add(b); } const n = box(0.14, 0.14, 0.6, plain("#ff8a2b")); n.position.set(-4.4, 2.8, -3.4); scene.add(n); for (const d of [-0.2, 0.2]) { const e = box(0.12, 0.12, 0.05, plain("#22222c")); e.position.set(-4.4 + d, 3, -3.58); scene.add(e); }
  }
  if (name === "candy") {
    for (const [x, z, k] of [[-5, -6, "red"], [5, -5, "mint"], [-8, -11, "yellow"], [8, -11, "purple"], [2, -15, "red"], [-3, -17, "mint"]]) { solid("stripe", x, x, 0, 3, z, z); for (let a = -2; a <= 2; a++) for (let b = -2; b <= 2; b++) if (Math.hypot(a, b) < 2.4) put((a + b) % 2 ? k : "candy", x + a, 6.5 + b, z); }
    solid("choco", -2, 2, 0, 2, -12, -9); for (let r = 0; r < 3; r++) solid("candy", -3 + r, 3 - r, 3 + r, 3 + r, -13 + r, -8 - r); put("red", 0, 6.5, -10.5); solid("mint", 0, 0, 0, 1, -8.95, -8.95);
  }
  if (name === "desert") {
    for (let r = 0; r < 9; r++) solid("brick", -9 + r, 9 - r, r, r, -26 + r, -10 - r); solid("lamp", 0, 0, 0, 2, -9.9, -9.9); for (const s of [-1, 1]) { solid("brick", s * 4, s * 4, 0, 4, -7, -7); put("lamp", s * 4, 5.5, -7); }
    for (const [x, z] of [[-7, -4], [7, -3], [-10, -9], [11, -8]]) { solid("cactus", x, x, 0, 3, z, z); put("cactus", x + 1, 2.5, z); put("cactus", x + 1, 3.5, z); put("cactus", x - 1, 1.5, z); }
  }
  if (name === "space") {
    solid("metal", 3, 5, 0, 6, -11, -9); for (const [x, z] of [[2, -10], [6, -10], [4, -8]]) solid("red", x, x, 0, 1, z, z); solid("red", 4, 4, 7, 8, -10, -10); solid("red", 3, 5, 7, 7, -11, -9); put("glass", 4, 4.5, -8.9);
    solid("metal", -7, -4, 0, 2, -10, -7); solid("glass", -6, -5, 3, 3, -9, -8); solid("lamp", -5, -5, 1, 1, -6.95, -6.95);
    const ball = new THREE.Mesh(new THREE.IcosahedronGeometry(6, 1), new THREE.MeshBasicMaterial({ color: "#5ea0ff", fog: false })); ball.position.set(-14, 21, -50); const ring = box(19, 0.5, 5, new THREE.MeshBasicMaterial({ color: "#ffd38a", fog: false })); ring.rotation.set(0.35, 0, 0.35); ring.position.copy(ball.position); scene.add(ball, ring);
  }
}

function buildWorld(scene, name = "village", halfMoon = false) {
  const place = PLACES[name]; if (!place) throw new Error(`No such place: ${name}`);
  const cells = Object.fromEntries(Object.keys(KINDS).map((k) => [k, []]));
  const put = (k, x, y, z) => cells[k].push([x, y, z]);
  const hill = (x, z) => { const d = Math.max(0, Math.hypot(x, z + 2) - 15); return Math.floor(Math.min(6, d * 0.34 * (0.6 + 0.8 * rand(Math.floor(x / 4) * 13 + Math.floor(z / 4) * 7)))); };
  for (let x = -26; x <= 26; x++) for (let z = -30; z <= 12; z++) {
    const h = z > 4 ? 0 : hill(x, z), road = Math.abs(x - Math.round(Math.sin(z * 0.3) * 1.6)) <= 1 && h === 0;
    put(road ? place.road || "path" : place.ground || "grass", x, h - 0.5, z);
    for (let y = 0; y < h; y++) if (y > h - 4) put(place.under || "dirt", x, y - 0.5, z);
  }
  const tree = (x, z, kind, tall = 3) => {
    const g = hill(x, z);
    for (let y = 0; y < tall; y++) put("bark", x, g + y + 0.5, z);
    for (let a = -2; a <= 2; a++) for (let b = -2; b <= 2; b++) for (let c = 0; c < 3; c++) {
      const r = Math.abs(a) + Math.abs(b) + c; if (r <= 4 - (c === 2 ? 1 : 0) && !(Math.abs(a) === 2 && Math.abs(b) === 2)) put(kind, x + a, g + tall + c + 0.5, z + b);
    }
  };
  if (place.trees || name === "village") [[-6, -6, "leaf", 3], [6, -5, "pink", 3], [-9, -12, "pink", 4], [9, -12, "leaf", 4], [-13, -7, "leaf", 4], [13, -8, "leaf", 3], [2, -17, "pink", 4], [-4, -19, "leaf", 5], [17, -15, "pink", 5], [-17, -16, "leaf", 5], [-8, 1, "leaf", 3], [9, 0, "pink", 3]].forEach(([x, z, k, h]) => { if (!(place.clear && Math.abs(x) < 9 && z > -10) && !(name === "night" && Math.abs(x) < 6 && z < -12)) tree(x, z, place.trees ? place.trees[k === "leaf" ? 0 : 1] : k, h); });
  const house = (x0, z0, w, d) => {
    for (let x = 0; x < w; x++) for (let z = 0; z < d; z++) for (let y = 0; y < 3; y++) {
      const edge = x === 0 || z === 0 || x === w - 1 || z === d - 1; if (!edge) continue;
      const front = z === d - 1, door = front && x === (w >> 1) && y < 2, win = y === 1 && ((front && (x === 1 || x === w - 2)) || (!front && z === (d >> 1)));
      if (!door) put(win ? "glass" : y === 0 ? "stone" : "plank", x0 + x, y + 0.5, z0 + z);
    }
    for (let r = 0; r <= Math.floor((w + 1) / 2); r++) for (let z = -1; z <= d; z++) for (let x = r - 1; x <= w - r; x++) if (x === r - 1 || x === w - r) put("roof", x0 + x, 3.5 + r, z0 + z); else if ((z === 0 || z === d - 1)) put("plank", x0 + x, 3.5 + r, z0 + z);
  };
  if (name === "village") { house(-6, -13, 5, 4); house(3, -12, 5, 4); }
  furnish(name, put, hill, scene);
  const m = new THREE.Matrix4();
  for (const [k, list] of Object.entries(cells)) {
    if (!list.length) continue;
    const mesh = new THREE.InstancedMesh(CUBE, KINDS[k], list.length); mesh.castShadow = !["grass", "path", "dirt", "ember", "lamp", place.ground, place.road, place.under].includes(k) || ["stone", "rock", "brick", "choco"].includes(k); mesh.receiveShadow = true;
    list.forEach((p, i) => mesh.setMatrixAt(i, m.makeTranslation(...p))); mesh.frustumCulled = false; scene.add(mesh);
  }
  const colours = ["#ff6b81", "#ffd54a", "#ffffff", "#b48cff"];
  if (["village", "playground"].includes(name)) for (let i = 0; i < 90; i++) {
    if (place.clear && Math.floor(rand(i + 700) * 14) - 11 < -1 && Math.abs(Math.floor(rand(i + 500) * 26) - 13) < 8) continue;
    const x = Math.floor(rand(i + 500) * 26) - 13, z = Math.floor(rand(i + 700) * 14) - 11; if (Math.abs(x) < 3 || hill(x, z)) continue;
    const s = box(0.06, 0.3, 0.06, plain("#3f9a50")); s.position.set(x + 0.2, 0.15, z); const f = box(0.2, 0.16, 0.2, plain(colours[i % 4], 0.25)); f.position.set(x + 0.2, 0.36, z); scene.add(s, f);
  }
  const clouds = new THREE.Group();
  if (place.clouds !== 0) for (let i = 0; i < 12; i++) for (let j = 0; j < 4; j++) {
    const c = box(3 + rand(i * 9 + j) * 3, 0.9, 2 + rand(i * 5 + j) * 2, plain("#ffffff", 0.45)); c.castShadow = false;
    c.position.set((rand(i + 31) - 0.5) * 70 + j * 1.8, 15 + rand(i + 3) * 8 + (j % 2) * 0.6, -34 - rand(i + 77) * 16 + (j % 2)); clouds.add(c);
  }
  if (place.stars) { const dot = new THREE.MeshBasicMaterial({ color: "#ffffff", fog: false }); for (let i = 0; i < 140; i++) { const s = new THREE.Mesh(CUBE, dot); s.scale.setScalar(0.12 + rand(i) * 0.3); s.position.set((rand(i + 11) - 0.5) * 100, 4 + rand(i + 22) * 48, -56); scene.add(s); } }
  if (name === "night") { const m = new THREE.Mesh(new THREE.BoxGeometry(halfMoon ? 3 : 7, 7, 1), new THREE.MeshBasicMaterial({ color: "#fff3c4", fog: false })); m.position.set(halfMoon ? 7 : 9, 25, -52); scene.add(m); if (halfMoon) for (const y of [-3, 0, 2]) { const tooth = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), m.material); tooth.position.set(9, 25 + y, -52); scene.add(tooth); } }
  scene.add(clouds); return { clouds, place };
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
    this.extras(add, hair, plain, W, hs);
    if (monster && !look.noHorns) { for (const s of [-1, 1]) { const h = add(0.16, 0.36, 0.16, plain("#ffe2a8"), s * 0.3, hs + 0.12, 0); h.rotation.z = -s * 0.35; } add(0.3, 0.16, 0.3, plain(look.trim), 0, hs + 0.02, 0); const b = box(0.4 * W, 0.4, 0.03, plain("#c9a5f7")); b.position.set(0, -0.02, 0.18 * W); this.body.add(b); this.pocket.visible = false; for (let i = 0; i < 4; i++) { const f = box(0.12, 0.12, 0.05, plain(look.trim)); f.position.set((i - 1.5) * 0.18, 0.24, -0.18 * W); this.body.add(f); } }
    this.base = this.scale = look.scale || 1; g.scale.setScalar(this.scale); this.phase = rand(id.length * 7 + id.charCodeAt(0)) * 6;
  }
  // Everything that makes a character its own: hair, hats, capes, wings, tails.
  extras(add, hair, plain, W, hs) {
    const L = this.look, g = this.root, on = (x) => (L.extras || []).includes(x), accent = plain(L.accent || "#ffd23f", 0.15);
    const body = (w, h, d, m, x, y, z) => { const b = box(w, h, d, m); b.position.set(x, y, z); this.body.add(b); return b; };
    if (L.style === "swoop") { for (let i = 0; i < 4; i++) { const b = add(0.24, 0.2 + i * 0.05, hs * 0.9, i === 2 ? accent : hair, -0.28 + i * 0.2, hs + 0.08 + i * 0.03, 0.03); b.rotation.z = -0.2; } add(0.3, 0.16, 0.12, hair, 0.2, hs * 0.88, hs * 0.47); }
    if (L.style === "buns") { for (const s of [-1, 1]) { add(0.32, 0.32, 0.32, hair, s * 0.36, hs + 0.12, -0.05); add(0.36, 0.08, 0.36, accent, s * 0.36, hs + 0.02, -0.05); } add(hs + 0.07, 0.13, 0.1, hair, 0, hs * 0.88, hs * 0.46); for (const s of [-1, 1]) add(0.12, 0.4, 0.1, hair, s * hs * 0.47, hs * 0.6, hs * 0.46); }
    if (L.style === "granny") { add(0.4, 0.34, 0.4, hair, 0, hs + 0.16, -0.12); add(hs + 0.1, 0.13, hs + 0.08, accent, 0, hs * 0.86, 0); for (const y of [0.05, -0.12]) { const b = add(0.1, 0.34, 0.05, accent, 0.26, hs * 0.72 + y, -hs * 0.56); b.rotation.z = 0.4; } }
    if (on("goggles")) { add(hs + 0.09, 0.1, hs + 0.08, plain("#3a2f2a"), 0, hs * 0.93, 0); for (const s of [-1, 1]) { add(0.26, 0.2, 0.08, accent, s * 0.17, hs * 0.96, hs * 0.53); add(0.17, 0.12, 0.04, plain("#8ff0ff", 0.5), s * 0.17, hs * 0.96, hs * 0.59); } }
    if (on("scarf")) { const s = box(0.64 * W, 0.16, 0.46 * W, accent); s.position.y = 1.17; g.add(s); this.cape = new THREE.Group(); this.cape.position.set(0.15, 0.34, -0.2 * W); const t = box(0.2, 0.62, 0.05, accent); t.position.y = -0.3; this.cape.add(t); this.body.add(this.cape); }
    if (on("cape")) { this.cape = new THREE.Group(); this.cape.position.set(0, 0.32, -0.2 * W); const t = box(0.72 * W, 1.05, 0.05, accent); t.position.y = -0.52; this.cape.add(t); this.body.add(this.cape); }
    if (on("overalls")) { body(0.4 * W, 0.36, 0.03, accent, 0, -0.1, 0.18 * W); for (const s of [-1, 1]) body(0.09, 0.62, 0.38 * W, accent, s * 0.17 * W, 0.01, 0); body(0.6 * W, 0.14, 0.38 * W, plain("#7a4a26"), 0, -0.27, 0); body(0.12, 0.2, 0.08, plain("#c9d2de"), 0.22 * W, -0.3, 0.2 * W); this.pocket.visible = false; }
    if (on("moss")) { const m = plain("#5fc46a"), c = plain("#5d6370"); add(hs + 0.05, 0.16, hs + 0.04, m, 0, hs * 0.96, 0); add(0.3, 0.16, 0.26, m, -0.2, hs * 0.82, hs * 0.4); add(0.08, 0.26, 0.08, plain("#3f9a50"), 0.18, hs + 0.14, 0); add(0.2, 0.18, 0.2, plain("#ff7ab8", 0.2), 0.18, hs + 0.3, 0); body(0.24, 0.16, 0.05, m, -0.18 * W, 0.2, 0.18 * W); body(0.05, 0.3, 0.02, c, 0.1, 0, 0.18 * W); body(0.2, 0.05, 0.02, c, 0.18, -0.1, 0.18 * W); this.pocket.visible = false; }
    if (on("dragon")) { this.wings = [-1, 1].map((s) => { const w = new THREE.Group(); w.position.set(s * 0.22, 0.2, -0.2); const a = box(0.6, 0.44, 0.05, accent), b = box(0.34, 0.3, 0.05, accent); a.position.set(s * 0.32, 0.14, 0); b.position.set(s * 0.72, 0.22, 0); w.add(a, b); this.body.add(w); return w; }); add(0.4, 0.2, 0.24, plain(L.trim), 0, hs * 0.17, hs * 0.58); for (const s of [-1, 1]) { const h = add(0.12, 0.26, 0.12, plain("#fff0c2"), s * 0.22, hs + 0.1, -0.1); h.rotation.z = -s * 0.3; } for (let i = 0; i < 3; i++) add(0.12, 0.18, 0.14, accent, 0, hs + 0.05, 0.2 - i * 0.24); body(0.36, 0.42, 0.03, plain(L.trim), 0, -0.04, 0.18 * W); this.tail2 = new THREE.Group(); this.tail2.position.set(0, -0.2, -0.18); for (let i = 0; i < 4; i++) { const b = box(0.24 - i * 0.04, 0.22 - i * 0.04, 0.24, plain(i === 3 ? L.accent : L.skin)); b.position.set(0, -i * 0.03, -0.1 - i * 0.2); this.tail2.add(b); } this.body.add(this.tail2); this.pocket.visible = false; }
    if (on("crown")) { add(hs * 0.9, 0.14, hs * 0.86, accent, 0, hs + 0.05, 0); for (const x of [-0.28, 0, 0.28]) { add(0.14, 0.26, 0.14, accent, x, hs + 0.2, hs * 0.36); add(0.09, 0.09, 0.05, plain("#ff3d7f", 0.5), x, hs + 0.16, hs * 0.48); } }
    if (on("moustache")) for (const s of [-1, 1]) { const b = add(0.24, 0.08, 0.06, hair, s * 0.13, hs * 0.32, hs * 0.5); b.rotation.z = s * 0.25; add(0.07, 0.15, 0.06, hair, s * 0.27, hs * 0.38, hs * 0.5); }
    if (on("glitch")) for (let i = 0; i < 9; i++) (i % 2 ? body : add)(0.13, 0.13, 0.13, plain(["#39ff9c", "#ff3d7f", "#36d6ff"][i % 3], 0.6), (rand(i) - 0.5) * 0.85, (rand(i + 5) - (i % 2 ? 0.5 : 0)) * 0.6, (rand(i + 9) - 0.5) * 0.5);
    if (on("turban")) { add(hs + 0.16, 0.24, hs + 0.14, accent, 0, hs * 1.0, 0); add(hs * 0.8, 0.18, hs * 0.8, accent, 0, hs * 1.2, 0); add(0.16, 0.2, 0.06, plain("#ff3d5a", 0.4), 0, hs * 1.06, hs * 0.58); }
    if (on("bandage")) { const b = plain("#f3ead2"); add(hs + 0.05, 0.12, hs + 0.05, b, 0, hs * 0.93, 0); body(0.58 * W, 0.1, 0.36 * W, b, 0, 0.05, 0); const e = body(0.3, 0.12, 0.05, plain("#c1444f"), 0, 0.22, 0.19 * W); e.rotation.z = 0; body(0.1, 0.34, 0.05, plain("#c1444f"), 0, 0.02, 0.19 * W); }
  }
  at(t, plan) {
    const acts = plan.actions.filter((a) => a.who === this.id && a.start <= t), g = this.root;
    let pos = null, turn = 0, size = 1; for (const a of acts) { if (a.size !== undefined) size = mix(size, a.size, a.start < 0 ? 1 : ease(span(t, a.start, a.start + 0.45))); if (a.to) { const k = a.hop ? span(t, a.start, a.end) : ease(span(t, a.start, a.end)), from = a.from || pos || a.to; pos = from.map((v, i) => mix(v, a.to[i], k)); if (a.hop) pos[1] += Math.abs(Math.sin(k * Math.PI * a.hop)) * 0.45; } if (a.turn !== undefined) turn = mix(turn, a.turn, ease(span(t, a.start, a.start + 0.25))); }
    g.visible = !!pos; if (!pos) return; this.scale = this.base * size; g.scale.setScalar(this.scale);
    let roll = 0; const look2 = [...acts].reverse().find((a) => a.head !== undefined && t < a.end);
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
      case "wave": aR = [-2.7, 0.35 + Math.sin(t * 11) * 0.35]; break;
      case "fall": { const k = ease(local / 0.35); roll = 1.5 * k; y = 0.24 * k; aL = [-0.9, -0.5]; aR = [-0.9, 0.5]; legs = Math.sin(t * 9) * 0.25 * k; break; }
      case "touch": aR = [-1.35 * ease(local / 0.3), -0.1]; lean = 0.12; break;
    }
    sit = act.sit ? 1 : 0;
    g.position.set(pos[0], pos[1] + y * this.scale - sit * 0.42 * this.scale, pos[2]); g.rotation.set(lean, turn, roll);
    this.body.scale.y = 1 + breathe; this.head.rotation.set(nod, look2 ? look2.head * ease(span(t, look2.start, look2.start + 0.25)) : 0, tilt); this.head.position.y = 1.17 + breathe;
    this.armL.rotation.set(aL[0], 0, aL[1]); this.armR.rotation.set(aR[0], 0, aR[1]);
    if (sit) { this.legL.rotation.set(-1.45, 0, -0.18); this.legR.rotation.set(-1.45, 0, 0.18); } else { this.legL.rotation.set(-legs, 0, 0); this.legR.rotation.set(legs, 0, 0); }
    if (this.tail) this.tail.rotation.z = 0.22 + Math.sin(t * 5 + p) * 0.14;
    if (this.cape) this.cape.rotation.x = 0.14 + Math.abs(lean) * 1.6 + Math.sin(t * 5 + p) * 0.08;
    if (this.wings) this.wings.forEach((w, i) => { w.rotation.y = (i ? -1 : 1) * (0.25 + Math.sin(t * (act.do === "fly" ? 18 : 6)) * 0.45); });
    if (this.tail2) this.tail2.rotation.y = Math.sin(t * 4 + p) * 0.35;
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
// Small things people hold or that lie on the ground, all built from blocks.
function thing(kind, colour) {
  const g = new THREE.Group(), gold = plain("#ffcf3f", 0.25), wood = plain("#9a6234"), c = plain(colour || { ball: "#ffffff", balloon: "#ff5d73", gift: "#ff5d73", box: "#c98f4e", apple: "#e23b3b" }[kind] || "#ffcf3f", 0.12);
  const b = (w, h, d, m, x = 0, y = 0, z = 0) => { const k = box(w, h, d, m); k.position.set(x, y, z); g.add(k); return k; };
  if (kind === "ball") { const m = new THREE.Mesh(new THREE.IcosahedronGeometry(0.27, 1), c); m.castShadow = true; g.add(m); for (let i = 0; i < 6; i++) { const a = i * 1.05; b(0.14, 0.14, 0.14, plain("#22222c"), Math.cos(a) * 0.2, Math.sin(i * 2.1) * 0.16, Math.sin(a) * 0.2); } }
  else if (kind === "sword") { b(0.12, 0.9, 0.06, plain("#bff4ff", 0.3), 0, 0.5); b(0.42, 0.1, 0.12, gold, 0, 0.04); b(0.1, 0.26, 0.1, wood, 0, -0.12); }
  else if (kind === "treasure_chest") { b(0.8, 0.4, 0.5, wood); b(0.84, 0.2, 0.54, plain("#b87a42"), 0, 0.3); b(0.16, 0.22, 0.06, gold, 0, 0.16, 0.28); for (const x of [-0.36, 0.36]) b(0.08, 0.62, 0.56, gold, x, 0.1); }
  else if (kind === "rocket") { b(0.9, 2.2, 0.9, plain("#f4f6fb"), 0, 1.3); b(0.6, 0.5, 0.6, plain("#ff5964"), 0, 2.65); b(0.3, 0.3, 0.3, plain("#ff5964"), 0, 3.0); for (const x of [-0.6, 0.6]) b(0.3, 0.8, 0.5, plain("#ff5964"), x, 0.5); b(0.4, 0.4, 0.06, plain("#7fdcff", 0.4), 0, 1.7, 0.46); }
  else if (kind === "gift") { b(0.5, 0.5, 0.5, c); b(0.12, 0.52, 0.52, gold); b(0.52, 0.52, 0.12, gold); b(0.3, 0.12, 0.12, gold, 0, 0.3); }
  else if (kind === "coin") { b(0.4, 0.28, 0.08, gold); b(0.28, 0.4, 0.08, gold); b(0.1, 0.2, 0.1, plain("#fff2b0", 0.4)); }
  else if (kind === "map") { b(0.66, 0.46, 0.04, plain("#f3e2b0")); for (let i = 0; i < 5; i++) b(0.07, 0.05, 0.05, plain("#c0392b"), -0.22 + i * 0.1, -0.1 + (i % 2) * 0.1); b(0.1, 0.1, 0.06, plain("#c0392b"), 0.26, 0.12); }
  else if (kind === "crown") { b(0.5, 0.14, 0.5, gold); for (const x of [-0.2, 0, 0.2]) b(0.1, 0.24, 0.1, gold, x, 0.16, 0.2); }
  else if (kind === "apple") { b(0.32, 0.3, 0.32, c); b(0.05, 0.12, 0.05, wood, 0, 0.2); b(0.14, 0.05, 0.08, plain("#4fae4a"), 0.08, 0.22); }
  else if (kind === "key") { b(0.1, 0.5, 0.08, gold, 0, -0.06); b(0.32, 0.1, 0.08, gold, 0, 0.36); b(0.32, 0.1, 0.08, gold, 0, 0.18); b(0.1, 0.24, 0.08, gold, -0.13, 0.27); b(0.1, 0.24, 0.08, gold, 0.13, 0.27); b(0.18, 0.08, 0.08, gold, 0.1, -0.26); }
  else if (kind === "balloon") { b(0.44, 0.52, 0.44, c, 0, 0.9); b(0.12, 0.08, 0.12, c, 0, 0.6); b(0.025, 0.6, 0.025, plain("#ffffff"), 0, 0.28); }
  else if (kind === "star") { for (const [w, h] of [[0.6, 0.18], [0.18, 0.6], [0.38, 0.38]]) b(w, h, 0.14, gold); }
  else if (kind === "trophy") { b(0.4, 0.36, 0.4, gold, 0, 0.3); b(0.1, 0.2, 0.1, gold, 0, 0.04); b(0.34, 0.12, 0.34, wood, 0, -0.1); for (const x of [-0.27, 0.27]) b(0.1, 0.22, 0.1, gold, x, 0.32); }
  else { b(0.56, 0.5, 0.56, c); b(0.58, 0.08, 0.58, plain("#8a5a2c"), 0, 0.12); }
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
  const world = buildWorld(scene, plan.place, plan.half_moon), cam = new THREE.PerspectiveCamera(50, W / H, 0.1, 120);
  { const p = world.place; if (p.sky) scene.background.set(p.sky); if (p.fog) scene.fog.color.set(p.fog); if (p.light) sky.intensity = p.light; if (p.sun) sun.intensity = p.sun; if (p.sunColour) sun.color.set(p.sunColour); }
  const people = Object.entries(plan.characters).map(([id, look]) => { const p = new Person(id, look); scene.add(p.root); return p; }), by = Object.fromEntries(people.map((p) => [p.id, p]));
  const magic = new THREE.Group(), core = box(0.8, 0.8, 0.8, mat({ map: pattern("#7b5cff", ["#9a82ff", "#6547ea"], 21, (g) => { g.fillStyle = "#ffe566"; g.fillRect(6, 3, 4, 10); g.fillRect(3, 6, 10, 4); g.fillRect(5, 5, 6, 6); }), emissive: "#7b5cff", emissiveIntensity: 0.55 })); magic.add(core); scene.add(magic);
  let door = null; if (plan.door !== undefined && plan.place === "night") { const hole = box(3, 3, 0.04, new THREE.MeshBasicMaterial({ color: "#0b0914" })); hole.position.set(0, 1.5, DOOR_Z); door = new THREE.Group(); const leafs = box(3, 3, 0.3, mat({ map: bark })); leafs.position.set(0, 1.5, 0.2); door.add(leafs); door.position.set(0, 0.03, DOOR_Z); scene.add(hole, door); }
  const things = (plan.things || []).map((k) => { const m = thing(k.kind, k.colour), low = new THREE.Box3().setFromObject(m).min.y; scene.add(m); return { ...k, m, low }; });
  const food = samosa(); scene.add(food); const bits = sparks(scene, 900), out = document.createElement("canvas"); out.width = W; out.height = H; const g2 = out.getContext("2d");
  const info = renderer.getContext().getExtension("WEBGL_debug_renderer_info"); const gpu = info ? renderer.getContext().getParameter(info.UNMASKED_RENDERER_WEBGL) : "";

  const list = (kind, t) => plan.effects.filter((e) => e.kind === kind && e.start <= t && t < e.end);
  let n = 0; const spark = (x, y, z, s, colour, spin = 0) => { if (n >= 900) return; Q.setFromEuler(E3.set(spin, spin * 1.3, 0)); bits.setMatrixAt(n, M.compose(V.set(x, y, z), Q, SC.setScalar(s))); bits.setColorAt(n, COL.set(colour)); n++; };
  const spot = (e, up = 1) => { if (e.at) return e.at; const p = by[e.who]; return [p.root.position.x, p.root.position.y + up * p.scale, p.root.position.z]; };

  function draw(t) {
    for (const p of people) p.at(t, plan);
    world.clouds.position.x = t * 0.35; n = 0; glow.intensity = 0;
    const mg = plan.effects.find((e) => e.kind === "magic" && t < e.end); magic.visible = !!mg; if (mg) { magic.position.set(mg.at[0], mg.at[1] + Math.sin(t * 3) * 0.1, mg.at[2]); magic.rotation.y = t * 1.6; const k = mg.pop && t > mg.pop ? 1 + Math.sin((t - mg.pop) * 40) * 0.12 : 1; magic.scale.setScalar(k * (mg.size || 1)); for (let i = 0; i < 26; i++) { const a = i * 2.4 + t * 1.5, u = (rand(i) + t * 0.5) % 1; spark(mg.at[0] + Math.cos(a) * 0.85, mg.at[1] - 0.6 + u * 1.7, mg.at[2] + Math.sin(a) * 0.85, 0.07 * (1 - u) + 0.02, i % 2 ? "#ffe566" : "#c7b6ff", a); } glow.color.set("#a48bff"); glow.intensity = 3; glow.position.set(...mg.at); }
    for (const e of list("fire", t)) { const p = by[e.who]; for (const arm of [p.armL, p.armR]) { const h = arm.localToWorld(new THREE.Vector3(0, -0.6, 0)); for (let i = 0; i < 60; i++) { const u = (rand(i) + t * (1.4 + rand(i + 5))) % 1, a = rand(i + 50) * 6.28 + t * 2; spark(h.x + Math.cos(a) * 0.17 * (1 - u), h.y - 0.05 + u * 0.95, h.z + Math.sin(a) * 0.17 * (1 - u), 0.17 * (1 - u) + 0.03, WARM[Math.min(3, Math.floor(u * 4))], a); } glow.position.copy(h); } glow.color.set("#ff9a3c"); glow.intensity = 5 + Math.sin(t * 31) * 1.2; }
    for (const e of list("wind", t)) { const s = spot(e, 0); for (let i = 0; i < 46; i++) { const u = (rand(i) + t * 1.5) % 1, a = i * 2.1 + t * 7; spark(s[0] + Math.cos(a) * (0.2 + u * 0.5), s[1] + 0.15 - u * 1.3, s[2] + Math.sin(a) * (0.2 + u * 0.5), 0.15 * (1 - u) + 0.03, i % 3 ? "#ffffff" : "#bdeaff", a); } }
    for (const e of list("lightning", t)) { const p = by[e.who], step = Math.floor(t * 14); for (const [k, arm] of [p.armL, p.armR].entries()) { const h = arm.localToWorld(new THREE.Vector3(0, -0.6, 0)); for (let b = 0; b < 3; b++) { let x = h.x, y = h.y, z = h.z; for (let i = 0; i < 16; i++) { x += (rand(step * 3 + i + b * 40 + k * 90) - 0.5) * 0.26 + (k ? 0.05 : -0.05) * (b - 0.4); y += 0.13; z += (rand(step + i * 5 + b * 17) - 0.5) * 0.14; spark(x, y, z, 0.085 - i * 0.003, i % 3 ? "#8ff4ff" : "#ffffff", 0); } } glow.position.copy(h); } glow.color.set("#7fe9ff"); glow.position.z += 0.5; glow.intensity = 1.6 + (step % 3) * 1.2; }
    for (const e of list("burst", t)) { const u = (t - e.start) / (e.end - e.start), s = spot(e, e.up ?? 1); for (let i = 0; i < 70; i++) { const a = rand(i) * 6.28, b = rand(i + 20) * 2.4 - 0.7, r = (0.5 + rand(i + 40)) * 2 * (1 - (1 - u) ** 3); spark(s[0] + Math.cos(a) * r, s[1] + b * r * 0.8 - u * u * 1.2, s[2] + Math.sin(a) * r, 0.16 * (1 - u), (e.colours || CONF)[i % (e.colours || CONF).length], a + t * 6); } }
    for (const e of list("dust", t)) { const u = (t - e.start) / (e.end - e.start), s = spot(e, 0); for (let i = 0; i < 40; i++) { const a = rand(i) * 6.28; spark(s[0] + Math.cos(a) * (0.6 + u * 2), s[1] + 0.1 + rand(i + 3) * u * 0.8, s[2] + Math.sin(a) * (0.6 + u * 2), 0.26 * (1 - u), i % 2 ? "#e8d9b5" : "#cdb88c", a); } }
    for (const e of list("hearts", t)) { const s = spot(e, 2.1); for (let i = 0; i < 5; i++) { const u = (i / 5 + (t - e.start) * 0.6) % 1, x = s[0] + (i - 2) * 0.42 + Math.sin(t * 3 + i) * 0.1, y = s[1] + u * 1.4, q = 0.085 * (1 - u * 0.5); for (const [a, b] of [[-1, 1], [1, 1], [-1.5, 0], [-0.5, 0], [0.5, 0], [1.5, 0], [-1, -1], [0, -1], [1, -1], [0, -2]]) spark(x + a * q, y + b * q, s[2] + 0.5, q, "#ff4d6d", 0); } }
    for (const e of list("confetti", t)) for (let i = 0; i < 170; i++) { const u = (rand(i) + (t - e.start) * 0.42) % 1; spark((rand(i + 60) - 0.5) * 7 + Math.sin(t * 2 + i) * 0.2, 5.2 - u * 6, (rand(i + 90) - 0.5) * 5, 0.075, CONF[i % 5], t * 5 + i); }
    bits.count = n; bits.instanceMatrix.needsUpdate = true; if (bits.instanceColor) bits.instanceColor.needsUpdate = true;
    const f = [...plan.effects].reverse().find((e) => e.kind === "food" && e.start <= t && t < e.end); food.visible = !!f; if (f) { const p = by[f.who], h = p.hand.localToWorld(new THREE.Vector3(0, 0.02, 0.12)); if (f.from) { const q = by[f.from].hand.localToWorld(new THREE.Vector3(0, 0.02, 0.12)), k = ease(span(t, f.start, f.start + 0.35)); h.lerpVectors(q, h, k); h.y += Math.sin(k * Math.PI) * 0.5; } food.position.copy(h); const k = (f.size || 1) * (f.pop === false ? 1 : 1 + 0.6 * Math.exp(-6 * (t - f.start)) * Math.cos(18 * (t - f.start))); food.scale.setScalar(k); food.rotation.y = t * 1.5; }
    for (const k of things) {
      k.m.visible = k.start <= t && t < k.end; if (!k.m.visible) continue;
      if (k.who) { k.m.position.copy(by[k.who].hand.localToWorld(new THREE.Vector3(0, 0.05, 0.14))); k.m.rotation.set(0, Math.sin(t * 1.5) * 0.3, 0); k.m.scale.setScalar(0.9 * by[k.who].scale); continue; }
      const u = span(t, k.from_t, k.to_t), at = k.at.map((v, i) => mix(v, k.to[i], ease(u))), moved = Math.abs(k.to[0] - k.at[0]) > 0.3; let y = 0;
      if (k.do === "jump" || (moved && k.kind === "ball")) y = Math.abs(Math.sin(u * Math.PI * 3)) * 0.7 * (1 - u * 0.5); if (k.do === "fly" || k.do === "rise") y = u * u * 7; if (k.do === "float") y = 0.9 + Math.sin(t * 2) * 0.15; if (k.do === "fall") y = 5 * (1 - u * u);
      k.m.position.set(at[0], at[1] + y - k.low, at[2]); k.m.rotation.set(0, k.do === "spin" || ["coin", "star", "key"].includes(k.kind) ? t * 3 : 0.35, moved && k.kind === "ball" ? -u * 9 : 0);
      if (k.kind === "rocket" && y > 0) for (let i = 0; i < 50; i++) { const q = (rand(i) + t * 2) % 1; spark(at[0] + (rand(i + 7) - 0.5) * 0.7, y - q * 1.6, at[2] + (rand(i + 9) - 0.5) * 0.7, 0.26 * (1 - q) + 0.05, WARM[Math.min(3, Math.floor(q * 4))], i); }
    }
    bits.count = n; bits.instanceMatrix.needsUpdate = true; if (bits.instanceColor) bits.instanceColor.needsUpdate = true;
    if (door) { const u = span(t, plan.door, plan.door + 0.5); door.rotation.x = u * u * Math.PI * 0.49; }  // the castle's door falls out of its frame
    const shot = plan.shots.find((s) => s.start <= t && t < s.end) || plan.shots.at(-1), k = ease(span(t, shot.start, shot.end)), pos = shot.from.map((v, i) => mix(v, (shot.to || shot.from)[i], k)), look = shot.look.map((v, i) => mix(v, (shot.lookTo || shot.look)[i], k));
    let shake = 0; for (const e of list("shake", t)) shake = Math.max(shake, (e.power || 0.12) * (1 - (t - e.start) / (e.end - e.start)));
    cam.position.set(pos[0] + Math.sin(t * 61) * shake + Math.sin(t * 0.9) * 0.03, pos[1] + Math.sin(t * 73) * shake + Math.sin(t * 1.1) * 0.03, pos[2]); cam.fov = shot.fov || 50; cam.updateProjectionMatrix(); cam.lookAt(...look);
    renderer.render(scene, cam); g2.drawImage(renderer.domElement, 0, 0);
    const flash = list("flash", t)[0]; if (flash) { g2.fillStyle = `rgba(255,255,255,${0.75 * (1 - (t - flash.start) / (flash.end - flash.start))})`; g2.fillRect(0, 0, W, H); }
    words(t);
  }
  function outlined(text, x, y, size, fill, line = 0.2) { g2.font = `900 ${size}px "Kohinoor Devanagari","Devanagari MT",sans-serif`; g2.lineJoin = "round"; g2.lineWidth = size * line; g2.strokeStyle = "#15121c"; g2.strokeText(text, x, y); g2.fillStyle = fill; g2.fillText(text, x, y); }
  function words(t) {
    const s = Math.min(W, H) / 1080; g2.textBaseline = "middle"; g2.textAlign = "left";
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
