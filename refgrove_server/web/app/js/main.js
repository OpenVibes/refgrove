// Refgrove web app entry point: top bar shell, mobile bottom nav, hash router,
// single SSE live stream, global PDF & folder drag-drop, and keyboard shortcuts (⌘K, /, ?, g ...).

import { get, post, live, whenSignedOut, whenReachability } from "./api.js";
import { state, prefs, applyTheme, resolvedTheme, updateSettings, refreshShellData, subscribe } from "./state.js";
import { h, fill, btn, icon, menu, toast, fail, isTypingFocus, MOD } from "./ui.js";
import { openPalette, openShortcutsDialog } from "./palette.js";
import { openAddDialog, extractDroppedPdfs } from "./add.js";
import { renderAuth } from "./pages/auth.js";
import { renderMap } from "./pages/map.js";
import { renderTopics, renderTopicDetail } from "./pages/topics.js";
import { renderPapers } from "./pages/papers.js";
import { renderPaper } from "./pages/paper.js";
import { renderMissing } from "./pages/missing.js";
import { renderAsk } from "./pages/ask.js";
import { renderActivity, renderTrash, renderSettings } from "./pages/account.js";

const root = document.getElementById("root");
let currentCleanup = null;
let shellMounted = false;
let mainSlot = null;
let offlineBar = null;
let navLinks = {};
let mobileLinks = {};
let jobsPillEl = null;
let acctBtnEl = null;

// Apply cached theme immediately before boot fetch to avoid flash
applyTheme(prefs.get("theme", "system"));

function parseHash() {
  const raw = (location.hash || "#/").slice(1) || "/";
  const [pathPart, qsPart] = raw.split("?");
  const path = pathPart.startsWith("/") ? pathPart : "/" + pathPart;
  const query = {};
  if (qsPart) {
    for (const [k, v] of new URLSearchParams(qsPart)) query[k] = v;
  }
  return { path, query };
}

function navigate(target) {
  const next = target.startsWith("#") ? target : "#" + target;
  if (location.hash === next) route();
  else location.hash = next;
}

function openAdd(initialTab = "files", initialFiles = null) {
  openAddDialog({ initialTab, initialFiles, navigate });
}

function updateShellChrome() {
  if (!shellMounted) return;
  const { path } = parseHash();
  const activeKey = path.startsWith("/topics") ? "topics"
    : path.startsWith("/papers") || path.startsWith("/paper/") ? "papers"
    : path.startsWith("/missing") ? "missing"
    : path.startsWith("/ask") ? "ask"
    : path === "/" ? "map"
    : "";

  for (const [k, a] of Object.entries(navLinks)) a.classList.toggle("active", k === activeKey);
  for (const [k, a] of Object.entries(mobileLinks)) a.classList.toggle("active", k === activeKey);

  // Missing count badge
  const missCount = state.home?.counts?.missing || 0;
  const missLink = navLinks.missing;
  if (missLink) {
    let badge = missLink.querySelector(".nav-count");
    if (missCount > 0) {
      if (!badge) { badge = h("span.nav-count"); missLink.append(badge); }
      badge.textContent = String(missCount);
    } else if (badge) {
      badge.remove();
    }
  }

  // Active jobs pill
  const activeJobs = (state.jobsRunning || 0) + (state.jobsWaiting || 0);
  if (jobsPillEl) {
    jobsPillEl.hidden = activeJobs === 0;
    if (activeJobs > 0) {
      fill(jobsPillEl, h("span.jobs-dot"), h("span.mono", String(activeJobs)), h("span.jobs-lbl", "reading"));
    }
  }

  // Offline server banner
  if (offlineBar) offlineBar.hidden = !state.offline;

  // Account button
  if (acctBtnEl && state.user) {
    const label = state.user.name || state.user.email.split("@")[0];
    const initials = label.slice(0, 2).toUpperCase();
    fill(acctBtnEl, h("span.avatar", initials), h("span.acct-name", label), icon("down", 13));
  }
}

