// Missing papers screen: works cited by 2+ papers in your library that you don't have yet.

import { get, post, qs, live } from "../api.js";
import { refreshShellData } from "../state.js";
import { h, fill, btn, icon, select, toast, fail, plural, venueYear } from "../ui.js";

export function renderMissing(mount, { navigate }) {
  let minCount = 2;
  let items = [];
  let total = 0;
  let nextCursor = null;
  let loading = false;
  let destroyed = false;

  const page = h("div.page");
  fill(mount, page);
  const countLbl = h("p", "Loading…");
  const listEl = h("div.stack-v");
  const footEl = h("div.mt-md");

  const minSel = select([
    { value: "2", label: "Cited by 2+" },
    { value: "3", label: "Cited by 3+" },
    { value: "5", label: "Cited by 5+" },
  ], String(minCount), (v) => { minCount = Number(v); load(true); }, { class: "sm", "aria-label": "Minimum citations" });

  function render() {
    countLbl.textContent = `${plural(total, "work")} cited by ${minCount} or more of your papers.`;
    if (!items.length && !loading) {
      fill(listEl, h("div.card",
        h("h3", "Nothing missing here"),
        h("p.mut.mt-xs", "Either your library already holds the heavily-cited works, or papers are still reading their reference lists.")));
      fill(footEl);
      return;
    }

    fill(listEl, items.map((m) => {
      const getBtn = btn("Get it", async () => {
        getBtn.disabled = true;
        try {
          await post(`/missing/${encodeURIComponent(m.key)}/get`, {});
          toast(`Downloading “${m.title}”…`);
          items = items.filter((x) => x.key !== m.key);
          total = Math.max(0, total - 1);
          render();
          refreshShellData();
        } catch (e) {
          if (e.status === 409 && e.code === "not_open") {
            const url = e.data?.url || m.url;
            toast("No open PDF copy found.", {
              bad: true,
              action: url ? { label: "Open page", fn: () => window.open(url, "_blank") } : null,
            });
          } else {
            fail(e);
          }
          getBtn.disabled = false;
        }
      }, m.open_pdf === false ? "sm subtle" : "sm primary", "download");

      const dismissBtn = btn("Dismiss", async () => {
        try {
          await post(`/missing/${encodeURIComponent(m.key)}/dismiss`, {});
          items = items.filter((x) => x.key !== m.key);
          total = Math.max(0, total - 1);
          render();
          refreshShellData();
        } catch (e) { fail(e); }
      }, "sm ghost");

      return h("article.card",
        h("div.row-between.missing-head",
          h("div.grow", { style: { minWidth: 0 } },
            h("div.row-wrap",
              h("span.pill.blossom.mono", `Cited by ${m.count}`),
              m.preprint ? h("span.pill.amber", "Preprint") : null,
              m.doi ? h("span.pill.mono", m.doi) : null,
              m.arxiv_id ? h("span.pill.mono", `arXiv:${m.arxiv_id}`) : null,
              m.open_pdf === true ? h("span.pill.leaf", "Open PDF") : null),
            h("h3.mt-sm", { style: { fontSize: "15.5px" } }, m.title),
            h("div.paper-meta", [m.authors_short, venueYear(m)].filter(Boolean).join(" · "))),
          h("div.row", { style: { flexShrink: 0 } },
            getBtn,
            m.url ? h("a.btn.sm.subtle", { href: m.url, target: "_blank", rel: "noopener noreferrer" }, icon("ext", 13), "Link") : null,
            dismissBtn)),
        m.cited_by?.length ? h("div.row-wrap.mt-sm",
          h("span.mut", { style: { fontSize: "12px" } }, "Cited in:"),
          ...m.cited_by.map((p) => h("button.pill.btn-pill", {
            type: "button",
            onclick: () => navigate(`/paper/${p.id}`),
          }, p.title.length > 44 ? p.title.slice(0, 43) + "…" : p.title))) : null);
    }));

    fill(footEl, nextCursor
      ? btn(loading ? "Loading…" : "Load more", () => load(false), "subtle", null, { disabled: loading })
      : null);
  }

  async function load(reset = true) {
    loading = true;
    try {
      const r = await get("/missing" + qs({ min: minCount, limit: 60, cursor: reset ? undefined : nextCursor }));
      if (destroyed) return;
      items = reset ? (r.missing || []) : [...items, ...(r.missing || [])];
      total = r.total ?? items.length;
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
      h("div", h("h1", "Missing"), countLbl),
      minSel),
    listEl,
    footEl);

  // Links and titles for cited works arrive in the background; don't pull the list from under a longer read
  const unsub = live.on("missing", () => { if (items.length <= 60 && window.scrollY < 40) load(true); });

  load(true);
  return () => { destroyed = true; unsub(); };
}
