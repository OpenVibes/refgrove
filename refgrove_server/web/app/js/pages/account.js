// Activity (with undo), Trash (30 days), and Settings (lookups, models/engine, AI access, sessions, storage, password, theme).

import { get, post, patch, del, qs, live } from "../api.js";
import { state, updateSettings, refreshShellData } from "../state.js";
import {
  h, fill, btn, icon, input, field, toggle, segmented, dialog, confirmAction, toast, fail,
  ago, daysLeft, bytes, copyText, plural, isTypingFocus,
} from "../ui.js";

// ---- Activity Screen
export function renderActivity(mount, { navigate }) {
  let items = [];
  let nextCursor = null;
  let loading = false;
  let destroyed = false;

  const page = h("div.page.narrow");
  fill(mount, page);
  const listEl = h("div.stack-sm");
  const footEl = h("div.mt-md");

  function render() {
    if (!items.length && !loading) {
      fill(listEl, h("div.card", h("p.mut", "No recent activity yet.")));
      fill(footEl);
      return;
    }
    fill(listEl, items.map((a) => {
      const targetHref = a.paper_id ? `#/paper/${a.paper_id}` : a.topic_id ? `#/topics/${a.topic_id}` : null;
      return h("div.card-tight.row-between",
        h("div.grow", { style: { minWidth: 0 } },
          h("div.row-wrap",
            h("span.pill.mono", a.via || "web"),
            a.undone ? h("span.pill.amber", "Undone") : null,
            h("span.mut.mono", { style: { fontSize: "11.5px" } }, ago(a.at)),
            a.who ? h("span.mut", { style: { fontSize: "12px" } }, a.who) : null),
          h("div.mt-xs", { style: { fontSize: "13.5px" } },
            targetHref
              ? h("a.link", {
                  href: targetHref,
                  onclick: (e) => { e.preventDefault(); navigate(targetHref.slice(1)); },
                }, a.label || a.action)
              : (a.label || a.action))),
        a.can_undo && !a.undone ? btn("Undo", async () => {
          try {
            await post(`/activity/${a.id}/undo`, {});
            a.undone = true;
            toast("Undone.");
            refreshShellData();
            render();
          } catch (e) { fail(e); }
        }, "xs subtle", "undo") : null);
    }));
    fill(footEl, nextCursor
      ? btn(loading ? "Loading…" : "Load more", () => load(false), "subtle", null, { disabled: loading })
      : null);
  }

  async function load(reset = true) {
    loading = true;
    try {
      const r = await get("/activity" + qs({ limit: 50, cursor: reset ? undefined : nextCursor }));
      if (destroyed) return;
      items = reset ? (r.activity || []) : [...items, ...(r.activity || [])];
      nextCursor = r.next_cursor || null;
      loading = false;
      render();
    } catch (e) {
      if (destroyed) return;
      loading = false;
      fill(listEl, h("div.card", h("p.err-text", e.message)));
    }
  }

  fill(page,
    h("div.page-head",
      h("div", h("h1", "Activity"), h("p", "Recent changes across web, gatherer, inbox, and AI agents."))),
    listEl,
    footEl);

  const unsub = live.on("activity", (ev) => {
    if (!ev.activity) return;
    items = [ev.activity, ...items.filter((x) => x.id !== ev.activity.id)];
    render();
  });

  load(true);
  return () => { destroyed = true; unsub(); };
}