function mountShell() {
  if (shellMounted) return;
  shellMounted = true;

  const mkNav = (key, label, href) => {
    const a = h("a", {
      href: "#" + href,
      onclick: (e) => { e.preventDefault(); navigate(href); },
    }, label);
    navLinks[key] = a;
    return a;
  };

  const mkMob = (key, label, ic, href) => {
    const a = h("a", {
      href: "#" + href,
      onclick: (e) => { e.preventDefault(); navigate(href); },
    }, icon(ic, 18), h("span", label));
    mobileLinks[key] = a;
    return a;
  };

  jobsPillEl = h("button.jobs-pill", {
    type: "button",
    hidden: true,
    title: "View active processing jobs",
    onclick: () => openAdd("files"),
  });

  const cmdkBtn = h("button.cmdk-btn", {
    type: "button",
    title: `Jump (${MOD}K)`,
    "aria-label": "Jump to paper, topic or action",
    onclick: () => openPalette({ navigate, onAdd: () => openAdd("files") }),
  }, icon("search", 14), h("span.cmdk-txt", "Jump…"), h("kbd", `${MOD}K`));

  const addBtn = btn("Add", () => openAdd("files"), "primary sm", "plus");

  acctBtnEl = h("button.acct-btn", {
    type: "button",
    "aria-haspopup": "menu",
    "aria-label": "Account menu",
    onclick: (e) => {
      const curTheme = resolvedTheme();
      menu(e.currentTarget, [
        { label: "Activity", sub: "History & undo", icon: "clock", fn: () => navigate("/activity") },
        { label: "Trash", sub: "30-day recovery", icon: "trash", fn: () => navigate("/trash") },
        { label: "Settings", sub: "Lookups, models, MCP", icon: "sliders", fn: () => navigate("/settings") },
        "-",
        {
          label: curTheme === "light" ? "Dark theme" : "Light theme",
          icon: curTheme === "light" ? "moon" : "sun",
          fn: () => updateSettings({ theme: curTheme === "light" ? "dark" : "light" }),
        },
        { label: "Shortcuts", hint: "?", icon: "info", fn: () => openShortcutsDialog() },
        "-",
        { label: "Sign out", icon: "out", cls: "danger", fn: signOut },
      ], { align: "right" });
    },
  });

  const topbar = h("header.topbar",
    h("a.brand", { href: "#/", onclick: (e) => { e.preventDefault(); navigate("/"); } },
      h("img", { src: "./icon.svg", alt: "" }),
      h("span", "Refgrove")),
    h("nav.topnav", { "aria-label": "Main sections" },
      mkNav("map", "Map", "/"),
      mkNav("topics", "Topics", "/topics"),
      mkNav("papers", "Papers", "/papers"),
      mkNav("missing", "Missing", "/missing"),
      mkNav("ask", "Ask", "/ask")),
    h("div.top-right", jobsPillEl, cmdkBtn, addBtn, acctBtnEl));

  offlineBar = h("div.offline-bar", { hidden: true, role: "status" },
    h("span", "Cannot reach the Refgrove server. Reconnecting automatically…"),
    btn("Retry", () => { refreshShellData(); live.start(); }, "xs subtle"));

  mainSlot = h("main.main-wrap");

  const mobNav = h("nav.mobile-nav", { "aria-label": "Mobile sections" },
    mkMob("map", "Map", "map", "/"),
    mkMob("topics", "Topics", "topics", "/topics"),
    mkMob("papers", "Papers", "book", "/papers"),
    mkMob("missing", "Missing", "missing", "/missing"),
    mkMob("ask", "Ask", "ask", "/ask"));

  fill(root, topbar, offlineBar, mainSlot, mobNav);
  updateShellChrome();
}

function unmountShell() {
  currentCleanup?.();
  currentCleanup = null;
  shellMounted = false;
  mainSlot = null;
  offlineBar = null;
  navLinks = {};
  mobileLinks = {};
  jobsPillEl = null;
  acctBtnEl = null;
}

async function signOut() {
  try { await post("/auth/logout", {}); } catch { /* ignore */ }
  live.stop();
  state.user = null;
  state.home = null;
  state.fields = [];
  unmountShell();
  navigate("/login");
  route();
}

whenSignedOut(() => {
  if (!state.user) return;
  live.stop();
  state.user = null;
  unmountShell();
  route();
});

whenReachability((ok) => {
  const nextOffline = !ok;
  if (state.offline !== nextOffline) {
    state.offline = nextOffline;
    updateShellChrome();
  }
});

function route() {
  currentCleanup?.();
  currentCleanup = null;

  const { path, query } = parseHash();

  if (!state.user) {
    unmountShell();
    const mode = path === "/register" ? "register" : null;
    renderAuth(root, {
      mode,
      navigate,
      onAuthed: async (user) => {
        state.user = user;
        live.start();
        await refreshShellData();
        navigate("/");
      },
    });
    return;
  }

  mountShell();
  updateShellChrome();
  mainSlot.classList.remove("map-host", "paper-host");

  const paperM = path.match(/^\/paper\/(\d+)$/);
  const topicM = path.match(/^\/topics\/(\d+)$/);

  if (paperM) {
    mainSlot.classList.add("paper-host");
    document.title = "Paper · Refgrove";
    currentCleanup = renderPaper(mainSlot, { paperId: Number(paperM[1]), query, navigate });
  } else if (topicM) {
    document.title = "Topic · Refgrove";
    currentCleanup = renderTopicDetail(mainSlot, { topicId: Number(topicM[1]), navigate });
  } else if (path.startsWith("/topics")) {
    document.title = "Topics · Refgrove";
    currentCleanup = renderTopics(mainSlot, { navigate, onAdd: openAdd });
  } else if (path.startsWith("/papers")) {
    document.title = "Papers · Refgrove";
    currentCleanup = renderPapers(mainSlot, { navigate, query, onAdd: openAdd });
  } else if (path.startsWith("/missing")) {
    document.title = "Missing · Refgrove";
    currentCleanup = renderMissing(mainSlot, { navigate });
  } else if (path.startsWith("/ask")) {
    document.title = "Ask · Refgrove";
    currentCleanup = renderAsk(mainSlot, { navigate, query });
  } else if (path.startsWith("/activity")) {
    document.title = "Activity · Refgrove";
    currentCleanup = renderActivity(mainSlot, { navigate });
  } else if (path.startsWith("/trash")) {
    document.title = "Trash · Refgrove";
    currentCleanup = renderTrash(mainSlot, { navigate });
  } else if (path.startsWith("/settings")) {
    document.title = "Settings · Refgrove";
    currentCleanup = renderSettings(mainSlot, { query, onLogout: signOut });
  } else {
    mainSlot.classList.add("map-host");
    document.title = "Map · Refgrove";
    currentCleanup = renderMap(mainSlot, { navigate, query, onAdd: openAdd });
  }
}

