// DOM builder, minimal stroke icons, dialogs, popovers, toasts, formatting, covers, status labels.

export function h(tag, attrs, ...kids) {
  const [head, ...cls] = tag.split(".");
  const [name, id] = head.split("#");
  const el = document.createElement(name || "div");
  if (id) el.id = id;
  if (cls.length) el.className = cls.join(" ");
  if (attrs && (typeof attrs !== "object" || attrs instanceof Node || Array.isArray(attrs))) {
    kids.unshift(attrs);
    attrs = null;
  }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k.startsWith("on")) el.addEventListener(k.slice(2).toLowerCase(), v);
    else if (k === "class") el.className += (el.className ? " " : "") + v;
    else if (k === "style" && typeof v === "object") {
      for (const [p, x] of Object.entries(v)) {
        if (x === undefined || x === null) continue;
        if (p.startsWith("--")) el.style.setProperty(p, String(x));
        else el.style[p] = String(x);
      }
    } else if (k === "html") el.innerHTML = v;
    else if (k === "dataset" && typeof v === "object") {
      for (const [dk, dv] of Object.entries(v)) {
        if (dv !== undefined && dv !== null) el.dataset[dk] = String(dv);
      }
    } else if (k in el && typeof v !== "string" && k !== "list" && k !== "type") el[k] = v;
    else el.setAttribute(k, v === true ? "" : String(v));
  }
  add(el, kids);
  return el;
}

export function add(el, ...kids) {
  for (const k of kids.flat(4)) {
    if (k !== null && k !== undefined && k !== false) {
      el.append(k instanceof Node ? k : document.createTextNode(String(k)));
    }
  }
  return el;
}

export const fill = (el, ...kids) => { el.textContent = ""; return add(el, ...kids); };
export const $ = (s, root = document) => root.querySelector(s);
export const $$ = (s, root = document) => [...root.querySelectorAll(s)];

