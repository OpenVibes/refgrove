// Cite dialog: BibTeX, RIS, IEEE, APA, MLA, Chicago, CSL-JSON with published-only switch.

import { get, qs } from "./api.js";
import { h, fill, btn, icon, segmented, toggle, dialog, copyText, fail, plural } from "./ui.js";

const STYLES = [
  { value: "bibtex", label: "BibTeX" },
  { value: "ris", label: "RIS" },
  { value: "ieee", label: "IEEE" },
  { value: "apa", label: "APA" },
  { value: "mla", label: "MLA" },
  { value: "chicago", label: "Chicago" },
  { value: "csl", label: "CSL-JSON" },
];

export function openCiteDialog({ ids = null, topic = null, tag = null, title = "Cite" } = {}) {
  let style = "bibtex";
  let publishedOnly = false;
  let lastText = "";

  const preEl = h("pre.cite-pre", "Loading…");
  const countEl = h("span.mut.mono", { style: { fontSize: "12px" } }, "");
  const notesEl = h("div.stack-sm");

  async function refresh() {
    preEl.textContent = "Loading…";
    fill(notesEl);
    try {
      const params = {
        style,
        published_only: publishedOnly ? 1 : 0,
      };
      if (ids?.length) params.ids = ids.join(",");
      else if (topic) params.topic = topic;
      else if (tag) params.tag = tag;
      const r = await get("/cite" + qs(params));
      lastText = r.text || "";
      preEl.textContent = lastText || "(No matching entries.)";
      countEl.textContent = plural(r.count || 0, "entry", "entries");

      if (r.swapped?.length) {
        notesEl.append(h("div.quiet-note",
          icon("check", 14),
          h("div.stack-sm.grow",
            h("strong", `Swapped ${plural(r.swapped.length, "preprint")} for published version`),
            ...r.swapped.map((s) => h("div", { style: { fontSize: "12.5px" } },
              s.title, s.venue ? h("span.mut", ` — ${s.venue}`) : null)))));
      }
      if (r.left_out?.length) {
        notesEl.append(h("div.quiet-note.amber",
          icon("warn", 14),
          h("div.stack-sm.grow",
            h("strong", `Left out ${plural(r.left_out.length, "paper")}`),
            ...r.left_out.map((o) => h("div", { style: { fontSize: "12.5px" } },
              o.title, o.why ? h("span.mut", ` (${o.why})`) : null)))));
      }
    } catch (e) {
      preEl.textContent = e.message || "Could not format citations.";
      fail(e);
    }
  }

  const downloadUrl = () => {
    const params = { style, published_only: publishedOnly ? 1 : 0, download: 1 };
    if (ids?.length) params.ids = ids.join(",");
    else if (topic) params.topic = topic;
    else if (tag) params.tag = tag;
    return "/api/v1/cite" + qs(params);
  };

  const styleSeg = segmented(STYLES, style, (v) => { style = v; refresh(); }, "Citation style");
  const pubToggle = toggle(publishedOnly, (on) => { publishedOnly = on; refresh(); }, "Published work only");

  const body = h("div.stack-v",
    h("div.row-wrap", { style: { justifyContent: "space-between" } },
      styleSeg,
      countEl),
    h("div.row-between", {
      style: { padding: "8px 10px", background: "var(--ink)", border: "1px solid var(--line)", borderRadius: "var(--r-sm)" },
    },
      h("div",
        h("div", { style: { fontWeight: 500, fontSize: "13px" } }, "Published work only"),
        h("div.mut", { style: { fontSize: "12px" } }, "Leaves preprints out and swaps in published versions when known.")),
      pubToggle),
    preEl,
    notesEl);

  dialog({
    title,
    cls: "lg",
    body,
    actions: [
      { label: "Download", icon: "download", fn: () => { window.open(downloadUrl(), "_blank"); return false; } },
      { label: "Copy", icon: "copy", cls: "primary", main: true, fn: async () => { if (lastText) await copyText(lastText, "Citations copied."); return false; } },
      { label: "Close" },
    ],
  });

  refresh();
}
