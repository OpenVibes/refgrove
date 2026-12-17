// Topics overview (fields as sections, topic cards with 3 covers) and Topic detail (rename, colour, merge, move, unlock).

import { get, post, patch, live } from "../api.js";
import { state, FIELD_COLORS_DARK, allTopics, refreshShellData } from "../state.js";
import { h, fill, btn, ibtn, icon, input, select, field, dialog, toast, fail, plural, paperThumb, venueYear, isTypingFocus } from "../ui.js";
import { openCiteDialog } from "../cite.js";

function colorPickerRow(current, onPick) {
  let chosen = current || FIELD_COLORS_DARK[0];
  const wrap = h("div.row-wrap", { style: { gap: "6px" } });
  const draw = () => fill(wrap, FIELD_COLORS_DARK.map((col) => h("button", {
    type: "button",
    title: col,
    style: {
      width: "24px", height: "24px", borderRadius: "50%", background: col,
      border: col.toLowerCase() === chosen.toLowerCase() ? "2px solid var(--text)" : "2px solid transparent",
      outlineOffset: "2px",
    },
    onclick: () => { chosen = col; draw(); onPick(col); },
  })));
  draw();
  return wrap;
}

export function renderTopics(mount, { navigate, onAdd }) {
  let fields = [];
  let destroyed = false;
  const page = h("div.page");
  fill(mount, page);

  function openEditFieldDialog(f) {
    const nameIn = input({ value: f.name, autofocus: true });
    let pickedColor = f.color || FIELD_COLORS_DARK[0];
    dialog({
      title: "Edit field",
      cls: "sm",
      body: h("div.stack-v",
        field("Field name", nameIn),
        field("Colour", colorPickerRow(pickedColor, (c) => { pickedColor = c; }))),
      actions: [
        { label: "Cancel" },
        {
          label: "Save", cls: "primary", main: true,
          fn: async () => {
            const name = nameIn.value.trim();
            if (!name) return false;
            await patch(`/fields/${f.id}`, { name, color: pickedColor });
            toast("Field updated.");
            refreshShellData();
            load();
          },
        },
      ],
    });
  }

  function openNewTopicDialog() {
    const nameIn = input({ placeholder: "e.g. Tool-use security", autofocus: true });
    const fieldOpts = [{ value: "", label: "Automatic field" }, ...fields.map((f) => ({ value: String(f.id), label: f.name }))];
    let fid = "";
    const fSel = select(fieldOpts, "", (v) => { fid = v; }, { style: { width: "100%" } });
    dialog({
      title: "New topic",
      cls: "sm",
      body: h("div.stack-v",
        field("Topic name", nameIn),
        field("Field", fSel)),
      actions: [
        { label: "Cancel" },
        {
          label: "Create", cls: "primary", main: true,
          fn: async () => {
            const name = nameIn.value.trim();
            if (!name) return false;
            const r = await post("/topics", { name, field_id: fid ? Number(fid) : undefined, paper_ids: [] });
            toast("Topic created.");
            refreshShellData();
            if (r?.topic?.id) navigate(`/topics/${r.topic.id}`);
            else load();
          },
        },
      ],
    });
  }

  function render() {
    const totalTopics = fields.reduce((acc, f) => acc + (f.topics?.length || 0), 0);
    const head = h("div.page-head",
      h("div",
        h("h1", "Topics"),
        h("p", fields.length
          ? `${plural(fields.length, "field")} · ${plural(totalTopics, "topic")}`
          : "Groups discovered across your library.")),
      h("div.row-wrap",
        btn("New topic", openNewTopicDialog, "sm", "plus"),
        btn("Regroup now", async () => {
          try {
            await post("/map/regroup", { names: true });
            toast("Regrouping library…");
          } catch (e) { fail(e); }
        }, "sm subtle", "refresh")));

    if (!fields.length) {
      fill(page, head,
        h("div.card.stack-v", { style: { maxWidth: "480px" } },
          h("h3", "No topics yet"),
          h("p.mut", "Topics form automatically once you have a few embedded papers."),
          h("div.row", btn("Add papers", () => onAdd?.(), "primary sm", "plus"))));
      return;
    }

    const sections = fields.map((f, idx) => {
      const col = f.color || FIELD_COLORS_DARK[idx % FIELD_COLORS_DARK.length];
      return h("section.field-section",
        h("div.field-head",
          h("span.swatch", { style: { background: col, width: "11px", height: "11px" } }),
          h("h2", f.name),
          h("span.pill.mono", plural(f.papers || 0, "paper")),
          f.named_by === "you" ? h("span.pill", "Named by you") : null,
          h("div", { style: { marginLeft: "auto" } },
            ibtn("edit", `Edit ${f.name}`, () => openEditFieldDialog(f), "sm"))),
        h("div.topic-grid", (f.topics || []).map((t) => {
          const yr = t.years?.length === 2
            ? (t.years[0] === t.years[1] ? String(t.years[0]) : `${t.years[0]}–${t.years[1]}`)
            : "";
          return h("button.topic-card", {
            type: "button",
            onclick: () => navigate(`/topics/${t.id}`),
          },
            h("div.row-between",
              h("h3.grow", t.name),
              t.locked ? icon("lock", 13) : null,
              h("span.pill.mono", String(t.papers || 0))),
            t.about ? h("p.topic-about", t.about) : null,
            h("div.row-between", { style: { fontSize: "12px" } },
              h("span.mut.mono", yr),
              t.keywords?.length ? h("span.mut.truncate", { style: { maxWidth: "65%" } }, t.keywords.slice(0, 3).join(" · ")) : null),
            t.covers?.length
              ? h("div.topic-covers", t.covers.slice(0, 3).map((url) =>
                  h("div.topic-cover-thumb", h("img", { src: url, alt: "", loading: "lazy", onerror: (e) => { e.target.remove(); } }))))
              : null);
        })));
    });

    fill(page, head, ...sections);
  }

  async function load() {
    try {
      const r = await get("/topics");
      if (destroyed) return;
      fields = r.fields || [];
      state.fields = fields;
      render();
    } catch (e) {
      if (destroyed) return;
      fill(page, h("div.card", h("p.err-text", e.message)));
    }
  }

  const unsub = live.on("topics", () => { if (!isTypingFocus()) load(); });
  load();

  return () => { destroyed = true; unsub(); };
}

