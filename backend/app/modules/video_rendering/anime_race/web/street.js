import * as THREE from "./three.module.js";
import { FX, LOOKS, V, add, box, cel, driver, head, lit, limb } from "./kit.js";
import { disc, mount, plate, rig, soft, wheel, words } from "./vehicles.js";
// The auto-rickshaw with its passenger, Nani's scooter and Kabir's tractor. Our own drawings: no real make, no real logo.
const rod = (g, a, b, r, m) => limb(g, V(...a), V(...b), r, m);

export function makeAuto() {
  const R = 0.34, root = new THREE.Group(), body = new THREE.Group(); root.add(body);
  const green = cel("#14a06a"), yellow = cel("#ffd23f"), black = cel("#23242e", { side: THREE.DoubleSide }), chrome = cel("#dfe4ee"), red = cel("#e4323a"), cream = cel("#fff3dc");
  const wheels = mount(root, R, [[0, 1.28, true], [0.74, -0.92, false], [-0.74, -0.92, false]], () => wheel(R, 0.2, "#ffffff", "#e4323a", 0));
  add(body, soft(1.5, 0.16, 2.5, 0.05), green, 0, 0.5, -0.1); add(body, soft(1.6, 0.8, 0.95, 0.16), green, 0, 0.88, -1.0); add(body, soft(1.64, 0.12, 0.99, 0.04), yellow, 0, 1.02, -1.0);
  // the nose: narrow at the wheel, wide at the windscreen
  add(body, soft(1.16, 0.86, 0.34, 0.14), yellow, 0, 0.98, 0.98, -0.12); add(body, soft(0.62, 0.5, 0.5, 0.12), yellow, 0, 0.8, 1.28, -0.1); add(body, soft(0.5, 0.12, 0.7, 0.05), green, 0, 0.75, 1.36, 0.12);
  add(body, new THREE.SphereGeometry(0.17, 20, 14), lit("#fffbe0", 1.05), 0, 1.0, 1.52).scale.z = 0.5; add(body, new THREE.TorusGeometry(0.18, 0.035, 8, 24), chrome, 0, 1.0, 1.55); for (const s of [-1, 1]) add(body, new THREE.SphereGeometry(0.07, 12, 10), lit("#ff9d2e", 1.1), s * 0.46, 1.12, 1.18);
  for (const s of [-1, 1]) { rod(body, [s * 0.6, 1.36, 0.9], [s * 0.68, 2.42, 0.62], 0.045, chrome); rod(body, [s * 0.76, 1.2, -0.52], [s * 0.74, 2.42, -0.52], 0.04, chrome); add(body, soft(0.06, 1.15, 0.86, 0.03), black, s * 0.77, 1.82, -1.05); add(body, soft(0.05, 0.1, 1.3, 0.02), chrome, s * 0.78, 0.62, 0.05); }
  { const w = new THREE.Mesh(new THREE.PlaneGeometry(1.2, 1.0), new THREE.MeshBasicMaterial({ color: "#c8f4ff", transparent: true, opacity: 0.10, side: THREE.DoubleSide, depthWrite: false })); w.position.set(0, 1.9, 0.78); w.rotation.x = -0.26; w.layers.set(FX); body.add(w); }
  const roof = add(body, soft(1.74, 0.2, 2.5, 0.09), yellow, 0, 2.5, -0.36); roof.castShadow = false; add(body, soft(1.6, 0.12, 2.2, 0.05), black, 0, 2.62, -0.4).castShadow = false; add(body, soft(1.5, 1.2, 0.08, 0.03), black, 0, 1.84, -1.46);
  plate(body, words("मीटर भैया", 900, 220, 120, "#e4323a", "#ffe14a"), 1.2, 0.29, 0, 2.5, 0.905); plate(body, words("हॉर्न धीरे बजाओ", 1100, 230, 120, "#14a06a", "#ffffff"), 1.44, 0.3, 0, 1.0, -1.5, 0, Math.PI); for (const s of [-1, 1]) plate(body, disc("१"), 0.4, 0.4, s * 0.815, 0.86, -1.0, 0, s * Math.PI / 2);
  for (let i = 0; i < 9; i++) { const t = add(body, new THREE.ConeGeometry(0.055, 0.17, 5), i % 2 ? red : cream, -0.6 + i * 0.15, 2.3, 0.9, Math.PI); t.castShadow = false; } // tassels
  add(body, soft(1.36, 0.16, 0.6, 0.06), red, 0, 1.12, -0.98); add(body, soft(1.36, 0.6, 0.14, 0.06), red, 0, 1.45, -1.32); add(body, soft(0.55, 0.14, 0.4, 0.05), red, -0.22, 0.98, -0.18);
  // the meter itself stands beside the driver
  add(body, soft(0.24, 0.3, 0.18, 0.04), cel("#1b1016"), 0.5, 1.5, 0.72); add(body, soft(0.18, 0.12, 0.02, 0.01), lit("#ff4a3a", 1.2), 0.5, 1.54, 0.6);
  const pilot = driver("meter"); pilot.g.position.set(-0.22, 0.34, 0.12); body.add(pilot.g); const kid = driver("kabir"); kid.g.position.set(0.52, 0.2, -0.42); kid.g.rotation.z = -0.1; body.add(kid.g);
  return rig({ root, body, wheels, R, pilot, who: "meter", rider: { who: "kabir", head: kid.head }, wide: 0.74, rear: 0.92, more(r, t) { kid.head.g.rotation.set(0, Math.sin(t * 2) * 0.12, -r[14] * 2 - 0.05); kid.tail.rotation.set(Math.sin(t * 19) * 0.2, Math.sin(t * 15) * 0.25, 0); body.position.y += Math.sin(t * 44) * 0.008; } });
}

