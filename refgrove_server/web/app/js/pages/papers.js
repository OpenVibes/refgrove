// Papers list: Words / Meaning / In-text search, facets & filters, sorting, Shift+click multi-select, batch bar, cursor paging.

import { get, post, patch, qs, live } from "../api.js";
import { state, allTopics, refreshShellData } from "../state.js";
import {
  h, fill, btn, ibtn, icon, input, select, segmented, dialog, confirmAction, toast, fail,
  debounce, plural, paperThumb, venueYear, isTypingFocus, READ_STATUSES, STATUS_LABEL, STAGE_LABEL,
} from "../ui.js";
import { openCiteDialog } from "../cite.js";

function renderMarkedSnippet(hit) {
  const text = hit.text || "";
  const marks = (hit.marks || []).slice().sort((a, b) => a[0] - b[0]);
  if (!marks.length) return [text];
  const out = [];
  let pos = 0;
  for (const [s, e] of marks) {
    const start = Math.max(pos, s);
    const end = Math.max(start, Math.min(text.length, e));
    if (start > pos) out.push(text.slice(pos, start));
    if (end > start) out.push(h("mark", text.slice(start, end)));
    pos = end;
  }
  if (pos < text.length) out.push(text.slice(pos));
  return out;
}

export function renderPapers(mount, { navigate, query = {}, onAdd }) {
  let filters = {
    q: query.q || "",
    mode: query.mode || "words",
    field: query.field || "",
    topic: query.topic || "",
    year_from: query.year_from || "",
    year_to: query.year_to || "",
    status: query.status || "",
    tag: query.tag || "",
    published: query.published || "",
    mine: query.mine === "1",
    starred: query.starred === "1",
    needs_check: query.needs_check === "1",
    stage: query.stage || "",
    sort: query.sort || "added",
  };

  let papers = [];
  let total = 0;
  let nextCursor = null;
  let facets = {};
  let selected = new Set();
  let lastClickedIdx = -1;
  let loading = false;
  let reqSeq = 0;
  let destroyed = false;

  const page = h("div.page");
  fill(mount, page);
  const headMeta = h("p", "Loading papers…");
  const listWrap = h("div.paper-list");
  const footWrap = h("div.mt-md");
  const batchWrap = h("div");
  const togglesWrap = h("div.filter-toggles");

  // Search input kept stable in DOM so SSE never disrupts typing focus!
  const searchIn = input({
    value: filters.q,
    placeholder: "Search papers… (press /)",
    "aria-label": "Search papers",
    class: "sm",
    oninput: debounce(() => {
      filters.q = searchIn.value.trim();
      load(true);
    }, 220),
    onkeydown: (e) => {
      if (e.key === "Escape") { searchIn.blur(); }
      if (e.key === "Enter") { filters.q = searchIn.value.trim(); load(true); }
    },
  });

  const modeSeg = segmented([
    { value: "words", label: "Words" },
    { value: "meaning", label: "Meaning" },
    { value: "text", label: "In text" },
  ], filters.mode, (v) => {
    filters.mode = v;
    if (filters.q) load(true);
  }, "Search mode");

  const fieldSel = select(
    [{ value: "", label: "All fields" }, ...(state.fields || []).map((f) => ({ value: String(f.id), label: f.name }))],
    filters.field,
    (v) => { filters.field = v; filters.topic = ""; refreshTopicSelect(); load(true); },
    { class: "sm", "aria-label": "Filter by field" },
  );

  const topicSel = h("select.in.sel.sm", {
    "aria-label": "Filter by topic",
    onchange: (e) => { filters.topic = e.target.value; load(true); },
  });

  function refreshTopicSelect() {
    const topics = allTopics().filter((t) => !filters.field || String(t.field_id) === String(filters.field));
    fill(topicSel,
      h("option", { value: "", selected: !filters.topic }, "All topics"),
      ...topics.map((t) => h("option", { value: String(t.id), selected: String(t.id) === String(filters.topic) }, t.name)));
  }
  refreshTopicSelect();

  const statusSel = select(
    [{ value: "", label: "Any status" }, ...READ_STATUSES.filter((s) => s.value !== "none")],
    filters.status,
    (v) => { filters.status = v; load(true); },
    { class: "sm", "aria-label": "Filter by reading status" },
  );

  const pubSel = select([
    { value: "", label: "Any publication" },
    { value: "published", label: "Published" },
    { value: "preprint", label: "Preprint" },
    { value: "unknown", label: "Unknown" },
  ], filters.published, (v) => { filters.published = v; load(true); }, { class: "sm", "aria-label": "Filter by published status" });

  const tagSel = h("select.in.sel.sm", {
    "aria-label": "Filter by tag",
    onchange: (e) => { filters.tag = e.target.value; load(true); },
  }, h("option", { value: "" }, "All tags"));

  const yearFromIn = input({
    class: "sm mono",
    type: "number",
    placeholder: "From yr",
    value: filters.year_from,
    style: { width: "86px" },
    onchange: () => { filters.year_from = yearFromIn.value.trim(); load(true); },
  });
  const yearToIn = input({
    class: "sm mono",
    type: "number",
    placeholder: "To yr",
    value: filters.year_to,
    style: { width: "86px" },
    onchange: () => { filters.year_to = yearToIn.value.trim(); load(true); },
  });

  const sortSel = select([
    { value: "added", label: "Sort: Added" },
    { value: "year", label: "Sort: Year" },
    { value: "cited", label: "Sort: Most cited" },
    { value: "title", label: "Sort: Title" },
    { value: "relevance", label: "Sort: Relevance" },
    { value: "read", label: "Sort: Status" },
  ], filters.sort, (v) => { filters.sort = v; load(true); }, { class: "sm", "aria-label": "Sort papers" });

  function renderFilterToggles() {
    const mkChip = (label, active, count, onclick) => h("button.btn.xs" + (active ? ".active" : ".subtle"), {
      type: "button",
      onclick,
    }, label, count !== undefined ? h("span.mono.mut", String(count)) : null);

    const hasAny = filters.q || filters.field || filters.topic || filters.status || filters.tag ||
      filters.published || filters.year_from || filters.year_to || filters.mine || filters.starred ||
      filters.needs_check || filters.stage;

    fill(togglesWrap,
      mkChip("Starred", filters.starred, facets.starred, () => { filters.starred = !filters.starred; load(true); }),
      mkChip("Yours", filters.mine, facets.mine, () => { filters.mine = !filters.mine; load(true); }),
      mkChip("Check title", filters.needs_check, facets.needs_check, () => { filters.needs_check = !filters.needs_check; load(true); }),
      (facets.failed > 0 || filters.stage === "failed")
        ? mkChip("Failed", filters.stage === "failed", facets.failed, () => {
            filters.stage = filters.stage === "failed" ? "" : "failed";
            load(true);
          })
        : null,
      hasAny ? btn("Reset", () => {
        filters = { q: "", mode: "words", field: "", topic: "", year_from: "", year_to: "", status: "", tag: "", published: "", mine: false, starred: false, needs_check: false, stage: "", sort: "added" };
        searchIn.value = "";
        fieldSel.value = "";
        refreshTopicSelect();
        statusSel.value = "";
        pubSel.value = "";
        tagSel.value = "";
        yearFromIn.value = "";
        yearToIn.value = "";
        sortSel.value = "added";
        load(true);
      }, "xs ghost") : null);
  }

  // On a phone the selects wait behind a button
  const filterFields = h("div.filter-fields", fieldSel, topicSel, statusSel, pubSel, tagSel, yearFromIn, yearToIn, sortSel);
  const filtersBtn = btn("Filters", () => {
    const open = filterFields.classList.toggle("open");
    filtersBtn.classList.toggle("active", open);
    filtersBtn.setAttribute("aria-expanded", String(open));
  }, "sm filters-btn");

  function renderBatchBar() {
    if (!selected.size) { fill(batchWrap); return; }
    const ids = [...selected];
    fill(batchWrap, h("div.batch-bar",
      h("strong.mono", `${ids.length} selected`),
      btn("Cite", () => openCiteDialog({ ids, title: `Cite ${plural(ids.length, "paper")}` }), "sm primary", "quote"),
      btn("Tag", () => {
        const tagIn = input({ placeholder: "tag-name", autofocus: true });
        dialog({
          title: `Tag ${plural(ids.length, "paper")}`,
          cls: "sm",
          body: field("Add tag", tagIn),
          actions: [
            { label: "Cancel" },
            {
              label: "Add tag", cls: "primary", main: true,
              fn: async () => {
                const t = tagIn.value.trim();
                if (!t) return false;
                await post("/papers/batch", { ids, set: { add_tags: [t] } });
                toast(`Added tag “${t}”.`);
                load(true);
              },
            },
          ],
        });
      }, "sm", "tag"),
      btn("Move topic", () => {
        const topics = allTopics();
        if (!topics.length) return;
        let tid = String(topics[0].id);
        const sel = select(topics.map((t) => ({ value: String(t.id), label: `${t.field_name} › ${t.name}` })), tid, (v) => { tid = v; }, { style: { width: "100%" } });
        dialog({
          title: `Move ${plural(ids.length, "paper")}`,
          cls: "sm",
          body: field("Topic", sel),
          actions: [
            { label: "Cancel" },
            {
              label: "Move", cls: "primary", main: true,
              fn: async () => {
                await post("/papers/batch", { ids, set: { topic_id: Number(tid) } });
                toast("Papers moved.");
                load(true);
              },
            },
          ],
        });
      }, "sm", "topics"),
      btn("Status", () => {
        let st = "read";
        const sel = select(READ_STATUSES, st, (v) => { st = v; }, { style: { width: "100%" } });
        dialog({
          title: `Set status for ${plural(ids.length, "paper")}`,
          cls: "sm",
          body: field("Reading status", sel),
          actions: [
            { label: "Cancel" },
            {
              label: "Apply", cls: "primary", main: true,
              fn: async () => {
                await post("/papers/batch", { ids, set: { status: st } });
                toast("Status updated.");
                load(true);
              },
            },
          ],
        });
      }, "sm"),
      btn("Export", () => window.open(`/api/v1/cite${qs({ ids: ids.join(","), style: "bibtex", download: 1 })}`, "_blank"), "sm", "download"),
      btn("Trash", async () => {
        const ok = await confirmAction("Move to trash?", `Move ${plural(ids.length, "paper")} to Trash? You can restore them within 30 days.`, "Move to trash");
        if (!ok) return;
        try {
          await post("/papers/trash", { ids });
          selected.clear();
          toast("Moved to trash.");
          refreshShellData();
          load(true);
        } catch (e) { fail(e); }
      }, "sm danger", "trash"),
      btn("Clear", () => { selected.clear(); renderList(); renderBatchBar(); }, "sm ghost", null, { style: { marginLeft: "auto" } })));
  }

  function renderList() {
    headMeta.textContent = `${plural(total, "paper")}${filters.q ? ` matching “${filters.q}”` : ""}`;
    renderFilterToggles();
    renderBatchBar();

    if (!papers.length && !loading) {
      fill(listWrap, h("div.card.stack-v", { style: { alignItems: "flex-start" } },
        h("h3", filters.q ? "No matching papers" : "No papers here yet"),
        h("p.mut", filters.q ? "Try switching search mode between Words, Meaning, and In text, or clear a filter." : "Drop PDFs anywhere or add by arXiv ID or DOI."),
        !filters.q ? btn("Add papers", () => onAdd?.(), "primary sm", "plus") : null));
      fill(footWrap);
      return;
    }

    fill(listWrap, papers.map((p, idx) => {
      const isSel = selected.has(p.id);
      const cb = h("input.paper-check", {
        type: "checkbox",
        checked: isSel,
        "aria-label": `Select ${p.title}`,
        onclick: (e) => {
          e.stopPropagation();
          if (e.shiftKey && lastClickedIdx >= 0) {
            const lo = Math.min(lastClickedIdx, idx);
            const hi = Math.max(lastClickedIdx, idx);
            for (let k = lo; k <= hi; k++) {
              if (cb.checked) selected.add(papers[k].id);
              else selected.delete(papers[k].id);
            }
          } else {
            if (cb.checked) selected.add(p.id);
            else selected.delete(p.id);
          }
          lastClickedIdx = idx;
          renderList();
        },
      });

      const starBtn = ibtn(p.starred ? "starFill" : "star", p.starred ? "Unstar" : "Star", async (e) => {
        e.stopPropagation();
        const next = !p.starred;
        p.starred = next;
        renderList();
        try { await patch(`/papers/${p.id}`, { starred: next }); }
        catch (err) { p.starred = !next; renderList(); fail(err); }
      }, "sm" + (p.starred ? " starred" : ""));

      return h("article.paper-row" + (isSel ? ".selected" : ""),
        cb,
        paperThumb(p),
        h("div.grow", { style: { minWidth: 0 } },
          h("a.paper-title-link", {
            href: `#/paper/${p.id}`,
            onclick: (e) => { e.preventDefault(); navigate(`/paper/${p.id}`); },
          }, p.title),
          h("div.paper-meta", [p.authors_short, venueYear(p)].filter(Boolean).join(" · ") || "Unknown authors / year"),
          h("div.paper-badges",
            p.topic ? h("button.pill.btn-pill", {
              type: "button",
              onclick: () => navigate(`/topics/${p.topic.id}`),
            }, h("span.swatch", { style: { background: p.field?.color || p.topic.color || "#FF9DB0" } }), p.topic.name) : null,
            p.doi ? h("span.pill.mono", "DOI") : null,
            p.published === "preprint" ? h("span.pill.amber", "Preprint") : null,
            p.mine ? h("span.pill.blossom", "Yours") : null,
            p.needs_check ? h("span.pill.amber", "Check title") : null,
            p.stage === "failed" ? h("span.pill.coral", p.problem || "Failed") : null,
            (p.stage && p.stage !== "ready" && p.stage !== "failed") ? h("span.pill.leaf", STAGE_LABEL[p.stage] || p.stage) : null,
            (p.status && p.status !== "none") ? h("span.pill", STATUS_LABEL[p.status] || p.status) : null,
            ...(p.tags || []).slice(0, 3).map((t) => h("span.pill", `#${t}`))),
          p.hits?.length ? h("div.paper-hits", p.hits.map((hit) =>
            h("a.paper-hit", {
              href: `#/paper/${p.id}?page=${hit.page}&quote=${encodeURIComponent((hit.text || "").slice(0, 120))}`,
              onclick: (e) => { e.preventDefault(); navigate(`/paper/${p.id}?page=${hit.page}&quote=${encodeURIComponent((hit.text || "").slice(0, 120))}`); },
            }, h("span.mono.mut", { style: { marginRight: "6px" } }, `p.${hit.page}`), ...renderMarkedSnippet(hit)))) : null),
        h("div.paper-row-right",
          starBtn,
          h("div.mut.mono", { style: { fontSize: "11.5px", textAlign: "right" }, title: "Cites / Cited by in library" },
            `${p.cites || 0} → · ← ${p.cited_by || 0}`)));
    }));

    fill(footWrap, nextCursor
      ? btn(loading ? "Loading…" : "Load more papers", () => load(false), "subtle", null, { disabled: loading })
      : null);
  }

  async function load(reset = true) {
    const mySeq = ++reqSeq;
    loading = true;
    try {
      const params = {
        q: filters.q,
        mode: filters.q ? filters.mode : undefined,
        field: filters.field,
        topic: filters.topic,
        year_from: filters.year_from,
        year_to: filters.year_to,
        status: filters.status,
        tag: filters.tag,
        published: filters.published,
        mine: filters.mine ? 1 : undefined,
        starred: filters.starred ? 1 : undefined,
        needs_check: filters.needs_check ? 1 : undefined,
        stage: filters.stage,
        sort: filters.sort,
        limit: 60,
        cursor: reset ? undefined : nextCursor,
      };
      const r = await get("/papers" + qs(params));
      if (destroyed || mySeq !== reqSeq) return;
      if (reset) papers = r.papers || [];
      else papers = [...papers, ...(r.papers || [])];
      total = r.total ?? papers.length;
      nextCursor = r.next_cursor || null;
      facets = r.facets || {};

      // Refresh tag dropdown preserving selection
      const tagEntries = Object.entries(facets.tags || {});
      fill(tagSel,
        h("option", { value: "", selected: !filters.tag }, "All tags"),
        ...tagEntries.map(([name, cnt]) =>
          h("option", { value: name, selected: name === filters.tag }, `#${name} (${cnt})`)));

      loading = false;
      renderList();
    } catch (e) {
      if (destroyed || mySeq !== reqSeq) return;
      loading = false;
      fill(listWrap, h("div.card", h("p.err-text", e.message)));
    }
  }

  // Mount static shell once so filter inputs never lose focus on SSE updates
  fill(page,
    h("div.page-head",
      h("div", h("h1", "Papers"), headMeta),
      h("div.row-wrap",
        btn("Select all shown", () => {
          if (selected.size === papers.length && papers.length > 0) selected.clear();
          else for (const p of papers) selected.add(p.id);
          renderList();
        }, "sm subtle"),
        btn("Add papers", () => onAdd?.(), "sm primary", "plus"))),
    h("div.filter-bar",
      h("div.search-group", searchIn, modeSeg, filtersBtn),
      filterFields,
      togglesWrap),
    listWrap,
    footWrap,
    batchWrap);

  // `/` focuses search
  const onKey = (e) => {
    if (isTypingFocus() || document.querySelector(".scrim")) return;
    if (e.key === "/") { e.preventDefault(); searchIn.focus(); searchIn.select(); }
  };
  document.addEventListener("keydown", onKey);

  // Live SSE: update matching paper in place without rebuilding search bar
  const unsubPaper = live.on("paper", (ev) => {
    if (!ev.paper) return;
    const idx = papers.findIndex((p) => p.id === ev.paper.id);
    if (idx >= 0) {
      papers[idx] = { ...papers[idx], ...ev.paper };
      renderList();
    } else if (!filters.q) {
      load(true);
    }
  });
  const unsubRemoved = live.on("paper.removed", (ev) => {
    selected.delete(ev.id);
    const before = papers.length;
    papers = papers.filter((p) => p.id !== ev.id);
    if (papers.length !== before) { total = Math.max(0, total - 1); renderList(); }
  });

  load(true);

  return () => {
    destroyed = true;
    document.removeEventListener("keydown", onKey);
    unsubPaper();
    unsubRemoved();
  };
}
