import * as THREE from "./three.module.js";
import { FONT, FX, V, add, box, cel, clamp, noise, paint, place, rand, scatter, smooth } from "./kit.js";
import { soft } from "./vehicles.js";
// Two more places for the lands builder: a village in the hills and a bazaar.
export const STREETS = {
  village: { sky: ["#2487ea", "#8ed4f7", "#fff1d2", true], fog: ["#d9eede", 120, 640], hemi: ["#f4fbff", "#93b47c"], sun: "#fff0c8", dust: "#dcbc8c", glow: "#6a5438", mark: "#8a6238", road: "#cfa270", edge: "#a9c862", rut: "#b08455", rock: "#a39b92", slab: "#c79a68",
    shade: (sl, n) => (sl > 1.15 ? (n > 0.5 ? "#b98755" : "#a5743f") : n > 0.62 ? "#a6d84e" : n > 0.35 ? "#7cc53f" : "#5fb03a"),
    rise: (d, side, wob, fine) => { const k = side > 0 ? smooth((d - 8.6) / 60) * (wob * 26 + 14) : -smooth((d - 10) / 60) * (wob * 16 + 12); const step = 2.6, f = k / step - Math.floor(k / step); return (Math.floor(k / step) + smooth((f - 0.72) / 0.28)) * step + fine * 0.35; },
    air: { c: "#ffb3d4", n: 160, s: [0.11, 0.07], v: [2.0, -1.1] } },
  bazaar: { sky: ["#2b86e6", "#9ad8f5", "#ffeecb", true], fog: ["#f3e3c6", 90, 460], hemi: ["#fff6e6", "#c79a78"], sun: "#fff0cc", dust: "#e6cfa6", glow: "#6b563c", mark: "#3f3c48", road: "#83808f", edge: "#d9b98a", rut: "#777484", rock: "#c8a883", slab: "#a9a5bf", rocks: 0,
    shade: (sl, n) => (n > 0.55 ? "#e2c596" : "#d6b684"), rise: (d) => smooth((d - 60) / 60) * 6, air: { c: "#ffd23f", n: 130, s: [0.1, 0.07], v: [1.2, -0.9] } } };
const pick = (list, k) => list[Math.floor(k * 0.9999 * list.length)];
const SIGNS = ["गरम समोसे", "जलेबी घर", "चाय की चाय", "पगड़ी महल", "चश्मा घर", "साड़ी सागर", "लस्सी राजा", "खिलौना नगर", "मिठाई मंदिर", "चूड़ी वाला", "किताबें", "जूता जंक्शन", "पान पैलेस", "मसाला मार्ट", "नानी का ढाबा", "घड़ी घर"];