// ---- Trash Screen
export function renderTrash(mount, { navigate }) {
  let items = [];
  let destroyed = false;

  const page = h("div.page.narrow");
  fill(mount, page);
  const listEl = h("div.stack-sm");
  const emptyBtn = btn("Empty trash", async () => {
    const ok = await confirmAction("Empty trash?", "Permanently delete all papers in Trash? This cannot be undone.", "Empty trash");
    if (!ok) return;
    try {
      await del("/trash");
      items = [];
      toast("Trash emptied.");
      refreshShellData();
      render();
    } catch (e) { fail(e); }
  }, "sm danger", "trash");

  function render() {
    emptyBtn.disabled = items.length === 0;
    if (!items.length) {
      fill(listEl, h("div.card", h("p.mut", "Trash is empty. Deleted papers stay here for 30 days before permanent removal.")));
      return;
    }
    fill(listEl, items.map((it) => h("div.card-tight.row-between",
      h("div.grow", { style: { minWidth: 0 } },
        h("div", { style: { fontWeight: 600, fontSize: "14px" } }, it.title),
        h("div.mut.mono", { style: { fontSize: "12px", marginTop: "2px" } },
          `${plural(it.files || 1, "file")} · ${bytes(it.bytes)} · Deleted ${ago(it.deleted_at)} · ${daysLeft(it.expires_at)}`)),
      h("div.row",
        btn("Restore", async () => {
          try {
            const r = await post(`/trash/${it.id}/restore`, {});
            items = items.filter((x) => x.id !== it.id);
            toast("Paper restored.", {
              action: r?.paper?.id ? { label: "Open", fn: () => navigate(`/paper/${r.paper.id}`) } : null,
            });
            refreshShellData();
            render();
          } catch (e) { fail(e); }
        }, "xs primary", "restore"),
        btn("Delete", async () => {
          const ok = await confirmAction("Delete permanently?", `Permanently delete “${it.title}”?`, "Delete forever");
          if (!ok) return;
          try {
            await del(`/trash/${it.id}`);
            items = items.filter((x) => x.id !== it.id);
            toast("Deleted permanently.");
            render();
          } catch (e) { fail(e); }
        }, "xs danger", "trash")))));
  }

  async function load() {
    try {
      const r = await get("/trash");
      if (destroyed) return;
      items = r.items || [];
      render();
    } catch (e) {
      if (!destroyed) fill(listEl, h("div.card", h("p.err-text", e.message)));
    }
  }

  fill(page,
    h("div.page-head",
      h("div", h("h1", "Trash"), h("p", "Kept for 30 days before permanent removal.")),
      emptyBtn),
    listEl);

  load();
  return () => { destroyed = true; };
}

