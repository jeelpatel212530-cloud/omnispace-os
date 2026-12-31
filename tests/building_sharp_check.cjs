// How sharp the detailed 3D view is while somebody moves (building_sharp.js) and what its surfaces are made of (building_surfaces.js), on devices that are only
// calculated here: quick ones, slow ones, one that stands still for a moment. Mistakes and numbers as JSON on stdout. Called by test_building_3d.py.
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const load = (file, name) => vm.runInThisContext(`${fs.readFileSync(path.join(__dirname, "..", "frontend", file), "utf8")};${name}`, { filename: file });
const sharp = load("building_sharp.js", "buildingSharp");
const surfaces = load("building_surfaces.js", "buildingSurfaces");
const mistakes = [];
const is = (right, text) => { if (!right) mistakes.push(text); };
const found = {};

/** Somebody walks for so many seconds on a device that needs `base` milliseconds for a picture and `each` for all points of the page once. */
function walk({ own, least = 0.75, start = 1, base = 2, each = 2, rate = 60, seconds = 30, slow = () => 1 }) {
  const pace = sharp.make({ own, least, start });
  let [t, changes, late, lower] = [0, 0, 0, 0];
  const tick = 1000 / rate;
  while (t < seconds * 1000) {
    const cost = (base + each * pace.ratio() ** 2) * slow(t);
    const ms = Math.max(tick, Math.ceil(cost / tick - 0.001) * tick); // a screen shows a picture only at its own times
    t += ms;
    const says = pace.took(ms);
    if (says === "ratio") { changes += 1; if (t > (seconds * 1000) / 2) late += 1; }
    if (says === "lower") lower += 1;
    is(pace.ratio() <= own + 1e-9 && pace.ratio() >= pace.least - 1e-9, `${own}: ${pace.ratio()} points`);
  }
  return { ratio: pace.ratio(), changes, late, lower, ms: (base + each * pace.ratio() ** 2), least: pace.least };
}
const quick = walk({ own: 2, start: 0 });
is(quick.ratio === 2 && quick.lower === 0, `a quick device has ${quick.ratio} of 2`);
is(walk({ own: 3, start: 0, rate: 120, base: 1, each: 0.5 }).ratio === 3, "a quick phone does not get all its points");
const hiccup = walk({ own: 2, slow: (t) => (t > 4000 && t < 6000 ? 25 : 1) });
is(hiccup.ratio === 2, `two slow seconds, and the picture stays coarse: ${hiccup.ratio}`);
const middle = walk({ own: 2, base: 4, each: 9 });
is(middle.ratio >= 1.5 && middle.ratio < 2 && middle.lower > 0, `a middling device: ${JSON.stringify(middle)}`);
is(middle.late <= 4, `a middling device changes ${middle.late} times in fifteen seconds`);
const weak = walk({ own: 2, base: 45, each: 10 });
is(weak.lower > 0 && weak.ratio === weak.least, `a weak device: ${JSON.stringify(weak)}`);
const saving = walk({ own: 3, rate: 30 }); // a phone that saves its battery shows thirty pictures in a second, whatever is in them
is(saving.ratio > 2.9 && saving.lower === 0, `a phone that saves its battery: ${JSON.stringify(saving)}`);
is(sharp.make({ own: 2, least: 0.3, start: 0 }).ratio() === 1, "coarser than the page itself");
Object.assign(found, { quick, hiccup, middle, weak, saving });
for (const [own, wide, high, most, cost] of [[1, 1440, 900, 8.5e6, 1], [2, 1512, 860, 8.5e6, 2], [3, 390, 700, 5e6, 4], [2, 2560, 1300, 8.5e6, 1], [1, 1280, 720, 8.5e6, 900], [1, 0, 0, 5e6, 0]]) {
  const r = sharp.still({ own, wide, high, most, cost });
  is(r >= 1 && r <= Math.max(2, own * 1.5) && (r === 1 || r * r * wide * high <= most * 1.0001), `nobody moves, ${own} ${wide} x ${high}: ${r}`);
}
is(sharp.still({ own: 1, wide: 1440, high: 900, most: 8.5e6, cost: 1 }) === 2, "an ordinary screen does not get smooth edges");