export function makeScooter(who) {
  const look = LOOKS[who], R = 0.33, root = new THREE.Group(), body = new THREE.Group(); root.add(body); const pink = cel("#ff6fa5"), white = cel("#fff6ee"), dark = cel("#2a2433"), chrome = cel("#dfe4ee"), brown = cel("#a4632f");
  const wheels = mount(root, R, [[0, 0.86, true], [0, -0.72, false]], () => wheel(R, 0.2, "#ffffff", "#ffd23f", 0)), bar = wheels[0].steer, up = (p) => [p[0], p[1] - R, p[2] - 0.86];
  rod(bar, up([0, 0.4, 0.86]), up([0, 1.28, 0.56]), 0.06, chrome); add(bar, soft(0.26, 0.1, 0.62, 0.04), pink, ...up([0, 0.7, 0.88]), 0.1); rod(bar, up([-0.4, 1.34, 0.46]), up([0.4, 1.34, 0.46]), 0.035, dark); add(bar, soft(0.36, 0.26, 0.22, 0.08), pink, ...up([0, 1.34, 0.62])); add(bar, new THREE.SphereGeometry(0.12, 18, 12), lit("#fffbe0", 1.05), ...up([0, 1.35, 0.74]));
  for (const s of [-1, 1]) { rod(bar, up([s * 0.3, 1.38, 0.5]), up([s * 0.44, 1.62, 0.52]), 0.016, chrome); const mirror = add(bar, new THREE.SphereGeometry(0.1, 14, 10), chrome, ...up([s * 0.46, 1.66, 0.52])); mirror.scale.z = 0.3; }
  add(body, soft(0.66, 0.78, 0.1, 0.05), pink, 0, 0.86, 0.56, -0.3); add(body, soft(0.5, 0.3, 0.05, 0.02), white, 0, 0.92, 0.63, -0.3); add(body, soft(0.44, 0.1, 0.85, 0.04), pink, 0, 0.46, 0.18); add(body, soft(0.4, 0.03, 0.7, 0.01), dark, 0, 0.525, 0.18);
  add(body, soft(0.52, 0.46, 0.95, 0.18), pink, 0, 0.72, -0.62); add(body, soft(0.54, 0.09, 0.97, 0.04), white, 0, 0.74, -0.62); add(body, soft(0.42, 0.13, 0.85, 0.06), brown, 0, 1.0, -0.5); add(body, box(0.3, 0.09, 0.05), lit("#ff2a3a", 1.1), 0, 0.88, -1.1); plate(body, disc("५"), 0.3, 0.3, 0.262, 0.72, -0.62, 0, Math.PI / 2); plate(body, disc("५"), 0.3, 0.3, -0.262, 0.72, -0.62, 0, -Math.PI / 2);
  // the shopping basket behind the seat: coriander and a bag, but no tomatoes yet
  add(body, soft(0.5, 0.3, 0.42, 0.05), cel("#d8a55a"), 0, 1.16, -1.06); for (let i = 0; i < 8; i++) add(body, new THREE.ConeGeometry(0.07, 0.34, 5), cel(i % 2 ? "#4cae3a" : "#3a9330"), (i % 4 - 1.5) * 0.11, 1.42, -1.06 + (i > 3 ? 0.1 : -0.08), (i % 3 - 1) * 0.3, 0, (i % 4 - 1.5) * 0.25);
  const g = new THREE.Group(); body.add(g); const saree = cel(look.coat), gold = cel(look.trim), skin = cel(look.skin);
  rod(g, [0, 1.12, -0.42], [0, 1.46, -0.36], 0.22, saree); add(g, new THREE.CylinderGeometry(0.2, 0.34, 0.62, 20), saree, 0, 0.92, -0.06, -0.95).scale.set(1, 1, 0.8); for (const s of [-1, 1]) { rod(g, [s * 0.13, 0.98, 0.0], [s * 0.13, 0.66, 0.2], 0.12, saree); add(g, new THREE.CylinderGeometry(0.135, 0.14, 0.06, 16), gold, s * 0.13, 0.64, 0.21, 0.4); add(g, soft(0.13, 0.1, 0.27, 0.04), brown, s * 0.13, 0.58, 0.28); rod(g, [s * 0.21, 1.44, -0.34], [s * 0.38, 1.26, 0.0], 0.07, saree); rod(g, [s * 0.38, 1.26, 0.0], [s * 0.34, 1.34, 0.36], 0.052, skin); add(g, new THREE.SphereGeometry(0.07, 12, 10), skin, s * 0.34, 1.36, 0.42); add(g, new THREE.TorusGeometry(0.06, 0.016, 6, 16), gold, s * 0.35, 1.33, 0.3); }
  rod(g, [-0.18, 1.5, -0.2], [0.14, 1.16, -0.2], 0.05, gold); const h = head(who, "helmet"); h.g.position.set(0, 1.88, -0.32); g.add(h.g); const tail = add(g, box(0.34, 0.03, 0.8), gold, -0.14, 1.46, -0.86);
  return rig({ root, body, wheels, R, who, wide: 0.04, rear: 0.72, leans: true, pilot: { g, head: h, tail } });
}