const PATHS = {
  plus: '<path d="M12 5v14M5 12h14"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  check: '<path d="M5 12.5l4.5 4.5L19 7.5"/>',
  search: '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4-4"/>',
  refresh: '<path d="M20 12a8 8 0 1 1-2.3-5.7M20 4v4h-4"/>',
  copy: '<rect x="8" y="8" width="12" height="12" rx="2"/><path d="M16 8V5a1 1 0 0 0-1-1H5a1 1 0 0 0-1 1v10a1 1 0 0 0 1 1h3"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16zM14 6l4 4"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  download: '<path d="M12 4v11M7 10l5 5 5-5M5 20h14"/>',
  upload: '<path d="M12 15V4M7 9l5-5 5 5M5 20h14"/>',
  star: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8L3.5 9.7l5.9-.9z"/>',
  starFill: '<path d="M12 3.5l2.6 5.3 5.9.9-4.3 4.1 1 5.8-5.2-2.7-5.2 2.7 1-5.8L3.5 9.7l5.9-.9z" fill="currentColor"/>',
  play: '<path d="M7 5l12 7-12 7z"/>',
  pause: '<path d="M7 5h3.5v14H7zM13.5 5H17v14h-3.5z" fill="currentColor" stroke="none"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="1.5" fill="currentColor" stroke="none"/>',
  left: '<path d="M14.5 6l-6 6 6 6"/>',
  right: '<path d="M9.5 6l6 6-6 6"/>',
  down: '<path d="M6 9.5l6 6 6-6"/>',
  up: '<path d="M6 14.5l6-6 6 6"/>',
  more: '<circle cx="5" cy="12" r="1.4" fill="currentColor"/><circle cx="12" cy="12" r="1.4" fill="currentColor"/><circle cx="19" cy="12" r="1.4" fill="currentColor"/>',
  grid: '<rect x="4" y="4" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1"/>',
  list: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  folder: '<path d="M3 6.5A1.5 1.5 0 0 1 4.5 5h4.6l2 2h8.4A1.5 1.5 0 0 1 21 8.5v9A1.5 1.5 0 0 1 19.5 19h-15A1.5 1.5 0 0 1 3 17.5z"/>',
  file: '<path d="M6 3h8l4 4v14H6zM14 3v4h4"/>',
  book: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3H20v17H6.5A2.5 2.5 0 0 0 4 22zM4 19.5A2.5 2.5 0 0 1 6.5 17H20"/>',
  map: '<circle cx="7" cy="9" r="2.2"/><circle cx="16.5" cy="7" r="2"/><circle cx="14.5" cy="16.5" r="2.5"/><path d="M9 9.5l5.5-1.8M8.7 10.7l4.3 4.1"/>',
  topics: '<circle cx="8" cy="8" r="3.5"/><circle cx="16.5" cy="9.5" r="2.5"/><circle cx="12" cy="16.5" r="3"/>',
  missing: '<circle cx="12" cy="12" r="8" stroke-dasharray="3 3"/><path d="M12 8.5v7M8.5 12h7"/>',
  ask: '<path d="M4 5.5A2.5 2.5 0 0 1 6.5 3h11A2.5 2.5 0 0 1 20 5.5v8A2.5 2.5 0 0 1 17.5 16H10l-4.5 4v-4H6.5A2.5 2.5 0 0 1 4 13.5z"/>',
  quote: '<path d="M9 8H5v4h3v4H5M19 8h-4v4h3v4h-3"/>',
  undo: '<path d="M9 14L4 9l5-5M4 9h10a6 6 0 0 1 0 12h-3"/>',
  pin: '<path d="M12 21s-6-5.3-6-10.5a6 6 0 1 1 12 0C18 15.7 12 21 12 21z"/><circle cx="12" cy="10.5" r="2"/>',
  route: '<circle cx="5.5" cy="17.5" r="2.5"/><circle cx="18.5" cy="6.5" r="2.5"/><path d="M8 17.5h4a3 3 0 0 0 3-3v-5a3 3 0 0 1 3-3h-2"/>',
  split: '<path d="M16 3h5v5M4 20L21 3M21 16v5h-5M15 15l6 6M4 4l5 5"/>',
  merge: '<path d="M6 3v6a6 6 0 0 0 6 6h6M18 15l-3-3M18 15l-3 3M6 21v-6"/>',
  warn: '<path d="M12 4l9 16H3zM12 10v4M12 17.2h.01"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 16v-4M12 8.2h.01"/>',
  key: '<circle cx="8" cy="15" r="4"/><path d="M11 12l9-9M17 6l3 3"/>',
  sliders: '<path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/>',
  clock: '<circle cx="12" cy="12" r="8.5"/><path d="M12 7.5V12l3 2"/>',
  db: '<ellipse cx="12" cy="5.5" rx="7.5" ry="2.5"/><path d="M4.5 5.5v13c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5v-13M4.5 12c0 1.4 3.4 2.5 7.5 2.5s7.5-1.1 7.5-2.5"/>',
  out: '<path d="M14 4h5v16h-5M4 12h11M11 8l4 4-4 4"/>',
  link: '<path d="M10 14a4 4 0 0 0 5.7 0l3-3a4 4 0 0 0-5.7-5.7l-1 1M14 10a4 4 0 0 0-5.7 0l-3 3a4 4 0 0 0 5.7 5.7l1-1"/>',
  moon: '<path d="M20 14.5A8 8 0 0 1 9.5 4a8 8 0 1 0 10.5 10.5z"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
  zoomIn: '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4-4M11 8v6M8 11h6"/>',
  zoomOut: '<circle cx="11" cy="11" r="6.5"/><path d="M20 20l-4-4M8 11h6"/>',
  target: '<circle cx="12" cy="12" r="7.5"/><circle cx="12" cy="12" r="2.5"/><path d="M12 2v2.5M12 19.5V22M2 12h2.5M19.5 12H22"/>',
  tag: '<path d="M20.5 11.5l-8.5 8.5-8.5-8.5V3.5h8z"/><circle cx="8" cy="8" r="1.2" fill="currentColor"/>',
  ext: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  terminal: '<path d="M4 6l6 6-6 6M12 18h8"/>',
  lock: '<rect x="5" y="11" width="14" height="9" rx="1.5"/><path d="M8 11V8a4 4 0 0 1 8 0v3"/>',
  unlock: '<rect x="5" y="11" width="14" height="9" rx="1.5"/><path d="M8 11V8a4 4 0 0 1 7.6-1.7"/>',
  cube: '<path d="M12 3l8 4.5v9L12 21l-8-4.5v-9zM12 12l8-4.5M12 12v9M12 12L4 7.5"/>',
  fit: '<path d="M4 9V4h5M20 9V4h-5M4 15v5h5M20 15v5h-5"/>',
  send: '<path d="M21 3L10 14M21 3l-7 18-4-7-7-4z"/>',
  restore: '<path d="M4 12a8 8 0 1 0 2.3-5.7L4 8.5M4 4v4.5h4.5"/>',
  eye: '<path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/>',
};

