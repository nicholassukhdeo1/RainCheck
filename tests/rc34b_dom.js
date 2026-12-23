// A small fake DOM and fake clock for the RC-34b page's own script. No packages, no network.
// stdin: {html, now, steps, brokenImages}; stdout: [{html: the visible page, requests: [...]}] for the start and each step.
"use strict";
const vm = require("vm");
const fs = require("fs");
const input = JSON.parse(fs.readFileSync(0, "utf8"));

const VOID = new Set(["area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "source", "wbr"]);
const RAW = new Set(["script", "style"]);
const NAMED = { amp: "&", lt: "<", gt: ">", quot: '"', apos: "'", nbsp: "\u00a0", yen: "\u00a5" };
const decode = s => s.replace(/&(#x[0-9a-fA-F]+|#\d+|\w+);/g, (all, e) =>
  e[0] === "#" ? String.fromCodePoint(e[1] === "x" ? parseInt(e.slice(2), 16) : +e.slice(1)) : (e in NAMED ? NAMED[e] : all));
const escape = s => s.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
const camel = s => s.replace(/-(\w)/g, (_, c) => c.toUpperCase());
const dashed = s => s.replace(/[A-Z]/g, c => "-" + c.toLowerCase());

class Target {
  constructor() { this.listeners = {}; }
  addEventListener(type, fn, options) {
    const capture = options === true || !!(options && options.capture);
    (this.listeners[type] ||= []).push({ fn, capture, once: !!(options && options.once) });
  }
  removeEventListener(type, fn) { this.listeners[type] = (this.listeners[type] || []).filter(l => l.fn !== fn); }
  fire(event, phase) {
    event.currentTarget = this;
    for (const l of [...(this.listeners[event.type] || [])]) {
      if (phase === "capture" && !l.capture) continue;
      if (phase === "bubble" && l.capture) continue;
      if (l.once) this.removeEventListener(event.type, l.fn);
      typeof l.fn === "function" ? l.fn.call(this, event) : l.fn.handleEvent(event);
    }
    if (phase !== "capture" && typeof this["on" + event.type] === "function") this["on" + event.type](event);
  }
}

class Text {
  constructor(data) { this.data = String(data); this.parentNode = null; this.nodeType = 3; }
  get textContent() { return this.data; }
  set textContent(v) { this.data = String(v); }
  get nodeValue() { return this.data; }
  set nodeValue(v) { this.data = String(v); }
  remove() { detach(this); }
}

function detach(node) {
  const parent = node.parentNode;
  if (parent) parent.childNodes.splice(parent.childNodes.indexOf(node), 1);
  node.parentNode = null;
}
const asNode = n => (typeof n === "object" && n !== null ? n : new Text(n));

class Element extends Target {
  constructor(tag) {
    super();
    this.tagName = this.nodeName = tag.toUpperCase();
    this.localName = tag;
    this.nodeType = 1;
    this.attrs = new Map();
    this.childNodes = [];
    this.parentNode = null;
    const self = this;
    this.style = new Proxy({
      setProperty(k, v) { this[camel(k)] = v; },
      removeProperty(k) { delete this[camel(k)]; },
      getPropertyValue(k) { return this[camel(k)] || ""; },
    }, {});
    this.dataset = new Proxy({}, {
      get: (_, k) => (self.attrs.has("data-" + dashed(String(k))) ? self.attrs.get("data-" + dashed(String(k))) : undefined),
      set: (_, k, v) => { self.attrs.set("data-" + dashed(k), String(v)); return true; },
      has: (_, k) => self.attrs.has("data-" + dashed(k)),
      deleteProperty: (_, k) => { self.attrs.delete("data-" + dashed(k)); return true; },
    });
    this.classList = {
      list: () => (self.getAttribute("class") || "").split(/\s+/).filter(Boolean),
      contains(c) { return this.list().includes(c); },
      add(...c) { self.setAttribute("class", [...new Set([...this.list(), ...c])].join(" ")); },
      remove(...c) { self.setAttribute("class", this.list().filter(x => !c.includes(x)).join(" ")); },
      toggle(c, on = !this.contains(c)) { on ? this.add(c) : this.remove(c); return on; },
    };
  }
  getAttribute(n) { return this.attrs.has(n) ? this.attrs.get(n) : null; }
  setAttribute(n, v) {
    this.attrs.set(n, String(v));
    if (n === "style") for (const part of String(v).split(";")) {
      const [k, ...rest] = part.split(":");
      if (rest.length) this.style[camel(k.trim())] = rest.join(":").trim();
    }
  }
  removeAttribute(n) { this.attrs.delete(n); }
  hasAttribute(n) { return this.attrs.has(n); }
  toggleAttribute(n, on = !this.attrs.has(n)) { on ? this.attrs.set(n, "") : this.attrs.delete(n); return on; }
  get children() { return this.childNodes.filter(c => c.nodeType === 1); }
  get childElementCount() { return this.children.length; }
  get firstChild() { return this.childNodes[0] || null; }
  get lastChild() { return this.childNodes[this.childNodes.length - 1] || null; }
  get firstElementChild() { return this.children[0] || null; }
  get lastElementChild() { return this.children[this.children.length - 1] || null; }
  get parentElement() { return this.parentNode && this.parentNode.nodeType === 1 ? this.parentNode : null; }
  sibling(step, elements) {
    const all = this.parentNode ? (elements ? this.parentNode.children : this.parentNode.childNodes) : [];
    return all[all.indexOf(this) + step] || null;
  }
  get nextSibling() { return this.sibling(1); }
  get previousSibling() { return this.sibling(-1); }
  get nextElementSibling() { return this.sibling(1, true); }
  get previousElementSibling() { return this.sibling(-1, true); }
  get isConnected() { let n = this; while (n.parentNode) n = n.parentNode; return n === documentElement; }
  insertBefore(node, ref) {
    detach(node);
    node.parentNode = this;
    this.childNodes.splice(ref ? this.childNodes.indexOf(ref) : this.childNodes.length, 0, node);
    return node;
  }
  appendChild(node) { return this.insertBefore(node, null); }
  append(...nodes) { nodes.forEach(n => this.appendChild(asNode(n))); }
  prepend(...nodes) { const ref = this.firstChild; nodes.forEach(n => this.insertBefore(asNode(n), ref)); }
  removeChild(node) { detach(node); return node; }
  replaceChild(node, old) { this.insertBefore(node, old); detach(old); return old; }
  replaceChildren(...nodes) { this.childNodes.slice().forEach(detach); this.append(...nodes); }
  replaceWith(...nodes) { const p = this.parentNode; if (!p) return; nodes.forEach(n => p.insertBefore(asNode(n), this)); detach(this); }
  before(...nodes) { nodes.forEach(n => this.parentNode.insertBefore(asNode(n), this)); }
  after(...nodes) { const ref = this.nextSibling; nodes.forEach(n => this.parentNode.insertBefore(asNode(n), ref)); }
  remove() { detach(this); }
  get textContent() { return this.childNodes.map(c => c.textContent).join(""); }
  set textContent(v) { this.replaceChildren(); if (v !== "" && v != null) this.append(String(v)); }
  get innerText() { return this.textContent; }
  set innerText(v) { this.textContent = v; }
  get innerHTML() { return this.childNodes.map(c => serialize(c, false)).join(""); }
  set innerHTML(v) { this.replaceChildren(); parseInto(this, String(v)); }
  insertAdjacentHTML(position, html) {
    const box = new Element("template");
    parseInto(box, html);
    const nodes = box.childNodes.slice();
    ({ beforebegin: () => this.before(...nodes), afterbegin: () => this.prepend(...nodes),
       beforeend: () => this.append(...nodes), afterend: () => this.after(...nodes) })[position]();
  }
  insertAdjacentText(position, text) { this.insertAdjacentHTML(position, escape(text)); }
  matches(selector) { return selector.split(",").some(s => matchChain(this, s.trim())); }
  closest(selector) { let n = this; while (n && n.nodeType === 1) { if (n.matches(selector)) return n; n = n.parentNode; } return null; }
  contains(other) { while (other) { if (other === this) return true; other = other.parentNode; } return false; }
  descendants() { return this.children.flatMap(c => [c, ...c.descendants()]); }
  querySelectorAll(selector) { return this.descendants().filter(e => e.matches(selector)); }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  getElementsByTagName(tag) { return this.querySelectorAll(tag); }
  getElementsByClassName(c) { return this.descendants().filter(e => e.classList.contains(c)); }
  getBoundingClientRect() { return { top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0 }; }
  scrollIntoView() {}
}
for (const name of ["id", "src", "href", "title", "alt", "rel", "target"]) {
  Object.defineProperty(Element.prototype, name, {
    get() { return this.getAttribute(name) || ""; },
    set(v) { this.setAttribute(name, v); },
  });
}
Object.defineProperty(Element.prototype, "className", {
  get() { return this.getAttribute("class") || ""; },
  set(v) { this.setAttribute("class", v); },
});
Object.defineProperty(Element.prototype, "hidden", {
  get() { return this.attrs.has("hidden"); },
  set(v) { this.toggleAttribute("hidden", !!v); },
});

function matchSimple(element, compound) {
  const negated = [...compound.matchAll(/:not\(([^)]*)\)/g)].map(m => m[1]);
  if (negated.some(n => matchSimple(element, n))) return false;
  const rest = compound.replace(/:not\([^)]*\)/g, "");
  const parts = rest.match(/\*|^[\w-]+|#[\w-]+|\.[\w-]+|\[[^\]]*\]|:[\w-]+/g) || [];
  return parts.join("") === rest && parts.every(part => {
    if (part === "*") return true;
    if (part[0] === "#") return element.getAttribute("id") === part.slice(1);
    if (part[0] === ".") return element.classList.contains(part.slice(1));
    if (part[0] === "[") {
      const [, name, operator, value] = part.match(/^\[([\w-]+)(?:([\^$*]?=)["']?([^"'\]]*)["']?)?\]$/);
      const actual = element.getAttribute(name);
      if (actual === null) return false;
      if (!operator) return true;
      return operator === "=" ? actual === value : operator === "^=" ? actual.startsWith(value)
        : operator === "$=" ? actual.endsWith(value) : actual.includes(value);
    }
    if (part[0] === ":") return false; // :hover and the like never apply here
    return element.localName === part;
  });
}
function matchChain(element, selector) {
  const tokens = selector.replace(/\s*>\s*/g, " > ").split(/\s+/);
  const match = (node, i) => {
    if (!node || node.nodeType !== 1 || !matchSimple(node, tokens[i])) return false;
    if (i === 0) return true;
    if (tokens[i - 1] === ">") return match(node.parentNode, i - 2);
    for (let up = node.parentNode; up; up = up.parentNode) if (match(up, i - 1)) return true;
    return false;
  };
  return match(element, tokens.length - 1);
}

function parseInto(root, html) {
  const token = /<!--[\s\S]*?-->|<![^>]*>|<\/([\w-]+)\s*>|<([\w-]+)((?:\s+[^\s"'<>\/=]+(?:\s*=\s*(?:"[^"]*"|'[^']*'|[^\s"'>]+))?)*)\s*(\/?)>|[^<]+|</g;
  let current = root, m;
  while ((m = token.exec(html))) {
    const [all, closing, opening, attributes, selfClosing] = m;
    if (all.startsWith("<!")) continue;
    if (closing) {
      let n = current;
      while (n !== root && n.localName !== closing.toLowerCase()) n = n.parentNode;
      if (n !== root) current = n.parentNode;
    } else if (opening) {
      const element = new Element(opening.toLowerCase());
      for (const a of attributes.matchAll(/([^\s"'<>\/=]+)(?:\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+)))?/g))
        element.setAttribute(a[1].toLowerCase(), decode(a[2] ?? a[3] ?? a[4] ?? ""));
      current.appendChild(element);
      if (RAW.has(element.localName)) {
        const end = html.toLowerCase().indexOf("</" + element.localName, token.lastIndex);
        element.append(html.slice(token.lastIndex, end));
        token.lastIndex = html.indexOf(">", end) + 1;
      } else if (!VOID.has(element.localName) && !selfClosing) current = element;
    } else current.appendChild(new Text(decode(all)));
  }
}

let documentElement = new Element("#holder");
parseInto(documentElement, input.html);
documentElement = documentElement.querySelector("html") || documentElement;

const hiddenSelectors = [];
for (const style of documentElement.querySelectorAll("style"))
  for (const [, selectors, body] of style.textContent.matchAll(/([^{}]+)\{([^{}]*)\}/g))
    if (/display\s*:\s*none/.test(body)) hiddenSelectors.push(selectors.trim());
const isHidden = e => e.style.display === "none" || hiddenSelectors.some(s => e.matches(s))
  || (e.hasAttribute("hidden"));

function serialize(node, visibleOnly) {
  if (node.nodeType === 3) return node.parentNode && RAW.has(node.parentNode.localName) ? node.data : escape(node.data);
  if (visibleOnly && isHidden(node)) return "";
  const attrs = [...node.attrs].map(([k, v]) => ` ${k}="${escape(v)}"`).join("");
  const open = `<${node.localName}${attrs}>`;
  if (VOID.has(node.localName)) return open;
  return open + node.childNodes.map(c => serialize(c, visibleOnly)).join("") + `</${node.localName}>`;
}

// ---- the fake clock
let now = input.now, sequence = 0;
const timers = new Map();
const addTimer = (fn, delay, interval, args) => {
  const id = ++sequence;
  const wait = Math.max(Number(delay) || 0, interval ? 1 : 0);
  timers.set(id, { fn, at: now + wait, every: interval ? wait : null, args });
  return id;
};
function advance(milliseconds) {
  const target = now + milliseconds;
  for (let count = 0; ; count++) {
    if (count > 20000) throw new Error("too many timer calls");
    let next = null;
    for (const [id, t] of timers) if (t.at <= target && (!next || t.at < next[1].at)) next = [id, t];
    if (!next) break;
    const [id, t] = next;
    now = Math.max(now, t.at);
    if (t.every) t.at += t.every; else timers.delete(id);
    t.fn(...t.args);
  }
  now = target;
}
const RealDate = Date;
class FakeDate extends RealDate {
  constructor(...args) { args.length ? super(...args) : super(now); }
  static now() { return now; }
}

// ---- document and window
const document = new Target();
Object.assign(document, {
  documentElement, nodeType: 9, readyState: "loading", visibilityState: "visible", hidden: false,
  createElement: tag => new Element(tag.toLowerCase()),
  createElementNS: (_, tag) => new Element(tag.toLowerCase()),
  createTextNode: text => new Text(text),
  querySelectorAll: s => (documentElement.matches(s) ? [documentElement] : []).concat(documentElement.querySelectorAll(s)),
  querySelector: s => document.querySelectorAll(s)[0] || null,
  getElementById: id => documentElement.descendants().find(e => e.getAttribute("id") === id) || null,
  getElementsByClassName: c => documentElement.getElementsByClassName(c),
  getElementsByTagName: t => documentElement.querySelectorAll(t),
});
Object.defineProperty(document, "body", { get: () => documentElement.querySelector("body") });
Object.defineProperty(document, "head", { get: () => documentElement.querySelector("head") });
Object.defineProperty(document, "images", { get: () => documentElement.querySelectorAll("img") });
for (const img of documentElement.querySelectorAll("img")) Object.assign(img, { complete: !!input.brokenImages, naturalWidth: 0 });

const requests = [];
const windowTarget = new Target();
const sandbox = {
  document, Date: FakeDate, console, URL, URLSearchParams,
  setTimeout: (fn, d, ...a) => addTimer(fn, d, false, a),
  setInterval: (fn, d, ...a) => addTimer(fn, d, true, a),
  clearTimeout: id => timers.delete(id), clearInterval: id => timers.delete(id),
  requestAnimationFrame: fn => addTimer(() => fn(now - input.now), 16, false, []),
  queueMicrotask, Promise,
  performance: { now: () => now - input.now },
  fetch: (url, options) => { requests.push({ url: String(url), method: (options && options.method) || "GET" }); return new Promise(() => {}); },
  XMLHttpRequest: class { open(method, url) { requests.push({ url: String(url), method }); } send() {} setRequestHeader() {} addEventListener() {} },
  location: { href: "http://127.0.0.1:8734/", pathname: "/", reload() { requests.push({ url: "/", method: "RELOAD" }); } },
  navigator: {}, history: {}, scrollY: 0, scrollX: 0, scrollTo() {}, scrollBy() {},
  MutationObserver: class { observe() {} disconnect() {} },
  IntersectionObserver: class { observe() {} disconnect() {} },
  Event: class { constructor(type) { this.type = type; } },
  addEventListener: (...a) => windowTarget.addEventListener(...a),
  removeEventListener: (...a) => windowTarget.removeEventListener(...a),
};
sandbox.window = sandbox.self = sandbox.globalThis = sandbox;
vm.createContext(sandbox);

const event = (type, target) => ({ type, target, preventDefault() {}, stopPropagation() {} });
for (const script of documentElement.querySelectorAll("script")) {
  const type = script.getAttribute("type");
  if (!type || /javascript|module/.test(type)) vm.runInContext(script.textContent, sandbox, { timeout: 2000 });
}
document.readyState = "interactive";
document.fire(event("DOMContentLoaded", document));
windowTarget.fire(event("DOMContentLoaded", document));
document.readyState = "complete";
windowTarget.fire(event("load", sandbox));
if (typeof sandbox.onload === "function") sandbox.onload(event("load", sandbox));
advance(0);

const snapshot = () => ({ html: serialize(documentElement, true), requests: requests.slice() });
const out = [snapshot()];
for (const step of input.steps) {
  if (step.advance !== undefined) advance(step.advance);
  if (step.failImages) {
    for (const img of documentElement.querySelectorAll("img")) {
      img.complete = true;
      const e = event("error", img);
      windowTarget.fire(e, "capture");
      document.fire(e, "capture");
      img.fire(e);
    }
    advance(0);
  }
  out.push(snapshot());
}
process.stdout.write(JSON.stringify(out));
