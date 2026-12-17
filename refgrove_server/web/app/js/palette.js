// ⌘K Jump Palette (backed by GET /search) and ? Keyboard Shortcuts sheet.

import { get } from "./api.js";
import { state, resolvedTheme, updateSettings } from "./state.js";
import { h, fill, icon, dialog, debounce, MOD, venueYear } from "./ui.js";

export function openPalette({ navigate, onAdd }) {
  const before = document.activeElement;
  let items = [];
  let sel = 0;
  let reqSeq = 0;

  const listEl = h("div.palette-list", { role: "listbox" });
  const inp = h("input", {
    type: "text",
    placeholder: "Jump to a paper, topic, passage, or action…",
    "aria-label": "Jump palette",
    oninput: debounce(() => refresh(inp.value), 110),
  });

  const close = () => {
    scrim.remove();
    document.removeEventListener("keydown", onKey, true);
    before?.focus?.({ preventScroll: true });
  };

  const runSelected = () => {
    const it = items[sel];
    if (!it) return;
    close();
    it.fn();
  };

  const render = () => {
    fill(listEl);
    if (!items.length) {
      listEl.append(h("div.mut.pad-sm", "No matches."));
      return;
    }
    let lastGroup = "";
    items.forEach((it, idx) => {
      if (it.group !== lastGroup) {
        lastGroup = it.group;
        listEl.append(h("div.palette-group", it.group));
      }
      const row = h("button.palette-item" + (idx === sel ? ".sel" : ""), {
        type: "button",
        role: "option",
        "aria-selected": String(idx === sel),
        onmouseenter: () => {
          sel = idx;
          for (const [j, el] of [...listEl.querySelectorAll(".palette-item")].entries()) {
            el.classList.toggle("sel", j === sel);
          }
        },
        onclick: () => { sel = idx; runSelected(); },
      },
        icon(it.icon || "file", 14),
        h("span.truncate", it.label),
        it.sub ? h("span.sub", it.sub) : null);
      listEl.append(row);
    });
    listEl.querySelector(".palette-item.sel")?.scrollIntoView({ block: "nearest" });
  };

  const onKey = (e) => {
    if (e.key === "Escape") { e.preventDefault(); e.stopPropagation(); close(); }
    else if (e.key === "ArrowDown") { e.preventDefault(); sel = (sel + 1) % Math.max(1, items.length); render(); }
    else if (e.key === "ArrowUp") { e.preventDefault(); sel = (sel - 1 + Math.max(1, items.length)) % Math.max(1, items.length); render(); }
    else if (e.key === "Enter") { e.preventDefault(); runSelected(); }
  };

  const buildActions = (ql) => {
    const match = (s) => !ql || (s || "").toLowerCase().includes(ql);
    const curTheme = resolvedTheme();
    const actions = [
      { label: "Add papers", icon: "plus", sub: "PDFs, links, gatherer", fn: () => onAdd?.() },
      { label: "Go to Map", icon: "map", sub: "g m", fn: () => navigate("/") },
      { label: "Go to Topics", icon: "topics", sub: "g t", fn: () => navigate("/topics") },
      { label: "Go to Papers", icon: "book", sub: "g p", fn: () => navigate("/papers") },
      { label: "Go to Missing", icon: "missing", sub: "g x", fn: () => navigate("/missing") },
      { label: "Ask the library", icon: "ask", sub: "g a", fn: () => navigate("/ask") },
      { label: "Activity log", icon: "clock", fn: () => navigate("/activity") },
      { label: "Trash", icon: "trash", fn: () => navigate("/trash") },
      { label: "Settings", icon: "sliders", fn: () => navigate("/settings") },
      {
        label: curTheme === "light" ? "Switch to Dark theme" : "Switch to Light theme",
        icon: curTheme === "light" ? "moon" : "sun",
        fn: () => updateSettings({ theme: curTheme === "light" ? "dark" : "light" }),
      },
      { label: "Keyboard shortcuts", icon: "info", sub: "?", fn: () => openShortcutsDialog() },
    ];
    return actions.filter((a) => match(a.label)).map((a) => ({ group: "Actions", ...a }));
  };

  const refresh = async (q) => {
    const trimmed = (q || "").trim();
    const ql = trimmed.toLowerCase();
    const mySeq = ++reqSeq;

    if (!trimmed) {
      const out = [];
      for (const p of (state.home?.recent || []).slice(0, 5)) {
        out.push({
          group: "Recent papers",
          icon: "file",
          label: p.title,
          sub: venueYear(p) || p.authors_short || "",
          fn: () => navigate(`/paper/${p.id}`),
        });
      }
      out.push(...buildActions(""));
      items = out;
      sel = 0;
      render();
      return;
    }

    items = buildActions(ql);
    sel = 0;
    render();

    try {
      const r = await get(`/search?q=${encodeURIComponent(trimmed)}&limit=8`);
      if (mySeq !== reqSeq) return;
      const out = [];
      for (const p of r.papers || []) {
        out.push({
          group: "Papers",
          icon: "file",
          label: p.title,
          sub: venueYear(p) || p.authors_short || "",
          fn: () => navigate(`/paper/${p.id}`),
        });
      }
      for (const t of r.topics || []) {
        out.push({
          group: "Topics",
          icon: "topics",
          label: t.name,
          sub: `${t.papers || 0} papers`,
          fn: () => navigate(`/topics/${t.id}`),
        });
      }
      for (const psg of (r.passages || []).slice(0, 4)) {
        out.push({
          group: "Passages",
          icon: "quote",
          label: (psg.text || "").slice(0, 90),
          sub: `${psg.paper?.title?.slice(0, 28) || "Paper"} · p.${psg.page}`,
          fn: () => navigate(`/paper/${psg.paper.id}?page=${psg.page}&quote=${encodeURIComponent((psg.text || "").slice(0, 120))}`),
        });
      }
      out.push(...buildActions(ql));
      items = out;
      sel = 0;
      render();
    } catch { /* keep actions */ }
  };

  const box = h("div.palette-box", { role: "dialog", "aria-modal": "true", "aria-label": "Jump palette" },
    h("div.palette-in-wrap", icon("search", 16), inp, h("kbd", "Esc")),
    listEl);
  const scrim = h("div.scrim", { onmousedown: (e) => { if (e.target === scrim) close(); } }, box);
  document.body.append(scrim);
  document.addEventListener("keydown", onKey, true);
  inp.focus();
  refresh("");
}