export function icon(name, size = 15) {
  const s = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  for (const [k, v] of Object.entries({
    viewBox: "0 0 24 24",
    width: size,
    height: size,
    fill: "none",
    stroke: "currentColor",
    "stroke-width": 1.75,
    "stroke-linecap": "round",
    "stroke-linejoin": "round",
    "aria-hidden": "true",
    class: "ic",
  })) s.setAttribute(k, v);
  s.innerHTML = PATHS[name] || "";
  return s;
}

export const btn = (label, onclick, cls = "", ic = null, attrs = {}) =>
  h("button.btn", { type: "button", class: cls, onclick, ...attrs }, ic ? icon(ic, 14) : null, label);

export const ibtn = (ic, title, onclick, cls = "", attrs = {}) =>
  h("button.ibtn", { type: "button", class: cls, title, "aria-label": title, onclick, ...attrs }, icon(ic, 15));

export const input = (attrs = {}) =>
  h("input.in", { type: "text", autocomplete: "off", spellcheck: "false", ...attrs });

export const select = (options, value, onchange, attrs = {}) => {
  const el = h("select.in.sel", { onchange: (e) => onchange?.(e.target.value), ...attrs },
    options.map((o) => {
      const val = typeof o === "string" ? o : o.value;
      const lbl = typeof o === "string" ? o : o.label;
      return h("option", { value: val, selected: String(val) === String(value ?? "") }, lbl);
    }));
  return el;
};

export const field = (label, control, help) =>
  h("label.field", h("span.lbl", label), control, help ? h("span.help", help) : null);

export function toggle(on, onchange, label = "") {
  const b = h("button.switch", {
    type: "button",
    role: "switch",
    "aria-checked": String(!!on),
    "aria-label": label,
    onclick: async () => {
      const next = b.getAttribute("aria-checked") !== "true";
      b.setAttribute("aria-checked", String(next));
      try { await onchange(next); }
      catch (e) { b.setAttribute("aria-checked", String(!next)); fail(e); }
    },
  }, h("i"));
  return b;
}

export function segmented(options, value, onchange, label = "") {
  const el = h("div.seg", { role: "radiogroup", "aria-label": label });
  let cur = value;
  const draw = () => fill(el, options.map((o) => h("button", {
    type: "button",
    role: "radio",
    "aria-checked": String(o.value === cur),
    class: o.cls || "",
    onclick: async () => {
      if (o.value === cur) return;
      const prev = cur;
      cur = o.value;
      draw();
      try { await onchange(cur); }
      catch (e) { cur = prev; draw(); fail(e); }
    },
  }, o.icon ? icon(o.icon, 13) : null, o.label)));
  draw();
  return el;
}

// ---- Toasts
export function toast(msg, { bad = false, action = null, ms = 4500 } = {}) {
  const box = document.getElementById("toasts");
  if (!box) return;
  while (box.children.length >= 3) box.firstElementChild.remove();
  const t = h("div.toast", { class: bad ? "bad" : "" },
    h("span.grow", msg),
    action ? h("button.btn.xs.ghost", {
      type: "button",
      onclick: async () => {
        t.remove();
        try { await action.fn(); } catch (e) { fail(e); }
      },
    }, action.label) : null);
  box.append(t);
  setTimeout(() => {
    if (!t.isConnected) return;
    t.classList.add("bye");
    setTimeout(() => t.remove(), 220);
  }, ms);
}

export const fail = (e) => {
  if (e?.name === "AbortError" || e?.status === 401) return;
  toast(e?.message || String(e), { bad: true, ms: 6500 });
};

