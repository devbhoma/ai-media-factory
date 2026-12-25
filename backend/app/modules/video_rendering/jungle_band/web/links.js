// The wordless scenes between two songs of a concert. Each returns where a friend is and what the friend does at a moment.
// o: { x, y, z, turn, walk (0 stands, 1 walks), hands, open (mouth), asleep, awe, seat }
const PI = Math.PI, BAND = ["elephant", "monkey", "rabbit", "bear", "peacock"];

export function links(scene, k) {
  const { THREE, group, cut, leafShape, disc, cloudShape, paper, V, ease, mix, clamp, end, seconds, rand } = k, G = () => { const g = new THREE.Group(); group.add(g); return g; };
  const HOP = (u) => u > 0 && u < 1 ? Math.sin(u * PI) : 0, high = (t, a) => [V(-.66, 2.2 + Math.sin(t * 11 + a) * .1, .25), V(.66, 2.2 + Math.cos(t * 11 + a) * .1, .25)];

  if (scene === "run") { // a leaf for everybody, the wrong size for everybody; the bear has a cloud of his own
    const size = { elephant: .75, monkey: 1.5, rabbit: 2.7, peacock: 1.7 }, wait = { rabbit: 0, monkey: .75, peacock: 1.55, elephant: 2.4 }, leaves = {};
    for (const [who, long] of Object.entries(size)) { const g = G(), m = cut(g, leafShape(long, long * .42), who === "rabbit" ? "#3bab5c" : "#7fd07a", 0, 0, 0, .05); m.position.set(0, -long * .5, 0); cut(g, [[-.025, -long * .75], [.025, -long * .75], [.02, long * .35], [-.02, long * .35]], "#2f7d4f", 0, 0, .06, .03, false); leaves[who] = g; }
    const own = G(); cut(own, cloudShape(.85), "#7d8ea6", 0, 0, 0, .1); cut(own, cloudShape(.6), "#a9b6c6", .1, .05, .14, .06); const wet = [...Array(12)].map((_, i) => { const m = cut(G(), [[0, .17], [.07, 0], [0, -.07], [-.07, 0]], "#4c9be8", 0, 0, 0, .03); m.userData.i = i; return m; });
    return {
      friend(who, t) {
        if (who === "bear") { const u = clamp((t - 2.6) / 2.6), x = mix(-7.2, 0, ease(u)), there = u >= 1; return { x, y: 0, z: 2.2, turn: there ? 0 : PI / 2 * .8, walk: there ? 0 : 1, slow: true, open: there ? .5 : 0, sad: there, hands: there ? [V(-.55, 1.0, .4), V(.62, 1.75 + Math.sin(t * 6) * .08, .4)] : null }; }
        const x = -6.6 + (t - wait[who]) * 5.2; return { x, y: 0, z: 1.6 + (BAND.indexOf(who) % 3) * .75, turn: PI / 2 * .85, walk: 1, open: .8, hands: [V(-.4, 2.05, .3), V(.4, 2.05, .3)] };
      },
      props(t, at) { for (const who in leaves) { const a = at(who); leaves[who].position.set(a.x + .1, a.y + (who === "elephant" ? 2.75 : who === "rabbit" ? 2.5 : 2.35), a.z); leaves[who].rotation.set(-.85, 0, -PI / 2 + Math.sin(t * 12) * .08); } const b = at("bear"); own.position.set(b.x, 3.05, b.z + .1); own.rotation.z = Math.sin(t * 3) * .06; wet.forEach((m, i) => m.parent.position.set(b.x - .6 + rand(i) * 1.2, 2.9 - (t * 3.4 + rand(i + 4) * 1.4) % 1.4, b.z + .5)); },
    };
  }

  if (scene === "train") { // it comes, the bear is late, one jump
    const engine = G(), W = 1.95, seats = { elephant: 0, monkey: 1, rabbit: 2, peacock: 3, bear: 4 }, cars = [0, 1, 2, 3, 4].map((i) => { const g = new THREE.Group(); g.position.x = -i * W; engine.add(g); const c = ["#e6394a", "#4c78ff", "#5cc168", "#b07bff", "#ff9f45"][i]; for (const z of [-.62, .62]) cut(g, [[-.85, .32], [.85, .32], [.85, 1.05], [-.85, 1.05]], c, 0, 0, z, .07, false); for (const x of [-.85, .8]) { const s = cut(g, [[-.62, .32], [.68, .32], [.68, 1.05], [-.62, 1.05]], c, x, 0, 0, .06, false); s.rotation.y = -PI / 2; } cut(g, [[-.85, .95], [.85, .95], [.85, 1.05], [-.85, 1.05]], "#fff3d6", 0, 0, .7, .03, false); return g; });
    { const g = cars[0]; cut(g, [[.8, .32], [1.75, .32], [1.75, 1.2], [.8, 1.2]], "#e6394a", 0, 0, .45, .1, false); cut(g, [[.8, .32], [1.75, .32], [1.75, 1.2], [.8, 1.2]], "#e6394a", 0, 0, -.45, .1, false); const lid = cut(g, [[.8, 0], [1.75, 0], [1.75, 1], [.8, 1]], "#e6394a", 0, 1.2, .55, .06, false); lid.rotation.x = -PI / 2; cut(g, [[1.3, 1.2], [1.6, 1.2], [1.7, 1.85], [1.2, 1.85]], "#3a3f5c", 0, 0, 0, .25, false); cut(g, disc(.16), "#ffd23f", 1.55, .8, .58, .04, false); }
    const wheels = []; for (const g of cars) for (const x of [-.5, .5]) { const w = new THREE.Group(); cut(w, disc(.3), "#3a3f5c", 0, 0, 0, .06, false); cut(w, disc(.17), "#ffd23f", 0, 0, .07, .03, false); cut(w, [[-.27, -.03], [.27, -.03], [.27, .03], [-.27, .03]], "#ffffff", 0, 0, .1, .02, false); w.position.set(x, .3, .72); g.add(w); wheels.push(w); }
    const puffs = [...Array(6)].map((_, i) => { const g = G(); cut(g, cloudShape(.45), "#ffffff", 0, 0, 0, .06); return g; });
    const stop = 3.95, X = (t) => t < 2.7 ? mix(-6.5, stop, 1 - (1 - clamp(t / 2.7)) ** 2) : t < 5.5 ? stop : stop + 1.5 * (t - 5.5) ** 2, seat = (who, t) => X(t) - seats[who] * W;
    return {
      friend(who, t) {
        const z = 2.25, bump = Math.abs(Math.sin(X(t) * 2.4)) * .03;
        if (who !== "bear") return { x: seat(who, t), y: .42 + bump, z, turn: PI / 2 * .55, walk: 0, open: .7, hands: t > 2.7 && t < 5.3 ? high(t, BAND.indexOf(who)) : null };
        const goal = seat("bear", 4), u = clamp((t - 2.1) / 2.1), j = clamp((t - 4.2) / .6);
        if (t >= 4.8) return { x: seat("bear", t), y: .42 + bump, z, turn: PI / 2 * .55, walk: 0, open: .9, hands: high(t, 3) };
        return { x: mix(-7.6, goal - .9, u) + j * .9, y: j * .42 + HOP(j) * 1.25, z, turn: PI / 2 * .85, walk: j ? 0 : 1, open: .6, hands: [V(-.55, 1.5 + Math.sin(t * 14) * .25, .5), V(.55, 1.5 - Math.sin(t * 14) * .25, .5)] };
      },
      props(t) { engine.position.set(X(t), 0, 2.25); wheels.forEach((w) => w.rotation.z = -X(t) / .3); puffs.forEach((g, i) => { const u = (t * .8 + i / 6) % 1; g.position.set(X(t) + 1.45 - u * 1.6, 2.1 + u * 1.7, 2.2); g.scale.setScalar(.3 + u * .8); }); },
    };
  }

  if (scene === "wake") { // tiptoe, one cymbal, a big jump
    const from = { monkey: -1, rabbit: 1, elephant: -1, peacock: 1 }, home = { monkey: -1.75, rabbit: 1.75, elephant: -3.45, peacock: 3.4 };
    return {
      friend(who, t) {
        const u = t - end, party = u > .55;
        if (who === "bear") return u < 0 ? { x: 0, y: 0, z: 2.0, turn: 0, walk: 0, asleep: true, open: Math.sin(t * 1.9) > .3 ? .35 : 0 } : { x: 0, y: HOP(u / .75) * 1.15 + (party ? Math.abs(Math.sin(u * 7)) * .15 : 0), z: 2.0, turn: 0, walk: 0, open: 1, awe: u < .8, hands: high(t, 3) };
        const s = from[who], go = clamp(t / (end * .82)), x = mix(s * 7.4, home[who], go), there = go >= 1;
        return { x, y: party ? Math.abs(Math.sin(u * 7 + BAND.indexOf(who))) * .28 : 0, z: who === "monkey" || who === "rabbit" ? 2.3 : 1.7, turn: party ? 0 : -s * PI / 2 * (there ? .45 : .8), walk: there ? 0 : 1, slow: true, open: u > 0 ? 1 : .15, hands: u > 0 ? high(t, BAND.indexOf(who)) : [V(-.42, 1.25, .55), V(.42, 1.25 + (there ? .5 : 0), .55)] };
      },
      props() { },
    };
  }

  const home = { monkey: -1.6, rabbit: 1.55, elephant: 0, bear: -3.2, peacock: 3.15 }; // dusk: they wave to the sun, then yawn one after the other
  return {
    friend(who, t) { const i = BAND.indexOf(who), at = seconds * (.45 + i * .07), y = clamp(1 - Math.abs(t - at - .6) / .65); return { x: home[who], y: 0, z: who === "elephant" ? 1.1 : 1.9, turn: Math.sin(i) * .15, walk: 0, open: y, yawn: y, hands: t < seconds * .3 ? [V(-.6, .95, .45), V(.72, 2.05 + Math.sin(t * 9 + i) * .16, .3)] : y > .1 ? [V(-.5, 1 + y * .8, .4), V(.3, .9 + y * .55, .6)] : null }; },
    props() { },
  };
}
