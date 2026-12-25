// The places of the jungle band: colours, light and moving paper things. band.js calls dress() once and the result for every picture.
export const LOOK = {
  jungle: { sky: "#8fdcf0", hills: ["#9fd8c4", "#6fc3a0", "#46a97f"], top: "#f58b6b", mid: "#ffc857", floor: "#5cc168", cloud: ["#ffffff", "#eaf7ff"], palms: true, flies: true, flags: true, sun: [1.1, 6.9, 1] },
  rain: { sky: "#8cc6ea", hills: ["#93d3c4", "#5fbf9f", "#3ca47f"], top: "#7f9bea", mid: "#8fd3c8", floor: "#5cc168", cloud: ["#8fa6c4", "#c3d3e6"], palms: true, sun: [1.1, .4, 1] },
  train: { sky: "#ffe0ae", top: "#e6394a", mid: "#4c78ff", floor: "#cfa86f", cloud: ["#ffffff", "#fff3dc"], sun: [1.9, 7.1, .7] },
  playground: { sky: "#a7e3ff", hills: ["#cdeb9b", "#9ad65c", "#5cc168"], top: "#b07bff", mid: "#ff9fb8", floor: "#8bd450", cloud: ["#ffffff", "#eaf7ff"], palms: true, flies: true, flags: true, sun: [-2.1, 7.6, .55] },
  night: { sky: "#2b3a7d", hills: ["#4a66b8", "#3a529c", "#2d4180"], top: "#8d7bd6", mid: "#6f97e0", floor: "#4fae84", cloud: ["#7f92d0", "#a5b4e6"], palms: true, flags: true },
  dusk: { sky: "#8fdcf0", hills: ["#9fd8c4", "#6fc3a0", "#46a97f"], top: "#f58b6b", mid: "#ffc857", floor: "#5cc168", cloud: ["#ffffff", "#eaf7ff"], palms: true, sun: [2.2, 6.4, 1] },
};
const PI = Math.PI;