// ---- Modal dialog with focus trap and Escape
export function dialog({ title, subtitle = null, body, actions = [], cls = "", onclose = null }) {
  const before = document.activeElement;
  const close = () => {
    if (!scrim.isConnected) return;
    scrim.remove();
    document.removeEventListener("keydown", key, true);
    onclose?.();
    before?.focus?.({ preventScroll: true });
  };
  const key = (e) => {
    if (e.key === "Escape") { e.stopPropagation(); close(); }
    if (e.key === "Tab") {
      const f = $$("button,input,textarea,select,a[href],[tabindex]:not([tabindex='-1'])", box)
        .filter((x) => !x.disabled && x.offsetParent);
      const i = f.indexOf(document.activeElement);
      if (f.length && (e.shiftKey ? i <= 0 : i === f.length - 1)) {
        e.preventDefault();
        f[e.shiftKey ? f.length - 1 : 0].focus();
      }
    }
  };
  const run = async (a, b) => {
    if (!a.fn) return close();
    b.disabled = true;
    b.classList.add("busy");
    try {
      if ((await a.fn(close)) !== false) close();
    } catch (e) { fail(e); }
    finally { b.disabled = false; b.classList.remove("busy"); }
  };
  const buttons = actions.map((a) => {
    const b = btn(a.label, () => run(a, b), a.cls || "", a.icon);
    return b;
  });
  const box = h("form.dialog", {
    class: cls,
    role: "dialog",
    "aria-modal": "true",
    "aria-label": title,
    onsubmit: (e) => {
      e.preventDefault();
      const i = actions.findIndex((a) => a.main);
      if (i >= 0 && !buttons[i].disabled) run(actions[i], buttons[i]);
    },
  },
    h("header.dialog-head",
      h("div.dialog-titles", h("h2", title), subtitle ? h("p.mut", subtitle) : null),
      ibtn("x", "Close", close, "sm")),
    h("div.dialog-body", body),
    actions.length ? h("footer.dialog-foot", buttons) : null,
    h("input", { type: "submit", hidden: true }));
  const scrim = h("div.scrim", { onmousedown: (e) => { if (e.target === scrim) close(); } }, box);
  document.body.append(scrim);
  document.addEventListener("keydown", key, true);
  setTimeout(() => ($("[autofocus]", box) || $("input.in,textarea,select", box) || buttons.at(-1))?.focus(), 20);
  return { close, box, scrim };
}

export const confirmAction = (title, text, ok = "Confirm", cls = "danger") => new Promise((res) => {
  let yes = false;
  dialog({
    title,
    cls: "sm",
    body: h("p.mut", text),
    onclose: () => res(yes),
    actions: [
      { label: "Cancel" },
      { label: ok, cls, main: true, fn: () => { yes = true; } },
    ],
  });
});

// ---- Anchored Popover & Menu
let currentPop = null;
export function closePopover() { currentPop?.close(); }
export function toggled(anchor) {
  if (currentPop?.anchor === anchor) { currentPop.close(); return true; }
  return false;
}

export function popover(anchor, content, { cls = "", align = "left", onclose } = {}) {
  closePopover();
  const m = h("div.pop", { class: cls }, content);
  document.body.append(m);
  const place = () => {
    const r = anchor.getBoundingClientRect();
    const w = m.offsetWidth, th = m.offsetHeight;
    const above = r.bottom + th + 10 > window.innerHeight && r.top - th - 6 > 8;
    const left = align === "right" ? r.right - w : r.left;
    m.style.left = Math.max(8, Math.min(left, window.innerWidth - w - 8)) + "px";
    m.style.top = Math.max(8, above ? r.top - th - 6 : Math.min(r.bottom + 6, window.innerHeight - th - 8)) + "px";
  };
  place();
  const close = () => {
    if (!m.isConnected) return;
    m.remove();
    document.removeEventListener("pointerdown", off, true);
    document.removeEventListener("keydown", key, true);
    anchor.removeAttribute("aria-expanded");
    if (currentPop?.el === m) currentPop = null;
    onclose?.();
  };
  const off = (e) => { if (!m.contains(e.target) && !anchor.contains(e.target)) close(); };
  const key = (e) => {
    if (e.key === "Escape") { e.stopPropagation(); close(); anchor.focus(); }
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      const f = $$("button:not(:disabled)", m);
      if (!f.length) return;
      e.preventDefault();
      f[(f.indexOf(document.activeElement) + (e.key === "ArrowDown" ? 1 : -1) + f.length) % f.length].focus();
    }
  };
  anchor.setAttribute("aria-expanded", "true");
  document.addEventListener("pointerdown", off, true);
  document.addEventListener("keydown", key, true);
  return (currentPop = { el: m, close, place, anchor });
}