export function street(scene, plan, { T, n, near, ground, items, put, posts, cones, keep }) {
  if (plan.world === "village") {
    const tr = [], leaf = [], tuft = [], flower = [], peak = [], mx = T[n >> 1][0], mz = T[n >> 1][2];
    items(520, 60, 11.5, (p, s, a) => { const h = (2.6 + rand(a) * 2) * s; tr.push({ p: p.clone().setY(p.y + h / 2), s: [s, h, s], c: "#7a4e32" }); const pink = a % 5 === 0; for (let b = 0; b < 5; b++) leaf.push({ p: V(p.x + (rand(a + b * 3) - 0.5) * 3 * s, p.y + h + (rand(a + b) - 0.25) * 1.7 * s, p.z + (rand(a + b * 7) - 0.5) * 3 * s), s: (1.05 + rand(b + a) * 0.75) * s, c: pink ? ["#ff9ec8", "#ffc1dc"][b % 2] : ["#2f9a4c", "#4cb84a", "#268a48"][b % 3] }); });
    items(1500, 12, 8.7, (p, s, a) => { if (a % 7 === 0) flower.push({ p: p.clone().setY(p.y + 0.35 * s), s: 0.15 * s, c: pick(["#ff4d8d", "#ffd23f", "#ffffff", "#b56bff"], rand(a)) }); else tuft.push({ p: p.clone().setY(p.y + 0.18 * s), s: [0.14 * s, 0.6 * s, 0.14 * s], rz: (rand(a + 1) - 0.5) * 0.9, c: a % 2 ? "#6cc244" : "#54a83a" }); }, 3000);
    put(new THREE.CylinderGeometry(0.16, 0.26, 1, 8), tr); put(new THREE.IcosahedronGeometry(1, 2), leaf).receiveShadow = false; put(cones(1, 1, 1, 5), tuft); put(new THREE.IcosahedronGeometry(1, 1), flower);
    for (let i = 0; i < 26; i++) { const a = i * 0.2417, r = 330 + rand(i) * 190; peak.push({ p: V(mx + Math.sin(a) * r, -14, mz + Math.cos(a) * r), s: [70 + rand(i) * 60, 34 + rand(i + 3) * 46, 60], ry: a, c: i % 3 ? "#8fc6c0" : "#a6d6cc" }); } put(new THREE.SphereGeometry(1, 20, 14), peak, new THREE.MeshBasicMaterial()).castShadow = false;
    posts(7, 7.5, soft(0.16, 0.95, 0.16, 0.03), (q, i) => ({ p: q.p.setY(q.p.y + 0.4), s: 1, c: (i / 7 | 0) % 2 ? "#ffffff" : "#e4323a" }));
    flags(scene, T, n, 34, keep, 9.6);
  }
  if (plan.world === "bazaar") {
    const taken = []; let k = 0;
    for (const side of [-1, 1]) for (let s = 2; s < n;) { const w = 6.5 + rand(k + 2) * 4.5, h = 5 + rand(k + 5) * 6, d = 8, q = place(T, s + w / 2, side * (11.2 + d / 2)), R = Math.hypot(w, d) / 2; k++;
      if (near(q.p.x, q.p.z).d > 14.4 && !taken.some((b) => Math.hypot(b[0] - q.p.x, b[1] - q.p.z) < (R + b[2]) * 0.72)) { taken.push([q.p.x, q.p.z, R]); shop(scene, q, side, w, h, d, k); } s += w + 0.5; }
    flags(scene, T, n, 17, keep, 9.4);
    const far = []; for (let i = 0; i < 60; i++) { const a = i * 0.105, r = 230 + rand(i) * 120; far.push({ p: V(T[n >> 1][0] + Math.sin(a) * r, 14, T[n >> 1][2] + Math.cos(a) * r), s: [26, 22 + rand(i + 4) * 60, 24], ry: a, c: pick(["#e8b48a", "#d99c8a", "#e6c9a0", "#c9a4b8"], rand(i)) }); } put(box(1, 1, 1), far, new THREE.MeshBasicMaterial()).castShadow = false;
  }
}
function shop(scene, q, side, w, h, d, k) { // the front looks at the road
  const g = new THREE.Group(), tone = pick(["#ff8f6b", "#5cc0c9", "#ffcf5a", "#a88be0", "#f28bb0", "#7cc47a", "#6fa8ec"], rand(k)), trim = pick(["#fff3dc", "#ffffff", "#ffe6b8"], rand(k + 1)), loud = pick(["#e4323a", "#1f6bff", "#14a06a", "#8a3fd0", "#ff7a1f"], rand(k + 7)); g.position.copy(q.p); g.position.y -= 0.35; g.rotation.y = q.h + (side > 0 ? -Math.PI / 2 : Math.PI / 2); scene.add(g);
  add(g, box(w, h, d), cel(tone), 0, h / 2, 0); add(g, box(w + 0.3, 0.35, d + 0.3), cel(trim), 0, h, 0); add(g, box(w * 0.84, 2.3, 0.1), cel("#4a2f3c"), 0, 1.35, d / 2 + 0.02);
  for (let i = 0; i < Math.floor(w / 2.2); i++) if (h > 6.6) { const x = (i - (Math.floor(w / 2.2) - 1) / 2) * 2.1; add(g, box(1.05, 1.35, 0.12), cel(trim), x, 5.75, d / 2 + 0.03); add(g, box(0.8, 1.1, 0.14), cel("#5f7fb0"), x, 5.75, d / 2 + 0.04); }
  const board = paint(768, 190, (c, a, b) => { c.fillStyle = loud; c.fillRect(0, 0, a, b); c.strokeStyle = "#ffe14a"; c.lineWidth = 14; c.strokeRect(12, 12, a - 24, b - 24); const text = SIGNS[k % SIGNS.length]; let size = 112; c.font = `900 ${size}px ${FONT}`; const m = c.measureText(text).width; if (m > a - 90) size *= (a - 90) / m; c.font = `900 ${size}px ${FONT}`; c.textAlign = "center"; c.textBaseline = "middle"; c.lineJoin = "round"; c.lineWidth = 16; c.strokeStyle = "#1b1016"; c.strokeText(text, a / 2, b / 2 + 8); c.fillStyle = "#fff"; c.fillText(text, a / 2, b / 2 + 8); });
  const bw = Math.min(w * 0.94, 6.4); add(g, box(bw + 0.16, bw / 4 + 0.16, 0.12), cel("#1b1016"), 0, 3.95, d / 2 + 0.1); const face = new THREE.Mesh(new THREE.PlaneGeometry(bw, bw / 4), new THREE.MeshBasicMaterial({ map: board })); face.position.set(0, 3.95, d / 2 + 0.18); g.add(face);
  const stripe = paint(256, 64, (c) => { for (let i = 0; i < 8; i++) { c.fillStyle = i % 2 ? "#ffffff" : loud; c.fillRect(i * 32, 0, 32, 64); } }); add(g, box(w * 0.95, 0.08, 1.7), cel("#ffffff", { map: stripe }), 0, 2.75, d / 2 + 0.85, 0.3); for (const s of [-1, 1]) add(g, new THREE.CylinderGeometry(0.04, 0.04, 2.5, 6), cel("#7a4522"), s * w * 0.44, 1.25, d / 2 + 1.6);
  const goods = pick(["#ff9d2e", "#e8392c", "#ffd23f", "#7cc53f", "#b56bff"], rand(k + 11)); for (let i = 0; i < 3; i++) { const x = (i - 1) * w * 0.26; add(g, new THREE.CylinderGeometry(0.5, 0.38, 0.45, 14), cel("#c08a4a"), x, 0.75, d / 2 + 1.25); add(g, new THREE.SphereGeometry(0.48, 14, 8, 0, 7, 0, 1.57), cel(i === 1 ? "#fff3dc" : goods), x, 0.95, d / 2 + 1.25); }
}
function flags(scene, T, n, step, keep, half) { // strings of little flags over the road
  const bits = []; for (let s = 12; s < n; s += step) { if (!keep(s) || !keep(s + 3) || !keep(Math.max(0, s - 3))) continue; for (let i = 0; i <= 22; i++) { const u = i / 22, q = place(T, s, (u - 0.5) * 2 * half, 7.6 - 4 * u * (1 - u) * 1.5); bits.push({ p: q.p, s: [0.62, 0.62, 0.05], ry: q.h, rz: Math.PI, c: ["#ff4d5e", "#ffd23f", "#2fa8ff", "#39c98a", "#ff8a1f", "#b56bff"][i % 6] }); } }
  if (bits.length) scatter(scene, new THREE.ConeGeometry(0.5, 1, 4), cel("#fff"), bits).castShadow = false;
}
