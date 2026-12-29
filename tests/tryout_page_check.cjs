// The scripts of the file to try (scripts/make_3d_tryout.py), one after the other in one place as in a browser, up to where the drawing begins.
// Finds two scripts with the same name for something, and mistakes in what the page itself does. The file is the argument.
const vm = require("vm");
const { Node, document } = require("./fake_page.cjs");
const text = require("fs").readFileSync(process.argv[2], "utf8");
const pen = new Proxy(function () {}, { get: (_, key) => (key === Symbol.toPrimitive ? () => 1 : pen), apply: () => pen, set: () => true });
const make = document.createElement.bind(document);
const known = {};
document.createElement = (name) => (name === "canvas" ? { width: 0, height: 0, getContext: () => pen, toDataURL: () => "data:image/png;base64," } : make(name));
document.getElementById = (id) => (known[id] ||= Object.assign(new Node("div"), { id, add() {} }));
Object.assign(globalThis, { document, window: globalThis, self: globalThis, Option: function () {}, addEventListener() {}, matchMedia: () => ({ matches: false, addEventListener() {} }) });
for (const [n, [, script]] of [...text.matchAll(/<script>([\s\S]*?)<\/script>/g)].entries()) {
  vm.runInThisContext(script, { filename: `script ${n + 1} of the file` });
  if (script.includes("const building3d =")) vm.runInThisContext("building3d.possible = () => false");
}
process.stdout.write(JSON.stringify({ says: known.says.textContent, files: vm.runInThisContext("Object.values(files).every((f) => /^(data|blob):/.test(f.url) && f.name)") }));
process.exit(0);