export function menu(anchor, items, opts = {}) {
  if (toggled(anchor)) return null;
  const p = popover(anchor, h("div.menu", { role: "menu" },
    items.filter(Boolean).map((it) => it === "-" ? h("hr") :
      h("button.menu-item", {
        type: "button",
        role: "menuitem",
        class: it.cls || "",
        disabled: !!it.disabled,
        onclick: () => { p.close(); it.fn?.(); },
      },
        it.icon ? icon(it.icon, 14) : null,
        h("span.grow", it.label, it.sub ? h("small", it.sub) : null),
        it.active ? icon("check", 14) : null,
        it.hint ? h("kbd", it.hint) : null))), opts);
  return p;
}

// ---- Cover Thumbnail
export function paperThumb(paper) {
  const blank = () => h("div.paper-thumb-blank",
    h("span", (paper.title || "Paper").slice(0, 34)),
    h("span.mono", paper.year ? String(paper.year) : "PDF"));
  if (!paper.cover_url) return h("div.paper-thumb", blank());
  return h("div.paper-thumb",
    h("img", {
      src: paper.cover_url,
      alt: "",
      loading: "lazy",
      onerror: (e) => { e.target.replaceWith(blank()); },
    }));
}

// ---- Formatting & Helpers
export function ago(iso) {
  if (!iso) return "never";
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return "";
  const s = (Date.now() - ts) / 1000;
  if (s < 45) return "just now";
  if (s < 3600) return `${Math.round(s / 60)}m ago`;
  if (s < 86400) return `${Math.round(s / 3600)}h ago`;
  if (s < 86400 * 14) return `${Math.round(s / 86400)}d ago`;
  return new Date(ts).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function daysLeft(iso) {
  if (!iso) return "";
  const ts = Date.parse(iso);
  if (Number.isNaN(ts)) return "";
  const d = Math.max(0, Math.ceil((ts - Date.now()) / 86400000));
  return d === 1 ? "1 day left" : `${d} days left`;
}

export function bytes(n) {
  if (n === null || n === undefined) return "—";
  const units = ["B", "KB", "MB", "GB", "TB"];
  let v = Number(n) || 0;
  let i = 0;
  while (v >= 1000 && i < units.length - 1) { v /= 1000; i++; }
  return `${i > 1 ? v.toFixed(v < 10 ? 1 : 0) : Math.round(v)} ${units[i]}`;
}

export const plural = (n, one, many = one + "s") => `${Number(n || 0).toLocaleString()} ${n === 1 ? one : many}`;

export const debounce = (fn, ms = 180) => {
  let t;
  return (...args) => { clearTimeout(t); t = setTimeout(() => fn(...args), ms); };
};

export async function copyText(text, label = "Copied") {
  try {
    if (navigator.clipboard && window.isSecureContext) {
      await navigator.clipboard.writeText(text);
    } else {
      const ta = h("textarea", { style: { position: "fixed", opacity: "0", pointerEvents: "none" } });
      ta.value = text;
      ($(".scrim") || document.body).append(ta);
      ta.select();
      const ok = document.execCommand("copy");
      ta.remove();
      if (!ok) throw new Error();
    }
    if (label) toast(label, { ms: 1800 });
    return true;
  } catch {
    toast("Could not copy to clipboard.", { bad: true });
    return false;
  }
}

export function venueYear(p) {
  const parts = [];
  if (p.venue) parts.push(p.venue);
  if (p.year) parts.push(String(p.year));
  return parts.join(" · ");
}

export function isTypingFocus(el = document.activeElement) {
  if (!el) return false;
  const tag = el.tagName || "";
  return /INPUT|TEXTAREA|SELECT/.test(tag) || !!el.isContentEditable;
}

export const MAC = /Mac|iPhone|iPad/.test(navigator.platform || navigator.userAgent);
export const MOD = MAC ? "⌘" : "Ctrl+";

export const READ_STATUSES = [
  { value: "none", label: "No status" },
  { value: "to_read", label: "To read" },
  { value: "reading", label: "Reading" },
  { value: "read", label: "Read" },
];

export const STATUS_LABEL = {
  none: "No status",
  to_read: "To read",
  reading: "Reading",
  read: "Read",
};

export const STAGE_LABEL = {
  queued: "Queued",
  reading: "Reading",
  looking_up: "Looking up",
  embedding: "Embedding",
  ready: "Ready",
  failed: "Failed",
};

export function gathererCommand() {
  const origin = window.location.origin;
  return `uv run ${origin}/gather.py ~/Papers --server ${origin}`;
}
