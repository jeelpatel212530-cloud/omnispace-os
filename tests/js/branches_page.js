// Runs frontend/branches.js with Node: `node branches_page.js <frontend> <file with { answer, home, time }>`. Prints what it draws as JSON.
// Only as much of a page as the script touches; how it looks and works in a browser is tested in tests/e2e.
const fs = require("fs");
const vm = require("vm");
const [folder, input] = process.argv.slice(2);
const { answer, home, time, press, search } = JSON.parse(fs.readFileSync(input, "utf8"));
const boxes = {};
const element = (id) => {
  const el = { id, dataset: {}, value: "", textContent: "", innerHTML: "", clientWidth: 1100, hidden: [], listeners: {}, attributes: {} };
  el.classList = { toggle: (name, on) => { el.hidden = on ? [name] : []; }, add() {}, remove() {}, contains: () => false };
  Object.assign(el, { addEventListener: (what, run) => { el.listeners[what] = run; }, setAttribute: (k, v) => { el.attributes[k] = v; }, contains: () => false, querySelectorAll: () => [], querySelector: () => null, scrollIntoView() {} });
  return el;
};
const RealDate = Date;
class FixedDate extends RealDate { constructor(...a) { super(...(a.length ? a : [time])); } static now() { return new RealDate(time).getTime(); } }
const document = { getElementById: (id) => (boxes[id] ||= element(id)), addEventListener() {}, querySelectorAll: () => [], querySelector: () => null };
const context = vm.createContext({
  document, console, Date: FixedDate, Intl, setInterval() {}, setTimeout, clearTimeout, URL,
  fetch: async (path) => ({ ok: true, json: async () => JSON.parse(fs.readFileSync(path.replace("/static", folder), "utf8")) }),
  state: { tenantId: home, section: "tab-branches", role: "CENTRAL_ADMIN", authUser: { role: "CENTRAL_ADMIN", tenant_id: home }, data: { timezone: "Asia/Kolkata", buildings: [{ building_id: "b", name: "Arts" }], spaces: [], branch: { several: true, name: "Ahmedabad" } }, hiddenTabs: [] },
  sections: {}, api: async () => answer, here: () => encodeURIComponent(home), buildingOptions: () => [["b", "Arts"]],
});
context.window = Object.assign(context, { addEventListener() {} });
for (const name of ["roles.js", "ui.js", "branches.js"]) vm.runInContext(fs.readFileSync(`${folder}/${name}`, "utf8"), context, { filename: name });
(async () => {
  await vm.runInContext('sections["tab-branches"]()', context);
  if (press) boxes.branchMap.listeners.click({ target: { closest: () => ({ dataset: { ids: press } }) } });
  if (search) { boxes.branchSearch.value = search; boxes.branchSearch.listeners.input(); }
  vm.runInContext("drawBranchButton()", context);
  console.log(JSON.stringify(Object.fromEntries(Object.entries(boxes).map(([id, el]) => [id, { html: el.innerHTML, text: el.textContent, hidden: el.hidden.includes("hidden") }]))));
})().catch((err) => { console.error(err); process.exit(1); });
