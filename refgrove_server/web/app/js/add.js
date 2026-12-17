// Add papers dialog & global drop-anywhere helper (PDFs, folders, paste IDs/links, gatherer command, live job progress).

import { get, post, uploadForm, live } from "./api.js";
import { state, refreshShellData } from "./state.js";
import { h, fill, btn, icon, segmented, dialog, toast, fail, copyText, gathererCommand, STAGE_LABEL, plural } from "./ui.js";

// Recursively extract PDF files from DataTransferItemList (supports folder drops).
export async function extractDroppedPdfs(dataTransfer) {
  const files = [];
  const items = [...(dataTransfer?.items || [])];

  async function walkEntry(entry, prefix = "") {
    if (!entry) return;
    if (entry.isFile) {
      const f = await new Promise((res) => entry.file(res, () => res(null)));
      if (f && (/\.pdf$/i.test(f.name) || f.type === "application/pdf")) {
        f._relPath = prefix ? `${prefix}/${f.name}` : f.name;
        files.push(f);
      }
    } else if (entry.isDirectory) {
      const reader = entry.createReader();
      const readBatch = () => new Promise((res) => reader.readEntries(res, () => res([])));
      let batch = await readBatch();
      while (batch.length) {
        for (const child of batch) {
          await walkEntry(child, prefix ? `${prefix}/${entry.name}` : entry.name);
        }
        batch = await readBatch();
      }
    }
  }

  const entries = items.map((it) => it.webkitGetAsEntry?.()).filter(Boolean);
  if (entries.length) {
    for (const ent of entries) await walkEntry(ent, "");
  } else {
    for (const f of [...(dataTransfer?.files || [])]) {
      if (/\.pdf$/i.test(f.name) || f.type === "application/pdf") {
        f._relPath = f.webkitRelativePath || f.name;
        files.push(f);
      }
    }
  }
  return files;
}

