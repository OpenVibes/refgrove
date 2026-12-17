// Ask screen: scoped questions to library, topic, or paper; streaming SSE answer;
// hover [1] for the source quote; click [1] to jump straight to that PDF page with the quote marked.

import { streamPost, get } from "../api.js";
import { allTopics } from "../state.js";
import { h, fill, btn, icon, select, fail, isTypingFocus, venueYear } from "../ui.js";
import { renderMarkdownHtml } from "../md.js";

export function renderAsk(mount, { navigate, query = {} }) {
  let scopeType = query.paper ? "paper" : query.topic ? "topic" : "all";
  let topicId = query.topic || "";
  let paperId = query.paper ? Number(query.paper) : null;
  let paperTitle = "";
  let controller = null;
  let streaming = false;
  let answerText = "";
  let sources = [];
  let enough = true;
  let modelName = "";
  let errMsg = "";
  let destroyed = false;

  const shell = h("div.ask-shell");
  fill(mount, shell);
  const answerWrap = h("div.stack-v");
  const quotePop = h("div.cite-quote-pop", { hidden: true });
  document.body.append(quotePop);

  const scopeSel = select([
    { value: "all", label: "Whole library" },
    { value: "topic", label: "One topic" },
    ...(paperId ? [{ value: "paper", label: "One paper" }] : []),
  ], scopeType, (v) => {
    scopeType = v;
    renderScopeDetail();
  }, { class: "sm", "aria-label": "Question scope" });

  const scopeDetailSlot = h("div.row");

  function renderScopeDetail() {
    if (scopeType === "topic") {
      const topics = allTopics();
      if (!topicId && topics.length) topicId = String(topics[0].id);
      fill(scopeDetailSlot, select(
        topics.map((t) => ({ value: String(t.id), label: `${t.field_name} › ${t.name}` })),
        topicId,
        (v) => { topicId = v; },
        { class: "sm", "aria-label": "Choose topic" },
      ));
    } else if (scopeType === "paper" && paperId) {
      fill(scopeDetailSlot, h("span.pill.blossom", paperTitle || `Paper #${paperId}`));
    } else {
      fill(scopeDetailSlot);
    }
  }

  if (paperId) {
    get(`/papers/${paperId}`).then((r) => {
      if (destroyed) return;
      paperTitle = r.paper?.title || `Paper #${paperId}`;
      renderScopeDetail();
    }).catch(() => {});
  }
  renderScopeDetail();

  const questionIn = h("textarea.in", {
    rows: 3,
    placeholder: "Ask a question grounded in your papers… (Enter to ask, Shift+Enter for newline)",
    "aria-label": "Question",
    onkeydown: (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        submit();
      }
    },
  });

  const submitBtn = btn("Ask", () => submit(), "primary sm", "send");
  const stopBtn = btn("Stop", () => { controller?.abort(); }, "sm danger", "stop");
  stopBtn.hidden = true;

  function showQuotePop(src, anchor) {
    fill(quotePop,
      h("div", { style: { fontWeight: 600, color: "var(--text)" } }, `[${src.n}] ${src.paper?.title || "Source"}`),
      h("div.mut.mono", { style: { fontSize: "11.5px", marginTop: "2px" } }, `Page ${src.page || 1}`),
      src.quote ? h("blockquote", src.quote) : null);
    quotePop.hidden = false;
    const r = anchor.getBoundingClientRect();
    const w = quotePop.offsetWidth || 320;
    const ht = quotePop.offsetHeight || 110;
    const left = Math.max(8, Math.min(r.left, window.innerWidth - w - 8));
    const top = r.top - ht - 8 > 8 ? r.top - ht - 8 : Math.min(r.bottom + 8, window.innerHeight - ht - 8);
    quotePop.style.left = `${left}px`;
    quotePop.style.top = `${top}px`;
  }

  function hideQuotePop() { quotePop.hidden = true; }

  function openSource(src) {
    hideQuotePop();
    const q = src.quote ? `&quote=${encodeURIComponent(src.quote.slice(0, 140))}` : "";
    navigate(`/paper/${src.paper.id}?page=${src.page || 1}${q}`);
  }

  // Render Markdown and turn [1], [2] markers into interactive hover/click citation buttons.
  function renderInteractiveAnswer(mdText) {
    const srcByN = new Map();
    for (const s of sources) srcByN.set(Number(s.n), s);

    const container = h("div.md", { html: renderMarkdownHtml(mdText || (streaming ? "Thinking…" : "")) });
    const walker = document.createTreeWalker(container, NodeFilter.SHOW_TEXT);
    const nodes = [];
    let cur;
    while ((cur = walker.nextNode())) {
      if (/\[\d+\]/.test(cur.nodeValue)) nodes.push(cur);
    }
    for (const textNode of nodes) {
      const frag = document.createDocumentFragment();
      const parts = textNode.nodeValue.split(/(\[\d+\])/g);
      for (const part of parts) {
        const m = /^\[(\d+)\]$/.exec(part);
        if (m && srcByN.has(Number(m[1]))) {
          const src = srcByN.get(Number(m[1]));
          const b = h("button.cite-ref", {
            type: "button",
            "aria-label": `Source ${src.n}: ${src.paper?.title || ""}, page ${src.page}`,
            onmouseenter: (e) => showQuotePop(src, e.currentTarget),
            onfocus: (e) => showQuotePop(src, e.currentTarget),
            onmouseleave: hideQuotePop,
            onblur: hideQuotePop,
            onclick: () => openSource(src),
          }, `[${src.n}]`);
          frag.append(b);
        } else {
          frag.append(document.createTextNode(part));
        }
      }
      textNode.replaceWith(frag);
    }
    return container;
  }

  function renderAnswer() {
    if (errMsg) {
      fill(answerWrap, h("div.quiet-note.coral",
        icon("warn", 16),
        h("div.grow", h("strong", "Could not answer"), h("div.mt-xs", errMsg))));
      return;
    }
    if (!answerText && !sources.length && !streaming) {
      fill(answerWrap, h("div.card.stack-sm",
        h("h3", "Grounded in retrieved passages"),
        h("p.mut", "Every claim is marked with a numbered source like [1]. Hover a mark to read the exact quote, or click it to open the PDF at that page.")));
      return;
    }

    const refused = !enough && !streaming;
    const cited = new Set([...answerText.matchAll(/\[(\d+)\]/g)].map((m) => Number(m[1])));
    const used = sources.filter((s) => cited.has(Number(s.n)));
    const rest = sources.filter((s) => !cited.has(Number(s.n)));

    const answerCard = h("div.ask-answer",
      refused ? h("div.quiet-note.amber", icon("info", 15), h("span", answerText || "Your papers don't answer this.")) : renderInteractiveAnswer(answerText),
      h("div.row-between", { style: { fontSize: "12px", borderTop: "1px solid var(--line)", paddingTop: "10px" } },
        h("span.mut", streaming ? "Writing…" : refused ? "It only answers from your papers" : "Check the sources before you rely on it"),
        modelName ? h("span.mut.mono", modelName) : null));

    const row = (s) => h("button.map-list-row", { type: "button", onclick: () => openSource(s) },
      h("div.row-between",
        h("div.row.grow", { style: { minWidth: 0 } },
          h("span.pill.mono", { class: cited.has(Number(s.n)) ? "blossom" : "" }, `[${s.n}]`),
          h("span.truncate", { style: { fontWeight: 600, fontSize: "13.5px" } }, s.paper?.title || "Paper")),
        h("span.pill.mono", `p.${s.page || 1}`)),
      s.paper ? h("div.mut", { style: { fontSize: "12px" } }, [s.paper.authors_short, venueYear(s.paper)].filter(Boolean).join(" · ")) : null,
      s.quote ? h("div.mut", { style: { fontSize: "12.5px", fontStyle: "italic", marginTop: "3px" } }, `“${s.quote}”`) : null);
    const sourcesBlock = streaming || !sources.length ? null : h("div.stack-sm",
      used.length ? h("h3", `Sources (${used.length})`) : null, ...used.map(row),
      rest.length ? h("details.also-read",
        h("summary", refused ? `The closest passages (${rest.length})` : `Also read (${rest.length})`),
        h("div.stack-sm", ...rest.map(row))) : null);

    fill(answerWrap, answerCard, sourcesBlock);
  }

  async function submit() {
    const question = questionIn.value.trim();
    if (!question || streaming) return;
    controller = new AbortController();
    streaming = true;
    answerText = "";
    sources = [];
    enough = true;
    modelName = "";
    errMsg = "";
    submitBtn.hidden = true;
    stopBtn.hidden = false;
    renderAnswer();

    const body = { question, stream: true };
    if (scopeType === "topic" && topicId) body.topic_id = Number(topicId);
    if (scopeType === "paper" && paperId) body.paper_ids = [paperId];

    try {
      await streamPost("/ask", body, (ev) => {
        if (destroyed) return;
        if (ev.type === "sources") {
          sources = ev.sources || [];
          renderAnswer();
        } else if (ev.type === "delta") {
          answerText += ev.text || "";
          renderAnswer();
        } else if (ev.type === "done") {
          if (ev.answer !== undefined) answerText = ev.answer;
          if (ev.enough !== undefined) enough = !!ev.enough;
          if (ev.model) modelName = ev.model;
          streaming = false;                 // the answer is complete even if the connection lingers
          submitBtn.hidden = false;
          stopBtn.hidden = true;
          renderAnswer();
        } else if (ev.type === "error") {
          errMsg = ev.detail || "Answer failed.";
          renderAnswer();
        }
      }, controller.signal);
    } catch (e) {
      if (e.name !== "AbortError") {
        errMsg = e.code === "engine_off"
          ? "The local language model is offline. Check Ollama in Settings → Models."
          : (e.message || "Could not answer.");
        renderAnswer();
        if (e.code !== "engine_off") fail(e);
      }
    } finally {
      streaming = false;
      submitBtn.hidden = false;
      stopBtn.hidden = true;
      if (!destroyed) renderAnswer();
    }
  }

  fill(shell,
    h("div.page-head", { style: { marginBottom: 0 } },
      h("div",
        h("h1", "Ask"),
        h("p", "Ask a question across your library, one topic, or a single paper."))),
    h("div.ask-form",
      h("div.row-wrap", scopeSel, scopeDetailSlot),
      questionIn,
      h("div.row-between",
        h("span.mut", { style: { fontSize: "12px" } }, "Answers cite retrieved passages only."),
        h("div.row", stopBtn, submitBtn))),
    answerWrap);

  renderAnswer();

  const onKey = (e) => {
    if (isTypingFocus() || document.querySelector(".scrim")) return;
    if (e.key === "/") { e.preventDefault(); questionIn.focus(); }
  };
  document.addEventListener("keydown", onKey);

  return () => {
    destroyed = true;
    controller?.abort();
    quotePop.remove();
    document.removeEventListener("keydown", onKey);
  };
}
