// A small fake DOM and fake clock for the RC-34b page's own script. No packages, no network.
// stdin: {html, now, steps, brokenImages, storage}; stdout: [{html: the visible page, requests: [...]}] for the start and each step.
// storage (RC-34d) is what localStorage holds at the start, "blocked" (every use of it throws, as in a browser that
// blocks site data), or "full" (nothing can be written). A step or a live command may also be {choose: an option's words}
// for the page's <select>, {scrollTo: y}, {storage: {...}} for what another tab has written meanwhile, or
// {back: true} (RC-35b): the browser shows this page again as it was left.
// url (RC-35b) is the page's address; where the script sends the browser is recorded in navigations, and nothing loads.
// RC-37b: session is sessionStorage (a dictionary or "blocked"), reducedMotion answers matchMedia, and noScripts
// leaves every script unrun. A step or a command may be {type: {email, password}}, {press: true} (the form's button),
// {offline: true or false}, {press: 2} (twice before any answer; a disabled button does nothing), {hold: true or false}
// (requests made while true wait, until {answer: true} sends them or the script gives them up), {instead: {status, body}}
// (what the next request gets, in place of the server's answer), {click: {name, value}} (RC-37c: that button, which may
// send a form that it belongs to by a form attribute; the navigation then also has the form's target), {load: [photo numbers]} or {fail: [photo numbers]}. A form that the script does not stop
// is recorded in navigations with how "form". With fade: true the stylesheet's opacity, visibility, transitions, and
// animations are followed on the fake clock, photos are on their way until a step answers them, the window's load
// event waits for them, and each moment also has seen (how much of each part can be seen, 0 to 1) and t.
// broken_scripts: true makes every script at the end of the page throw, and errors are recorded, as in a browser.
// RC-37c2: a window of 375 by 800 that {resize: [width, height]} changes, frame (milliseconds between two frames, 16 if
// not given), {away: milliseconds} (the tab was hidden that long, so no frame came), and {reduce: true or false} (the
// person changes the setting for reduced motion). Each moment has fixed: where each part with position: fixed is, and
// frames: how many animation frames are asked for.
// With the argument "live" (RC-34c): the first line of stdin is that object plus live: {port, host, cookie}, and fetch
// really asks that server, with that session cookie (RC-37a) if there is one. Each further line is one command, and every line is answered by one line with the page as it is then.
"use strict";
const vm = require("vm");
const fs = require("fs");
const http = require("http");
const live = process.argv[2] === "live";
const lines = live ? require("readline").createInterface({ input: process.stdin })[Symbol.asyncIterator]() : null;
(async () => {
const input = JSON.parse(live ? (await lines.next()).value : fs.readFileSync(0, "utf8"));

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
  get isConnected() { return documentElement.contains(this); }
  insertBefore(node, ref) {
    if (node.localName === "#fragment") { node.childNodes.slice().forEach(n => this.insertBefore(n, ref)); return node; }
    if (ref === node) ref = node.nextSibling;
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
  set innerHTML(v) { const into = this.localName === "template" ? this.content : this; into.replaceChildren(); parseInto(into, String(v)); }
  get content() { return this.localName === "template" ? (this.fragment ||= new Element("#fragment")) : this.getAttribute("content"); }
  get outerHTML() { return serialize(this, false); }
  set outerHTML(v) { const box = new Element("#fragment"); parseInto(box, String(v)); this.replaceWith(...box.childNodes.slice()); }
  cloneNode(deep) {
    const copy = new Element(this.localName);
    for (const [k, v] of this.attrs) copy.setAttribute(k, v);
    if (deep) for (const c of this.childNodes) copy.appendChild(c.nodeType === 3 ? new Text(c.data) : c.cloneNode(true));
    return copy;
  }
  get offsetTop() { return offsetOf(this); }
  get offsetHeight() { return isFixed(this) ? fixedSize(this)[1] : heightOf(this); }
  get offsetWidth() { return isFixed(this) ? fixedSize(this)[0] : 240; }
  get clientWidth() { return this === documentElement ? view[0] : this.offsetWidth; }
  get clientHeight() { return this === documentElement ? view[1] : this.offsetHeight; }
  get scrollTop() { return scrollY; }
  set scrollTop(v) { scrollTo(0, v); }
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
  getBoundingClientRect() {
    const top = offsetOf(this) - scrollY, height = heightOf(this);
    return { top, y: top, bottom: top + height, height, left: 0, x: 0, right: 240, width: 240 };
  }
  scrollIntoView() { scrollTo(0, offsetOf(this)); }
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

// ---- form values: a <select> and its options behave as in a browser; a progress bar has numbers
const optionsOf = select => select.descendants().filter(e => e.localName === "option");
const wordsOf = option => option.textContent.replace(/\s+/g, " ").trim();
function selectedOption(select) {
  const options = optionsOf(select);
  if (select.picked !== undefined) return options.includes(select.picked) ? select.picked : null;
  return options.filter(o => o.hasAttribute("selected")).pop() || options[0] || null;
}
Object.defineProperty(Element.prototype, "max", {
  get() { return Number(this.getAttribute("max") ?? 1); },
  set(v) { this.setAttribute("max", v); },
});
Object.defineProperty(Element.prototype, "value", {
  get() {
    if (this.localName === "input") return this.typed ?? this.getAttribute("value") ?? "";
    if (this.localName === "select") { const o = selectedOption(this); return o ? o.value : ""; }
    if (this.localName === "option") return this.getAttribute("value") ?? wordsOf(this);
    return Number(this.getAttribute("value") ?? 0);
  },
  set(v) {
    // an unknown value leaves a browser's select with nothing chosen
    if (this.localName === "select") this.picked = optionsOf(this).find(o => o.value === String(v)) || null;
    else if (this.localName === "input") this.typed = String(v);
    else this.setAttribute("value", v);
  },
});
Object.defineProperty(Element.prototype, "options", { get() { return this.localName === "select" ? optionsOf(this) : undefined; } });
Object.defineProperty(Element.prototype, "selectedOptions", { get() { const o = selectedOption(this); return o ? [o] : []; } });
Object.defineProperty(Element.prototype, "selectedIndex", {
  get() { return optionsOf(this).indexOf(selectedOption(this)); },
  set(i) { this.picked = optionsOf(this)[i] || null; },
});
Object.defineProperty(Element.prototype, "text", {
  get() { return this.textContent; },
  set(v) { this.textContent = v; },
});
Object.defineProperty(Element.prototype, "defaultSelected", { get() { return this.hasAttribute("selected"); } });
Object.defineProperty(Element.prototype, "selected", {
  get() { const select = this.closest("select"); return !!select && selectedOption(select) === this; },
  set(on) { const select = this.closest("select"); if (select) select.picked = on ? this : null; },
});

// ---- form fields (RC-37b)
for (const name of ["name", "type", "placeholder"]) {
  Object.defineProperty(Element.prototype, name, {
    get() { return this.getAttribute(name) || ""; },
    set(v) { this.setAttribute(name, v); },
  });
}
Object.defineProperty(Element.prototype, "disabled", {
  get() { return this.attrs.has("disabled"); },
  set(v) { this.toggleAttribute("disabled", !!v); },
});
const controlsOf = form => form.descendants().filter(e => ["input", "button", "select", "textarea"].includes(e.localName));
Object.defineProperty(Element.prototype, "elements", {
  get() {
    const all = controlsOf(this);
    for (const control of all) if (control.name) all[control.name] = control;
    all.namedItem = name => all.find(c => c.name === name) || null;
    return all;
  },
});
Object.defineProperty(Element.prototype, "form", {
  get() {
    const named = this.getAttribute("form");
    return named === null ? this.closest("form") : documentElement.descendants().find(e => e.getAttribute("id") === named) || null;
  },
});
for (const name of ["action", "method"]) {
  Object.defineProperty(Element.prototype, name, {
    get() {
      const own = this.getAttribute(name);
      return name === "action" ? new URL(own || "", address).href : (own || "get").toLowerCase();
    },
    set(v) { this.setAttribute(name, v); },
  });
}
const fieldsOf = form => controlsOf(form).filter(c => c.name && !c.disabled && c.localName !== "button")
  .map(c => [c.name, String(c.value)]);
class FakeFormData {
  constructor(form) { this.pairs = form ? fieldsOf(form) : []; }
  append(k, v) { this.pairs.push([k, String(v)]); }
  set(k, v) { this.delete(k); this.append(k, v); }
  delete(k) { this.pairs = this.pairs.filter(p => p[0] !== k); }
  get(k) { const found = this.pairs.find(p => p[0] === k); return found ? found[1] : null; }
  entries() { return this.pairs.map(p => [...p])[Symbol.iterator](); }
  [Symbol.iterator]() { return this.entries(); }
  forEach(fn) { this.pairs.forEach(([k, v]) => fn(v, k, this)); }
}
// what the browser does by itself when nothing stops it: the form goes to the server and the page is left
function sendForm(form, submitter) {
  const fields = fieldsOf(form);
  if (submitter && submitter.name) fields.push([submitter.name, submitter.getAttribute("value") || ""]);
  const target = form.getAttribute("target");
  navigations.push({ url: form.action, how: "form", body: new URLSearchParams(fields).toString(), ...(target ? { target } : {}) });
}
function askToSubmit(form, submitter) {
  if (dispatch(form, "submit", { submitter }) !== false) sendForm(form, submitter);
}
function press(button) {
  if (button.disabled) return;
  if (dispatch(button, "click") !== false && button.form && button.type !== "button") askToSubmit(button.form, button);
}
Object.assign(Element.prototype, {
  submit() { sendForm(this); },
  requestSubmit(submitter) { askToSubmit(this, submitter || null); },
  reset() { for (const c of controlsOf(this)) c.typed = undefined; },
  click() { press(this); },
  focus() {},
  blur() {},
  select() {},
  decode() {
    return new Promise((resolve, reject) => {
      const done = () => (this.naturalWidth ? resolve() : reject(new Error("the photo did not load")));
      if (this.complete) return done();
      this.addEventListener("load", done, { once: true });
      this.addEventListener("error", done, { once: true });
    });
  },
});

// ---- a one-column layout: every listing is 400 high, a line of text 30
let scrollY = 0;
const isListing = e => e.localName === "div"
  && e.children.some(c => (c.localName === "a" || c.localName === "button" || c.localName === "label") && c.classList.contains("photo"));
const orderOf = n => (n.nodeType === 1 ? Number(n.style.order) || 0 : 0);
const laidOut = nodes => [...nodes].sort((a, b) => orderOf(a) - orderOf(b));
// a part with position: fixed takes no room in the page. Its width follows from the pictures' 250 by 440
const view = [375, 800];
const isFixed = e => !!e.getAttribute("id") && cascade(e).position === "fixed";
const fixedSize = e => { const height = parseFloat(cascade(e).height); return [Math.round(height * 250 / 440), height]; };
function fixedPlace(e) {
  const style = cascade(e), [width, height] = fixedSize(e);
  const moved = /^translate\((-?[\d.e-]+)px, ?(-?[\d.e-]+)px\)$/.exec(style.transform || "translate(0px, 0px)");
  if (!moved) throw new Error("not a movement: " + style.transform);
  const left = view[0] - width - parseFloat(style.right) + Number(moved[1]);
  const top = view[1] - height - parseFloat(style.bottom) + Number(moved[2]);
  return { id: e.getAttribute("id"), left, top, width, height, moved: "transform" in style };
}
function heightOf(e) {
  if (isFixed(e)) return 0;
  if (["script", "style", "head", "template"].includes(e.localName) || isHidden(e)) return 0;
  if (input.fade && e.localName === "img") return 122;
  if (isListing(e)) return 400;
  if (["p", "section", "label", "progress", "select"].includes(e.localName)) return 30;
  return e.children.reduce((sum, child) => sum + heightOf(child), 0);
}
function offsetOf(element) {
  let at = element;
  while (at.parentNode && !isListing(at)) at = at.parentNode;
  if (!isListing(at)) at = element;
  let top = 0;
  for (; at.parentNode; at = at.parentNode)
    for (const before of laidOut(at.parentNode.children)) { if (before === at) break; top += heightOf(before); }
  return top;
}
function scrollTo(x, y) { scrollY = Math.max(0, typeof x === "object" ? (x.top ?? scrollY) : y); }
function scrollBy(x, y) { scrollTo(0, scrollY + (typeof x === "object" ? (x.top || 0) : y)); }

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
    if (part === ":checked") return element.localName === "option" && element.selected;
    if (part === ":root") return element.localName === "html";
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
const isHidden = e => e.style.display === "none" || (input.fade ? cascade(e).display === "none"
  : hiddenSelectors.some(s => e.matches(s))) || (e.hasAttribute("hidden"));

function serialize(node, visibleOnly) {
  if (node.nodeType === 3) return node.parentNode && RAW.has(node.parentNode.localName) ? node.data : escape(node.data);
  if (visibleOnly && isHidden(node)) return "";
  const attrs = [...node.attrs].map(([k, v]) => ` ${k}="${escape(v)}"`).join("");
  const open = `<${node.localName}${attrs}>`;
  if (VOID.has(node.localName)) return open;
  const children = visibleOnly ? laidOut(node.childNodes) : node.childNodes;
  return open + children.map(c => serialize(c, visibleOnly)).join("") + `</${node.localName}>`;
}

// ---- the fake clock
let now = input.now, sequence = 0;
const timers = new Map(), frames = new Set();
const addTimer = (fn, delay, interval, args) => {
  const id = ++sequence;
  const wait = Math.max(Number(delay) || 0, interval ? 1 : 0);
  timers.set(id, { fn, at: now + wait, every: interval ? wait : null, args });
  return id;
};
function nextTimer(target) {
  let next = null;
  for (const [id, t] of timers) if (t.at <= target && (!next || t.at < next[1].at)) next = [id, t];
  return next;
}
function fire([id, t]) {
  now = Math.max(now, t.at);
  if (t.every) t.at += t.every; else timers.delete(id);
  t.fn(...t.args);
}
function advance(milliseconds) {
  const target = now + milliseconds;
  for (let count = 0; ; count++) {
    if (count > 20000) throw new Error("too many timer calls");
    const next = nextTimer(target);
    if (!next) break;
    fire(next);
  }
  now = target;
}
// RC-37b: promises that a timer settles run before the next timer, and each change of style is seen when it is made
const drain = () => new Promise(resolve => setImmediate(resolve));
async function pass(milliseconds) {
  if (!input.fade) return advance(milliseconds);
  const target = now + milliseconds;
  await drain();
  render();
  for (let count = 0; ; count++) {
    if (count > 20000) throw new Error("too many timer calls");
    const next = nextTimer(target);
    if (!next) break;
    fire(next);
    await drain();
    render();
  }
  now = target;
  render();
}

// ---- styles (RC-37b): only what decides whether something can be seen, and how that changes
let reduced = !!input.reducedMotion;
const motionListeners = [];
function mediaMatches(query) {
  return String(query).toLowerCase().split(",").some(one => {
    const negated = /^\s*not\b/.test(one);
    const all = one.replace(/^\s*(not|only)\b/, "").split(/\band\b/).every(part => {
      const [, name, value] = part.trim().match(/^\(?\s*([\w-]+)\s*(?::\s*([^)]*?))?\s*\)?$/) || [];
      if (name === "prefers-reduced-motion") return value === "no-preference" ? !reduced : reduced;
      if (name === "min-width") return 375 >= parseFloat(value);
      if (name === "max-width") return 375 <= parseFloat(value);
      return name === "screen" || name === "all";
    });
    return negated ? !all : all;
  });
}
const rules = [], keyframes = new Map();
function blocks(css) {
  const found = [];
  for (let at = 0; ;) {
    const open = css.indexOf("{", at);
    if (open < 0) return found;
    let depth = 1, end = open + 1;
    for (; end < css.length && depth; end++) depth += css[end] === "{" ? 1 : css[end] === "}" ? -1 : 0;
    found.push([css.slice(at, open).replace(/^[\s\S]*;/, "").trim(), css.slice(open + 1, end - 1)]);
    at = end;
  }
}
const times = value => {
  const found = /^([\d.]+)(ms|s)$/.exec(value);
  return found ? parseFloat(found[1]) * (found[2] === "s" ? 1000 : 1) : null;
};
const list = value => String(value).split(/,(?![^(]*\))/).map(v => v.trim());
const EASING = /^(ease|ease-in|ease-out|ease-in-out|linear|step-start|step-end|steps\(.*|cubic-bezier\(.*)$/;
function expand(name, value, into) {
  if (name === "transition") {
    const parts = list(value).map(one => one.split(/\s+(?![^(]*\))/));
    into["transition-property"] = parts.map(p => p.find(w => times(w) === null && !EASING.test(w)) || "all").join(",");
    into["transition-duration"] = parts.map(p => (p.filter(w => times(w) !== null)[0] || "0s")).join(",");
    into["transition-delay"] = parts.map(p => (p.filter(w => times(w) !== null)[1] || "0s")).join(",");
  } else if (name === "animation") {
    const words = list(value)[0].split(/\s+(?![^(]*\))/), spans = words.filter(w => times(w) !== null);
    into["animation-name"] = words.find(w => times(w) === null && !EASING.test(w) &&
      !/^(\d+|infinite|normal|reverse|alternate|alternate-reverse|forwards|backwards|both|running|paused)$/.test(w)) || "none";
    into["animation-duration"] = spans[0] || "0s";
    into["animation-delay"] = spans[1] || "0s";
    into["animation-fill-mode"] = words.find(w => /^(forwards|backwards|both)$/.test(w)) || "none";
  } else into[name] = value;
}
function declarations(body) {
  const found = {};
  for (const part of body.split(";")) {
    const colon = part.indexOf(":");
    if (colon > 0) expand(part.slice(0, colon).trim().toLowerCase(), part.slice(colon + 1).replace("!important", "").trim(), found);
  }
  return found;
}
const specificity = selector => 10000 * (selector.match(/#[\w-]+/g) || []).length
  + 100 * (selector.match(/\.[\w-]+|\[[^\]]*\]|:(?!not\b)[\w-]+/g) || []).length
  + (selector.match(/(^|[\s>(])[a-z][\w-]*/g) || []).length;
function readStyle(css) {
  for (const [prelude, body] of blocks(css)) {
    if (/^@media/i.test(prelude)) { if (mediaMatches(prelude.slice(6))) readStyle(body); continue; }
    if (/^@(-webkit-)?keyframes/i.test(prelude)) {
      const frames = {};
      for (const [keys, frame] of blocks(body)) for (const key of list(keys))
        frames[key === "from" ? 0 : key === "to" ? 100 : parseFloat(key)] = declarations(frame);
      keyframes.set(prelude.split(/\s+/)[1], frames);
      continue;
    }
    if (prelude.startsWith("@")) continue;
    const declared = declarations(body);
    for (const selector of list(prelude)) rules.push({ selector, weight: specificity(selector), declared });
  }
}
function cascade(e) {
  const found = {};
  const matching = rules.filter(r => e.matches(r.selector)).sort((a, b) => a.weight - b.weight);
  for (const rule of matching) Object.assign(found, rule.declared);
  for (const [k, v] of Object.entries(e.style)) {
    if (k === "cssText") Object.assign(found, declarations(String(v)));
    else if (typeof v !== "function" && v !== "" && v != null) expand(dashed(k), String(v), found);
  }
  return found;
}
const states = new WeakMap();
const numberOr = (value, other) => (value === undefined || Number.isNaN(parseFloat(value)) ? other
  : String(value).trim().endsWith("%") ? parseFloat(value) / 100 : parseFloat(value));
function transitionOf(style, property) {
  const names = list(style["transition-property"] || "all");
  const at = names.findIndex(n => n === property || n === "all");
  if (at < 0) return [0, 0];
  const pick = value => { const all = list(value || "0s"); return times(all[at % all.length]) || 0; };
  return [pick(style["transition-duration"]), pick(style["transition-delay"])];
}
const between = (points, at) => {
  if (at <= points[0][0]) return points[0][1];
  for (let i = 1; i < points.length; i++) {
    const [left, low] = points[i - 1], [right, high] = points[i];
    if (at <= right) return low + (high - low) * ((at - left) / (right - left || 1));
  }
  return points[points.length - 1][1];
};
function running(run, resting) {
  const passed = now - run.start;
  if (passed < 0) return /backwards|both/.test(run.fill) ? run.points[0][1] : resting;
  if (passed >= run.duration) return /forwards|both/.test(run.fill) ? run.points[run.points.length - 1][1] : resting;
  return between(run.points, passed / run.duration);
}
function ended(element, type, extra, after) {
  addTimer(() => dispatch(element, type, { ...extra, elapsedTime: after / 1000 }), after, false, []);
}
function renderOne(e, parentVisibility) {
  const style = cascade(e);
  const opacity = numberOr(style.opacity, 1);
  const visibility = style.visibility && style.visibility !== "inherit" ? style.visibility : parentVisibility;
  let state = states.get(e);
  if (!state) states.set(e, (state = { opacity, target: opacity, visibility, hideAt: 0, animations: [] }));
  if (opacity !== state.target) {
    const [duration, delay] = transitionOf(style, "opacity");
    state.change = duration + delay > 0
      ? { start: now + delay, duration: duration || 1, fill: "both", points: [[0, state.opacity], [1, opacity]] } : null;
    state.target = opacity;
    if (state.change) ended(e, "transitionend", { propertyName: "opacity" }, duration + delay);
  }
  if (visibility !== state.visibility) {
    const [duration, delay] = transitionOf(style, "visibility");
    state.hideAt = visibility === "hidden" && state.visibility !== "hidden" ? now + duration + delay : 0;
    state.visibility = visibility;
  }
  const name = style["animation-name"];
  if (name !== state.name) {
    state.name = name;
    state.animation = null;
    const frames = keyframes.get(name);
    if (frames) {
      const points = [...new Set([0, 100, ...Object.keys(frames).map(Number)])].sort((a, b) => a - b)
        .map(key => [key / 100, numberOr((frames[key] || {}).opacity, opacity)]);
      const duration = times(style["animation-duration"] || "0s") || 0, delay = times(style["animation-delay"] || "0s") || 0;
      state.animation = { start: now + delay, duration: duration || 1, fill: style["animation-fill-mode"] || "none", points };
      ended(e, "animationend", { animationName: name }, duration + delay);
    }
  }
  let value = opacity;
  if (state.change) value = running(state.change, opacity);
  if (state.animation) value = running(state.animation, value);
  for (const animation of state.animations) value = running(animation, value);
  state.opacity = value;
  return state;
}
function render(root = documentElement, parentVisibility = "visible") {
  if (!input.fade) return;
  const state = renderOne(root, parentVisibility);
  for (const child of root.children) if (!["head", "script", "style", "template"].includes(child.localName)) render(child, state.visibility);
}
// how much of an element can be seen, from 0 (not at all) to 1
function seenOf(element) {
  const state = states.get(element);
  if (!state || (state.visibility === "hidden" && now >= state.hideAt)) return 0;
  let product = 1;
  for (let node = element; node && node.nodeType === 1 && node.localName !== "#holder"; node = node.parentNode) {
    if (isHidden(node)) return 0;
    product *= states.has(node) ? states.get(node).opacity : 1;
  }
  return Math.round(product * 10000) / 10000;
}
function animate(keys, options) {
  const set = typeof options === "number" ? { duration: options } : options || {};
  const frames = Array.isArray(keys) ? keys : [];
  const values = Array.isArray(keys) ? frames.map(f => f.opacity) : [].concat((keys || {}).opacity);
  render();
  const state = states.get(this) || renderOne(this, "visible");
  const wanted = values.filter(v => v !== undefined).map(Number);
  if (wanted.length === 1) wanted.unshift(state.opacity);
  const duration = reduced && set.reduced ? 0 : Number(set.duration) || 0, delay = Number(set.delay) || 0;
  const run = { start: now + delay, duration: duration || 1, fill: set.fill || "none",
    points: wanted.map((v, i) => [wanted.length > 1 ? i / (wanted.length - 1) : 1, v]) };
  if (wanted.length) state.animations.push(run);
  let settle;
  const handle = {
    onfinish: null, finished: new Promise(resolve => (settle = resolve)),
    cancel() { state.animations = state.animations.filter(a => a !== run); },
    finish() { run.start = now - run.duration; finish(); },
    addEventListener(type, fn) { if (type === "finish") this.finished.then(() => fn({ type })); },
  };
  let done = false;
  function finish() { if (done) return; done = true; if (handle.onfinish) handle.onfinish({ type: "finish" }); settle(handle); }
  addTimer(finish, delay + duration, false, []);
  return handle;
}
Element.prototype.animate = animate;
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
  createDocumentFragment: () => new Element("#fragment"),
  importNode: (node, deep) => node.cloneNode(deep),
  adoptNode: node => node,
  createRange: () => ({
    selectNode() {}, selectNodeContents() {},
    createContextualFragment(html) { const box = new Element("#fragment"); parseInto(box, String(html)); return box; },
  }),
  elementFromPoint: (x, y) => documentElement.querySelectorAll("a.photo").find(a => {
    const rect = a.getBoundingClientRect();
    return rect.top <= y && y < rect.bottom;
  }) || document.body,
});
Object.defineProperty(document, "scrollingElement", { get: () => documentElement });
Object.defineProperty(document, "body", { get: () => documentElement.querySelector("body") });
Object.defineProperty(document, "head", { get: () => documentElement.querySelector("head") });
Object.defineProperty(document, "images", { get: () => documentElement.querySelectorAll("img") });
// the header's two pictures (D140) have arrived already, so the steps count the other pictures
const inHeader = img => !!img.closest("header");
for (const img of documentElement.querySelectorAll("img").filter(inHeader)) Object.assign(img, { complete: true, naturalWidth: input.brokenImages ? 0 : 110 });
const photos = documentElement.querySelectorAll("img").filter(img => !inHeader(img));
for (const img of photos) Object.assign(img, { complete: !!input.brokenImages || !!input.cachedImages, naturalWidth: input.cachedImages ? 122 : 0 });

const requests = [];
const windowTarget = new Target();

// ---- requests that really reach the test server
let pending = 0, offline = false, holding = false, instead = null;
let held = [];
let cookie = live ? input.live.cookie || "" : "";
function ask(url, method, headers, body) {
  const target = new URL(url, "http://127.0.0.1:8734/");
  pending++;
  return new Promise((resolve, reject) => {
    const sent = http.request({
      host: "127.0.0.1", port: input.live.port, method, path: target.pathname + target.search,
      headers: {
        ...headers, Host: input.live.host, "Sec-Fetch-Site": "same-origin",
        ...(cookie ? { Cookie: "raincheck_session=" + cookie } : {}),
        ...(method === "GET" ? {} : { Origin: "http://" + input.live.host, "Content-Length": String(Buffer.byteLength(body || "")) }),
      },
    }, answer => {
      const chunks = [];
      answer.on("data", chunk => chunks.push(chunk));
      answer.on("end", () => { pending--; resolve({ status: answer.statusCode, headers: answer.headers, body: Buffer.concat(chunks).toString("utf8") }); });
    });
    sent.on("error", error => { pending--; reject(error); });
    sent.end(body || "");
  });
}
// a body and the type a browser would give it
function encoded(body) {
  if (body === undefined || body === null) return ["", null];
  if (body instanceof URLSearchParams) return [body.toString(), "application/x-www-form-urlencoded;charset=UTF-8"];
  if (body instanceof FakeFormData) {
    const edge = "----madeUpBoundary";
    return [body.pairs.map(([k, v]) => `--${edge}\r\nContent-Disposition: form-data; name="${k}"\r\n\r\n${v}\r\n`).join("")
      + `--${edge}--\r\n`, "multipart/form-data; boundary=" + edge];
  }
  return [String(body), "text/plain;charset=UTF-8"];
}
const liveFetch = async (url, options = {}) => {
  const method = (options.method || "GET").toUpperCase();
  requests.push({ url: String(url), method });
  if (offline) throw new TypeError("Failed to fetch");
  if (instead) {
    const { status, body: page } = instead;
    instead = null;
    return { ok: status < 300, status, type: "basic", redirected: false, headers: { get: () => null },
      text: async () => page, json: async () => JSON.parse(page) };
  }
  if (holding) await new Promise((resolve, reject) => {
    held.push(resolve);
    if (options.signal) options.signal.addEventListener("abort", () => {
      held = held.filter(other => other !== resolve);
      reject(new DOMException("This operation was aborted", "AbortError"));
    });
  });
  const [body, type] = encoded(options.body);
  const headers = { ...(type ? { "content-type": type } : {}), ...Object.fromEntries(new Headers(options.headers || {})) };
  let answer = await ask(String(url), method, headers, body);
  const keep = () => {
    for (const line of options.credentials === "omit" ? [] : answer.headers["set-cookie"] || []) {
      const found = /^raincheck_session=([^;]*)/.exec(line);
      if (found) cookie = found[1];
    }
  };
  keep();
  let redirected = false;
  if (answer.status >= 300 && answer.status < 400) {
    if (options.redirect === "manual") {
      return { ok: false, status: 0, type: "opaqueredirect", redirected: false, url: "",
        headers: { get: () => null }, text: async () => "", json: async () => JSON.parse("") };
    }
    if (options.redirect === "error") throw new TypeError("Failed to fetch");
    const to = answer.headers.location;
    requests.push({ url: to, method: "GET" });
    answer = await ask(to, "GET", {}, "");
    keep();
    redirected = true;
  }
  const last = answer;
  return {
    ok: last.status >= 200 && last.status < 300, status: last.status, type: "basic", redirected,
    headers: { get: name => last.headers[name.toLowerCase()] ?? null },
    text: async () => last.body, json: async () => JSON.parse(last.body),
  };
};
async function settle() {
  for (let quiet = 0; quiet < 3;) {
    await new Promise(resolve => (pending ? setTimeout(resolve, 2) : setImmediate(resolve)));
    quiet = pending ? 0 : quiet + 1;
  }
}
const errors = [];
const record = (...parts) => errors.push(parts.map(String).join(" "));
const stored = new Map(Object.entries(typeof input.storage === "object" && input.storage ? input.storage : {}));
const refuse = () => { throw Object.assign(new Error("storage is not available"), { name: "SecurityError" }); };
const storageMethods = {
  getItem: key => (stored.has(String(key)) ? stored.get(String(key)) : null),
  setItem: (key, value) => { if (input.storage === "full") refuse(); stored.set(String(key), String(value)); },
  removeItem: key => { stored.delete(String(key)); },
  clear: () => stored.clear(),
  key: i => [...stored.keys()][i] ?? null,
};
const localStorage = new Proxy(storageMethods, {
  get: (methods, k) => (k in methods ? methods[k] : k === "length" ? stored.size : stored.get(k)),
  set: (methods, k, v) => { methods.setItem(k, v); return true; },
  deleteProperty: (methods, k) => { methods.removeItem(k); return true; },
});
const kept = new Map(Object.entries(typeof input.session === "object" && input.session ? input.session : {}));
const sessionStorage = new Proxy({
  getItem: key => (kept.has(String(key)) ? kept.get(String(key)) : null),
  setItem: (key, value) => { kept.set(String(key), String(value)); },
  removeItem: key => { kept.delete(String(key)); },
  clear: () => kept.clear(),
  key: i => [...kept.keys()][i] ?? null,
}, {
  get: (methods, k) => (k in methods ? methods[k] : k === "length" ? kept.size : kept.get(k)),
  set: (methods, k, v) => { methods.setItem(k, v); return true; },
  deleteProperty: (methods, k) => { methods.removeItem(k); return true; },
});
const sandbox = {
  FormData: FakeFormData, Headers,
  matchMedia: query => ({ media: query, get matches() { return mediaMatches(query); }, addEventListener: (_, fn) => motionListeners.push(fn), removeEventListener() {}, addListener() {}, removeListener() {} }),
  getComputedStyle: element => {
    render();
    const style = input.fade ? cascade(element) : {};
    const state = states.get(element);
    const found = { ...Object.fromEntries(Object.entries(style).map(([k, v]) => [camel(k), v])),
      opacity: String(state ? state.opacity : 1), visibility: state ? state.visibility : "visible" };
    return { ...found, getPropertyValue: name => found[camel(name)] || "" };
  },
  document, Date: FakeDate, URL, URLSearchParams,
  console: { log: console.error, info: console.error, debug: console.error, warn: record, error: record },
  setTimeout: (fn, d, ...a) => addTimer(fn, d, false, a),
  setInterval: (fn, d, ...a) => addTimer(fn, d, true, a),
  clearTimeout: id => timers.delete(id), clearInterval: id => timers.delete(id),
  requestAnimationFrame: fn => {
    const id = addTimer(() => { frames.delete(id); fn(now - input.now); }, input.frame || 16, false, []);
    frames.add(id);
    return id;
  },
  cancelAnimationFrame: id => { timers.delete(id); frames.delete(id); },
  queueMicrotask, Promise,
  performance: { now: () => now - input.now },
  fetch: (url, options) => { requests.push({ url: String(url), method: (options && options.method) || "GET" }); return new Promise(() => {}); },
  XMLHttpRequest: class { open(method, url) { requests.push({ url: String(url), method }); } send() {} setRequestHeader() {} addEventListener() {} },
  AbortController, DOMException, AbortSignal: {
    timeout: milliseconds => {
      const control = new AbortController();
      addTimer(() => control.abort(), milliseconds, false, []);
      return control.signal;
    },
  }, DOMParser: class {
    parseFromString(html) {
      const holder = new Element("#holder");
      parseInto(holder, String(html));
      const body = holder.querySelector("body") || holder;
      return { body, documentElement: holder, querySelector: s => holder.querySelector(s),
        querySelectorAll: s => holder.querySelectorAll(s), getElementById: id => holder.descendants().find(e => e.getAttribute("id") === id) || null };
    }
  },
  navigator: { sendBeacon: url => { requests.push({ url: String(url), method: "POST" }); return true; } }, history: {}, scrollX: 0, scrollTo, scrollBy, scroll: scrollTo, get innerHeight() { return view[1]; }, get innerWidth() { return view[0]; },
  MutationObserver: class { observe() {} disconnect() {} },
  IntersectionObserver: class {
    constructor(callback) { this.callback = callback; this.gone = new Set(); }
    observe(target) {
      if (!input.fade) return;
      addTimer(() => {
        if (this.gone.has(target)) return;
        const rect = target.getBoundingClientRect(), inside = rect.top < 800 && rect.bottom > 0;
        this.callback([{ target, isIntersecting: inside, intersectionRatio: inside ? 1 : 0, boundingClientRect: rect }], this);
      }, 0, false, []);
    }
    unobserve(target) { this.gone.add(target); }
    disconnect() {}
  },
  Event: class { constructor(type) { this.type = type; } },
  addEventListener: (...a) => windowTarget.addEventListener(...a),
  removeEventListener: (...a) => windowTarget.removeEventListener(...a),
};
if (live) sandbox.fetch = liveFetch;
const address = new URL(input.url || "http://127.0.0.1:8734/");
const navigations = [];
const go = (to, how) => { navigations.push({ url: new URL(String(to), address).href, how }); };
const location = {
  assign: url => go(url, "assign"),
  replace: url => go(url, "replace"),
  reload() { requests.push({ url: "/", method: "RELOAD" }); },
  toString: () => address.href,
};
for (const part of ["href", "protocol", "host", "hostname", "port", "pathname", "search", "hash", "origin"]) {
  Object.defineProperty(location, part, {
    get: () => address[part],
    set: value => {
      if (part === "href") return go(value, "href");
      const next = new URL(address);
      next[part] = value;
      go(next, "href");
    },
  });
}
for (const holder of [sandbox, document])
  Object.defineProperty(holder, "location", { get: () => location, set: value => go(value, "href"), enumerable: true });
Object.defineProperty(sandbox, "sessionStorage", {
  get: () => (input.session === "blocked" ? refuse() : sessionStorage), enumerable: true,
});
Object.defineProperty(sandbox, "localStorage", {
  get: () => (input.storage === "blocked" ? refuse() : localStorage), enumerable: true,
});
for (const name of ["scrollY", "pageYOffset"]) Object.defineProperty(sandbox, name, { get: () => scrollY, enumerable: true });
sandbox.window = sandbox.self = sandbox.globalThis = sandbox;
vm.createContext(sandbox);

const event = (type, target) => ({
  type, target, defaultPrevented: false, preventDefault() { this.defaultPrevented = true; }, stopPropagation() {},
});
for (const style of documentElement.querySelectorAll("style")) readStyle(style.textContent.replace(/\/\*[\s\S]*?\*\//g, ""));
function runScripts(scripts, atEnd) {
  for (const script of scripts) {
    const type = script.getAttribute("type");
    if (input.noScripts || (type && !/javascript|module/.test(type))) continue;
    const source = atEnd && input.brokenScripts ? "throw new Error('broken on purpose')" : script.textContent;
    try {
      vm.runInContext(source, sandbox, { timeout: 30000 });
    } catch (error) {
      if (!input.brokenScripts) throw error;
      record(error);
    }
  }
}
// a script in the head runs before there is a body
const wholeBody = documentElement.querySelector("body");
const head = documentElement.querySelector("head");
if (wholeBody) detach(wholeBody);
runScripts(head ? head.querySelectorAll("script") : [], false);
if (wholeBody) documentElement.appendChild(wholeBody);
render();
runScripts(wholeBody ? wholeBody.querySelectorAll("script") : documentElement.querySelectorAll("script"), true);
document.readyState = "interactive";
document.fire(event("DOMContentLoaded", document));
windowTarget.fire(event("DOMContentLoaded", document));
let loaded = false;
// the window's load event comes after every photo has been answered
function maybeLoaded() {
  if (loaded || (input.fade && !photos.every(img => img.complete))) return;
  loaded = true;
  document.readyState = "complete";
  windowTarget.fire(event("load", sandbox));
  if (typeof sandbox.onload === "function") sandbox.onload(event("load", sandbox));
}
maybeLoaded();
function pageShow(persisted) {
  const e = { ...event("pageshow", sandbox), persisted };
  windowTarget.fire(e);
  if (typeof sandbox.onpageshow === "function") sandbox.onpageshow(e);
  advance(0);
}
pageShow(false);
await pass(0);

// what a person does with the page's one menu; a browser says "input" and "change" only when the choice changes
function dispatch(target, type, extra = {}) {
  const path = [];
  for (let node = target; node; node = node.parentNode) path.push(node);
  path.push(document, windowTarget);
  const e = { ...event(type, target), bubbles: true, ...extra };
  for (const node of path.slice(1).reverse()) node.fire(e, "capture");
  target.fire(e);
  for (const node of path.slice(1)) node.fire(e, "bubble");
  return !e.defaultPrevented;
}
function choose(words) {
  const select = documentElement.querySelector("select");
  if (!select) throw new Error("the page has no <select>");
  const option = optionsOf(select).find(o => wordsOf(o) === words);
  if (!option) throw new Error("the menu has no choice " + words);
  if (selectedOption(select) !== option) {
    select.picked = option;
    dispatch(select, "input");
    dispatch(select, "change");
  }
  advance(0);
}
function act(step) {
  if (step.storage) for (const [k, v] of Object.entries(step.storage)) stored.set(k, v);
  if (step.scrollTo !== undefined) scrollTo(0, step.scrollTo);
  if (step.choose !== undefined) choose(step.choose);
  if (step.back) pageShow(true);
  if (step.resize) view.splice(0, 2, ...step.resize);
  if (step.away) now += step.away;
  if (step.reduce !== undefined) { reduced = step.reduce; motionListeners.forEach(fn => fn({ matches: reduced })); }
  if (step.offline !== undefined) offline = step.offline;
  if (step.hold !== undefined) holding = step.hold;
  if (step.instead) instead = step.instead;
  if (step.answer) held.splice(0).forEach(resolve => resolve());
  if (step.type) for (const [name, words] of Object.entries(step.type)) {
    const field = documentElement.querySelectorAll("input").find(i => i.name === name);
    if (!field) throw new Error("the page has no field " + name);
    field.value = words;
    dispatch(field, "input");
    dispatch(field, "change");
  }
  if (step.click) {
    const found = documentElement.querySelectorAll("button")
      .find(b => b.name === step.click.name && b.getAttribute("value") === step.click.value);
    if (!found) throw new Error("the page has no such button");
    press(found);
  }
  if (step.press) {
    const button = documentElement.querySelectorAll("form button").find(b => b.type !== "button");
    if (!button) throw new Error("the form has no button");
    for (let times = 0; times < Number(step.press); times++) press(button);
  }
  for (const [numbers, width] of [[step.load, 122], [step.fail, 0]]) for (const number of numbers || [])
    answerPhoto(photos[number], width);
}
function answerPhoto(img, width) {
  Object.assign(img, { complete: true, naturalWidth: width });
  const e = event(width ? "load" : "error", img);
  windowTarget.fire(e, "capture");
  document.fire(e, "capture");
  img.fire(e);
  maybeLoaded();
}
const menus = () => documentElement.querySelectorAll("select").map(select => ({
  options: optionsOf(select).map(wordsOf), chosen: selectedOption(select) ? wordsOf(selectedOption(select)) : null,
}));

const snapshot = () => ({
  html: serialize(documentElement, true), requests: requests.slice(), scrollY,
  menus: menus(), navigations: navigations.slice(), storage: Object.fromEntries(stored), errors: errors.slice(),
  tops: documentElement.querySelectorAll(".photo").map(a => [
    a.localName === "a" ? (a.getAttribute("href") || "").split("/").pop() : a.getAttribute("value"),
    a.getBoundingClientRect().top,
  ]),
  fixed: documentElement.querySelectorAll("[id]").filter(isFixed).map(fixedPlace), frames: frames.size,
  session: Object.fromEntries(kept), cookie, t: now - input.now, ...(input.fade ? { seen: seen() } : {}),
});
function seen() {
  render();
  const all = selector => documentElement.querySelectorAll(selector);
  const found = {
    fields: Object.fromEntries(all("#login input").map(i => [i.name, seenOf(i)])),
    listings: all("a.photo").map(seenOf),
    menu: all("select").map(seenOf),
    logout: all(".out button").map(seenOf),
    lines: all("p").map(p => [p.textContent, seenOf(p)]),
    values: Object.fromEntries(all("#login input").map(i => [i.name, i.value])),
  };
  // the most that anything on the page can be seen; 0 is a white screen
  found.most = Math.max(0, ...all("a.photo, img, input, select, p, span, label, progress, .out button").map(seenOf));
  return found;
}
function failImages() {
  for (const img of documentElement.querySelectorAll("img")) {
    img.complete = true;
    const e = event("error", img);
    windowTarget.fire(e, "capture");
    document.fire(e, "capture");
    img.fire(e);
  }
  advance(0);
}

if (!live) {
  const out = [snapshot()];
  for (const step of input.steps) {
    if (step.advance !== undefined) await pass(step.advance);
    act(step);
    if (step.failImages) failImages();
    await pass(0);
    out.push(snapshot());
  }
  process.stdout.write(JSON.stringify(out));
  return;
}
for (;;) {
  await settle();
  process.stdout.write(JSON.stringify(snapshot()) + "\n");
  const next = await lines.next();
  if (next.done) return;
  const command = JSON.parse(next.value);
  for (let left = command.advance || 0; left > 0; left -= 250) { await pass(Math.min(left, 250)); await settle(); }
  act(command);
  await pass(0);
  if (command.failImages) failImages();
  if (command.comeBack) {
    for (const state of ["hidden", "visible"]) {
      document.visibilityState = state;
      document.hidden = state === "hidden";
      document.fire(event("visibilitychange", document));
      windowTarget.fire(event(state === "hidden" ? "blur" : "focus", sandbox));
    }
    windowTarget.fire(event("pageshow", sandbox));
    advance(1000);
  }
}
})();