// ---- Settings Screen
export function renderSettings(mount, { query = {}, onLogout }) {
  let tab = query.tab || "general"; // general | engine | ai | account | storage
  let settingsData = null;
  let keysList = [];
  let sessionsList = [];
  let destroyed = false;

  const page = h("div.page");
  fill(mount, page);
  const navEl = h("nav.settings-nav", { "aria-label": "Settings sections" });
  const paneEl = h("div.stack-v");

  const TABS = [
    { id: "general", label: "Lookups & Theme" },
    { id: "engine", label: "Models & Engine" },
    { id: "ai", label: "AI Access & MCP" },
    { id: "account", label: "Account & Sessions" },
    { id: "storage", label: "Storage & Export" },
  ];

  function renderNav() {
    fill(navEl, TABS.map((t) => h("button" + (tab === t.id ? ".active" : ""), {
      type: "button",
      onclick: () => { tab = t.id; renderNav(); renderPane(); },
    }, t.label)));
  }

  function renderGeneral() {
    const s = settingsData?.settings || state.settings;
    const contactIn = input({
      type: "email",
      value: s.contact || "",
      placeholder: "you@example.com (optional, polite pool for Crossref)",
    });
    const delayIn = input({
      type: "number",
      class: "sm mono",
      value: String(s.regroup_after_s ?? 45),
      style: { width: "90px" },
      onchange: async () => {
        const v = Math.max(5, Number(delayIn.value) || 45);
        try { await updateSettings({ regroup_after_s: v }); toast("Regroup delay updated."); }
        catch (e) { fail(e); }
      },
    });

    fill(paneEl,
      h("div.card.stack-sm",
        h("h2", "Online lookups"),
        h("div.setting-row",
          h("div",
            h("div", { style: { fontWeight: 500 } }, "Look papers up online"),
            h("div.mut", { style: { fontSize: "12.5px" } }, "Sends titles and DOIs to Crossref, OpenAlex and arXiv, never the PDFs.")),
          toggle(!!s.online, async (on) => {
            await updateSettings({ online: on });
            if (settingsData?.settings) settingsData.settings.online = on;
            toast(on ? "Online lookups enabled." : "Online lookups disabled.");
          }, "Online lookups")),
        h("div.setting-row",
          h("div.grow",
            field("Contact email for Crossref polite pool", contactIn, "Sent only in the User-Agent header when online lookups are enabled.")),
          btn("Save", async () => {
            try {
              const val = contactIn.value.trim() || null;
              await updateSettings({ contact: val });
              if (settingsData?.settings) settingsData.settings.contact = val;
              toast("Contact saved.");
            } catch (e) { fail(e); }
          }, "sm", null, { style: { alignSelf: "flex-end" } }))),

      h("div.card.stack-sm",
        h("h2", "Reading & Grouping"),
        h("div.setting-row",
          h("div",
            h("div", { style: { fontWeight: 500 } }, "Local LLM summaries"),
            h("div.mut", { style: { fontSize: "12.5px" } }, "Write one sentence and five short fields for each new paper.")),
          toggle(s.summaries !== false, async (on) => {
            await updateSettings({ summaries: on });
            if (settingsData?.settings) settingsData.settings.summaries = on;
          }, "Summaries")),
        h("div.setting-row",
          h("div",
            h("div", { style: { fontWeight: 500 } }, "OCR for scanned pages"),
            h("div.mut", { style: { fontSize: "12.5px" } }, "Run local Tesseract OCR when a page has no readable text.")),
          toggle(s.ocr !== false, async (on) => {
            await updateSettings({ ocr: on });
            if (settingsData?.settings) settingsData.settings.ocr = on;
          }, "OCR")),
        h("div.setting-row",
          h("div",
            h("div", { style: { fontWeight: 500 } }, "Regroup quiet time (seconds)"),
            h("div.mut", { style: { fontSize: "12.5px" } }, "How long to wait after the last new paper before regrouping topics and map.")),
          delayIn)),

      h("div.card.stack-sm",
        h("h2", "Appearance"),
        h("div.setting-row",
          h("div",
            h("div", { style: { fontWeight: 500 } }, "Theme"),
            h("div.mut", { style: { fontSize: "12.5px" } }, "Follow your system or lock to dark or light.")),
          segmented([
            { value: "system", label: "System" },
            { value: "dark", label: "Dark", icon: "moon" },
            { value: "light", label: "Light", icon: "sun" },
          ], s.theme || "system", async (v) => {
            await updateSettings({ theme: v });
            if (settingsData?.settings) settingsData.settings.theme = v;
          }, "Theme"))));
  }

  function renderEngine() {
    const eng = settingsData?.engine || state.engine;
    if (!eng) {
      fill(paneEl, h("div.card", h("p.mut", "Loading engine state…")));
      return;
    }
    const statusRow = (label, ok, sub, actionEl = null) => h("div.setting-row",
      h("div.row",
        h("span", { class: `status-dot ${ok ? "ok" : "off"}` }),
        h("div",
          h("div", { style: { fontWeight: 500 } }, label),
          h("div.mut.mono", { style: { fontSize: "12px" } }, sub))),
      actionEl);

    const anyDown = !eng.grobid?.ready || !eng.ollama?.ready || !eng.embed?.ready || !eng.llm?.ready;

    fill(paneEl,
      anyDown ? h("div.quiet-note.amber",
        icon("warn", 15),
        h("span", "One or more local engine components are offline. Papers remain readable; queued steps resume automatically once back online.")) : null,
      h("div.card.stack-sm",
        h("div.row-between",
          h("h2", "Local engine"),
          btn("Refresh", () => loadAll(), "xs subtle", "refresh")),
        statusRow("GROBID (headers & references)", !!eng.grobid?.ready,
          eng.grobid?.ready ? `Ready · v${eng.grobid.version || "0.9"}` : "Offline"),
        statusRow("Ollama (local models)", !!eng.ollama?.ready,
          eng.ollama?.ready ? "Ready" : "Offline"),
        statusRow("Embedding model", !!eng.embed?.ready,
          `${eng.embed?.model || "—"}${eng.embed?.loaded_dim ? ` · ${eng.embed.loaded_dim}d` : ""}${eng.embed?.ready ? " · Ready" : " · Not loaded"}`,
          !eng.embed?.ready ? btn("Pull model", async () => {
            try { await post("/engine/pull", { which: "embed" }); toast("Pulling embedding model…"); }
            catch (e) { fail(e); }
          }, "xs primary", "download") : null),
        statusRow("Language model (summaries & Ask)", !!eng.llm?.ready,
          `${eng.llm?.model || "—"}${eng.llm?.ready ? " · Ready" : " · Not loaded"}`,
          !eng.llm?.ready ? btn("Pull model", async () => {
            try { await post("/engine/pull", { which: "llm" }); toast("Pulling language model…"); }
            catch (e) { fail(e); }
          }, "xs primary", "download") : null),
        statusRow("Tesseract OCR", !!eng.ocr, eng.ocr ? "Available" : "Not installed"),
        h("div.setting-row",
          h("div",
            h("div", { style: { fontWeight: 500 } }, "Job queue"),
            h("div.mut.mono", { style: { fontSize: "12px" } }, `${eng.queue?.running || 0} running · ${eng.queue?.waiting || 0} waiting`)),
          btn("Regroup library now", async () => {
            try { await post("/map/regroup", { names: true }); toast("Regrouping started."); }
            catch (e) { fail(e); }
          }, "sm subtle", "refresh"))));
  }

  function renderAiAccess() {
    const origin = window.location.origin;
    const claudeCmd = `claude mcp add --transport http refgrove ${origin}/mcp --header "Authorization: Bearer YOUR_RGK_KEY"`;
    const codexCmd = `codex mcp add refgrove --url ${origin}/mcp --bearer-token-env-var REFGROVE_TOKEN`;

    const openNewKeyDialog = () => {
      const nameIn = input({ placeholder: "e.g. Claude Code on laptop", autofocus: true });
      let scope = "full";
      const scopeSeg = segmented([
        { value: "full", label: "Full" },
        { value: "read", label: "Read-only" },
        { value: "add", label: "Add (gatherer)" },
      ], scope, (v) => { scope = v; }, "Key scope");

      dialog({
        title: "Create API key",
        cls: "sm",
        body: h("div.stack-v",
          field("Name", nameIn),
          field("Scope", scopeSeg, "Read keys can search and Ask; Add keys only upload papers.")),
        actions: [
          { label: "Cancel" },
          {
            label: "Create key", cls: "primary", main: true,
            fn: async (close) => {
              const r = await post("/keys", { name: nameIn.value.trim() || "API key", scope });
              close();
              keysList = [r.key, ...keysList];
              renderPane();
              dialog({
                title: "Copy your new API key",
                subtitle: "Shown once only. Store it safely.",
                cls: "sm",
                body: h("div.stack-sm",
                  h("pre.cmd-pre", r.token),
                  btn("Copy token", () => copyText(r.token, "API key copied."), "primary sm", "copy")),
                actions: [{ label: "Done", main: true }],
              });
              return false;
            },
          },
        ],
      });
    };

    fill(paneEl,
      h("div.card.stack-v",
        h("h2", "Connect AI agents (MCP)"),
        h("p.mut", { style: { fontSize: "13px" } }, "Create an API key below, then run one of these commands to give your coding agent read or full access to Refgrove:"),
        h("div.stack-sm",
          h("div.row-between",
            h("strong", { style: { fontSize: "13px" } }, "Claude Code"),
            btn("Copy", () => copyText(claudeCmd, "Claude Code command copied."), "xs subtle", "copy")),
          h("pre.cmd-pre", claudeCmd)),
        h("div.stack-sm",
          h("div.row-between",
            h("strong", { style: { fontSize: "13px" } }, "Codex"),
            btn("Copy", () => copyText(codexCmd, "Codex command copied."), "xs subtle", "copy")),
          h("pre.cmd-pre", codexCmd))),

      h("div.card.stack-v",
        h("div.row-between",
          h("h2", "API keys"),
          btn("New key", openNewKeyDialog, "sm primary", "plus")),
        keysList.length
          ? h("table.plain-table",
              h("thead", h("tr", h("th", "Name"), h("th", "Scope"), h("th", "Prefix"), h("th", "Last used"), h("th", ""))),
              h("tbody", keysList.map((k) => h("tr",
                h("td", { style: { fontWeight: 500 } }, k.name),
                h("td", h("span.pill.mono", k.scope)),
                h("td.mono.mut", k.prefix),
                h("td.mono.mut", k.last_used_at ? ago(k.last_used_at) : "Never"),
                h("td", { style: { textAlign: "right" } }, btn("Revoke", async () => {
                  const ok = await confirmAction("Revoke API key?", `Revoke “${k.name}”? Agents using it will lose access immediately.`, "Revoke");
                  if (!ok) return;
                  await del(`/keys/${k.id}`);
                  keysList = keysList.filter((x) => x.id !== k.id);
                  toast("API key revoked.");
                  renderPane();
                }, "xs danger"))))))
          : h("p.mut", "No API keys yet.")));
  }

  function renderAccount() {
    const minLen = state.authState?.password_min || 10;
    const nameIn = input({ value: state.user?.name || "", placeholder: "Your name" });
    const curPass = input({ type: "password", placeholder: "Current password", autocomplete: "current-password" });
    const newPass = input({ type: "password", placeholder: `At least ${minLen} characters`, autocomplete: "new-password" });

    fill(paneEl,
      h("div.card.stack-v",
        h("h2", "Profile"),
        h("div.row-between", { style: { alignItems: "flex-end" } },
          h("div.grow", field("Display name", nameIn, state.user?.email || "")),
          btn("Save name", async () => {
            try {
              const r = await patch("/auth/me", { name: nameIn.value.trim() });
              if (r?.user) state.user = r.user;
              toast("Name updated.");
            } catch (e) { fail(e); }
          }, "sm primary"))),

      h("div.card.stack-v",
        h("h2", "Change password"),
        h("form.stack-v", {
          onsubmit: async (e) => {
            e.preventDefault();
            if (newPass.value.length < minLen) {
              toast(`New password must be at least ${minLen} characters.`, { bad: true });
              return;
            }
            try {
              await post("/auth/password", { current: curPass.value, new: newPass.value });
              curPass.value = "";
              newPass.value = "";
              toast("Password changed. Older signed links were invalidated.");
            } catch (err) { fail(err); }
          },
        },
          field("Current password", curPass),
          field("New password", newPass, `At least ${minLen} characters.`),
          h("div", btn("Update password", null, "sm primary", null, { type: "submit" })))),

      h("div.card.stack-v",
        h("div.row-between",
          h("h2", "Active sessions"),
          btn("Sign out everywhere", async () => {
            const ok = await confirmAction("Sign out everywhere?", "Every browser and phone session will be signed out immediately.", "Sign out all");
            if (!ok) return;
            try {
              await post("/auth/logout-all", {});
              onLogout?.();
            } catch (e) { fail(e); }
          }, "xs danger", "out")),
        sessionsList.length
          ? h("table.plain-table",
              h("thead", h("tr", h("th", "Device"), h("th", "Created"), h("th", "Last active"), h("th", ""))),
              h("tbody", sessionsList.map((s) => h("tr",
                h("td", s.name || "Browser", s.current ? h("span.pill.leaf", { style: { marginLeft: "6px" } }, "This device") : null),
                h("td.mono.mut", ago(s.created_at)),
                h("td.mono.mut", ago(s.last_used_at)),
                h("td", { style: { textAlign: "right" } }, !s.current ? btn("Sign out", async () => {
                  await del(`/auth/sessions/${s.id}`);
                  sessionsList = sessionsList.filter((x) => x.id !== s.id);
                  toast("Session revoked.");
                  renderPane();
                }, "xs subtle") : null)))))
          : h("p.mut", "No active sessions.")));
  }

  function renderStorage() {
    const st = settingsData?.storage || state.storage;
    fill(paneEl,
      h("div.card.stack-sm",
        h("h2", "Storage on disk"),
        st ? h("div.stack-sm",
          h("div.setting-row", h("span.mut", "Folder"), h("span.mono", st.folder || "—")),
          h("div.setting-row", h("span.mut", "Papers / Files"), h("span.mono", `${st.papers ?? 0} papers · ${st.files ?? 0} files`)),
          h("div.setting-row", h("span.mut", "PDFs size"), h("span.mono", bytes(st.pdf_bytes))),
          h("div.setting-row", h("span.mut", "Index & covers"), h("span.mono", bytes(st.data_bytes))),
          h("div.setting-row", h("span.mut", "Free disk space"), h("span.mono", bytes(st.free_bytes))))
          : h("p.mut", "Storage info unavailable.")),

      h("div.card.stack-v",
        h("h2", "Export library"),
        h("p.mut", { style: { fontSize: "13px" } }, "Download a zip containing library.json, library.bib, and your Markdown notes."),
        h("div.row-wrap",
          btn("Export metadata & notes (.zip)", () => window.open("/api/v1/export", "_blank"), "sm primary", "download"),
          btn("Export with all PDFs (.zip)", () => window.open("/api/v1/export?pdfs=1", "_blank"), "sm subtle", "download"))));
  }

  function renderPane() {
    if (tab === "general") renderGeneral();
    else if (tab === "engine") renderEngine();
    else if (tab === "ai") renderAiAccess();
    else if (tab === "account") renderAccount();
    else renderStorage();
  }

  async function loadAll() {
    const [setRes, keyRes, sesRes] = await Promise.all([
      get("/settings").catch(() => null),
      get("/keys").catch(() => null),
      get("/auth/sessions").catch(() => null),
    ]);
    if (destroyed) return;
    if (setRes) {
      settingsData = setRes;
      if (setRes.settings) state.settings = { ...state.settings, ...setRes.settings };
      if (setRes.engine) state.engine = setRes.engine;
      if (setRes.storage) state.storage = setRes.storage;
    }
    if (keyRes?.keys) keysList = keyRes.keys;
    if (sesRes?.sessions) sessionsList = sesRes.sessions;
    renderPane();
  }

  fill(page,
    h("div.page-head",
      h("div", h("h1", "Settings"), h("p", `Refgrove ${state.authState?.version || ""}`))),
    h("div.settings-grid", navEl, paneEl));

  renderNav();
  renderPane();
  loadAll();

  const unsubEngine = live.on("engine", (ev) => {
    if (!ev.engine) return;
    state.engine = ev.engine;
    if (settingsData) settingsData.engine = ev.engine;
    if (tab === "engine" && !isTypingFocus()) renderEngine();
  });

  return () => { destroyed = true; unsubEngine(); };
}