export function renderTopicDetail(mount, { topicId, navigate }) {
  let data = null;
  let destroyed = false;
  const page = h("div.page");
  fill(mount, page);

  function openRenameDialog() {
    const t = data.topic;
    const nameIn = input({ value: t.name, autofocus: true });
    const aboutIn = input({ value: t.about || "", placeholder: "One sentence on what these papers share" });
    let pickedColor = t.color || data.field?.color || FIELD_COLORS_DARK[0];
    let pickedField = String(t.field_id || data.field?.id || "");
    const fSel = select(
      (state.fields || []).map((f) => ({ value: String(f.id), label: f.name })),
      pickedField,
      (v) => { pickedField = v; },
      { style: { width: "100%" } },
    );

    dialog({
      title: "Edit topic",
      cls: "sm",
      body: h("div.stack-v",
        field("Name", nameIn),
        field("Description", aboutIn),
        field("Field", fSel),
        field("Colour", colorPickerRow(pickedColor, (c) => { pickedColor = c; }))),
      actions: [
        { label: "Cancel" },
        {
          label: "Save", cls: "primary", main: true,
          fn: async () => {
            await patch(`/topics/${t.id}`, {
              name: nameIn.value.trim() || t.name,
              about: aboutIn.value.trim() || null,
              color: pickedColor,
              field_id: pickedField ? Number(pickedField) : undefined,
            });
            toast("Topic updated.");
            refreshShellData();
            load();
          },
        },
      ],
    });
  }

  function openMergeDialog() {
    const others = allTopics().filter((x) => x.id !== data.topic.id);
    if (!others.length) { toast("No other topics to merge into.", { bad: true }); return; }
    let targetId = String(others[0].id);
    const sel = select(others.map((o) => ({ value: String(o.id), label: `${o.field_name} › ${o.name}` })), targetId, (v) => { targetId = v; }, { style: { width: "100%" } });
    dialog({
      title: "Merge topic",
      cls: "sm",
      body: h("div.stack-v",
        h("p.mut", `Move all papers from “${data.topic.name}” into another topic:`),
        field("Merge into", sel)),
      actions: [
        { label: "Cancel" },
        {
          label: "Merge", cls: "primary", main: true,
          fn: async () => {
            await post("/topics/merge", { ids: [data.topic.id], into: Number(targetId) });
            toast("Topics merged.");
            refreshShellData();
            navigate(`/topics/${targetId}`);
          },
        },
      ],
    });
  }

  function openMovePaperDialog(paper) {
    const others = allTopics().filter((x) => x.id !== data.topic.id);
    if (!others.length) return;
    let targetId = String(others[0].id);
    const sel = select(others.map((o) => ({ value: String(o.id), label: `${o.field_name} › ${o.name}` })), targetId, (v) => { targetId = v; }, { style: { width: "100%" } });
    dialog({
      title: "Move paper",
      cls: "sm",
      body: h("div.stack-v",
        h("p.mut", paper.title),
        field("Destination topic", sel)),
      actions: [
        { label: "Cancel" },
        {
          label: "Move", cls: "primary", main: true,
          fn: async () => {
            await post(`/topics/${targetId}/papers`, { paper_ids: [paper.id] });
            toast("Paper moved and pinned.");
            load();
          },
        },
      ],
    });
  }

  function render() {
    const { topic: t, field: f, papers = [], near = [], cites_out = [] } = data;
    const col = t.color || f?.color || "#FF9DB0";
    const yr = t.years?.length === 2
      ? (t.years[0] === t.years[1] ? String(t.years[0]) : `${t.years[0]}–${t.years[1]}`)
      : "";

    const head = h("div.stack-v", { style: { marginBottom: "20px" } },
      h("div.row",
        h("a.btn.xs.ghost", { href: "#/topics", onclick: (e) => { e.preventDefault(); navigate("/topics"); } }, icon("left", 13), "Topics"),
        f ? h("span.pill", h("span.swatch", { style: { background: col } }), f.name) : null,
        yr ? h("span.pill.mono", yr) : null,
        t.locked ? h("span.pill", icon("lock", 11), "Pinned name") : null),
      h("div.page-head", { style: { marginBottom: 0 } },
        h("div",
          h("h1", t.name),
          t.about ? h("p", t.about) : null),
        h("div.row-wrap",
          btn("Ask topic", () => navigate(`/ask?topic=${t.id}`), "primary sm", "ask"),
          btn("Cite topic", () => openCiteDialog({ topic: t.id, title: `Cite · ${t.name}` }), "sm", "quote"),
          btn("Edit", openRenameDialog, "sm", "edit"),
          btn("Merge", openMergeDialog, "sm", "merge"),
          t.locked ? btn("Unlock", async () => {
            try { await post(`/topics/${t.id}/unlock`, {}); toast("Topic unlocked for automatic regrouping."); load(); }
            catch (e) { fail(e); }
          }, "sm ghost", "unlock") : null)),
      t.keywords?.length ? h("div.row-wrap", t.keywords.map((k) => h("span.pill", k))) : null);

    const nearBlock = near.length ? h("div.card-tight.row-wrap", { style: { marginBottom: "16px" } },
      h("span.mut", { style: { fontSize: "12px", fontWeight: 600 } }, "Nearby topics:"),
      ...near.map((n) => h("button.pill.btn-pill", {
        type: "button",
        onclick: () => navigate(`/topics/${n.topic.id}`),
      }, n.topic.name, h("span.mono.mut", `${Math.round((n.score || 0) * 100)}%`)))) : null;

    const citesBlock = cites_out.length ? h("div.card-tight.row-wrap", { style: { marginBottom: "16px" } },
      h("span.mut", { style: { fontSize: "12px", fontWeight: 600 } }, "Cites topics:"),
      ...cites_out.map((c) => {
        const target = allTopics().find((x) => x.id === c.topic_id);
        return h("button.pill.btn-pill", {
          type: "button",
          onclick: () => navigate(`/topics/${c.topic_id}`),
        }, target?.name || `Topic #${c.topic_id}`, h("span.mono.mut", String(c.count)));
      })) : null;

    const list = h("div.paper-list",
      papers.length
        ? papers.map((p) => h("div.paper-row",
            paperThumb(p),
            h("div.grow", { style: { minWidth: 0 } },
              h("a.paper-title-link", {
                href: `#/paper/${p.id}`,
                onclick: (e) => { e.preventDefault(); navigate(`/paper/${p.id}`); },
              }, p.title),
              h("div.paper-meta", [p.authors_short, venueYear(p)].filter(Boolean).join(" · ") || "Unknown authors"),
              h("div.paper-badges",
                p.published === "preprint" ? h("span.pill.amber", "Preprint") : null,
                p.mine ? h("span.pill.blossom", "Yours") : null,
                p.needs_check ? h("span.pill.amber", "Check title") : null,
                p.cited_by ? h("span.pill.mono", `Cited by ${p.cited_by}`) : null)),
            h("div.paper-row-right",
              btn("Move", () => openMovePaperDialog(p), "xs subtle"))))
        : h("div.card", h("p.mut", "No papers in this topic yet.")));

    fill(page, head, nearBlock, citesBlock, list);
  }

  async function load() {
    try {
      const r = await get(`/topics/${topicId}`);
      if (destroyed) return;
      data = r;
      render();
    } catch (e) {
      if (destroyed) return;
      fill(page, h("div.card", h("p.err-text", e.message)));
    }
  }

  load();
  return () => { destroyed = true; };
}