export function openAddDialog({ initialTab = "files", initialFiles = null, navigate = null } = {}) {
  let tab = initialTab;
  const trackedJobs = new Map(); // jobId -> Job
  const notOpenList = [];
  let uploading = false;

  const pane = h("div.stack-v");
  const jobsWrap = h("div.stack-sm");
  const notOpenWrap = h("div.stack-sm");

  function renderJobs() {
    const list = [...trackedJobs.values()].sort((a, b) => (b.id || 0) - (a.id || 0));
    if (!list.length) { fill(jobsWrap); return; }
    fill(jobsWrap,
      h("div.mut", { style: { fontSize: "12px", fontWeight: 600, textTransform: "uppercase", letterSpacing: "0.04em" } }, "Progress"),
      ...list.map((j) => {
        const cls = j.state === "done" ? "leaf" : j.state === "failed" ? "coral" : j.state === "skipped" ? "amber" : "blossom";
        const label = j.state === "running" ? (STAGE_LABEL[j.stage] || j.stage || "Working") : j.state;
        return h("div.card-tight.row-between",
          h("div.grow", { style: { minWidth: 0 } },
            h("div.truncate", { style: { fontWeight: 500, fontSize: "13px" } }, j.name || `Job #${j.id}`),
            j.note ? h("div.mut", { style: { fontSize: "12px" } }, j.note) : null),
          h("div.row",
            h("span", { class: `pill ${cls}` }, label),
            j.paper_id && navigate ? btn("Open", () => { dlg.close(); navigate(`/paper/${j.paper_id}`); }, "xs subtle") : null));
      }));
  }

  function renderNotOpen() {
    if (!notOpenList.length) { fill(notOpenWrap); return; }
    fill(notOpenWrap,
      h("div.quiet-note.amber",
        icon("warn", 15),
        h("div.stack-sm.grow",
          h("strong", "Could not download automatically"),
          ...notOpenList.map((it) => h("div", { style: { fontSize: "12.5px" } },
            it.title || it.text,
            it.why ? h("span.mut", ` — ${it.why}`) : null,
            it.url ? h("a.link", { href: it.url, target: "_blank", rel: "noopener noreferrer", style: { marginLeft: "6px" } }, "Open page") : null)))));
  }

  async function uploadPdfFiles(fileList) {
    const pdfs = [...fileList].filter((f) => /\.pdf$/i.test(f.name) || f.type === "application/pdf");
    if (!pdfs.length) {
      toast("Select one or more PDF files.", { bad: true });
      return;
    }
    uploading = true;
    const batchSize = 8;
    try {
      for (let i = 0; i < pdfs.length; i += batchSize) {
        const slice = pdfs.slice(i, i + batchSize);
        const fd = new FormData();
        const origins = [];
        for (const f of slice) {
          fd.append("file", f, f.name);
          origins.push({ computer: "Web browser", path: f._relPath || f.webkitRelativePath || f.name });
        }
        fd.append("origin", JSON.stringify(origins));
        const r = await uploadForm("/papers", fd);
        for (const j of r.jobs || []) trackedJobs.set(j.id, j);
        renderJobs();
      }
      toast(`Added ${plural(pdfs.length, "file")}. Reading in background.`);
      refreshShellData();
    } catch (e) {
      fail(e);
    } finally {
      uploading = false;
    }
  }

  function drawTab() {
    if (tab === "files") {
      const fileIn = h("input", {
        type: "file",
        accept: ".pdf,application/pdf",
        multiple: true,
        hidden: true,
        onchange: () => { if (fileIn.files?.length) uploadPdfFiles(fileIn.files); fileIn.value = ""; },
      });
      const folderIn = h("input", {
        type: "file",
        webkitdirectory: true,
        directory: true,
        multiple: true,
        hidden: true,
        onchange: () => { if (folderIn.files?.length) uploadPdfFiles(folderIn.files); folderIn.value = ""; },
      });
      const dz = h("div.drop-zone", {
        ondragover: (e) => { e.preventDefault(); dz.classList.add("over"); },
        ondragleave: () => dz.classList.remove("over"),
        ondrop: async (e) => {
          e.preventDefault();
          e.stopPropagation();
          dz.classList.remove("over");
          const pdfs = await extractDroppedPdfs(e.dataTransfer);
          if (pdfs.length) uploadPdfFiles(pdfs);
          else toast("No PDF files found in drop.", { bad: true });
        },
      },
        h("div.row", { style: { justifyContent: "center" } }, icon("upload", 24)),
        h("div", { style: { fontWeight: 600, marginTop: "8px" } }, "Drop PDFs or a folder here"),
        h("p.mut", { style: { fontSize: "12.5px", marginTop: "4px" } }, "Duplicates are recognised automatically. PDFs up to 200 MB each."),
        h("div.row", { style: { justifyContent: "center", marginTop: "14px" } },
          btn("Choose PDFs", () => fileIn.click(), "primary sm", "file"),
          btn("Choose folder", () => folderIn.click(), "sm", "folder")),
        fileIn, folderIn);
      fill(pane, dz, jobsWrap);
    } else if (tab === "links") {
      const ta = h("textarea.in.mono", {
        placeholder: "2401.12345\n10.1145/3589132.3625610\nhttps://arxiv.org/abs/2305.18290",
        rows: 5,
        autofocus: true,
      });
      const addBtn = btn("Fetch papers", async () => {
        const text = ta.value.trim();
        if (!text) return;
        addBtn.disabled = true;
        try {
          const r = await post("/papers/link", { text });
          for (const j of r.jobs || []) trackedJobs.set(j.id, j);
          for (const item of r.not_open || []) notOpenList.push(item);
          renderJobs();
          renderNotOpen();
          if (r.jobs?.length) {
            ta.value = "";
            toast(`Queued ${plural(r.jobs.length, "paper")}.`);
            refreshShellData();
          } else if (!r.not_open?.length) {
            toast("Nothing recognised in pasted lines.", { bad: true });
          }
        } catch (e) { fail(e); }
        finally { addBtn.disabled = false; }
      }, "primary", "download");

      fill(pane,
        h("p.mut", { style: { fontSize: "13px" } }, "Paste arXiv IDs, DOIs, or open PDF links — one per line. Only legal open copies are downloaded."),
        ta,
        h("div.row-between",
          h("span.mut", { style: { fontSize: "12px" } }, state.settings.online ? "Online lookups enabled" : "Enable online lookups in Settings for DOI resolution"),
          addBtn),
        notOpenWrap,
        jobsWrap);
    } else {
      const cmd = gathererCommand();
      const watchCmd = `${cmd} --watch`;
      fill(pane,
        h("p.mut", { style: { fontSize: "13px" } },
          "The gatherer scans folders on any of your computers, filters out non-papers (receipts, slides, forms), and lets you confirm before sending. Originals are never moved or modified."),
        h("div.stack-sm",
          h("span.mut", { style: { fontSize: "12px", fontWeight: 500 } }, "Run once"),
          h("pre.cmd-pre", cmd),
          h("div.row",
            btn("Copy command", () => copyText(cmd, "Command copied."), "primary sm", "copy"),
            btn("Download gather.py", () => window.open("/gather.py", "_blank"), "sm", "download"))),
        h("div.stack-sm",
          h("span.mut", { style: { fontSize: "12px", fontWeight: 500 } }, "Keep watching a folder"),
          h("pre.cmd-pre", watchCmd),
          h("div.row",
            btn("Copy watch command", () => copyText(watchCmd, "Watch command copied."), "sm", "copy"),
            navigate ? btn("Create an add-only API key", () => { dlg.close(); navigate("/settings?tab=ai"); }, "sm ghost", "key") : null)));
    }
  }

  const unsubJob = live.on("job", (ev) => {
    if (!ev.job) return;
    if (trackedJobs.has(ev.job.id) || uploading) {
      trackedJobs.set(ev.job.id, ev.job);
      renderJobs();
    }
  });

  // Also show any currently active server jobs
  get("/jobs?limit=12").then((r) => {
    for (const j of r.jobs || []) {
      if (j.state === "running" || j.state === "waiting") trackedJobs.set(j.id, j);
    }
    renderJobs();
  }).catch(() => {});

  const seg = segmented([
    { value: "files", label: "PDFs / Folder", icon: "upload" },
    { value: "links", label: "Paste IDs & Links", icon: "link" },
    { value: "gather", label: "Gatherer", icon: "terminal" },
  ], tab, (v) => { tab = v; drawTab(); }, "Add method");

  const dlg = dialog({
    title: "Add papers",
    cls: "lg",
    body: h("div.stack-v", seg, pane),
    actions: [{ label: "Done" }],
    onclose: () => unsubJob(),
  });

  drawTab();
  if (initialFiles?.length) uploadPdfFiles(initialFiles);
  return dlg;
}