// ---- Global Keyboard Shortcuts (⌘K, ?, g m/t/p/x/a)
let gPending = false;
let gTimer = null;

document.addEventListener("keydown", (e) => {
  if (!state.user) return;
  if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
    e.preventDefault();
    openPalette({ navigate, onAdd: () => openAdd("files") });
    return;
  }
  if (isTypingFocus() || document.querySelector(".scrim")) return;
  if (e.key === "?" && !e.metaKey && !e.ctrlKey) {
    e.preventDefault();
    openShortcutsDialog();
    return;
  }
  if (gPending) {
    gPending = false;
    clearTimeout(gTimer);
    if (e.key === "m") navigate("/");
    else if (e.key === "t") navigate("/topics");
    else if (e.key === "p") navigate("/papers");
    else if (e.key === "x") navigate("/missing");
    else if (e.key === "a") navigate("/ask");
    return;
  }
  if (e.key === "g" && !e.metaKey && !e.ctrlKey && !e.altKey) {
    gPending = true;
    clearTimeout(gTimer);
    gTimer = setTimeout(() => { gPending = false; }, 900);
  }
});

// ---- Global Drag & Drop PDFs or Folders Anywhere on the Page
let dragDepth = 0;
let dropOverlay = null;

function isFileDrag(e) {
  return e.dataTransfer && [...(e.dataTransfer.types || [])].includes("Files");
}

window.addEventListener("dragenter", (e) => {
  if (!state.user || !isFileDrag(e)) return;
  if (document.querySelector(".drop-zone")) return; // Add dialog already open
  dragDepth++;
  if (!dropOverlay) {
    dropOverlay = h("div.drop-overlay",
      h("div.drop-box",
        icon("upload", 28),
        h("h2.mt-sm", "Drop PDFs or a folder to add"),
        h("p.mut.mt-xs", "Refgrove reads them locally and places each paper on the map.")));
    document.body.append(dropOverlay);
  }
});

window.addEventListener("dragover", (e) => {
  if (state.user && isFileDrag(e)) e.preventDefault();
});

window.addEventListener("dragleave", (e) => {
  if (!isFileDrag(e)) return;
  dragDepth = Math.max(0, dragDepth - 1);
  if (dragDepth === 0 && dropOverlay) { dropOverlay.remove(); dropOverlay = null; }
});

window.addEventListener("drop", async (e) => {
  if (!state.user || !isFileDrag(e)) return;
  if (e.target?.closest?.(".drop-zone")) return;
  e.preventDefault();
  dragDepth = 0;
  if (dropOverlay) { dropOverlay.remove(); dropOverlay = null; }
  const pdfs = await extractDroppedPdfs(e.dataTransfer);
  if (pdfs.length) openAdd("files", pdfs);
  else toast("No PDF files found in drop.", { bad: true });
});

// ---- Live SSE Global Counters
live.on("job", (ev) => {
  if (!ev.job) return;
  const idx = state.jobs.findIndex((j) => j.id === ev.job.id);
  if (idx >= 0) state.jobs[idx] = ev.job;
  else state.jobs.unshift(ev.job);
  state.jobsRunning = state.jobs.filter((j) => j.state === "running").length;
  state.jobsWaiting = state.jobs.filter((j) => j.state === "waiting").length;
  updateShellChrome();
});

live.on("missing", () => refreshShellData());

live.on("stream.open", (ev) => {
  if (ev.reconnect) refreshShellData();
});

live.on("stream.error", () => {
  // Verify reachability softly on SSE drop
  get("/health").catch(() => {});
});

subscribe(() => updateShellChrome());
window.addEventListener("hashchange", route);

// ---- Boot
(async function boot() {
  try {
    state.authState = await get("/auth/state");
  } catch (e) {
    state.offline = true;
    fail(e);
  }
  try {
    const me = await get("/auth/me");
    state.user = me.user;
    live.start();
    await refreshShellData();
  } catch {
    state.user = null;
  }
  route();
})();
