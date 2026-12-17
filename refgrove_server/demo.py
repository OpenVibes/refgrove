"""`refgrove demo`: a throwaway server full of made-up papers, for trying Refgrove out, screenshots and the film.

The papers (`demo_data/`) go through the real pipeline; only GROBID, the models and the internet are played by the data.
The finished library is kept in the temp folder, so the second start takes a second. The format is in demo_data/README.md.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import logging
import math
import os
import re
import shutil
import tempfile
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np

from . import __version__
from .config import Settings
from .core import Core
from .db import Actor, jdump
from .engine import pdf as epdf
from .engine import titles as etitles
from .library import LIVE, PALETTE
from .services import Services

log = logging.getLogger("refgrove.demo")

EMAIL, PASSWORD, NAME = "demo@example.com", "demo-password-1", "Maya Lind"
TICK_S = 25.0
DAY = 86400.0
WORD = re.compile(r"[a-z][a-z\-]{2,}")
STOP = set("the and for with from that this are was were has have not but how why what which when who our your its their they into "
           "than then over under between about does did can could would should papers paper study studies use uses using".split())


class DemoData:
    def __init__(self, folder: Path | None = None):
        self.folder = folder or Path(__file__).parent / "demo_data"
        raw = (self.folder / "library.json").read_bytes()
        d = json.loads(raw)
        self.hash = hashlib.sha256(raw + (self.folder / "vectors.npz").read_bytes() + (self.folder / "pdfs.py").read_bytes()
                                   + Path(__file__).read_bytes() + __version__.encode()).hexdigest()[:16]
        self.fields, self.papers, self.works = d["fields"], d["papers"], d.get("works", [])
        self.answers = d.get("answers", [])
        self.by_id = {p["id"]: p for p in self.papers}
        self.work_by_id = {w["id"]: w for w in self.works}
        z = np.load(self.folder / "vectors.npz", allow_pickle=False)
        ids = [str(i) for i in z["ids"]]
        m = z["vectors"].astype(np.float32)
        self.vectors = m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-6)
        self.row = {i: k for k, i in enumerate(ids)}
        self.map2 = {i: z["map2"][k] for i, k in self.row.items()}
        self.map3 = {i: z["map3"][k] for i, k in self.row.items()}
        self.by_title = {etitles.norm(p["title"]): p for p in self.papers}
        self.words = [Counter(self.tokens(f"{self.by_id[i]['title']} {self.by_id[i]['title']} {self.by_id[i]['abstract']}")) for i in ids]
        seen = Counter(w for c in self.words for w in c)
        self.idf = {w: math.log(1 + len(ids) / n) for w, n in seen.items()}

    @staticmethod
    def tokens(text: str) -> list[str]:
        return [w.rstrip("s") for w in WORD.findall((text or "").lower()) if w not in STOP]

    def pdf_writer(self) -> Any:
        spec = importlib.util.spec_from_file_location("refgrove_demo_pdfs", self.folder / "pdfs.py")
        mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        return mod

    def query_vector(self, text: str) -> np.ndarray:
        """Where a text belongs: the vectors of the papers that share its rarer words, weighted by how much they share."""
        q = set(self.tokens(text))
        s = np.array([sum(self.idf.get(w, 0) * min(c[w], 3) for w in q if w in c) / (1 + math.log(1 + sum(c.values()))) for c in self.words])
        if not s.any():
            return self.vectors.mean(axis=0)
        top = np.argsort(-s)[:5]
        v = (self.vectors[top] * (s[top] ** 2)[:, None]).sum(axis=0)
        return v / max(float(np.linalg.norm(v)), 1e-6)

    def record(self, r: dict[str, Any]) -> dict[str, Any]:
        """A paper or an outside work the way the online catalogues would describe it."""
        doi, arxiv = r.get("doi"), r.get("arxiv")
        links = ([{"kind": "doi", "label": "DOI", "url": f"https://doi.org/{doi}"}] if doi else []) + (
            [{"kind": "arxiv", "label": "arXiv", "url": f"https://arxiv.org/abs/{arxiv}"}] if arxiv else [])
        return {"doi": doi, "arxiv": arxiv, "title": r["title"], "authors": list(r["authors"]), "year": r["year"], "venue": r.get("venue"),
                "kind": r.get("kind", "journal"), "published": r.get("published", "published"), "world_citations": r.get("world_citations"),
                "open_pdf": "https://example.org/open.pdf" if r.get("open_pdf") else None, "references": [], "links": links,
                "published_version": r.get("published_version")}


class DemoLookup:
    trouble = False

    def __init__(self, data: DemoData):
        self.d = data
        every = [*data.papers, *data.works]
        self.ids = {r[k].lower(): r for r in every for k in ("doi", "arxiv") if r.get(k)}
        self.titles = {etitles.norm(r["title"]): r for r in every}

    def _out(self, r: dict[str, Any] | None) -> dict[str, Any] | None:
        return self.d.record(r) if r else None

    def by_doi(self, doi: str) -> dict[str, Any] | None:
        return self._out(self.ids.get((doi or "").lower()))

    by_arxiv = by_doi

    def by_title(self, title: str, first: Any = None, year: Any = None, full: bool = True, page: str = "") -> dict[str, Any] | None:
        return self._out(self.titles.get(etitles.norm(title)))

    def by_arxiv_title(self, *a: Any, **kw: Any) -> None:
        return None

    def resolve(self, text: str) -> dict[str, Any]:
        r = self.ids.get((text or "").strip().lower())
        return {"title": r["title"] if r else None, "pdf_url": None, "url": text, "why": "The demo doesn't fetch papers from the internet."}


class DemoServices(Services):
    def __init__(self, settings: Settings, data: DemoData):
        super().__init__(settings, None)
        self.d, self._lk = data, DemoLookup(data)
        self.quick = False                        # while building: read PDFs in this process

    def _known(self, title: str | None) -> dict[str, Any] | None:
        return self.d.by_title.get(etitles.norm(title))

    def read_pdf(self, path: Path | str) -> dict[str, Any]:
        return epdf.read(str(path)) if self.quick else super().read_pdf(path)

    def cover_pdf(self, path: Path | str, width: int = 480) -> bytes | None:
        return epdf.cover(str(path), width=width) if self.quick else super().cover_pdf(path, width)

    def grobid_alive(self) -> str | None:
        return "demo"

    def grobid_process(self, pdf_bytes: bytes) -> str:
        with tempfile.NamedTemporaryFile(suffix=".pdf") as f:
            f.write(pdf_bytes)
            f.flush()
            got = self.read_pdf(f.name)
        return " ".join((got.get("texts") or [""])[0].split())

    def grobid_parse(self, tei: str) -> dict[str, Any]:
        page = etitles.norm(tei)[:1500]
        p = next((p for t, p in self.d.by_title.items() if t in page), None)
        empty = {"title": None, "authors": [], "abstract": None, "doi": None, "arxiv": None, "year": None, "venue": None, "keywords": [],
                 "sections": [], "code": [], "data": [], "references": []}
        if not p:
            return empty
        refs = []
        for n, r in enumerate(p["references"], 1):
            w = self.d.by_id.get(r["paper"]) if r.get("paper") else self.d.work_by_id[r["work"]]
            raw = f"{', '.join(w['authors'])} ({w['year']}). {w['title']}. {w.get('venue') or 'arXiv'}."
            refs.append({"n": n, "raw": raw, "title": w["title"], "authors": w["authors"], "year": w["year"], "venue": w.get("venue"),
                         "doi": w.get("doi"), "arxiv": w.get("arxiv"), "pages_cited": r.get("pages") or [1 + n % max(1, p["pages"] - 1)]})
        return {**empty, "title": p["title"], "authors": [{"name": a, "orcid": None} for a in p["authors"]], "abstract": p["abstract"],
                "doi": p.get("doi"), "arxiv": p.get("arxiv"), "year": p["year"], "venue": p.get("venue"), "keywords": p["keywords"],
                "sections": p["sections"], "code": [p["code"]] if p.get("code") else [], "references": refs}

    def lookup(self, *, openalex_key: str | None = None, contact: str | None = None) -> Any:
        return self._lk

    def embed_papers(self, papers: list[dict[str, Any]]) -> np.ndarray:
        out = []
        for p in papers:
            k = self._known(p["title"])
            out.append(self.d.vectors[self.d.row[k["id"]]] if k else self.d.query_vector(f"{p['title']} {p.get('abstract') or p.get('text') or ''}"))
        return np.array(out, dtype=np.float32)

    def embed_queries(self, texts: list[str], kind: str = "paper") -> np.ndarray:
        return np.array([self.d.query_vector(t) for t in texts], dtype=np.float32)

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        raise OSError("the demo searches passages by words")

    def ollama_models(self) -> tuple[bool, set[str]]:
        return True, {self.settings.embed_model.lower(), self.settings.model.lower()}

    def llm_ask(self, *a: Any, **kw: Any) -> str:
        raise OSError("no language model in the demo")

    def summarise(self, paper: dict[str, Any]) -> dict[str, Any]:
        p = self._known(paper["title"])
        if p:
            return {"tldr": p["tldr"], "keywords": p["keywords"], **{k: p["summary"].get(k) for k in ("problem", "approach", "data", "findings", "limits")}}
        first = re.split(r"(?<=[.!?])\s", (paper.get("abstract") or paper["title"]).strip())[0]
        return {"tldr": first[:240], "keywords": [], "problem": None, "approach": None, "data": None, "findings": None, "limits": None}

    def answer(self, question: str) -> dict[str, Any] | None:
        """The prepared answer that fits a question, if one does."""
        q = set(self.d.tokens(question))
        best, score = None, 0.0
        for a in self.d.answers:
            own = set(self.d.tokens(a["question"]))
            words = own | set(self.d.tokens(" ".join(a.get("keywords") or [])))
            s = len(q & words) / max(1, len(q))
            if s >= 0.6 and len(q & own) / max(1, len(own)) >= 0.5 and s > score:   # alike both ways, not just sharing two words
                best, score = a, s
        return best


# ------------------------------------------------------------------ building the library

def build(data: DemoData, folder: Path) -> None:
    """Run every paper through the pipeline into folder/{data,storage}, then place the map, topics and owner's marks."""
    st = Settings(data=folder / "data", store_dir=folder / "storage", run_background=False, online=True, inbox_stable_s=0,
                  regroup_after_s=86400)
    svc = DemoServices(st, data)
    svc.quick = True
    core = Core(st, svc=svc)
    core.auth.register(EMAIL, PASSWORD, NAME)
    pdfs = folder / "pdfs"
    pdfs.mkdir(parents=True, exist_ok=True)
    writer = data.pdf_writer()
    now = time.time()
    me = Actor(NAME, "web")
    agent = Actor("Claude", "mcp")
    pid: dict[str, int] = {}
    events: list[tuple[float, Any]] = []

    def add(p: dict[str, Any], name: str, layout: str | None = None) -> None:
        path = pdfs / name
        writer.write_pdf(data, p, path, layout=layout)
        size = path.stat().st_size
        got = core.ingest_local_file(path, name, actor_who=NAME, via="web", mine=bool(p.get("mine")), found=p.get("found") if not layout else None)
        core.pipeline.drain()
        if not layout:
            pid[p["id"]] = got["paper_id"]
        log.debug("%s %d bytes", name, size)

    def mark(p: dict[str, Any], who: Actor, **patch: Any) -> None:
        core.edits.update(pid[p["id"]], patch, who)

    for p in data.papers:
        if p.get("later"):
            continue
        t = now - float(p["added_days_ago"]) * DAY
        files = p.get("files") or [f"{p['id']}.pdf"]
        events.append((t, lambda p=p, f=files: add(p, f[0])))
        for k, extra in enumerate(files[1:], 1):
            events.append((t + (2 + k) * DAY / 4, lambda p=p, f=extra: add(p, f, layout="preprint")))
        after = min(now - 1800, t + DAY * (0.3 + (len(p["title"]) % 7) / 3))
        if p.get("tags"):
            events.append((after, lambda p=p: mark(p, agent if len(p["title"]) % 3 == 0 else me, tags=p["tags"])))
        if p.get("status", "none") != "none" or p.get("starred"):
            patch = {k: p[k] for k in ("status", "starred") if p.get(k) and p[k] != "none"}
            events.append((after + 900, lambda p=p, patch=patch: mark(p, me, **patch)))
        if p.get("note"):
            events.append((min(now - 900, after + 5400), lambda p=p: mark(p, me, note=p["note"])))
    last_activity = 0
    for t, fn in sorted(events, key=lambda e: e[0]):
        fn()
        core.db.x("UPDATE activity SET at=? WHERE id>?", (t, last_activity))
        last_activity = core.db.val("SELECT MAX(id) FROM activity", default=0)
    core.pipeline.drain(max_steps=20000)

    while core.sources.step():
        pass
    core.sources.flush()

    with core.db.tx():
        for p in data.papers:
            if p["id"] not in pid:
                continue
            i, t = pid[p["id"]], now - float(p["added_days_ago"]) * DAY
            x, y = (float(v) for v in data.map2[p["id"]])
            x3, y3, z3 = (float(v) for v in data.map3[p["id"]])
            core.db.x("UPDATE papers SET x=?, y=?, x3=?, y3=?, z3=?, added_at=?, updated_at=?, stage_at=? WHERE id=?", (x, y, x3, y3, z3, t, t, t, i))
            core.db.x("UPDATE files SET added_at=? WHERE paper_id=?", (t, i))
            if p.get("needs_check"):
                core.db.x("UPDATE papers SET needs_check=1, title_confidence=0.45, title_options=? WHERE id=?", (jdump(p.get("title_options") or []), i))
        core.db.x("UPDATE papers SET field_id=NULL, topic_id=NULL")
        core.db.x("DELETE FROM topics")
        core.db.x("DELETE FROM fields")
        for n, f in enumerate(data.fields):
            mine = [p for p in data.papers if p["field"] == f["name"] and p["id"] in pid]
            c = np.array([data.map2[p["id"]] for p in mine]).mean(axis=0)
            fid = core.db.x("INSERT INTO fields(key, name, color, named_by, x, y) VALUES(?,?,?,'ai',?,?)",
                            (f"f{n}", f["name"], f.get("color") or PALETTE[n % len(PALETTE)], float(c[0]), float(c[1]))).lastrowid
            for k, t in enumerate(f["topics"]):
                members = [p for p in mine if p["topic"] == t["name"]]
                pts = [[float(v) for v in data.map2[p["id"]]] for p in members]
                cx, cy = np.array(pts).mean(axis=0)
                tid = core.db.x("INSERT INTO topics(field_id, key, name, about, keywords, named_by, x, y, hull) VALUES(?,?,?,?,?,'ai',?,?,?)",
                                (fid, f"f{n}t{k}", t["name"], t["about"], jdump(t["keywords"]), float(cx), float(cy), jdump(svc.hull(pts)))).lastrowid
                for p in members:
                    core.db.x("UPDATE papers SET field_id=?, topic_id=? WHERE id=?", (fid, tid, pid[p["id"]]))
        core.db.x("UPDATE jobs SET at=?, created_at=?", (now - 3600, now - 3600))
        core.db.set_meta("calibration", svc.calibrate(data.vectors))
    for key in ("map_version", "topics_version"):
        core.db.bump(key)
    late = folder / "later"
    late.mkdir(exist_ok=True)
    for p in data.papers:
        if p.get("later"):
            writer.write_pdf(data, p, late / (p.get("files") or [f"{p['id']}.pdf"])[0], layout=None)
    bad = core.db.q(f"SELECT p.id, p.title, p.stage, p.problem FROM papers p WHERE {LIVE} AND p.stage!='ready'")
    if bad or core.db.val(f"SELECT COUNT(*) FROM papers p WHERE {LIVE}") != len(pid):
        raise RuntimeError(f"the demo library didn't come out right: {bad[:3]}")
    core.db.close()