export function openShortcutsDialog() {
  const rows = [
    ["Global", `${MOD}K`, "Jump to paper, topic, passage or action"],
    ["Global", "/", "Focus search or thought box"],
    ["Global", "?", "Show keyboard shortcuts"],
    ["Global", "g m", "Go to Map"],
    ["Global", "g t", "Go to Topics"],
    ["Global", "g p", "Go to Papers"],
    ["Global", "g x", "Go to Missing"],
    ["Global", "g a", "Go to Ask"],
    ["Map", "Arrow keys", "Pan map (or turn in 3D)"],
    ["Map", "+ / −", "Zoom in / out"],
    ["Map", "0", "Fit whole library in view"],
    ["Map", "Enter", "Open selected paper"],
    ["Map", "Esc", "Clear selection, pin, or path"],
    ["Papers", "Shift + click", "Select a range of papers"],
  ];
  dialog({
    title: "Keyboard shortcuts",
    cls: "sm",
    body: h("table.plain-table",
      h("tbody", rows.map(([sec, key, desc]) =>
        h("tr",
          h("td.mut", { style: { width: "70px", fontSize: "12px" } }, sec),
          h("td", { style: { width: "118px" } }, h("kbd", key)),
          h("td", desc))))),
    actions: [{ label: "Close", main: true }],
  });
}
