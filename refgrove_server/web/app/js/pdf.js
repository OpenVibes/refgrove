// Self-hosted pdf.js viewer: text selection, find, thumbnails, outline, zoom/fit,
// dark-page invert, page memory, and jumping to a page with a quote marked.

import * as pdfjsLib from "../vendor/pdf.js";
import { prefs } from "./state.js";
import { h, fill, btn, ibtn, icon, input, debounce } from "./ui.js";

pdfjsLib.GlobalWorkerOptions.workerSrc = new URL("../vendor/pdf.worker.js", import.meta.url).href;
const CMAP_URL = new URL("../vendor/cmaps/", import.meta.url).href;
const STD_FONT_URL = new URL("../vendor/standard_fonts/", import.meta.url).href;

const MAX_PAGE_W = 940;

export function createPdfViewer(mount, opts = {}) {
  const {
    url: initialUrl = null,
    storageKey = null,
    initialPage = null,
    initialQuote = null,
    sections = [],
  } = opts;

  let doc = null;
  let loadTask = null;
  let numPages = 0;
  let currentPage = initialPage || (storageKey ? Math.max(1, Number(prefs.get(storageKey, 1)) || 1) : 1);
  let fitMode = "width";
  let scale = 1.1;
  let darkPage = !!prefs.get("pdf.darkPage", false);
  let sideMode = null;
  let searchOpen = false;
  let searchQuery = "";
  let searchMatches = [];
  let searchPos = -1;
  let activeQuote = initialQuote ? { page: Number(initialPage) || 1, text: initialQuote } : null;
  let destroyed = false;

  const pageSlots = new Map();
  const textCache = new Map();
  let observer = null;

  const btnThumbs = ibtn("grid", "Page thumbnails", () => toggleSide("thumbs"), "sm");
  const btnOutline = ibtn("list", "Document outline", () => toggleSide("outline"), "sm");
  const btnPrev = ibtn("left", "Previous page", () => goToPage(currentPage - 1), "sm");
  const pageIn = input({
    class: "page-in mono",
    value: String(currentPage),
    "aria-label": "Page number",
    onchange: () => goToPage(parseInt(pageIn.value, 10) || 1),
    onkeydown: (e) => { if (e.key === "Enter") { e.preventDefault(); goToPage(parseInt(pageIn.value, 10) || 1); } },
  });
  const totalLbl = h("span.mut.mono", { style: { fontSize: "12px" } }, "/ 0");
  const btnNext = ibtn("right", "Next page", () => goToPage(currentPage + 1), "sm");

  const btnZoomOut = ibtn("zoomOut", "Zoom out", () => setZoom(Math.max(0.45, scale - 0.15)), "sm");
  const zoomLbl = h("span.zoom-lbl", "Fit");
  const btnZoomIn = ibtn("zoomIn", "Zoom in", () => setZoom(Math.min(2.8, scale + 0.15)), "sm");
  const btnFitW = btn("Fit", () => { fitMode = "width"; rescaleAll(); }, "xs ghost");
  const btnSearch = ibtn("search", "Find in PDF", () => toggleSearch(), "sm");
  const btnDark = ibtn(darkPage ? "sun" : "moon", "Invert page colours for dark reading", () => {
    darkPage = !darkPage;
    prefs.set("pdf.darkPage", darkPage);
    shell.classList.toggle("dark-page", darkPage);
    btnDark.classList.toggle("active", darkPage);
    fill(btnDark, icon(darkPage ? "sun" : "moon", 15));
  }, "sm" + (darkPage ? " active" : ""));

  const searchIn = input({
    class: "sm",
    placeholder: "Find in PDF…",
    style: { width: "190px" },
    oninput: debounce(() => runSearch(searchIn.value), 200),
    onkeydown: (e) => {
      if (e.key === "Enter") { e.preventDefault(); stepMatch(e.shiftKey ? -1 : 1); }
      if (e.key === "Escape") { e.preventDefault(); toggleSearch(false); }
    },
  });
  const searchCount = h("span.mut.mono", { style: { fontSize: "12px" } }, "");
  const searchBar = h("div.pdf-search-bar", { hidden: true },
    searchIn, searchCount,
    ibtn("up", "Previous match", () => stepMatch(-1), "sm"),
    ibtn("down", "Next match", () => stepMatch(1), "sm"),
    ibtn("x", "Close find", () => toggleSearch(false), "sm"));

  const quoteBanner = h("div.pdf-quote-banner", { hidden: true });

  const toolbar = h("div.pdf-bar",
    btnThumbs,
    btnOutline,
    h("div.row", { style: { gap: "4px" } }, btnPrev, pageIn, totalLbl, btnNext),
    h("div.row", { style: { gap: "3px", marginLeft: "auto" } },
      btnZoomOut, zoomLbl, btnZoomIn, btnFitW, btnSearch, btnDark));

  const sideEl = h("aside.pdf-side", { hidden: true });
  const viewportEl = h("div.pdf-viewport");
  const mainEl = h("div.pdf-main", sideEl, viewportEl);
  const shell = h("div.pdf-shell" + (darkPage ? ".dark-page" : ""), toolbar, searchBar, quoteBanner, mainEl);
  fill(mount, shell);

  function renderQuoteBanner() {
    if (!activeQuote?.text) {
      quoteBanner.hidden = true;
      return;
    }
    quoteBanner.hidden = false;
    fill(quoteBanner,
      icon("quote", 14),
      h("span.grow.truncate", `p. ${activeQuote.page}: “${activeQuote.text}”`),
      btn("Jump", () => highlightQuote(activeQuote.page, activeQuote.text), "xs subtle"),
      ibtn("x", "Clear quote highlight", () => {
        activeQuote = null;
        renderQuoteBanner();
        for (const el of viewportEl.querySelectorAll(".pdf-quote-mark")) el.classList.remove("pdf-quote-mark");
      }, "sm"));
  }

  function rememberPage(n) {
    currentPage = Math.max(1, Math.min(numPages || 1, n));
    pageIn.value = String(currentPage);
    btnPrev.disabled = currentPage <= 1;
    btnNext.disabled = currentPage >= numPages;
    if (storageKey && numPages > 0) prefs.set(storageKey, currentPage);
    if (sideMode === "thumbs") {
      for (const el of sideEl.querySelectorAll(".pdf-thumb-item")) {
        el.classList.toggle("active", Number(el.dataset.page) === currentPage);
      }
    }
  }

  function computeScale(vp1) {
    const availW = Math.max(220, viewportEl.clientWidth - 36);
    if (fitMode === "width") return Math.max(0.45, Math.min(2.4, Math.min(availW, MAX_PAGE_W) / vp1.width));
    return scale;
  }

  function updateZoomLabel() {
    zoomLbl.textContent = `${Math.round(scale * 100)}%`;
    btnFitW.classList.toggle("active", fitMode === "width");
  }

  function setZoom(next) {
    fitMode = "custom";
    scale = Math.round(next * 100) / 100;
    rescaleAll();
  }

  async function rescaleAll() {
    if (!doc || destroyed) return;
    const p1 = await doc.getPage(1);
    scale = computeScale(p1.getViewport({ scale: 1 }));
    updateZoomLabel();
    for (const [pn, slot] of pageSlots.entries()) {
      const p = await doc.getPage(pn);
      const vp = p.getViewport({ scale });
      slot.viewport = vp;
      slot.wrap.style.width = `${Math.floor(vp.width)}px`;
      slot.wrap.style.height = `${Math.floor(vp.height)}px`;
      slot.renderedScale = 0;
    }
    renderVisibleNow();
  }

  function renderVisibleNow() {
    const vr = viewportEl.getBoundingClientRect();
    for (const [pn, slot] of pageSlots.entries()) {
      const r = slot.wrap.getBoundingClientRect();
      if (r.bottom >= vr.top - 480 && r.top <= vr.bottom + 480) {
        renderPage(pn);
      }
    }
  }

  function applyQuoteHighlightToPage(pn) {
    const slot = pageSlots.get(pn);
    if (!slot) return;
    for (const sp of slot.textDiv.querySelectorAll(".pdf-quote-mark")) sp.classList.remove("pdf-quote-mark");
    if (!activeQuote || activeQuote.page !== pn || !activeQuote.text) return;

    const words = (t) => (t || "").toLowerCase().match(/[\p{L}\p{N}]+/gu) || [];
    const quote = words(activeQuote.text);
    const want = new Map();
    for (const w of quote) want.set(w, (want.get(w) || 0) + 1);
    const tokens = [];
    for (const sp of slot.textDiv.querySelectorAll("span")) for (const w of words(sp.textContent)) tokens.push({ w, sp });
    if (!quote.length || !tokens.length) return;

    // The stretch of the page, as long as the quote, that shares the most words with it
    const size = Math.min(quote.length, tokens.length);
    const seen = new Map();
    let shared = 0, best = 0, at = 0;
    for (let i = 0; i < tokens.length; i++) {
      const n = (seen.get(tokens[i].w) || 0) + 1;
      seen.set(tokens[i].w, n);
      if (n <= (want.get(tokens[i].w) || 0)) shared++;
      if (i >= size) {
        const old = tokens[i - size].w, m = seen.get(old);
        seen.set(old, m - 1);
        if (m <= (want.get(old) || 0)) shared--;
      }
      if (shared > best) { best = shared; at = Math.max(0, i - size + 1); }
    }
    if (best < size * 0.5) return;
    let from = at, to = Math.min(tokens.length, at + size) - 1;
    while (from < to && !want.has(tokens[from].w)) from++;
    while (to > from && !want.has(tokens[to].w)) to--;
    const matched = [...new Set(tokens.slice(from, to + 1).map((t) => t.sp))];
    for (const sp of matched) sp.classList.add("pdf-quote-mark");
    if (matched[0]) matched[0].scrollIntoView({ behavior: "smooth", block: "center" });
  }

  async function renderPage(pn) {
    const slot = pageSlots.get(pn);
    if (!slot || !doc || destroyed) return;
    if (slot.renderedScale === scale || slot.rendering) return;
    slot.rendering = true;
    const myScale = scale;
    try {
      const page = await doc.getPage(pn);
      if (destroyed) return;
      const vp = page.getViewport({ scale: myScale });
      slot.viewport = vp;
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      slot.wrap.style.width = `${Math.floor(vp.width)}px`;
      slot.wrap.style.height = `${Math.floor(vp.height)}px`;

      const canvas = slot.canvas;
      canvas.width = Math.floor(vp.width * dpr);
      canvas.height = Math.floor(vp.height * dpr);
      canvas.style.width = `${Math.floor(vp.width)}px`;
      canvas.style.height = `${Math.floor(vp.height)}px`;

      const ctx = canvas.getContext("2d", { alpha: false });
      const transform = dpr !== 1 ? [dpr, 0, 0, dpr, 0, 0] : null;
      await page.render({ canvasContext: ctx, viewport: vp, transform }).promise;
      if (destroyed) return;

      let tc = textCache.get(pn);
      if (!tc) {
        tc = await page.getTextContent();
        textCache.set(pn, tc);
      }
      if (destroyed) return;
      slot.textDiv.textContent = "";
      slot.textDiv.style.setProperty("--scale-factor", String(myScale));
      if (typeof pdfjsLib.setLayerDimensions === "function") {
        pdfjsLib.setLayerDimensions(slot.textDiv, vp);
      } else {
        slot.textDiv.style.width = `${Math.floor(vp.width)}px`;
        slot.textDiv.style.height = `${Math.floor(vp.height)}px`;
      }
      const tl = new pdfjsLib.TextLayer({
        textContentSource: tc,
        container: slot.textDiv,
        viewport: vp,
      });
      await tl.render();
      slot.renderedScale = myScale;
      if (searchQuery) applySearchHighlightsToPage(pn);
      if (activeQuote && activeQuote.page === pn) applyQuoteHighlightToPage(pn);
    } catch (e) {
      if (e?.name !== "RenderingCancelledException") {
        console.error("PDF page render error:", e);
      }
    } finally {
      slot.rendering = false;
      if (!destroyed && slot.renderedScale !== scale) renderPage(pn);
    }
  }

  function goToPage(n, smooth = false) {
    if (!numPages) return;
    const clamped = Math.max(1, Math.min(numPages, n));
    rememberPage(clamped);
    const slot = pageSlots.get(clamped);
    if (slot) {
      slot.wrap.scrollIntoView({ behavior: smooth ? "smooth" : "auto", block: "start" });
      renderPage(clamped);
    }
  }

  async function highlightQuote(page, quoteText) {
    activeQuote = quoteText ? { page: Number(page) || 1, text: quoteText } : null;
    renderQuoteBanner();
    if (!doc || !activeQuote) return;
    const pn = Math.max(1, Math.min(numPages, activeQuote.page));
    goToPage(pn, true);
    await renderPage(pn);
    applyQuoteHighlightToPage(pn);
  }

  async function toggleSide(mode) {
    sideMode = sideMode === mode ? null : mode;
    sideEl.hidden = !sideMode;
    btnThumbs.classList.toggle("active", sideMode === "thumbs");
    btnOutline.classList.toggle("active", sideMode === "outline");
    if (!sideMode || !doc) return;
    fill(sideEl, h("div.mut", { style: { fontSize: "12.5px" } }, "Loading…"));
    if (sideMode === "thumbs") {
      const items = [];
      for (let i = 1; i <= numPages; i++) {
        const cvs = h("canvas");
        const item = h("button.pdf-thumb-item" + (i === currentPage ? ".active" : ""), {
          type: "button",
          dataset: { page: String(i) },
          onclick: () => goToPage(i),
        }, cvs, h("span.mono", { style: { fontSize: "11px" } }, String(i)));
        items.push({ i, cvs, item });
      }
      fill(sideEl, items.map((x) => x.item));
      for (const { i, cvs } of items) {
        if (destroyed || sideMode !== "thumbs") break;
        const p = await doc.getPage(i);
        const vp = p.getViewport({ scale: 150 / p.getViewport({ scale: 1 }).width });
        cvs.width = Math.floor(vp.width);
        cvs.height = Math.floor(vp.height);
        await p.render({ canvasContext: cvs.getContext("2d", { alpha: false }), viewport: vp }).promise;
      }
    } else if (sideMode === "outline") {
      const outline = await doc.getOutline().catch(() => null);
      const rows = [];
      if (outline?.length) {
        const walk = (list, depth) => {
          for (const it of list) {
            rows.push(h("button.pdf-outline-item", {
              type: "button",
              style: { paddingLeft: `${7 + depth * 12}px` },
              onclick: async () => {
                let dest = it.dest;
                if (typeof dest === "string") dest = await doc.getDestination(dest);
                if (Array.isArray(dest) && dest[0]) {
                  const idx = await doc.getPageIndex(dest[0]).catch(() => -1);
                  if (idx >= 0) goToPage(idx + 1, true);
                }
              },
            }, it.title));
            if (it.items?.length) walk(it.items, depth + 1);
          }
        };
        walk(outline, 0);
      } else if (sections?.length) {
        for (const sec of sections) {
          rows.push(h("button.pdf-outline-item", {
            type: "button",
            onclick: () => { if (sec.page) goToPage(sec.page, true); },
          }, sec.title, sec.page ? h("span.mut.mono", { style: { float: "right", fontSize: "11px" } }, `p.${sec.page}`) : null));
        }
      }
      fill(sideEl, rows.length ? rows : h("div.mut", { style: { fontSize: "12.5px" } }, "No outline in this PDF."));
    }
  }

  function toggleSearch(force) {
    searchOpen = force !== undefined ? force : !searchOpen;
    searchBar.hidden = !searchOpen;
    btnSearch.classList.toggle("active", searchOpen);
    if (searchOpen) { searchIn.focus(); searchIn.select(); }
    else { searchQuery = ""; searchMatches = []; searchPos = -1; clearSearchHighlights(); }
  }

  function clearSearchHighlights() {
    for (const el of viewportEl.querySelectorAll(".pdf-hit")) el.classList.remove("pdf-hit", "cur");
  }

  function applySearchHighlightsToPage(pn) {
    const slot = pageSlots.get(pn);
    if (!slot) return;
    const q = searchQuery.toLowerCase();
    const spans = slot.textDiv.querySelectorAll("span");
    let localIdx = 0;
    const curMatch = searchMatches[searchPos];
    for (const sp of spans) {
      sp.classList.remove("pdf-hit", "cur");
      if (q && (sp.textContent || "").toLowerCase().includes(q)) {
        sp.classList.add("pdf-hit");
        if (curMatch && curMatch.page === pn && curMatch.idx === localIdx) sp.classList.add("cur");
        localIdx++;
      }
    }
  }

  async function runSearch(raw) {
    searchQuery = (raw || "").trim();
    searchMatches = [];
    searchPos = -1;
    clearSearchHighlights();
    if (!searchQuery || !doc) { searchCount.textContent = ""; return; }
    const q = searchQuery.toLowerCase();
    for (let pn = 1; pn <= numPages; pn++) {
      let tc = textCache.get(pn);
      if (!tc) {
        const p = await doc.getPage(pn);
        tc = await p.getTextContent();
        textCache.set(pn, tc);
      }
      let localIdx = 0;
      for (const item of tc.items) {
        if ((item.str || "").toLowerCase().includes(q)) {
          searchMatches.push({ page: pn, idx: localIdx });
          localIdx++;
        }
      }
    }
    if (!searchMatches.length) {
      searchCount.textContent = "0 matches";
      return;
    }
    searchPos = 0;
    updateSearchUi();
  }

  function stepMatch(delta) {
    if (!searchMatches.length) return;
    searchPos = (searchPos + delta + searchMatches.length) % searchMatches.length;
    updateSearchUi();
  }

  function updateSearchUi() {
    searchCount.textContent = `${searchPos + 1} / ${searchMatches.length}`;
    const m = searchMatches[searchPos];
    if (!m) return;
    goToPage(m.page);
    for (const pn of pageSlots.keys()) applySearchHighlightsToPage(pn);
    pageSlots.get(m.page)?.textDiv.querySelector(".pdf-hit.cur")?.scrollIntoView({ block: "center" });
  }

  async function load(url, { page = null, quote = null } = {}) {
    if (loadTask) { try { await loadTask.destroy(); } catch { /* ignore */ } loadTask = null; }
    if (doc) { try { await doc.destroy(); } catch { /* ignore */ } doc = null; }
    if (observer) { observer.disconnect(); observer = null; }
    pageSlots.clear();
    textCache.clear();
    numPages = 0;
    if (quote !== null) activeQuote = quote ? { page: Number(page) || 1, text: quote } : null;
    renderQuoteBanner();

    if (!url) {
      totalLbl.textContent = "/ 0";
      fill(viewportEl, h("div.mut", { style: { marginTop: "48px" } }, "No PDF available for this paper."));
      return;
    }

    const targetPage = page || activeQuote?.page || currentPage;
    fill(viewportEl, h("div.mut", { style: { marginTop: "48px" } }, "Loading PDF…"));

    try {
      loadTask = pdfjsLib.getDocument({
        url,
        withCredentials: true,
        cMapUrl: CMAP_URL,
        cMapPacked: true,
        standardFontDataUrl: STD_FONT_URL,
      });
      doc = await loadTask.promise;
      if (destroyed) return;
      numPages = doc.numPages;
      totalLbl.textContent = `/ ${numPages}`;
      const p1 = await doc.getPage(1);
      scale = computeScale(p1.getViewport({ scale: 1 }));
      updateZoomLabel();

      fill(viewportEl);
      observer = new IntersectionObserver((entries) => {
        let best = null;
        for (const ent of entries) {
          const pn = Number(ent.target.dataset.page);
          if (ent.isIntersecting) {
            renderPage(pn);
            if (!best || ent.intersectionRatio > best.ratio) best = { pn, ratio: ent.intersectionRatio };
          }
        }
        if (best) rememberPage(best.pn);
      }, { root: viewportEl, rootMargin: "320px 0px", threshold: [0.05, 0.35, 0.7] });

      for (let pn = 1; pn <= numPages; pn++) {
        const pageObj = pn === 1 ? p1 : await doc.getPage(pn);
        const vp = pageObj.getViewport({ scale });
        const canvas = h("canvas");
        const textDiv = h("div.pdf-text-layer");
        const wrap = h("div.pdf-page-wrap", {
          dataset: { page: String(pn) },
          style: { width: `${Math.floor(vp.width)}px`, height: `${Math.floor(vp.height)}px` },
        }, canvas, textDiv);
        pageSlots.set(pn, { wrap, canvas, textDiv, renderedScale: 0, rendering: false, viewport: vp });
        viewportEl.append(wrap);
        observer.observe(wrap);
      }

      const startPage = Math.max(1, Math.min(numPages, targetPage));
      rememberPage(startPage);
      if (startPage > 1) pageSlots.get(startPage)?.wrap.scrollIntoView({ block: "start" });
      await renderPage(startPage);
      renderVisibleNow();
      if (activeQuote) applyQuoteHighlightToPage(startPage);
    } catch (e) {
      if (destroyed) return;
      fill(viewportEl, h("div.err-text", { style: { marginTop: "48px" } }, `Could not load PDF: ${e.message || e}`));
    }
  }

  const ro = new ResizeObserver(debounce(() => {
    if (fitMode === "width" && doc && !destroyed) rescaleAll();
  }, 180));
  ro.observe(viewportEl);

  if (initialUrl) load(initialUrl, { page: initialPage, quote: initialQuote });
  else fill(viewportEl, h("div.mut", { style: { marginTop: "48px" } }, "No PDF available for this paper."));

  return {
    el: shell,
    load,
    goToPage,
    highlightQuote,
    destroy() {
      destroyed = true;
      ro.disconnect();
      observer?.disconnect();
      try { loadTask?.destroy(); } catch { /* ignore */ }
      try { doc?.destroy(); } catch { /* ignore */ }
    },
  };
}
