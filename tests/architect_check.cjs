// Raises drawings of an architect into 3D without a browser and says what came out. {project, lines, systems, storey} as JSON on stdin; numbers as JSON on stdout.
// Called by test_architect.py. frontend/architect_shapes.js only calculates.
const fs = require("fs");
const vm = require("vm");
const path = require("path");
const shapes = vm.runInThisContext(`${fs.readFileSync(path.join(__dirname, "..", "frontend", "architect_shapes.js"), "utf8")};architectShapes`, { filename: "architect_shapes.js" });
const { project, lines, systems, storey } = JSON.parse(fs.readFileSync(0, "utf8"));
const started = process.hrtime.bigint();
const made = shapes.raise(project, lines, systems, storey);
const milliseconds = Number(process.hrtime.bigint() - started) / 1e6;
const mistakes = [];
const say = (text) => { if (mistakes.length < 30) mistakes.push(text); };
const parts = made.parts.map((p) => {
  if (!p.points.every(Number.isFinite)) say(`${p.title}: a corner that is nowhere`);
  if (p.points.length !== p.normals.length) say(`${p.title}: ${p.points.length} numbers for corners and ${p.normals.length} for directions`);
  let last = 0;
  for (const o of p.owners) { if (o.from < last || o.to <= o.from) say(`${p.title}: triangles that belong to nobody or to two`); last = o.to; }
  if (last !== p.points.length / 9) say(`${p.title}: ${p.points.length / 9 - last} triangles belong to nobody`);
  const things = p.owners.map(({ from, to, info }) => {
    const low = [Infinity, Infinity, Infinity];
    const high = [-Infinity, -Infinity, -Infinity];
    for (let i = from * 9; i < to * 9; i += 1) { low[i % 3] = Math.min(low[i % 3], p.points[i]); high[i % 3] = Math.max(high[i % 3], p.points[i]); }
    return { ...info, low: low.map((v) => Math.round(v * 1000) / 1000), high3: high.map((v) => Math.round(v * 1000) / 1000) };
  });
  return { title: p.title, kind: p.kind, level: p.level, how: p.how, triangles: p.points.length / 9, length: Math.round(p.length * 100) / 100, things };
});
process.stdout.write(JSON.stringify({ floors: made.floors, names: made.names, totals: made.totals, parts, mistakes, milliseconds }));
