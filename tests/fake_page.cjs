// A very small page for tests in Node: enough of the DOM for building_play.js and building_editor.js, so that they can be used without a browser.
// The real browser is in tests/e2e/test_detailed_3d.py.
class Node {
  constructor(tag) { this.tagName = tag.toUpperCase(); this.children = []; this.parent = null; this.on = {}; this.attributes = {}; this.style = {}; this.className = ""; this.hidden = false; this.value = ""; this.scrollTop = 0; }
  get classList() { const all = () => this.className.split(/\s+/).filter(Boolean); const set = (l) => { this.className = l.join(" "); }; return { add: (c) => set([...new Set([...all(), c])]), remove: (c) => set(all().filter((x) => x !== c)), contains: (c) => all().includes(c), toggle: (c, on = !all().includes(c)) => { set(on ? [...new Set([...all(), c])] : all().filter((x) => x !== c)); return on; } }; }
  append(...all) { for (const one of all) { const c = one instanceof Node ? one : Object.assign(new Node("#text"), { text: String(one) }); c.remove(); c.parent = this; this.children.push(c); } }
  replaceChildren(...all) { this.children.forEach((c) => { c.parent = null; }); this.children = []; this.append(...all); }
  replaceWith(one) { const p = this.parent; if (!p) return; p.children[p.children.indexOf(this)] = one; one.parent = p; this.parent = null; }
  remove() { if (this.parent) this.parent.children = this.parent.children.filter((c) => c !== this); this.parent = null; }
  get textContent() { return this.text !== undefined ? this.text : this.children.map((c) => c.textContent).join(" "); }
  set textContent(t) { this.replaceChildren(...(t === "" ? [] : [t])); }
  setAttribute(k, v) { this.attributes[k] = String(v); }
  getAttribute(k) { return this.attributes[k] ?? null; }
  removeAttribute(k) { delete this.attributes[k]; if (k === "src") this.src = ""; }
  addEventListener(name, does) { (this.on[name] ||= []).push(does); }
  removeEventListener(name, does) { this.on[name] = (this.on[name] || []).filter((d) => d !== does); }
  dispatch(name, more = {}) { const e = { type: name, target: this, stopped: false, prevented: false, preventDefault() { this.prevented = true; }, stopPropagation() { this.stopped = true; }, ...more }; for (let n = this; n && !e.stopped; n = n.parent) for (const d of n.on[name] || []) d(e); return e; }
  click() { if (!this.disabled) this.dispatch("click"); }
  focus() { document.activeElement = this; }
  get parentElement() { return this.parent; }
  contains(o) { for (let n = o; n; n = n.parent) if (n === this) return true; return false; }
  get all() { return this.children.flatMap((c) => [c, ...c.all]); }
  matches(sel) { return sel.split(",").some((s) => { const t = s.trim().split(/\s+/).pop().replace(/:not\([^)]*\)/g, ""); const [, tag, rest] = /^([a-z0-9]*)(.*)$/i.exec(t); if (tag && this.tagName !== tag.toUpperCase()) return false; return [...rest.matchAll(/\.([\w-]+)|\[([\w-]+)(?:=["']?([^\]"']*)["']?)?\]/g)].every(([, cls, key, val]) => (cls ? this.classList.contains(cls) : val === undefined ? this.getAttribute(key) !== null || this[key] !== undefined : (this.getAttribute(key) ?? String(this[key])) === val)); }); }
  querySelectorAll(sel) { return this.all.filter((c) => c.text === undefined && c.matches(sel)); }
  querySelector(sel) { return this.querySelectorAll(sel)[0] || null; }
  closest(sel) { for (let n = this; n; n = n.parent) if (n.matches(sel)) return n; return null; }
  getBoundingClientRect() { return { left: 0, top: 0, width: 116, height: 116 }; }
  setPointerCapture() {}
  play() { this.paused = false; return Promise.resolve(); }
  pause() { this.paused = true; }
}
const document = { activeElement: null, hidden: false, createElement: (tag) => new Node(tag), querySelector: () => null, addEventListener() {} };
module.exports = { Node, document };
