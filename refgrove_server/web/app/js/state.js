// Shared client state, theme (system/dark/light), preferences, and live shell refreshes.

import { get, patch } from "./api.js";

const PREF_KEY = "refgrove.prefs.v1";

function loadPrefs() {
  try { return JSON.parse(localStorage.getItem(PREF_KEY) || "{}"); }
  catch { return {}; }
}

function savePrefs(p) {
  try { localStorage.setItem(PREF_KEY, JSON.stringify(p)); }
  catch { /* ignore quota */ }
}

export const prefs = {
  get(key, fallback) {
    const all = loadPrefs();
    return key in all ? all[key] : fallback;
  },
  set(key, val) {
    const all = loadPrefs();
    all[key] = val;
    savePrefs(all);
  },
};

export const FIELD_COLORS_DARK = [
  "#FF9DB0", "#7FC8F8", "#F2C14E", "#8FD694", "#C9A6FF", "#FF9F6B",
  "#5FD6C4", "#E6E08A", "#F58BD0", "#9DB2FF", "#B9C4A8", "#D9A07C",
];

export const state = {
  authState: { needs_owner: false, registration: "closed", password_min: 10, version: "0.1.0" },
  user: null,
  offline: false,
  settings: {
    online: false,
    contact: null,
    summaries: true,
    ocr: true,
    regroup_after_s: 45,
    theme: "system",
  },
  engine: null,
  storage: null,
  home: null,
  fields: [],
  jobs: [],
  jobsWaiting: 0,
  jobsRunning: 0,
  regroup: { state: "idle", at: null },
};

const listeners = new Set();
export function subscribe(fn) {
  listeners.add(fn);
  return () => listeners.delete(fn);
}
export function notify(what = "state") {
  for (const fn of [...listeners]) {
    try { fn(what); } catch (e) { console.error(e); }
  }
}

const mediaDark = window.matchMedia?.("(prefers-color-scheme: dark)");

export function resolvedTheme(pref = state.settings?.theme || prefs.get("theme", "system")) {
  if (pref === "light") return "light";
  if (pref === "dark") return "dark";
  return mediaDark?.matches === false ? "light" : "dark";
}

export function applyTheme(themePref) {
  const pref = themePref === "light" || themePref === "dark" ? themePref : "system";
  prefs.set("theme", pref);
  const actual = resolvedTheme(pref);
  document.documentElement.dataset.theme = actual;
  const meta = document.querySelector('meta[name="theme-color"]');
  if (meta) meta.setAttribute("content", actual === "light" ? "#F6F5EF" : "#0D110E");
  notify("theme");
}

mediaDark?.addEventListener?.("change", () => {
  if ((state.settings?.theme || prefs.get("theme", "system")) === "system") {
    applyTheme("system");
  }
});

export function reducedMotion() {
  return !!window.matchMedia?.("(prefers-reduced-motion: reduce)")?.matches;
}

export async function refreshShellData() {
  if (!state.user) return;
  const [settingsRes, homeRes, topicsRes, jobsRes] = await Promise.all([
    get("/settings").catch(() => null),
    get("/home").catch(() => null),
    get("/topics").catch(() => null),
    get("/jobs?limit=40").catch(() => null),
  ]);
  if (settingsRes) {
    if (settingsRes.settings) state.settings = { ...state.settings, ...settingsRes.settings };
    if (settingsRes.engine) state.engine = settingsRes.engine;
    if (settingsRes.storage) state.storage = settingsRes.storage;
    if (settingsRes.settings?.theme) applyTheme(settingsRes.settings.theme);
  }
  if (homeRes) state.home = homeRes;
  if (topicsRes?.fields) state.fields = topicsRes.fields;
  if (jobsRes) {
    state.jobs = jobsRes.jobs || [];
    state.jobsWaiting = jobsRes.waiting || 0;
    state.jobsRunning = jobsRes.running || 0;
    if (jobsRes.regroup) state.regroup = jobsRes.regroup;
  }
  notify("shell");
}

export async function updateSettings(partial) {
  const r = await patch("/settings", partial);
  if (r?.settings) state.settings = { ...state.settings, ...r.settings };
  else state.settings = { ...state.settings, ...partial };
  if (r?.engine) state.engine = r.engine;
  if (partial.theme) applyTheme(partial.theme);
  notify("settings");
  return r;
}

export function allTopics() {
  const out = [];
  for (const f of state.fields || []) {
    for (const t of f.topics || []) {
      out.push({ ...t, field_name: f.name, field_color: f.color });
    }
  }
  return out;
}