export function dress(place, k) {
  const { THREE, scene, S, row, cut, disc, cloudShape, flower, paper, clay, blob, shadowed, rand, ease, mix, clamp, spring, V, feet } = k, steps = [], G = () => { const g = new THREE.Group(); scene.add(g); return g; };
  const ringShape = (R, r, a = 0, b = PI * 2) => { const s = new THREE.Shape(); s.absarc(0, 0, R, a, b); if (b - a > 6.2) { const h = new THREE.Path(); h.absarc(0, 0, r, 0, PI * 2, true); s.holes.push(h); } else { s.absarc(0, 0, r, b, a, true); s.closePath(); } return s; };
  const star = (r) => [...Array(10)].map((_, i) => [Math.sin(i * PI / 5) * r * (i % 2 ? .45 : 1), Math.cos(i * PI / 5) * r * (i % 2 ? .45 : 1)]);
  const thread = (g, long) => { const m = shadowed(new THREE.Mesh(new THREE.CylinderGeometry(.01, .01, long), paper("#ffffff"))); m.position.y = long / 2; g.add(m); };
  const wrap = (x, half) => ((x + half) % (2 * half) + 2 * half) % (2 * half) - half;
  const half = row ? 8 : 4;

  if (place === "rain") {
    const drop = new THREE.Shape(); drop.moveTo(0, .26); drop.quadraticCurveTo(.13, .02, .1, -.06); drop.absarc(0, -.06, .1, 0, PI, true); drop.quadraticCurveTo(-.13, .02, 0, .26);
    const drops = [...Array(row ? 90 : 52)].map((_, i) => { const g = G(), m = cut(g, drop, ["#4c9be8", "#7fc4f5", "#ffffff"][i % 3], 0, 0, 0, .025); m.scale.setScalar(.75 + rand(i) * .5); g.position.set((rand(i + 40) * 2 - 1) * half, 0, i % 4 ? -4.4 + rand(i + 80) * 1.7 : 1 + rand(i + 80) * 3); g.userData.near = i % 4 === 0; return g; });
    const water = clay("#6db9ee", .12), puddles = (row ? [[-1.6, 3.5, 1.15], [1.6, 3.5, 1.1], [0, 3.9, .8], [-3.6, 3, .8], [3.7, 3.1, .85]] : [[-1.18, 3.75, 1.05], [1.2, 3.75, 1], [0, 3.2, .6]]).map(([x, z, r], i) => { const p = [...Array(12)].map((_, a) => [Math.cos(a * PI / 6) * r * (.88 + rand(a + i * 13) * .24), Math.sin(a * PI / 6) * r * .5 * (.88 + rand(a + i * 7) * .24)]); p.push(p[0]); const m = cut(scene, p, "#6db9ee", x, .015, z, .02); m.material = water; m.rotation.x = -PI / 2; return m; });
    const bow = G(); bow.position.set(0, row ? .9 : 3.7, -4.9); ["#ff5f6d", "#ff9f45", "#ffd23f", "#5cc168", "#4cc9f0", "#b07bff"].forEach((c, i) => cut(bow, ringShape((row ? 5 : 3.5) - i * .3, (row ? 5 : 3.5) - i * .3 - .31, 0, PI), c, 0, 0, i * .03, .04, false));
    const splash = [...Array(70)].map((_, i) => { const m = blob(scene, water, .06, .08, .06, 0, 0, 0, .01); m.visible = false; m.userData.i = i; return m; });
    steps.push((o) => {
      const stopped = !o.soft && o.t >= o.endT, dry = stopped ? o.t - o.endT : 0;
      drops.forEach((g, i) => { const fall = o.tt * (7 + rand(i) * 2) + rand(i + 9) * 10, y = 9 - fall % 10; g.visible = !(g.userData.near && o.close) && (!stopped || y - dry * 9 > 0 && dry < 1 && y < 4); g.position.y = y; });
      bow.visible = stopped; bow.scale.setScalar(Math.max(.01, spring(dry / 1.1))); S.sun.position.y = mix(-.6, row ? 5.4 : 6.9, ease(dry / 1.3));
      const landed = o.landed; splash.forEach((m, i) => { m.visible = landed >= 0 && landed < .5; if (!m.visible) return; const f = feet()[i % 5], a = rand(i) * PI * 2, v = .5 + rand(i + 3) * 1.1; m.position.set(f[0] + Math.cos(a) * v * landed * 1.5, f[1] + .08 + (2.6 + rand(i + 8)) * landed - 6 * landed * landed, f[2] + .35 + Math.sin(a) * v * landed); });
      puddles.forEach((p, i) => p.scale.setScalar(1 + (landed >= 0 && landed < .4 ? Math.sin(landed * 24 + i) * .06 : Math.sin(o.tt * 5 + i) * .015)));
    });
  }

  if (place === "train") {
    const wheel = (x, y, z, r) => { const g = G(); cut(g, disc(r), "#3a3f5c", 0, 0, 0, .08, false); cut(g, disc(r * .72), "#ffd23f", 0, 0, .09, .03, false); for (let i = 0; i < 4; i++) { const s = cut(g, [[-r * .7, -.035], [r * .7, -.035], [r * .7, .035], [-r * .7, .035]], "#e6394a", 0, 0, .13, .03, false); s.rotation.z = i * PI / 4; } cut(g, disc(r * .2), "#ffffff", 0, 0, .17, .03, false); g.position.set(x, y, z); g.userData.r = r; return g; };
    const wheels = row ? [-5.6, -4.2, -2.9, 2.9, 4.2, 5.6].map((x) => wheel(x, .36, 1.2, .42)) : [...[-2.55, 2.55].map((x) => wheel(x, .42, 1.2, .42)), ...[-2.45, 0, 2.45].map((x) => wheel(x, 1.75, -.75, .5))];
    const chimney = G(); chimney.position.set(row ? 5.2 : 0, row ? 1.7 : 2.6, row ? -1.6 : -2.7); cut(chimney, [[-.3, 0], [.3, 0], [.3, 1.5], [.52, 2], [-.52, 2], [-.3, 1.5]], "#5f6aa0", 0, 0, 0, .3, false); cut(chimney, [[-.55, 1.95], [.55, 1.95], [.55, 2.15], [-.55, 2.15]], "#ffd23f", 0, 0, -.02, .36, false);
    const smoke = [...Array(7)].map((_, i) => { const g = G(); cut(g, cloudShape(.62), i % 2 ? "#ffffff" : "#f1e4d0", 0, 0, 0, .06); return g; }), WAVE = 24;
    const hills = [["#f9c98f", 3.6, -7.2, .7, 2, 0, .18], ["#f2a07a", 2.8, -6.3, .55, 3, 2, .4], ["#86c98a", 1.9, -5.2, .4, 5, 4, .8]].map(([c, y, z, amp, n, o, speed]) => { const p = [[-WAVE, -6]]; for (let i = 0; i <= 160; i++) { const x = -WAVE + i * WAVE / 80, a = x * 2 * PI / WAVE; p.push([x, amp * Math.sin(a * n + o) + amp * .4 * Math.sin(a * n * 2 + o)]); } p.push([WAVE, -6]); const m = cut(scene, p, c, 0, y, z, .09, false); m.userData.speed = speed; return m; });
    const trees = [...Array(row ? 7 : 5)].map((_, i) => { const g = G(), h = 2.6 + rand(i) * 1.4; cut(g, [[-.13, 0], [.13, 0], [.1, h], [-.1, h]], "#96592f", 0, 0, 0, .08, false); for (const [x, y, r, c] of [[-.45, h, .62, "#3bab5c"], [.45, h + .1, .6, "#5cc168"], [0, h + .5, .7, "#7fd07a"]]) cut(g, disc(r), c, x, y, .06 + r * .1, .05, false); g.position.z = -4.3; g.userData.x = (i / (row ? 7 : 5) * 2 - 1) * (half + 2); return g; });
    const sleepers = [...Array(row ? 22 : 14)].map((_, i) => { const m = shadowed(new THREE.Mesh(new THREE.BoxGeometry(.26, .06, 1.1), paper("#96592f"))); m.userData.x = i * .75; scene.add(m); return m; }); for (const z of [3.75, 4.45]) { const m = shadowed(new THREE.Mesh(new THREE.BoxGeometry(30, .09, .09), paper("#8b93a8"))); m.position.set(0, .1, z); scene.add(m); }
    steps.push((o) => {
      const stop = o.t >= o.endT ? Math.min(1, (o.t - o.endT) / .9) : 0, run = (o.t >= o.endT ? o.beatAt(o.endT) + (stop - stop * stop / 2) * 1.1 : o.beat) * .95;
      wheels.forEach((g) => g.rotation.z = -run / g.userData.r); hills.forEach((m) => m.position.x = -((run * m.userData.speed) % WAVE) + (row ? 0 : WAVE / 4)); trees.forEach((g) => g.position.x = wrap(g.userData.x - run, half + 2)); sleepers.forEach((m, i) => m.position.set(wrap(m.userData.x - run, sleepers.length * .375), .03, 4.1));
      smoke.forEach((g, i) => { const u = (o.beat / 6 + i / 7) % 1; g.position.set(chimney.position.x - u * 2.6, chimney.position.y + 2.3 + u * 1.9, chimney.position.z - .1 - i * .06); g.scale.setScalar(.25 + u * .95); g.rotation.z = Math.sin(o.beat + i) * .15; });
      chimney.scale.y = 1 + Math.max(0, 1 - (o.beat % 1) * 3) * .06;
    });
  }

  if (place === "playground") {
    const big = G(); big.position.set(row ? 3.9 : .6, row ? 3.9 : 5.5, -5); const R = row ? 2 : 2.05, wheel = new THREE.Group(); big.add(wheel); cut(wheel, ringShape(R, R - .14), "#ff5f6d", 0, 0, 0, .06, false); cut(wheel, ringShape(R * .55, R * .55 - .1), "#ffd23f", 0, 0, .02, .05, false);
    for (let i = 0; i < 8; i++) { const s = cut(wheel, [[0, -.04], [R - .05, -.04], [R - .05, .04], [0, .04]], "#ffffff", 0, 0, .05, .03, false); s.rotation.z = i * PI / 4; } cut(big, disc(.28), "#4cc9f0", 0, 0, .1, .05, false); for (const s of [-1, 1]) cut(big, [[0, 0], [s * 1.3, -5], [s * 1.5, -5], [s * .16, 0]], "#b07bff", 0, 0, -.12, .06, false);
    const cabins = [...Array(8)].map((_, i) => { const g = new THREE.Group(); cut(g, [[-.27, 0], [.27, 0], [.2, -.38], [-.2, -.38]], ["#4cc9f0", "#ff9f45", "#5cc168", "#b07bff"][i % 4], 0, -.12, .12, .1, false); cut(g, [[-.31, 0], [0, .24], [.31, 0]], "#fff3d6", 0, -.02, .12, .1, false); big.add(g); return g; });
    const balloons = (row ? [[-5.4, 4.3], [-4.6, 5], [5.9, 4.6], [-2.4, 5.4]] : [[-2.55, 5.3], [2.75, 4.7], [-2.1, 6.4]]).map(([x, y], i) => { const g = G(); blob(g, ["#ff5f6d", "#ffd23f", "#4cc9f0", "#b07bff"][i], .42, .52, .42, 0, 0, 0); const m = shadowed(new THREE.Mesh(new THREE.CylinderGeometry(.012, .012, 3), paper("#ffffff"))); m.position.y = -2; g.add(m); g.userData = { x, y }; g.position.z = -2.9; return g; });
    steps.push((o) => { wheel.rotation.z = -o.beat * .07; cabins.forEach((g, i) => { const a = i * PI / 4 - o.beat * .07; g.position.set(Math.cos(a) * R, Math.sin(a) * R, 0); g.rotation.z = Math.sin(o.beat * PI / 2 + i) * .12; }); balloons.forEach((g, i) => { g.position.x = g.userData.x + Math.sin(o.beat * .8 + i) * .08; g.position.y = g.userData.y + Math.sin(o.beat * PI / 2 + i * 1.4) * .1; }); });
  }

  if (place === "night" || place === "dusk") {
    const moon = G(), c = new THREE.Shape(); c.absarc(0, 0, 1.45, .75, PI * 2 - .75, false); c.absarc(.72, 0, 1.2, -.95 * PI * .62, .95 * PI * .62, true); c.closePath(); cut(moon, c, "#fff1b8", 0, 0, 0, .14, false); const eye = cut(moon, ringShape(.17, .12, PI * 1.08, PI * 1.92), "#a8843c", -.72, .32, .16, .03, false), grin = cut(moon, ringShape(.26, .2, PI * 1.15, PI * 1.8), "#a8843c", -.62, -.3, .16, .03, false); for (const m of [eye, grin]) m.castShadow = false; cut(moon, disc(.14), "#ffc9a3", -1.02, -.02, .15, .02, false); thread(moon, 5); moon.children.at(-1).position.y += 1.3;
    const home = row ? [-3.6, 5.1, -7.4] : [1.2, 6.9, -7.4], stars = [...Array(row ? 20 : 13)].map((_, i) => { const g = G(); cut(g, star(.2 + rand(i) * .13), i % 3 ? "#ffe27a" : "#ffffff", 0, 0, 0, .05, false); thread(g, 7); let x = (rand(i + 31) * 2 - 1) * (row ? 8 : 3.6); if (Math.abs(x - home[0]) < 2.3) x += row ? 5 : -3; g.userData = { x, y: (row ? 3.9 : 5.2) + rand(i + 61) * (row ? 2.6 : 3.2) }; g.position.set(x, 0, -6.9 + rand(i) * 3); return g; });
    const glow = new THREE.MeshStandardMaterial({ color: "#fff3a0", emissive: "#ffd84a", emissiveIntensity: 1.6 }), bugs = [...Array(14)].map((_, i) => { const m = new THREE.Mesh(new THREE.SphereGeometry(.05, 12, 12), glow); scene.add(m); m.userData.i = i; return m; });
    const lamps = place === "night" ? [...Array(row ? 9 : 5)].map((_, i) => { const n = row ? 4 : 2, x = (i - n) * (row ? 1.5 : 1.35), g = G(); blob(g, glow, .15, .19, .15, 0, 0, 0, .01); cut(g, [[-.12, 0], [.12, 0], [.08, .08], [-.08, .08]], "#e6394a", 0, .17, -.05, .1, false); g.position.set(x, (row ? 4.2 : 5.75) + (x / (row ? 6 : 3)) ** 2 * .5, -2.4); return g; }) : [];
    const shoot = G(); cut(shoot, star(.34), "#ffffff", 0, 0, 0, .05, false); for (let i = 0; i < 3; i++) cut(shoot, [[0, 0], [1.5 - i * .3, .5 - i * .2], [1.5 - i * .3, .56 - i * .2]], ["#ffe27a", "#ffffff", "#4cc9f0"][i], .2, .12 - i * .1, -.02, .02, false);
    steps.push((o) => {
      const n = o.night; moon.position.set(home[0], home[1] + (1 - ease(n * 1.3 - .3)) * 6, home[2]); moon.rotation.z = Math.sin(o.tt * .7) * .04; stars.forEach((g, i) => { g.position.y = g.userData.y + (1 - ease(clamp(n * 1.8 - .5 - rand(i + 5) * .3))) * 6; g.rotation.z = Math.sin(o.tt * 1.2 + i) * .1; g.children[0].scale.setScalar(.9 + Math.sin(o.tt * 3 + i * 1.7) * .14); });
      bugs.forEach((m, i) => { const a = o.tt * (.35 + rand(i) * .3) + i; m.visible = !o.close && n > .6 && Math.sin(o.tt * 2.2 + i * 1.3) > -.35; m.position.set(Math.sin(a) * (row ? 5 : 2.4) * (.5 + rand(i + 3) * .5), 1 + rand(i + 7) * 3 + Math.sin(a * 2.1) * .3, 1 + rand(i + 11) * 3); }); lamps.forEach((g, i) => g.rotation.z = Math.sin(o.tt * 1.4 + i) * .1);
      const u = (o.t - o.endT) / 1.7; shoot.visible = place === "night" && u > 0 && u < 1; shoot.position.set(mix(half * .8, -half * .8, u), mix(row ? 6 : 8.2, row ? 4.3 : 6.4, u), -5.8);
      if (place === "dusk") S.sun.position.y = mix(row ? 5.2 : 6.4, .4, ease(clamp(n * 1.25)));
    });
  }
  return (o) => { for (const step of steps) step(o); };
}