// it goes on after a finger, for a moment
const swing = sharp.glide();
for (let n = 0; n < 6; n += 1) swing.moves(10, 0, n * 16);
is(swing.leaves(85), "a quick finger leaves nothing behind");
let [way, steps] = [0, 0];
for (let by = swing.goesOn(16); by; by = swing.goesOn(16)) { way += by[0]; steps += 1; if (steps > 500) break; }
is(way > 60 && way < 200 && steps < 200, `it goes on ${way} in ${steps}`);
for (let n = 0; n < 6; n += 1) swing.moves(10, 0, n * 16);
is(!swing.leaves(400) && swing.goesOn(16) === null, "a finger that has stopped still pushes");
let was = 0;
for (let t = 0; t <= 1.0001; t += 0.05) { const e = sharp.ease(t); is(e >= was && e <= 1, "a door goes back"); was = e; }
const once = sharp.closes(32, 60);
for (const ms of [4, 16, 60]) { // the view arrives, softly, and never goes past
  let [at, speed, last] = [0, 0, 0];
  for (let t = 0; t < 900; t += ms) { [at, speed] = sharp.spring(at, 1, speed, ms, 90); is(at >= last - 1e-9 && at <= 1 + 1e-9, `with ${ms} the view is at ${at} after ${last}`); last = at; }
  is(at > 0.999, `with ${ms} it never arrives: ${at}`);
}
is(Math.abs(once - (1 - (1 - sharp.closes(16, 60)) ** 2)) < 1e-9, "with few pictures it moves differently than with many");

// the surfaces: finer, the same colour as before, and without a seam
const mean = (p) => { const c = [0, 0, 0]; for (let n = 0; n < p.data.length; n += 4) for (let j = 0; j < 3; j += 1) c[j] += p.data[n + j]; return c.map((v) => v / (p.data.length / 4)); };
for (const name of Object.keys(surfaces.SURFACES)) {
  const small = surfaces.picture(name);
  const k = Math.min(2, surfaces.need(name, 4));
  const fine = surfaces.picture(name, k);
  is(small.size === 256 && fine.size === 256 * k && fine.data.length === (256 * k) ** 2 * 4 && Boolean(small.slopes) === Boolean(fine.slopes), `${name}: ${fine.size}`);
  is(small.metres / (256 * surfaces.need(name, 4)) < 0.002 || surfaces.need(name, 4) === 4, `${name} stays coarse`);
  const [a, b] = [mean(small), mean(fine)];
  is(a.every((v, j) => Number.isFinite(v) && Math.abs(v - b[j]) < 9), `${name} has another colour when it is finer: ${a.map(Math.round)} and ${b.map(Math.round)}`);
  const size = fine.size;
  const across = (x) => { let d = 0; for (let y = 0; y < size; y += 1) d += Math.abs(fine.data[(y * size + x) * 4 + 1] - fine.data[(y * size + ((x + 1) % size)) * 4 + 1]); return d / size; };
  const usual = Array.from({ length: size - 1 }, (_, x) => across(x)).sort((p, q) => p - q);
  is(across(size - 1) <= usual[size - 2] * 1.05 + 1, `${name} has a seam: ${across(size - 1).toFixed(1)}, elsewhere up to ${usual[size - 2].toFixed(1)}`);
}
let given = null;
const off = surfaces.finer("vinyl", 2, () => { mistakes.push("it was called off"); });
surfaces.finer("wood", 2, (p) => { given = p; });
is(typeof surfaces.finer("weave", 4, () => mistakes.push("weave is fine enough")) === "function", "nothing to call off");
off();
setTimeout(() => {
  is(given?.size === 512, "the finer wood never came");
  console.log(JSON.stringify({ mistakes, found }));
}, 2500);