export function makeTractor() {
  const R = 0.86, F = 0.46, root = new THREE.Group(), body = new THREE.Group(); root.add(body); const red = cel("#e4323a"), dark = cel("#23242e"), cream = cel("#fff3dc"), yellow = cel("#ffd23f"), chrome = cel("#dfe4ee");
  const back = mount(root, R, [[0.92, -0.75, false], [-0.92, -0.75, false]], () => wheel(R, 0.5, "#ffd23f", "#e4323a", 20)), front = mount(root, F, [[0.7, 1.35, true], [-0.7, 1.35, true]], () => wheel(F, 0.28, "#ffd23f", "#e4323a", 14)); front.forEach((w) => { w.R = F; });
  add(body, soft(0.5, 0.34, 2.5, 0.08), dark, 0, 0.72, 0.35); add(body, soft(0.86, 0.72, 1.55, 0.16), red, 0, 1.22, 0.98); add(body, soft(0.9, 0.1, 1.5, 0.04), cream, 0, 1.18, 0.98); add(body, soft(0.7, 0.56, 0.08, 0.05), dark, 0, 1.2, 1.76); for (let i = 0; i < 4; i++) add(body, soft(0.6, 0.05, 0.05, 0.015), chrome, 0, 1.03 + i * 0.12, 1.81);
  for (const s of [-1, 1]) { add(body, new THREE.SphereGeometry(0.1, 18, 12), lit("#fffbe0", 1.05), s * 0.27, 1.42, 1.78).scale.z = 0.5; add(body, new THREE.TorusGeometry(0.11, 0.025, 8, 22), chrome, s * 0.27, 1.42, 1.79); plate(body, disc("७"), 0.42, 0.42, s * 0.445, 1.32, 0.75, 0, s * Math.PI / 2); rod(body, [s * 0.3, 0.68, 1.35], [s * 0.66, 0.5, 1.35], 0.06, dark);
    add(body, soft(0.5, 0.1, 1.5, 0.05), red, s * 0.9, 1.84, -0.75); add(body, soft(0.5, 0.1, 0.6, 0.05), red, s * 0.9, 1.62, 0.1, 0.75); add(body, soft(0.5, 0.1, 0.6, 0.05), red, s * 0.9, 1.62, -1.6, -0.75); add(body, soft(0.5, 0.05, 0.7, 0.02), dark, s * 0.45, 0.82, 0.05); add(body, box(0.18, 0.1, 0.05), lit("#ff2a3a", 1.1), s * 0.9, 1.5, -1.86); }
  rod(body, [0.3, 1.5, 1.25], [0.3, 2.3, 1.25], 0.055, dark); rod(body, [0.3, 2.3, 1.25], [0.3, 2.42, 1.15], 0.06, chrome); add(body, soft(0.6, 0.14, 0.5, 0.05), yellow, 0, 1.12, -0.62); add(body, soft(0.6, 0.46, 0.12, 0.05), yellow, 0, 1.4, -0.9); add(body, soft(0.9, 0.5, 0.5, 0.08), dark, 0, 0.9, -0.75); rod(body, [0, 0.7, -1.0], [0, 0.7, -1.75], 0.07, dark);
  for (let i = 0; i < 7; i++) { const t = add(body, new THREE.ConeGeometry(0.05, 0.16, 5), i % 2 ? yellow : cream, -0.36 + i * 0.12, 1.02 + 0.05, 1.86, Math.PI); t.castShadow = false; }
  const pilot = driver("kabir"); pilot.g.position.set(0, 0.42, -0.28); body.add(pilot.g);
  return rig({ root, body, wheels: [...back, ...front], R, pilot, who: "kabir", wide: 0.92, rear: 0.75, more(r, t) { body.position.y += Math.sin(t * 31) * 0.012; body.rotation.z += Math.sin(t * 31 + 1) * 0.004; } });
}
