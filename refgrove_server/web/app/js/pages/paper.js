// Paper detail screen: resizable split view with self-hosted PDF viewer on the left
// and structured details, summary, similar papers, links, full references, files, and notes on the right.

import { get, post, patch, del, live } from "../api.js";
import { prefs, allTopics, refreshShellData } from "../state.js";
import {
  h, fill, btn, ibtn, icon, input, select, field, dialog, confirmAction, menu, toast, fail,
  venueYear, bytes, ago, isTypingFocus, READ_STATUSES, STAGE_LABEL,
} from "../ui.js";
import { markdownEl } from "../md.js";
import { createPdfViewer } from "../pdf.js";
import { openCiteDialog } from "../cite.js";

export function renderPaper(mount, { paperId, query = {}, navigate }) {
  let paper = null;
  let activeTab = query.tab || "overview"; // overview | similar | links | references
  let similarData = null;
  let linksData = null;
  let refsData = null;
  let pdfViewer = null;
  let currentPdfUrl = null;
  let noteEditing = false;
  let noteDraft = "";
  let mobilePane = query.page || query.quote ? "pdf" : "details";
  let destroyed = false;

  const pdfPane = h("section.paper-pdf-pane", { "aria-label": "PDF reader" });
  const detailPane = h("aside.paper-detail-pane", { "aria-label": "Paper details" });
  const handle = h("div.split-handle", { role: "separator", "aria-orientation": "vertical", title: "Drag to resize" });

  // Restore split width preference
  const savedPct = Number(prefs.get("paper.detailPct", 45));
  if (savedPct >= 28 && savedPct <= 68) {
    detailPane.style.flexBasis = `${savedPct}%`;
  }

  let draggingSplit = false;
  const onHandleDown = (e) => {
    draggingSplit = true;
    handle.classList.add("active");
    e.preventDefault();
  };
  const onSplitMove = (e) => {
    if (!draggingSplit) return;
    const rect = split.getBoundingClientRect();
    const rightPx = rect.right - e.clientX;
    const pct = Math.max(28, Math.min(68, (rightPx / rect.width) * 100));
    detailPane.style.flexBasis = `${pct.toFixed(1)}%`;
    prefs.set("paper.detailPct", Math.round(pct));
  };
  const onSplitUp = () => {
    if (!draggingSplit) return;
    draggingSplit = false;
    handle.classList.remove("active");
  };
  handle.addEventListener("pointerdown", onHandleDown);
  window.addEventListener("pointermove", onSplitMove);
  window.addEventListener("pointerup", onSplitUp);

  // Mobile switcher (PDF | Details)
  const mobPdfBtn = btn("PDF", () => setMobilePane("pdf"), "sm grow", "file");
  const mobDetBtn = btn("Details", () => setMobilePane("details"), "sm grow", "book");
  const mobileBar = h("div.paper-mobile-tabs", mobPdfBtn, mobDetBtn);

  const split = h("div.paper-split", { dataset: { mobilePane } }, mobileBar, pdfPane, handle, detailPane);
  fill(mount, split);

  function setMobilePane(p) {
    mobilePane = p;
    split.dataset.mobilePane = p;
    mobPdfBtn.classList.toggle("primary", p === "pdf");
    mobDetBtn.classList.toggle("primary", p === "details");
  }
  setMobilePane(mobilePane);

  // Keep detail inner sections modular so editing a note never gets clobbered by SSE!
  const headerSlot = h("div.stack-v");
  const tabsSlot = h("div.detail-tabs");
  const bodySlot = h("div.stack-v");
  fill(detailPane, headerSlot, tabsSlot, bodySlot);

  function openEditMetadataDialog() {
    const titleIn = input({ value: paper.title || "", autofocus: true });
    const authorsIn = input({ value: (paper.authors || []).map((a) => a.name).join(", "), placeholder: "Author One, Author Two" });
    const venueIn = input({ value: paper.venue || "" });
    const yearIn = input({ type: "number", value: paper.year || "", placeholder: "2025" });
    const doiIn = input({ value: paper.doi || "", placeholder: "10.1145/..." });
    const arxivIn = input({ value: paper.arxiv_id || "", placeholder: "2401.12345" });
    let pubVal = paper.published || "unknown";
    const pubSel = select([
      { value: "published", label: "Published" },
      { value: "preprint", label: "Preprint" },
      { value: "unknown", label: "Unknown" },
    ], pubVal, (v) => { pubVal = v; }, { style: { width: "100%" } });

    const topics = allTopics();
    let topicVal = paper.topic?.id ? String(paper.topic.id) : "";
    const topicSel = select(
      [{ value: "", label: "Unassigned" }, ...topics.map((t) => ({ value: String(t.id), label: `${t.field_name} › ${t.name}` }))],
      topicVal,
      (v) => { topicVal = v; },
      { style: { width: "100%" } },
    );

    dialog({
      title: "Edit details",
      body: h("div.stack-v",
        field("Title", titleIn),
        field("Authors (comma-separated)", authorsIn),
        h("div.row",
          h("div.grow", field("Venue", venueIn)),
          h("div", { style: { width: "110px" } }, field("Year", yearIn))),
        h("div.row",
          h("div.grow", field("DOI", doiIn)),
          h("div.grow", field("arXiv ID", arxivIn))),
        h("div.row",
          h("div.grow", field("Publication", pubSel)),
          h("div.grow", field("Topic", topicSel)))),
      actions: [
        { label: "Cancel" },
        {
          label: "Save", cls: "primary", main: true,
          fn: async () => {
            const body = {
              title: titleIn.value.trim() || paper.title,
              authors: authorsIn.value.split(",").map((s) => s.trim()).filter(Boolean),
              venue: venueIn.value.trim() || null,
              year: yearIn.value ? Number(yearIn.value) : null,
              doi: doiIn.value.trim() || null,
              arxiv_id: arxivIn.value.trim() || null,
              published: pubVal,
            };
            if (topicVal) body.topic_id = Number(topicVal);
            const r = await patch(`/papers/${paper.id}`, body);
            paper = { ...paper, ...r.paper };
            toast("Saved.");
            renderHeader();
            renderTabBody();
          },
        },
      ],
    });
  }

  function openMergePaperDialog() {
    const qIn = input({ placeholder: "Search another paper to merge into this one…", autofocus: true });
    const resEl = h("div.stack-sm");
    let chosen = null;

    const search = async () => {
      const q = qIn.value.trim();
      if (!q) { fill(resEl); return; }
      try {
        const r = await get(`/papers?q=${encodeURIComponent(q)}&limit=8`);
        const list = (r.papers || []).filter((p) => p.id !== paper.id);
        fill(resEl, list.length
          ? list.map((p) => h("button.map-list-row", {
              type: "button",
              style: { borderColor: chosen?.id === p.id ? "var(--blossom)" : "" },
              onclick: () => { chosen = p; search(); },
            }, h("strong", p.title), h("span.mut", { style: { fontSize: "12px" } }, [p.authors_short, venueYear(p)].filter(Boolean).join(" · "))))
          : h("div.mut", "No matching papers."));
      } catch { /* ignore */ }
    };
    qIn.addEventListener("input", () => search());

    dialog({
      title: "Merge another paper into this one",
      subtitle: "Combines files and metadata into a single work (undoable in Activity).",
      body: h("div.stack-v", qIn, resEl),
      actions: [
        { label: "Cancel" },
        {
          label: "Merge", cls: "primary", main: true,
          fn: async () => {
            if (!chosen) { toast("Pick a paper to merge first.", { bad: true }); return false; }
            const r = await post(`/papers/${paper.id}/merge`, { other_id: chosen.id });
            paper = { ...paper, ...r.paper };
            toast("Papers merged.");
            loadPaper();
          },
        },
      ],
    });
  }

  function openFixRefMatchDialog(ref) {
    const qIn = input({ placeholder: "Search your library for this reference…", value: (ref.title || "").slice(0, 60), autofocus: true });
    const resEl = h("div.stack-sm");
    let chosenId = ref.paper_id || null;

    const run = async () => {
      const q = qIn.value.trim();
      if (!q) { fill(resEl); return; }
      try {
        const r = await get(`/papers?q=${encodeURIComponent(q)}&limit=8`);
        fill(resEl, (r.papers || []).map((p) => h("button.map-list-row", {
          type: "button",
          style: { borderColor: chosenId === p.id ? "var(--blossom)" : "" },
          onclick: () => { chosenId = p.id; run(); },
        }, h("strong", p.title), h("span.mut", { style: { fontSize: "12px" } }, [p.authors_short, venueYear(p)].filter(Boolean).join(" · ")))));
      } catch { /* ignore */ }
    };
    qIn.addEventListener("input", run);
    run();

    dialog({
      title: `Match reference [${ref.n}]`,
      body: h("div.stack-v",
        h("p.mut", { style: { fontSize: "12.5px" } }, ref.title || ref.raw),
        qIn, resEl),
      actions: [
        ref.paper_id ? {
          label: "Unlink", cls: "danger",
          fn: async () => {
            await patch(`/papers/${paper.id}/references/${ref.n}`, { paper_id: null });
            toast("Reference unlinked.");
            loadRefs();
          },
        } : null,
        { label: "Cancel" },
        {
          label: "Save match", cls: "primary", main: true,
          fn: async () => {
            if (!chosenId) return false;
            await patch(`/papers/${paper.id}/references/${ref.n}`, { paper_id: chosenId });
            toast("Reference matched.");
            loadRefs();
          },
        },
      ].filter(Boolean),
    });
  }

  function renderHeader() {
    if (!paper) return;
    document.title = `${paper.title} · Refgrove`;

    const rerunBtn = ibtn("refresh", "Re-run processing step", (e) => {
      const steps = [
        { label: "Re-read PDF", fn: () => rerunStep("read") },
        { label: "Re-extract title & references", fn: () => rerunStep("header") },
        { label: "Look up online again", fn: () => rerunStep("lookup") },
        { label: "Re-embed", fn: () => rerunStep("embed") },
        { label: "Re-summarise", fn: () => rerunStep("summary") },
        "-",
        { label: "Run all steps", fn: () => rerunStep("all") },
      ];
      menu(e.currentTarget, steps, { align: "right" });
    }, "sm");

    const moreBtn = ibtn("more", "More actions", (e) => {
      menu(e.currentTarget, [
        { label: "Edit details", icon: "edit", fn: openEditMetadataDialog },
        { label: "Find on Map", icon: "map", fn: () => navigate(`/?paper=${paper.id}`) },
        { label: "Papers between…", icon: "route", fn: () => navigate(`/?between=${paper.id}`) },
        { label: "Ask this paper", icon: "ask", fn: () => navigate(`/ask?paper=${paper.id}`) },
        { label: "Merge another paper into this", icon: "merge", fn: openMergePaperDialog },
        "-",
        {
          label: "Move to Trash", icon: "trash", cls: "danger",
          fn: async () => {
            const ok = await confirmAction("Move paper to trash?", `Move “${paper.title}” to Trash? You can restore it within 30 days.`, "Move to trash");
            if (!ok) return;
            await del(`/papers/${paper.id}`);
            toast("Moved to trash.");
            refreshShellData();
            navigate("/papers");
          },
        },
      ], { align: "right" });
    }, "sm");

    const statusSel = select(READ_STATUSES, paper.status || "none", async (val) => {
      try {
        const r = await patch(`/papers/${paper.id}`, { status: val });
        paper = { ...paper, ...r.paper };
      } catch (e) { fail(e); }
    }, { class: "sm", "aria-label": "Reading status" });

    const starBtn = ibtn(paper.starred ? "starFill" : "star", paper.starred ? "Unstar" : "Star", async () => {
      const next = !paper.starred;
      paper.starred = next;
      renderHeader();
      try { await patch(`/papers/${paper.id}`, { starred: next }); }
      catch (e) { paper.starred = !next; renderHeader(); fail(e); }
    }, "sm" + (paper.starred ? " starred" : ""));

    const mineBtn = btn(paper.mine ? "Yours" : "Mark yours", async () => {
      const next = !paper.mine;
      try {
        const r = await patch(`/papers/${paper.id}`, { mine: next });
        paper = { ...paper, ...r.paper };
        renderHeader();
      } catch (e) { fail(e); }
    }, "xs" + (paper.mine ? " active" : " subtle"));

    // Check title banner when needs_check is true
    const checkBanner = paper.needs_check ? h("div.quiet-note.amber",
      icon("warn", 16),
      h("div.stack-sm.grow",
        h("div", h("strong", "Check the title"), h("span.mut", ` (from ${paper.title_source || "file"}, ${Math.round((paper.title_confidence || 0) * 100)}% confidence)`)),
        paper.title_options?.length ? h("div.row-wrap",
          ...paper.title_options.map((opt) => btn(opt.length > 56 ? opt.slice(0, 55) + "…" : opt, async () => {
            try {
              const r = await patch(`/papers/${paper.id}`, { title: opt });
              paper = { ...paper, ...r.paper, needs_check: false };
              toast("Title updated.");
              renderHeader();
            } catch (e) { fail(e); }
          }, "xs subtle"))) : null,
        h("div.row-wrap",
          btn("Keep this title", async () => {
            try {
              const r = await patch(`/papers/${paper.id}`, { title: paper.title });
              paper = { ...paper, ...r.paper, needs_check: false };
              renderHeader();
            } catch (e) { fail(e); }
          }, "xs primary"),
          btn("Edit title", openEditMetadataDialog, "xs ghost")))) : null;

    // Processing / Failed banner
    const stageBanner = (paper.stage && paper.stage !== "ready") ? h("div", {
      class: paper.stage === "failed" ? "quiet-note coral" : "quiet-note",
    },
      icon(paper.stage === "failed" ? "warn" : "clock", 15),
      h("div.grow",
        h("strong", STAGE_LABEL[paper.stage] || paper.stage),
        paper.problem ? h("div", { style: { fontSize: "12.5px", marginTop: "2px" } }, paper.problem) : null),
      paper.stage === "failed" ? btn("Retry", () => rerunStep("all"), "xs primary") : null) : null;

    // Published version notice for preprints
    const pubNotice = paper.published_version ? h("div.quiet-note",
      icon("check", 15),
      h("div.grow",
        "Published version known: ",
        h("strong", paper.published_version.venue || paper.published_version.title),
        paper.published_version.year ? ` (${paper.published_version.year})` : ""),
      paper.published_version.url ? h("a.btn.xs.subtle", { href: paper.published_version.url, target: "_blank", rel: "noopener noreferrer" }, "Open") : null) : null;

    fill(headerSlot,
      h("div.row-between",
        h("div.row-wrap",
          paper.topic ? h("button.pill.btn-pill", {
            type: "button",
            onclick: () => navigate(`/topics/${paper.topic.id}`),
          }, h("span.swatch", { style: { background: paper.field?.color || paper.topic.color || "#FF9DB0" } }), paper.topic.name) : null,
          paper.published === "preprint" ? h("span.pill.amber", "Preprint") : null,
          paper.published === "published" ? h("span.pill.leaf", "Published") : null,
          paper.kind ? h("span.pill", paper.kind) : null),
        h("div.row", starBtn, rerunBtn, moreBtn)),
      h("h1.paper-detail-title", paper.title),
      h("div.mut", { style: { fontSize: "13px" } },
        (paper.authors?.length ? paper.authors.map((a) => a.name).join(", ") : paper.authors_short) || "Unknown authors"),
      h("div.row-wrap", { style: { fontSize: "12.5px" } },
        venueYear(paper) ? h("span.mono", venueYear(paper)) : h("span.mut", "Year unknown"),
        paper.pages ? h("span.mut.mono", `· ${paper.pages} pp`) : null,
        paper.world_citations !== null && paper.world_citations !== undefined
          ? h("span.mut.mono", `· ${paper.world_citations.toLocaleString()} citations`) : null),
      h("div.row-wrap",
        statusSel,
        mineBtn,
        btn("Cite", () => openCiteDialog({ ids: [paper.id], title: "Cite paper" }), "xs subtle", "quote"),
        btn("Ask", () => navigate(`/ask?paper=${paper.id}`), "xs subtle", "ask"),
        btn("Map", () => navigate(`/?paper=${paper.id}`), "xs ghost", "map")),
      stageBanner,
      checkBanner,
      pubNotice,
      paper.links?.length ? h("div.row-wrap", paper.links.map((lk) =>
        h("a.pill.btn-pill", { href: lk.url, target: "_blank", rel: "noopener noreferrer" },
          icon("ext", 11), lk.label || lk.kind))) : null);
  }

  async function rerunStep(step) {
    try {
      await post(`/papers/${paper.id}/again`, { step });
      toast(`Queued ${step} step.`);
    } catch (e) { fail(e); }
  }

  function renderTabs() {
    const tabs = [
      { id: "overview", label: "Overview" },
      { id: "similar", label: "Similar" },
      { id: "links", label: `Links (${(paper?.cites || 0) + (paper?.cited_by || 0)})` },
      { id: "references", label: `References (${paper?.references || 0})` },
    ];
    fill(tabsSlot, tabs.map((t) => h("button.detail-tab" + (activeTab === t.id ? ".active" : ""), {
      type: "button",
      onclick: () => {
        activeTab = t.id;
        renderTabs();
        renderTabBody();
      },
    }, t.label)));
  }

  function renderOverview() {
    const summaryFields = [
      ["Problem", paper.summary?.problem],
      ["Approach", paper.summary?.approach],
      ["Data", paper.summary?.data],
      ["Findings", paper.summary?.findings],
      ["Limits", paper.summary?.limits],
    ].filter(([, v]) => v);

    // Tags editor
    const tagIn = input({
      class: "sm",
      placeholder: "Add tag…",
      style: { width: "130px" },
      onkeydown: async (e) => {
        if (e.key !== "Enter") return;
        e.preventDefault();
        const t = tagIn.value.trim().replace(/^#/, "");
        if (!t) return;
        const next = [...new Set([...(paper.tags || []), t])];
        try {
          const r = await patch(`/papers/${paper.id}`, { tags: next });
          paper = { ...paper, ...r.paper };
          tagIn.value = "";
          renderTabBody();
        } catch (err) { fail(err); }
      },
    });

    // Note block (keeps focus intact while editing)
    let noteBlock;
    if (noteEditing) {
      const ta = h("textarea.in", {
        value: noteDraft,
        rows: 6,
        placeholder: "Write notes in Markdown…",
        oninput: () => { noteDraft = ta.value; },
      });
      noteBlock = h("div.stack-sm",
        h("div.row-between",
          h("h3", "Notes"),
          h("div.row",
            btn("Cancel", () => { noteEditing = false; renderTabBody(); }, "xs ghost"),
            btn("Save note", async () => {
              try {
                const r = await patch(`/papers/${paper.id}`, { note: noteDraft });
                paper = { ...paper, ...r.paper };
                noteEditing = false;
                toast("Note saved.");
                renderTabBody();
              } catch (e) { fail(e); }
            }, "xs primary"))),
        ta);
    } else {
      noteBlock = h("div.stack-sm",
        h("div.row-between",
          h("h3", "Notes"),
          btn(paper.note ? "Edit" : "Add note", () => {
            noteDraft = paper.note || "";
            noteEditing = true;
            renderTabBody();
          }, "xs subtle", "edit")),
        paper.note
          ? h("div.card-tight", markdownEl(paper.note))
          : h("p.mut", { style: { fontSize: "13px" } }, "No notes yet."));
    }

    // Files & origins
    const filesBlock = paper.files?.length ? h("div.stack-sm",
      h("h3", `Files (${paper.files.length})`),
      ...paper.files.map((f) => h("div.card-tight.stack-sm",
        h("div.row-between",
          h("div.grow", { style: { minWidth: 0 } },
            h("div.truncate", { style: { fontWeight: 500, fontSize: "13px" } }, f.name),
            h("div.mut.mono", { style: { fontSize: "11.5px" } }, `${bytes(f.bytes)} · ${f.pages || 0} pp`)),
          h("div.row",
            f.main ? h("span.pill.leaf", "Main") : btn("Set main", async () => {
              try { await post(`/papers/${paper.id}/main-file`, { file_id: f.id }); toast("Main file updated."); loadPaper(); }
              catch (e) { fail(e); }
            }, "xs subtle"),
            f.pdf_url ? btn("View", () => {
              currentPdfUrl = f.pdf_url;
              pdfViewer?.load(f.pdf_url, { page: 1 });
              setMobilePane("pdf");
            }, "xs ghost") : null,
            paper.files.length > 1 ? btn("Split", async () => {
              try {
                const r = await post(`/papers/${paper.id}/split`, { file_id: f.id });
                toast("File split into its own paper.");
                if (r?.paper?.id) navigate(`/paper/${r.paper.id}`);
                else loadPaper();
              } catch (e) { fail(e); }
            }, "xs ghost") : null)),
        f.found?.length ? h("div.mut.mono", { style: { fontSize: "11.5px" } },
          f.found.map((o) => `Found at ${o.computer}: ${o.path}`).join(" · ")) : null))) : null;

    // Sections jump list
    const sectionsBlock = paper.sections?.length ? h("div.stack-sm",
      h("h3", "Sections"),
      h("div.row-wrap", paper.sections.map((s) => h("button.pill.btn-pill", {
        type: "button",
        onclick: () => { if (s.page) { pdfViewer?.goToPage(s.page, true); setMobilePane("pdf"); } },
      }, s.title, s.page ? h("span.mono.mut", `p.${s.page}`) : null)))) : null;

    fill(bodySlot,
      paper.tldr ? h("div.card-tight",
        h("div.mut", { style: { fontSize: "11px", fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.05em", marginBottom: "4px" } }, "In one sentence"),
        h("p", { style: { fontSize: "14px", lineHeight: "1.55" } }, paper.tldr)) : null,
      summaryFields.length ? h("div.stack-sm",
        h("div.row-between",
          h("h3", "Summary"),
          paper.summary_model ? h("span.mut.mono", { style: { fontSize: "11px" } }, paper.summary_model) : null),
        h("dl.summary-grid", summaryFields.map(([k, v]) =>
          h("div.summary-item", h("dt", k), h("dd", v))))) : null,
      paper.abstract ? h("details", { open: !summaryFields.length },
        h("summary", { style: { cursor: "pointer", fontWeight: 600, fontSize: "13.5px", marginBottom: "6px" } }, "Abstract"),
        h("p.mut", { style: { fontSize: "13.5px", lineHeight: "1.6" } }, paper.abstract)) : null,
      h("div.stack-sm",
        h("h3", "Tags"),
        h("div.row-wrap",
          ...(paper.tags || []).map((t) => h("span.pill",
            `#${t}`,
            h("button", {
              type: "button",
              "aria-label": `Remove tag ${t}`,
              style: { marginLeft: "2px", color: "var(--muted)" },
              onclick: async () => {
                const next = (paper.tags || []).filter((x) => x !== t);
                try {
                  const r = await patch(`/papers/${paper.id}`, { tags: next });
                  paper = { ...paper, ...r.paper };
                  renderTabBody();
                } catch (e) { fail(e); }
              },
            }, "×"))),
          tagIn)),
      noteBlock,
      sectionsBlock,
      filesBlock,
      h("div.mut.mono", { style: { fontSize: "11.5px", paddingTop: "8px", borderTop: "1px solid var(--line)" } },
        `Added ${ago(paper.added_at)} · ${paper.words ? `${paper.words.toLocaleString()} words · ` : ""}${bytes(paper.bytes)}`));
  }

  async function loadSimilar() {
    fill(bodySlot, h("div.mut", "Finding similar papers…"));
    try {
      const r = await get(`/papers/${paperId}/similar?limit=12`);
      if (destroyed) return;
      similarData = r.near || [];
      if (activeTab === "similar") renderSimilar();
    } catch (e) {
      if (!destroyed && activeTab === "similar") fill(bodySlot, h("div.err-text", e.message));
    }
  }

  function renderSimilar() {
    if (!similarData) { loadSimilar(); return; }
    if (!similarData.length) {
      fill(bodySlot, h("p.mut", "No similar papers found yet."));
      return;
    }
    fill(bodySlot, similarData.map((n) => h("button.map-list-row", {
      type: "button",
      onclick: () => navigate(`/paper/${n.paper.id}`),
    },
      h("div.row-between",
        h("span.grow", { style: { fontWeight: 600, fontSize: "13.5px" } }, n.paper.title),
        h("span.pill.blossom.mono", `${Math.round((n.score || 0) * 100)}%`)),
      h("div.mut", { style: { fontSize: "12px" } }, [n.paper.authors_short, venueYear(n.paper)].filter(Boolean).join(" · ")),
      (n.why || n.shared_references || n.linked) ? h("div.row-wrap.mt-xs",
        n.linked === "cites" ? h("span.pill.leaf", "Cites") : null,
        n.linked === "cited_by" ? h("span.pill.blossom", "Cited by") : null,
        n.shared_references ? h("span.pill.mono", `${n.shared_references} shared refs`) : null,
        n.why ? h("span.mut", { style: { fontSize: "12px" } }, n.why) : null) : null)));
  }

  async function loadLinks() {
    fill(bodySlot, h("div.mut", "Loading citation links…"));
    try {
      const r = await get(`/papers/${paperId}/links`);
      if (destroyed) return;
      linksData = r;
      if (activeTab === "links") renderLinks();
    } catch (e) {
      if (!destroyed && activeTab === "links") fill(bodySlot, h("div.err-text", e.message));
    }
  }

  function renderLinks() {
    if (!linksData) { loadLinks(); return; }
    const renderGroup = (title, list, cls) => h("div.stack-sm",
      h("div.row", h("h3", title), h("span", { class: `pill ${cls} mono` }, String(list.length))),
      list.length
        ? list.map((p) => h("button.map-list-row", {
            type: "button",
            onclick: () => navigate(`/paper/${p.id}`),
          },
            h("div", { style: { fontWeight: 500, fontSize: "13.5px" } }, p.title),
            h("div.mut", { style: { fontSize: "12px" } }, [p.authors_short, venueYear(p)].filter(Boolean).join(" · "))))
        : h("p.mut", { style: { fontSize: "13px" } }, "None in your library."));

    fill(bodySlot,
      renderGroup("Cites", linksData.cites || [], "leaf"),
      renderGroup("Cited by", linksData.cited_by || [], "blossom"));
  }

  async function loadRefs() {
    fill(bodySlot, h("div.mut", "Loading references…"));
    try {
      const r = await get(`/papers/${paperId}/references`);
      if (destroyed) return;
      refsData = r;
      if (activeTab === "references") renderRefs();
    } catch (e) {
      if (!destroyed && activeTab === "references") fill(bodySlot, h("div.err-text", e.message));
    }
  }

  function renderRefs() {
    if (!refsData) { loadRefs(); return; }
    const list = refsData.references || [];
    if (!list.length) {
      fill(bodySlot, h("p.mut", "No references extracted for this paper."));
      return;
    }
    fill(bodySlot,
      h("div.mut.mono", { style: { fontSize: "12px" } }, `${refsData.in_library || 0} of ${refsData.total || list.length} in your library`),
      ...list.map((ref) => {
        const inLib = !!ref.paper_id;
        const fallbackSearch = `https://scholar.google.com/scholar?q=${encodeURIComponent(ref.title || ref.raw || "")}`;
        const href = inLib ? `#/paper/${ref.paper_id}` : (ref.url || (ref.doi ? `https://doi.org/${ref.doi}` : ref.arxiv_id ? `https://arxiv.org/abs/${ref.arxiv_id}` : fallbackSearch));

        const titleEl = inLib
          ? h("a.link", { href, onclick: (e) => { e.preventDefault(); navigate(`/paper/${ref.paper_id}`); } }, ref.title || ref.raw)
          : h("a.link", { href, target: "_blank", rel: "noopener noreferrer" }, ref.title || ref.raw);

        return h("div.ref-item" + (inLib ? ".in-lib" : ""),
          h("span.ref-n", `[${ref.n}]`),
          h("div.grow", { style: { minWidth: 0 } },
            h("div", { style: { fontWeight: inLib ? 600 : 500, lineHeight: "1.4" } }, titleEl),
            (ref.authors_short || ref.year || ref.venue) ? h("div.mut", { style: { fontSize: "12px", marginTop: "2px" } },
              [ref.authors_short, venueYear(ref)].filter(Boolean).join(" · ")) : null,
            h("div.row-wrap.mt-xs",
              inLib ? h("span.pill.leaf", "In library") : null,
              ref.preprint ? h("span.pill.amber", "Preprint") : null,
              ref.pages_cited?.length ? ref.pages_cited.slice(0, 4).map((pg) => h("button.pill.btn-pill.mono", {
                type: "button",
                onclick: () => { pdfViewer?.goToPage(pg, true); setMobilePane("pdf"); },
              }, `p.${pg}`)) : null,
              (!inLib && ref.missing_key) ? btn("Get it", async () => {
                try {
                  await post(`/missing/${encodeURIComponent(ref.missing_key)}/get`, {});
                  toast("Downloading open copy…");
                } catch (e) {
                  if (e.status === 409 && e.code === "not_open") {
                    toast("No open PDF available.", { bad: true, action: (e.data?.url || ref.url) ? { label: "Open", fn: () => window.open(e.data?.url || ref.url, "_blank") } : null });
                  } else fail(e);
                }
              }, "xs subtle", "download") : null,
              btn(inLib ? "Fix match" : "Match", () => openFixRefMatchDialog(ref), "xs ghost"))));
      }));
  }

  function renderTabBody() {
    if (!paper) return;
    if (activeTab === "overview") renderOverview();
    else if (activeTab === "similar") renderSimilar();
    else if (activeTab === "links") renderLinks();
    else if (activeTab === "references") renderRefs();
  }

  async function loadPaper() {
    try {
      const r = await get(`/papers/${paperId}`);
      if (destroyed) return;
      paper = r.paper;
      renderHeader();
      renderTabs();
      if (!noteEditing) renderTabBody();

      const targetUrl = paper.pdf_url || paper.files?.find((f) => f.main)?.pdf_url || paper.files?.[0]?.pdf_url || null;
      if (!pdfViewer) {
        currentPdfUrl = targetUrl;
        pdfViewer = createPdfViewer(pdfPane, {
          url: targetUrl,
          storageKey: `paper.page.${paperId}`,
          initialPage: query.page ? Number(query.page) : null,
          initialQuote: query.quote || null,
          sections: paper.sections || [],
        });
      } else if (targetUrl && targetUrl !== currentPdfUrl) {
        currentPdfUrl = targetUrl;
        pdfViewer.load(targetUrl, { page: query.page ? Number(query.page) : null, quote: query.quote || null });
      }
    } catch (e) {
      if (destroyed) return;
      fill(headerSlot, h("div.card.stack-v",
        h("h2", "Paper unavailable"),
        h("p.err-text", e.message),
        btn("Back to Papers", () => navigate("/papers"), "sm")));
    }
  }

  const unsubPaper = live.on("paper", (ev) => {
    if (ev.paper?.id !== paperId) return;
    paper = { ...paper, ...ev.paper };
    renderHeader();
    renderTabs();
    // Preserve active note editor focus & content on live updates!
    if (!noteEditing && !isTypingFocus(document.activeElement)) {
      renderTabBody();
    }
  });

  loadPaper();

  return () => {
    destroyed = true;
    unsubPaper();
    handle.removeEventListener("pointerdown", onHandleDown);
    window.removeEventListener("pointermove", onSplitMove);
    window.removeEventListener("pointerup", onSplitUp);
    pdfViewer?.destroy();
  };
}