def template(data: DemoData) -> Path:
    """The finished library, built once per version of the data."""
    base = Path(os.environ.get("REFGROVE_DEMO_CACHE") or Path(tempfile.gettempdir()) / f"refgrove-demo-{os.getuid()}")
    done = base / data.hash
    if not (done / "ok").exists():
        print("Making the demo library (only the first time)…", flush=True)
        base.mkdir(parents=True, exist_ok=True)
        for old in base.iterdir():
            shutil.rmtree(old, ignore_errors=True)
        work = base / f"{data.hash}.part"
        build(data, work)
        (work / "ok").write_text("ok")
        work.rename(done)
    return done


def make_core(folder: Path, data: DemoData, *, background: bool = True) -> Core:
    """A server's core on a private copy of the demo library in `folder`."""
    shutil.copytree(template(data), folder, dirs_exist_ok=True)
    st = Settings(data=folder / "data", store_dir=folder / "storage", online=True, run_background=background,
                  inbox_stable_s=1, regroup_after_s=86400)
    svc = DemoServices(st, data)
    core = Core(st, svc=svc)
    ids = {etitles.norm(r["title"]): r["id"] for r in core.db.q(f"SELECT p.id, p.title FROM papers p WHERE {LIVE}")}

    def prepared(question: str) -> dict[str, Any] | None:
        a = svc.answer(question)
        return a and {"answer": a["answer"], "enough": a.get("enough", True), "sources": [
            {"paper_id": ids[etitles.norm(data.by_id[s["paper"]]["title"])], "page": s["page"], "quote": s["text"]} for s in a["sources"]]}

    core.search.prepared = prepared
    return core


def ticker(core: Core, folder: Path, stop: threading.Event, every: float = TICK_S) -> None:
    """Drop the held-back papers in one by one."""
    for path in sorted(folder.glob("*.pdf")):
        if stop.wait(every):
            return
        core.ingest_local_file(path, path.name, actor_who=NAME, via="web")


def run_demo(host: str | None = None, port: int | None = None) -> int:
    import uvicorn

    from .app import create_app

    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    data = DemoData()
    stop = threading.Event()
    with tempfile.TemporaryDirectory(prefix="refgrove-demo-run-") as tmp:
        tick = os.environ.get("REFGROVE_DEMO_TICK", "").strip().lower() in ("1", "on", "true", "yes")
        core = make_core(Path(tmp), data)
        app = create_app(core=core)
        if tick:
            threading.Thread(target=ticker, args=(core, Path(tmp) / "later", stop), daemon=True).start()
        host, port = host or "127.0.0.1", port or 8961
        print(f"Refgrove demo: http://{host}:{port}/app/  ({EMAIL} / {PASSWORD}). Everything in it is made up; it's gone when you stop it.",
              flush=True)
        uvicorn.run(app, host=host, port=port, log_level="warning", access_log=False, timeout_graceful_shutdown=3)
        stop.set()
    return 0
