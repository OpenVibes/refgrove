// Map screen: interactive 2D/3D map, hover card, selected paper side card / mobile bottom sheet,
// drop a thought, papers between, year slider with histogram & play, field legend filter, list-in-view panel, and empty state.

import { get, post, live } from "../api.js";
import { state, subscribe, FIELD_COLORS_DARK } from "../state.js";
import { h, fill, btn, ibtn, icon, select, toast, fail, copyText, gathererCommand, venueYear, isTypingFocus, plural, STATUS_LABEL } from "../ui.js";
import { createMapEngine } from "../map_engine.js";
import { openCiteDialog } from "../cite.js";

export function renderMap(mount, { navigate, query = {}, onAdd }) {
  let mapData = null;
  let engine = null;
  let destroyed = false;

  // UI state
  let mode3d = false;
  let showSimilar = false;
  let showCites = false;
  let colorBy = "field";
  let activeFields = new Set();
  let selectedId = query.paper ? Number(query.paper) : null;
  let selectedDetail = null;
  let thoughtResult = null;
  let betweenFrom = query.between ? Number(query.between) : null;
  let betweenResult = null;
  let listInViewOpen = false;
  let playingYears = false;
  let playTimer = null;
  let yearCutoff = null;

  // DOM slots
  const shell = h("div.map-shell");
  fill(mount, shell);

  function renderEmptyState() {
    const cmd = gathererCommand();
    fill(shell, h("div.empty-wrap",
      h("div.empty-box",
        h("div.empty-head",
          h("h1", "Your grove is ready"),
          h("p", "Add your first papers and Refgrove will read them on this machine, group them into topics, and place every paper near its kin.")),
        h("div.empty-ways",
          h("div.empty-way",
            h("h3", icon("upload", 16), "Drop PDFs or a folder"),
            h("p", "Drag any PDF or folder onto this window, or pick files directly. Duplicates are merged automatically."),
            btn("Choose PDFs", () => onAdd?.("files"), "primary sm", "upload")),
          h("div.empty-way",
            h("h3", icon("link", 16), "Paste IDs or links"),
            h("p", "Drop in arXiv IDs, DOIs, or direct links to open PDFs — one per line."),
            btn("Paste links", () => onAdd?.("links"), "sm", "link")),
          h("div.empty-way",
            h("h3", icon("terminal", 16), "Run the gatherer"),
            h("p", "Scan folders across your computers, filter out receipts and slides, and send only papers."),
            h("pre.cmd-pre", cmd),
            btn("Copy command", () => copyText(cmd, "Command copied."), "sm", "copy"))))));
  }

  // Hover card (fixed positioned near cursor)
  const hoverCard = h("div.map-hover-card", { hidden: true });

  // Floating controls
  const btn2d3d = h("button.map-chip", {
    type: "button",
    onclick: () => {
      mode3d = !mode3d;
      btn2d3d.classList.toggle("active", mode3d);
      fill(btn2d3d, icon("cube", 13), mode3d ? "3D" : "2D");
      engine?.set3D(mode3d);
    },
  }, icon("cube", 13), "2D");

  const btnSim = h("button.map-chip", {
    type: "button",
    onclick: () => {
      showSimilar = !showSimilar;
      btnSim.classList.toggle("active", showSimilar);
      engine?.setShowSimilar(showSimilar);
    },
  }, "Similar");

  const btnCites = h("button.map-chip", {
    type: "button",
    onclick: () => {
      showCites = !showCites;
      btnCites.classList.toggle("active", showCites);
      engine?.setShowCites(showCites);
    },
  }, "Cites");

  const colorSel = select([
    { value: "field", label: "Colour: Field" },
    { value: "topic", label: "Colour: Topic" },
    { value: "year", label: "Colour: Year" },
    { value: "status", label: "Colour: Status" },
  ], colorBy, (v) => {
    colorBy = v;
    engine?.setColorBy(v);
  }, { class: "sm", "aria-label": "Colour dots by", style: { height: "28px", fontSize: "12.5px", minWidth: "118px" } });

  const btnList = h("button.map-chip", {
    type: "button",
    title: "List papers currently in view",
    onclick: () => {
      listInViewOpen = !listInViewOpen;
      btnList.classList.toggle("active", listInViewOpen);
      renderDrawer();
    },
  }, icon("list", 13), "In view");

  // Drop a thought input
  const thoughtIn = h("input", {
    type: "text",
    placeholder: "Drop a thought on the map…",
    "aria-label": "Drop a thought on the map",
    onkeydown: (e) => {
      if (e.key === "Enter") { e.preventDefault(); submitThought(); }
      if (e.key === "Escape") { thoughtIn.blur(); clearThought(); }
    },
  });
  const thoughtClearBtn = ibtn("x", "Clear thought pin", () => clearThought(), "sm");
  thoughtClearBtn.hidden = true;
  const thoughtGoBtn = btn("Pin", () => submitThought(), "xs primary", "pin");
  const thoughtBar = h("div.thought-bar", icon("pin", 14), thoughtIn, thoughtClearBtn, thoughtGoBtn);

  async function submitThought() {
    const text = thoughtIn.value.trim();
    if (!text) return;
    thoughtGoBtn.disabled = true;
    try {
      const r = await post("/map/locate", { text });
      thoughtResult = { text, ...r };
      betweenFrom = null;
      betweenResult = null;
      selectedId = null;
      selectedDetail = null;
      listInViewOpen = false;
      btnList.classList.remove("active");
      thoughtClearBtn.hidden = false;
      engine?.setSelected(null);
      engine?.setBetween(null);
      engine?.setThought(thoughtResult);
      renderBetweenBanner();
      renderDrawer();
    } catch (e) {
      fail(e);
    } finally {
      thoughtGoBtn.disabled = false;
    }
  }

  function clearThought() {
    thoughtResult = null;
    thoughtIn.value = "";
    thoughtClearBtn.hidden = true;
    engine?.setThought(null);
    renderDrawer();
  }

  const betweenBanner = h("div.between-banner", { hidden: true });
  function renderBetweenBanner() {
    if (!betweenFrom) { betweenBanner.hidden = true; return; }
    const pt = engine?.getPoint(betweenFrom);
    betweenBanner.hidden = false;
    fill(betweenBanner,
      icon("route", 15),
      h("span.grow", `Click a second paper to trace a path from “${pt?.title || `#${betweenFrom}`}”`),
      btn("Cancel", () => { betweenFrom = null; renderBetweenBanner(); }, "xs ghost"));
  }

  async function runBetween(a, b) {
    if (a === b) return;
    try {
      const r = await get(`/map/between?a=${a}&b=${b}&limit=6`);
      betweenFrom = null;
      betweenResult = r;
      thoughtResult = null;
      thoughtClearBtn.hidden = true;
      selectedId = null;
      selectedDetail = null;
      listInViewOpen = false;
      btnList.classList.remove("active");
      engine?.setThought(null);
      engine?.setSelected(null);
      engine?.setBetween(r);
      renderBetweenBanner();
      renderDrawer();
    } catch (e) {
      fail(e);
    }
  }

  // Legend (clickable field filter)
  const legendEl = h("div.map-legend");
  function renderLegend() {
    const fields = mapData?.fields || [];
    if (!fields.length) { legendEl.hidden = true; return; }
    legendEl.hidden = false;
    const rows = fields.map((f, idx) => {
      const col = f.color || FIELD_COLORS_DARK[idx % FIELD_COLORS_DARK.length];
      const active = activeFields.has(f.id);
      const dim = activeFields.size > 0 && !active;
      return h("button.legend-item" + (active ? ".active" : "") + (dim ? ".dim" : ""), {
        type: "button",
        onclick: () => {
          if (activeFields.has(f.id)) activeFields.delete(f.id);
          else activeFields.add(f.id);
          engine?.setActiveFields(activeFields);
          renderLegend();
          if (listInViewOpen) renderDrawer();
        },
      },
        h("span.swatch", { style: { background: col } }),
        h("span.truncate", f.name),
        h("span.cnt", String(f.papers || 0)));
    });
    fill(legendEl,
      h("div.legend-head",
        h("span", "Fields"),
        activeFields.size ? h("button.link", {
          type: "button",
          style: { fontSize: "11px", textTransform: "none", letterSpacing: 0 },
          onclick: () => { activeFields.clear(); engine?.setActiveFields(activeFields); renderLegend(); },
        }, "Show all") : null),
      ...rows);
  }

  // Year slider + histogram + play button
  const yearBar = h("div.map-year-bar");
  let yearHistEl = null;
  let yearRangeEl = null;
  let yearReadoutEl = null;
  let playBtn = null;
  let yearBuckets = [];

  function stopYearPlay() {
    playingYears = false;
    clearInterval(playTimer);
    playTimer = null;
    if (playBtn) fill(playBtn, icon("play", 14));
  }

  function renderYearBar() {
    const pts = mapData?.points || [];
    const counts = new Map();
    let minY = Infinity, maxY = -Infinity;
    for (const p of pts) {
      if (p.year) {
        counts.set(p.year, (counts.get(p.year) || 0) + 1);
        if (p.year < minY) minY = p.year;
        if (p.year > maxY) maxY = p.year;
      }
    }
    if (!Number.isFinite(minY) || minY === maxY) {
      yearBar.hidden = true;
      return;
    }
    yearBar.hidden = false;
    yearBuckets = [];
    let maxC = 1;
    for (let y = minY; y <= maxY; y++) {
      const c = counts.get(y) || 0;
      if (c > maxC) maxC = c;
      yearBuckets.push({ y, c });
    }
    if (yearCutoff !== null && (yearCutoff < minY || yearCutoff > maxY)) yearCutoff = null;

    yearHistEl = h("div.year-hist", yearBuckets.map((b) =>
      h("span", {
        class: (yearCutoff === null || b.y <= yearCutoff) ? "on" : "",
        style: { height: `${Math.max(10, Math.round((b.c / maxC) * 100))}%` },
        title: `${b.y}: ${b.c}`,
      })));

    yearRangeEl = h("input.year-range", {
      type: "range",
      min: String(minY),
      max: String(maxY),
      value: String(yearCutoff ?? maxY),
      "aria-label": "Filter papers by year",
      oninput: () => {
        const val = Number(yearRangeEl.value);
        yearCutoff = val >= maxY ? null : val;
        engine?.setYearCutoff(yearCutoff);
        syncYearVisuals(maxY);
      },
    });
    yearReadoutEl = h("span.year-readout", yearCutoff ? String(yearCutoff) : "All");

    playBtn = ibtn("play", "Play library through time", () => {
      if (playingYears) {
        stopYearPlay();
        return;
      }
      playingYears = true;
      fill(playBtn, icon("pause", 14));
      let cur = (yearCutoff === null || yearCutoff >= maxY) ? minY : yearCutoff;
      yearCutoff = cur;
      yearRangeEl.value = String(cur);
      engine?.setYearCutoff(cur);
      syncYearVisuals(maxY);
      playTimer = setInterval(() => {
        cur++;
        if (cur > maxY) {
          yearCutoff = null;
          yearRangeEl.value = String(maxY);
          engine?.setYearCutoff(null);
          syncYearVisuals(maxY);
          stopYearPlay();
          return;
        }
        yearCutoff = cur;
        yearRangeEl.value = String(cur);
        engine?.setYearCutoff(cur);
        syncYearVisuals(maxY);
      }, 650);
    }, "sm");

    fill(yearBar,
      playBtn,
      h("div.year-hist-wrap", yearHistEl, yearRangeEl),
      yearReadoutEl);
  }

  function syncYearVisuals(maxY) {
    if (yearReadoutEl) yearReadoutEl.textContent = yearCutoff ? String(yearCutoff) : "All";
    if (yearHistEl) {
      const bars = yearHistEl.children;
      yearBuckets.forEach((b, i) => {
        bars[i]?.classList.toggle("on", yearCutoff === null || b.y <= yearCutoff);
      });
    }
    if (yearRangeEl && yearCutoff === null) yearRangeEl.value = String(maxY);
  }

  // Zoom / fit column
  const zoomCol = h("div.map-zoom-col",
    ibtn("zoomIn", "Zoom in (+)", () => engine?.zoomBy(1.32), "sm"),
    ibtn("zoomOut", "Zoom out (−)", () => engine?.zoomBy(1 / 1.32), "sm"),
    ibtn("fit", "Fit whole map (0)", () => engine?.fit(true), "sm"));

  // Side drawer (desktop) / bottom sheet (mobile)
  const drawerEl = h("aside.map-drawer", { hidden: true, "aria-label": "Map details" });

  function renderDrawer() {
    if (listInViewOpen) {
      const visible = engine?.getVisibleInView() || [];
      drawerEl.hidden = false;
      fill(drawerEl,
        h("div.map-sheet-handle"),
        h("div.map-drawer-head",
          h("div",
            h("h3", "Papers in view"),
            h("div.mut.mono", { style: { fontSize: "12px" } }, plural(visible.length, "paper"))),
          ibtn("x", "Close list", () => { listInViewOpen = false; btnList.classList.remove("active"); renderDrawer(); }, "sm")),
        h("div.map-drawer-body",
          visible.length
            ? visible.slice(0, 120).map((p) => h("button.map-list-row", {
                type: "button",
                onclick: () => {
                  listInViewOpen = false;
                  btnList.classList.remove("active");
                  selectPaper(p.id, true);
                },
              },
                h("div", { style: { fontWeight: 500, fontSize: "13px" } }, p.title),
                h("div.mut", { style: { fontSize: "12px" } },
                  [p.first, p.year].filter(Boolean).join(" · "),
                  p.cited_by ? ` · cited by ${p.cited_by}` : "")))
            : h("p.mut", "No papers inside the current viewport. Press 0 to fit all.")));
      return;
    }

    if (thoughtResult) {
      drawerEl.hidden = false;
      const nearRows = (thoughtResult.near || []).map((n) => {
        const pt = engine?.getPoint(n.id);
        return h("button.map-list-row", {
          type: "button",
          onclick: () => selectPaper(n.id, true),
        },
          h("div.row-between",
            h("span.grow", { style: { fontWeight: 500, fontSize: "13px" } }, pt?.title || `Paper #${n.id}`),
            h("span.pill.blossom.mono", `${Math.round((n.score || 0) * 100)}%`)),
          pt ? h("div.mut", { style: { fontSize: "12px" } }, [pt.first, pt.year].filter(Boolean).join(" · ")) : null);
      });
      fill(drawerEl,
        h("div.map-sheet-handle"),
        h("div.map-drawer-head",
          h("div.grow",
            h("span.pill.blossom", icon("pin", 11), "Thought pin"),
            h("h3.mt-xs", `“${thoughtResult.text}”`)),
          ibtn("x", "Clear pin", () => clearThought(), "sm")),
        h("div.map-drawer-body",
          h("div.mut", { style: { fontSize: "12px" } }, `Nearest ${plural(nearRows.length, "paper")}`),
          ...(nearRows.length ? nearRows : [h("p.mut", "No nearby papers found.")])));
      return;
    }

    if (betweenResult) {
      drawerEl.hidden = false;
      const steps = (betweenResult.path || []).map((p, idx) =>
        h("button.map-list-row", {
          type: "button",
          onclick: () => navigate(`/paper/${p.id}`),
        },
          h("div.row",
            h("span.pill.blossom.mono", String(idx + 1)),
            h("span.grow", { style: { fontWeight: 500, fontSize: "13px" } }, p.title)),
          h("div.mut", { style: { fontSize: "12px", paddingLeft: "28px" } },
            [p.authors_short, venueYear(p)].filter(Boolean).join(" · "))));
      fill(drawerEl,
        h("div.map-sheet-handle"),
        h("div.map-drawer-head",
          h("div.grow",
            h("span.pill.blossom", icon("route", 11), "Path between papers"),
            h("div.mut.mt-xs", { style: { fontSize: "12px" } }, plural(steps.length, "step"))),
          ibtn("x", "Clear path", () => {
            betweenResult = null;
            engine?.setBetween(null);
            renderDrawer();
          }, "sm")),
        h("div.map-drawer-body", ...steps));
      return;
    }

    if (selectedId) {
      const pt = engine?.getPoint(selectedId);
      const d = selectedDetail?.id === selectedId ? selectedDetail : null;
      if (!pt && !d) { drawerEl.hidden = true; return; }
      drawerEl.hidden = false;
      const fieldObj = (mapData?.fields || []).find((f) => f.id === (d?.field?.id || pt?.field));
      const topicObj = fieldObj?.topics?.find((t) => t.id === (d?.topic?.id || pt?.topic));

      fill(drawerEl,
        h("div.map-sheet-handle"),
        h("div.map-drawer-head",
          h("div.grow",
            topicObj ? h("span.pill",
              h("span.swatch", { style: { background: fieldObj?.color || "#FF9DB0" } }),
              topicObj.name) : null,
            h("h3.serif.mt-xs", { style: { fontSize: "17px", lineHeight: "1.3" } }, d?.title || pt?.title)),
          ibtn("x", "Clear selection", () => clearSelection(), "sm")),
        h("div.map-drawer-body",
          h("div.mut", { style: { fontSize: "12.5px" } },
            [d?.authors_short || pt?.first, venueYear(d || pt || {})].filter(Boolean).join(" · ")),
          h("div.row-wrap",
            (d?.published || pt?.published) === "preprint" ? h("span.pill.amber", "Preprint") : null,
            (d?.mine || pt?.mine) ? h("span.pill.blossom", "Yours") : null,
            (d?.status && d.status !== "none") ? h("span.pill", STATUS_LABEL[d.status] || d.status) : null,
            h("span.pill.leaf.mono", `Cites ${d?.cites ?? "—"}`),
            h("span.pill.blossom.mono", `Cited by ${d?.cited_by ?? pt?.cited_by ?? 0}`)),
          d?.tldr ? h("p", { style: { fontSize: "13.5px", lineHeight: "1.5" } }, d.tldr) : null,
          d?.abstract && !d?.tldr ? h("p.mut", { style: { fontSize: "13px", lineHeight: "1.5" } }, d.abstract.slice(0, 260) + (d.abstract.length > 260 ? "…" : "")) : null,
          !d ? h("div.mut", { style: { fontSize: "12.5px" } }, "Loading details…") : null),
        h("div.map-drawer-foot",
          btn("Open paper", () => navigate(`/paper/${selectedId}`), "primary sm", "book"),
          btn("Papers between…", () => {
            betweenFrom = selectedId;
            renderBetweenBanner();
            toast("Click another dot on the map to trace the path.");
          }, "sm", "route"),
          btn("Cite", () => openCiteDialog({ ids: [selectedId], title: "Cite paper" }), "sm", "quote"),
          btn("Ask", () => navigate(`/ask?paper=${selectedId}`), "sm ghost", "ask")));
      return;
    }

    drawerEl.hidden = true;
  }

  async function selectPaper(id, center = false) {
    selectedId = id;
    thoughtResult = null;
    betweenResult = null;
    thoughtClearBtn.hidden = true;
    engine?.setThought(null);
    engine?.setBetween(null);
    if (center) engine?.focusPaper(id, 2.2);
    else engine?.setSelected(id);
    renderDrawer();
    try {
      const r = await get(`/papers/${id}`);
      if (!destroyed && selectedId === id) {
        selectedDetail = r.paper;
        renderDrawer();
      }
    } catch { /* keep point info */ }
  }

  function clearSelection() {
    selectedId = null;
    selectedDetail = null;
    betweenFrom = null;
    betweenResult = null;
    thoughtResult = null;
    thoughtClearBtn.hidden = true;
    listInViewOpen = false;
    btnList.classList.remove("active");
    engine?.setSelected(null);
    engine?.setThought(null);
    engine?.setBetween(null);
    renderBetweenBanner();
    renderDrawer();
  }

  function positionHoverCard(clientX, clientY) {
    const pad = 14;
    const w = hoverCard.offsetWidth || 260;
    const ht = hoverCard.offsetHeight || 90;
    const left = clientX + pad + w > window.innerWidth ? clientX - w - pad : clientX + pad;
    const top = clientY + pad + ht > window.innerHeight ? clientY - ht - pad : clientY + pad;
    hoverCard.style.left = Math.max(8, left) + "px";
    hoverCard.style.top = Math.max(8, top) + "px";
  }

  function mountCanvasUi() {
    const canvas = h("canvas.map-canvas", { tabindex: "0", "aria-label": "Interactive paper map" });
    const topLeft = h("div.map-top-left",
      h("div.map-bar", btn2d3d, btnSim, btnCites, colorSel, btnList),
      thoughtBar);

    fill(shell, canvas, topLeft, betweenBanner, legendEl, yearBar, zoomCol, drawerEl, hoverCard);

    engine = createMapEngine(canvas, {
      onHover(pt, cx, cy) {
        if (!pt) { hoverCard.hidden = true; return; }
        const f = (mapData?.fields || []).find((x) => x.id === pt.field);
        const t = f?.topics?.find((x) => x.id === pt.topic);
        fill(hoverCard,
          h("div.map-hover-title", pt.title),
          h("div.map-hover-meta", [pt.first, pt.year].filter(Boolean).join(" · ") || "Unknown year"),
          h("div.map-hover-foot",
            f ? h("span.swatch", { style: { background: f.color } }) : null,
            h("span.truncate", t?.name || f?.name || ""),
            pt.cited_by ? h("span.mono", { style: { marginLeft: "auto" } }, `${pt.cited_by} cites`) : null));
        hoverCard.hidden = false;
        positionHoverCard(cx, cy);
      },
      onHoverMove(_pt, cx, cy) {
        if (!hoverCard.hidden) positionHoverCard(cx, cy);
      },
      onClick(pt) {
        if (!pt) {
          if (!betweenFrom) clearSelection();
          return;
        }
        if (betweenFrom) {
          runBetween(betweenFrom, pt.id);
          return;
        }
        selectPaper(pt.id, false);
      },
      onOpen(pt) {
        if (pt) navigate(`/paper/${pt.id}`);
      },
    });

    // Expose safe reference for Playwright performance benchmarks
    window.__refgroveMap = engine;
  }

  async function loadMap(animate = false) {
    try {
      const data = await get("/map");
      if (destroyed) return;
      mapData = data;
      const totalKnown = state.home?.counts?.papers ?? data.count ?? (data.points?.length || 0);
      if (!data.points?.length && totalKnown === 0 && !(data.waiting > 0)) {
        if (engine) { engine.destroy(); engine = null; }
        renderEmptyState();
        return;
      }
      if (!engine) mountCanvasUi();
      engine.setData(data, { animate });
      renderLegend();
      renderYearBar();
      renderBetweenBanner();
      if (selectedId && engine.getPoint(selectedId)) {
        selectPaper(selectedId, !animate);
      } else {
        renderDrawer();
      }
    } catch (e) {
      if (destroyed) return;
      fill(shell, h("div.empty-wrap",
        h("div.card.stack-v", { style: { maxWidth: "420px" } },
          h("h2", "Could not load the map"),
          h("p.mut", e.message),
          btn("Retry", () => loadMap(false), "primary sm", "refresh"))));
    }
  }

  // Keyboard shortcuts for map
  function onKey(e) {
    if (isTypingFocus() || document.querySelector(".scrim")) return;
    if (e.key === "/") {
      e.preventDefault();
      thoughtIn.focus();
      return;
    }
    if (!engine) return;
    const step = 64;
    if (e.key === "ArrowLeft") { e.preventDefault(); engine.panBy(-step, 0); }
    else if (e.key === "ArrowRight") { e.preventDefault(); engine.panBy(step, 0); }
    else if (e.key === "ArrowUp") { e.preventDefault(); engine.panBy(0, -step); }
    else if (e.key === "ArrowDown") { e.preventDefault(); engine.panBy(0, step); }
    else if (e.key === "+" || e.key === "=") { e.preventDefault(); engine.zoomBy(1.25); }
    else if (e.key === "-" || e.key === "_") { e.preventDefault(); engine.zoomBy(1 / 1.25); }
    else if (e.key === "0") { e.preventDefault(); engine.fit(true); }
    else if (e.key === "Escape") { clearSelection(); }
    else if (e.key === "Enter" && selectedId) { e.preventDefault(); navigate(`/paper/${selectedId}`); }
  }

  document.addEventListener("keydown", onKey);

  // Live SSE updates: glide on `map` event; theme repaint on state theme change
  const unsubMap = live.on("map", () => loadMap(true));
  const unsubRemoved = live.on("paper.removed", (ev) => {
    if (selectedId === ev.id) clearSelection();
    loadMap(true);
  });
  const unsubState = subscribe((what) => {
    if (what === "theme") engine?.markDirty();
  });

  loadMap(false);

  return () => {
    destroyed = true;
    stopYearPlay();
    document.removeEventListener("keydown", onKey);
    unsubMap();
    unsubRemoved();
    unsubState();
    engine?.destroy();
    if (window.__refgroveMap === engine) window.__refgroveMap = null;
  };
}
