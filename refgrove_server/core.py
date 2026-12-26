"""Central coordinator wiring DB, Auth, Store, Bus, Services, Vectors, Activity, Library, Edits, Search and Pipeline."""

from __future__ import annotations

import json
import os
import re
import time
import zipfile
from pathlib import Path
from typing import Any

import numpy as np

from .activity import Activity
from .auth import Auth
from .bus import Bus
from .changes import Changes
from .config import Settings
from .db import DB, SYSTEM, Actor, Conflict, Invalid, NotFound, jdump, jload, marks
from .edits import Edits
from .library import LIVE, Library
from .notify import Notifier
from .pipeline import Pipeline
from .search import Search
from .services import Services
from .sources import Sources
from .store import Store, file_base, safe_component, sha256_file, surname
from .vectors import Index, paper_index, passage_index, unpack

ALLOWED_SETTINGS = ("online", "contact", "summaries", "ocr", "regroup_after_s", "theme")


def _dir_bytes(path: Path) -> int:
    total = 0
    if not path.exists():
        return 0
    for dp, _, files in os.walk(path):
        for f in files:
            try:
                total += (Path(dp) / f).stat().st_size
            except OSError:
                pass
    return total


def _merge_found(existing: list[dict[str, Any]], incoming: list[dict[str, Any]]) -> list[dict[str, Any]]:
    out = list(existing)
    seen = {(x.get("computer"), x.get("path")) for x in out if isinstance(x, dict)}
    for item in incoming:
        if not isinstance(item, dict):
            continue
        comp = str(item.get("computer") or "").strip()[:120]
        path = str(item.get("path") or "").strip()[:1000]
        if not comp and not path:
            continue
        key = (comp, path)
        if key not in seen:
            seen.add(key)
            out.append({"computer": comp, "path": path})
    return out


class Core:
    def __init__(self, settings: Settings, svc: Services | None = None):
        self.settings = settings
        self.settings.data.mkdir(parents=True, exist_ok=True)
        (self.settings.data / "covers").mkdir(parents=True, exist_ok=True)
        self.store = Store(settings.store_dir)
        self.store.ensure()

        self.db = DB(settings.data / "refgrove.sqlite")
        self.auth = Auth(self.db, settings.registration, settings.session_days)
        self.bus = Bus()
        self.svc = svc or Services(settings, cache_dir=settings.data)

        self.pvec: Index = paper_index(self.db, lambda: self.settings.embed_model)
        self.passv: Index = passage_index(self.db, lambda: self.settings.embed_model)
        self.map_cache: dict[str, Any] = {}

        self.notifier = Notifier("refgrove", self.db.path, settings.notify_url, settings.notify_key, settings.tz)
        self.changes = Changes(self.db, settings.tz)
        self.activity = Activity(self)
        self.lib = Library(self)
        self.edits = Edits(self)
        self.search = Search(self)
        self.sources = Sources(self)
        self.pipeline = Pipeline(self)

    def cover_path(self, sha: str) -> Path:
        return self.settings.data / "covers" / f"{sha}.webp"

    # ------------------------------------------------------------------ paper creation & ingestion

    def new_paper(self, actor: Actor, title: str, mine: bool = False) -> int:
        now = time.time()
        clean_title = re.sub(r"\s+", " ", (title or "Untitled")).strip()[:500] or "Untitled"
        return self.db.x(
            "INSERT INTO papers(title, title_source, title_confidence, needs_check, mine, stage, stage_at, "
            "added_at, added_by, updated_at) VALUES(?, 'filename', 0.2, 0, ?, 'queued', ?, ?, ?, ?)",
            (clean_title, 1 if mine else 0, now, now, actor.who[:80], now),
        ).lastrowid

    def ingest_local_file(
        self,
        src: Path,
        original_name: str,
        *,
        actor_who: str,
        via: str,
        mine: bool = False,
        found: list[dict[str, Any]] | None = None,
        from_inbox: bool = False,
        actor_type: str | None = None,
    ) -> dict[str, Any]:
        """Take an already-written local file (temp upload, download, or inbox file) into the library."""
        display_name = Path(original_name or "paper.pdf").name[:200] or "paper.pdf"
        if not src.is_file():
            raise Invalid("Uploaded file is missing.")
        size = src.stat().st_size
        if size == 0:
            if not from_inbox:
                src.unlink(missing_ok=True)
            raise Invalid("That file is empty.")
        with open(src, "rb") as fh:
            head = fh.read(1024)
        if b"%PDF-" not in head:
            if not from_inbox:
                src.unlink(missing_ok=True)
                raise Invalid(f"'{display_name}' doesn't look like a PDF file.")
            return self.pipeline.record_skipped(None, display_name, "Not a PDF file")

        sha = sha256_file(src)
        if via in ("gather", "inbox") and self.db.one("SELECT 1 FROM removed WHERE sha=?", (sha.lower(),)):
            if from_inbox:
                self.store.keep_duplicate(src)
            else:
                src.unlink(missing_ok=True)
            return self.pipeline.record_skipped(None, display_name, "Deleted from the library before")
        self.db.x("DELETE FROM removed WHERE sha=?", (sha.lower(),))     # you added it yourself: it's welcome again
        existing = self.db.one(
            "SELECT f.id, f.paper_id, f.found, p.deleted_at, p.merged_into "
            "FROM files f JOIN papers p ON p.id=f.paper_id WHERE f.sha=?",
            (sha,),
        )
        if existing:
            target_pid = existing["merged_into"] or existing["paper_id"]
            if found:
                merged = _merge_found(jload(existing["found"], []), found)
                self.db.x("UPDATE files SET found=? WHERE id=?", (jdump(merged), existing["id"]))
            if from_inbox:
                self.store.keep_duplicate(src)
            else:
                src.unlink(missing_ok=True)
            note = "Already in the trash" if existing["deleted_at"] else "Already in the library"
            return self.pipeline.record_skipped(None if existing["deleted_at"] else target_pid, display_name, note)

        stem_title = re.sub(r"\.pdf$", "", display_name, flags=re.I).replace("_", " ").strip() or "Untitled"
        rel = self.store.take_in(src, stem_title)
        actor = Actor(actor_who, via, actor_type)
        now = time.time()
        with self.db.tx():
            pid = self.new_paper(actor, title=stem_title, mine=mine)
            self.db.x(
                "INSERT INTO files(paper_id, sha, name, path, bytes, pages, main, found, meta, added_at) "
                "VALUES(?,?,?,?,?,0,1,?,?,?)",
                (pid, sha, display_name, rel, size, jdump(_merge_found([], found or [])), "{}", now),
            )
            self.search.index_paper(pid)
            self.edits.added(pid, actor)
        self.bus.publish({"type": "paper", "paper": self.lib.paper(pid, detail=False)})
        return self.pipeline.enqueue(pid, "read", display_name)

    def known_shas(self, shas: list[str], origins: dict[str, dict[str, Any]] | None = None) -> dict[str, int]:
        shas = [s.strip().lower() for s in shas if s and s.strip()]
        if not shas:
            return {}
        rows = self.db.q(
            f"SELECT f.id, f.sha, f.paper_id, f.found, p.merged_into FROM files f "
            f"JOIN papers p ON p.id=f.paper_id WHERE lower(f.sha) IN ({marks(len(shas))})",
            shas,
        )
        known: dict[str, int] = {}
        for sha in self.db.col(f"SELECT sha FROM removed WHERE sha IN ({marks(len(shas))})", shas):
            known[sha] = 0                                  # deleted for good: not sent again
        origins = origins or {}
        for r in rows:
            pid = r["merged_into"] or r["paper_id"]
            if not self.db.one(f"SELECT 1 FROM papers p WHERE p.id=? AND {LIVE}", (pid,)):
                known.setdefault(r["sha"], 0)               # in the trash: not sent again
                continue
            known[r["sha"]] = pid
            orig = origins.get(r["sha"]) or origins.get(r["sha"].lower())
            if isinstance(orig, dict):
                merged = _merge_found(jload(r["found"], []), [orig])
                self.db.x("UPDATE files SET found=? WHERE id=?", (jdump(merged), r["id"]))
        return known

    def ingest_links(self, text: str, actor: Actor) -> dict[str, Any]:
        lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
        if not lines:
            raise Invalid("Paste at least one arXiv id, DOI or PDF link.")
        st = self.lib.settings()
        lk = self.svc.lookup(openalex_key=self.settings.openalex_key, contact=st.get("contact"))
        jobs: list[dict[str, Any]] = []
        not_open: list[dict[str, Any]] = []
        for line in lines[:50]:
            res = lk.resolve(line)
            pdf_url = res.get("pdf_url")
            if not pdf_url:
                not_open.append({
                    "text": line,
                    "title": res.get("title"),
                    "url": res.get("url"),
                    "why": res.get("why") or "No open PDF copy is available.",
                })
                continue
            tmp = self.store.tmp_file()
            try:
                final_url, _ctype, _n = self.svc.download_pdf(pdf_url, tmp)
                fname = (res.get("title") or Path(final_url.split("?")[0]).name or "paper") + ".pdf"
                if fname.lower().endswith(".pdf.pdf"):
                    fname = fname[:-4]
                job = self.ingest_local_file(tmp, fname, actor_who=actor.who, via=actor.via, actor_type=actor.kind)
                jobs.append(job)
            except Invalid as e:
                tmp.unlink(missing_ok=True)
                not_open.append({"text": line, "title": res.get("title"), "url": res.get("url") or pdf_url, "why": e.detail})
            except Exception as e:
                tmp.unlink(missing_ok=True)
                not_open.append({"text": line, "title": res.get("title"), "url": res.get("url") or pdf_url, "why": str(e)})
        return {"jobs": jobs, "not_open": not_open}

    def get_missing(self, key: str, actor: Actor) -> dict[str, Any]:
        item = self.lib.missing_item(key)
        query = item.get("arxiv_id") or item.get("doi") or item.get("url") or ""
        st = self.lib.settings()
        lk = self.svc.lookup(openalex_key=self.settings.openalex_key, contact=st.get("contact"))
        res = lk.resolve(query) if query else {"pdf_url": None, "url": item.get("url"), "why": "No open copy is known."}
        pdf_url = res.get("pdf_url")
        if not pdf_url:
            raise Conflict("No open copy is known for this work.", code="not_open", url=res.get("url") or item.get("url"))
        tmp = self.store.tmp_file()
        try:
            self.svc.download_pdf(pdf_url, tmp)
            fname = (item.get("title") or "paper") + ".pdf"
            return self.ingest_local_file(tmp, fname, actor_who=actor.who, via=actor.via, actor_type=actor.kind)
        except Invalid as e:
            tmp.unlink(missing_ok=True)
            raise Conflict(e.detail, code="not_open", url=res.get("url") or item.get("url")) from e
        except Exception as e:
            tmp.unlink(missing_ok=True)
            raise Conflict(str(e), code="not_open", url=res.get("url") or item.get("url")) from e

    # ------------------------------------------------------------------ references, joining, refiling

    def _library_ref_index(self) -> list[dict[str, Any]]:
        rows = self.db.q(f"SELECT id, doi, arxiv_id, title, year, authors FROM papers p WHERE {LIVE}")
        out = []
        for r in rows:
            authors = jload(r["authors"], [])
            out.append({
                "id": r["id"],
                "doi": r["doi"],
                "arxiv": r["arxiv_id"],
                "title": r["title"],
                "year": r["year"],
                "first": authors[0]["name"] if authors else "",
            })
        return out

    def rematch_refs(self, pid: int) -> None:
        lib_items = self._library_ref_index()
        changed = False
        # 1. Match pid's own references against library
        my_refs = self.db.q("SELECT * FROM refs WHERE paper_id=? AND (matched_by IS NULL OR matched_by!='you')", (pid,))
        if my_refs:
            ref_dicts = [
                {"n": r["n"], "raw": r["raw"], "title": r["title"], "authors": jload(r["authors"], []),
                 "year": r["year"], "doi": r["doi"], "arxiv": r["arxiv"]}
                for r in my_refs
            ]
            other_lib = [x for x in lib_items if x["id"] != pid]
            hits = self.svc.match_refs(ref_dicts, other_lib)
            with self.db.tx():
                for r in my_refs:
                    h = hits.get(r["n"])
                    new_id = h["paper_id"] if h else None
                    new_by = h["matched_by"] if h else None
                    if new_id != r["matched_id"] or new_by != r["matched_by"]:
                        self.db.x("UPDATE refs SET matched_id=?, matched_by=? WHERE id=?", (new_id, new_by, r["id"]))
                        changed = True

        # 2. Match other papers' unmatched references against pid
        me = next((x for x in lib_items if x["id"] == pid), None)
        if me:
            unmatched = self.db.q(
                f"SELECT r.* FROM refs r JOIN papers p ON p.id=r.paper_id AND {LIVE} "
                "WHERE r.paper_id!=? AND r.matched_id IS NULL AND (r.matched_by IS NULL OR r.matched_by!='you')",
                (pid,),
            )
            if unmatched:
                ref_dicts = [
                    {"n": r["id"], "raw": r["raw"], "title": r["title"], "authors": jload(r["authors"], []),
                     "year": r["year"], "doi": r["doi"], "arxiv": r["arxiv"]}
                    for r in unmatched
                ]
                hits = self.svc.match_refs(ref_dicts, [me])
                if hits:
                    with self.db.tx():
                        for rid, h in hits.items():
                            self.db.x("UPDATE refs SET matched_id=?, matched_by=? WHERE id=?",
                                      (h["paper_id"], h["matched_by"], rid))
                            changed = True
        if changed:
            self.db.bump("map_version")
            self.map_cache.clear()

    def maybe_join_same_work(self, pid: int) -> int | None:
        p = self.db.one(f"SELECT p.* FROM papers p WHERE p.id=? AND {LIVE}", (pid,))
        if not p:
            return None
        apart = set(self.db.col("SELECT CASE WHEN a=? THEN b ELSE a END FROM apart WHERE a=? OR b=?", (pid, pid, pid)))
        index = self._library_ref_index()
        me = next(x for x in index if x["id"] == pid)
        winner = next((o["id"] for o in sorted(index, key=lambda x: x["id"])
                       if o["id"] != pid and o["id"] not in apart and self.svc.same_paper(me, o)), None)
        if winner is None:
            return None
        self.edits.merge(winner, pid, SYSTEM, auto=True)
        return winner

    def refile_paper(self, pid: int) -> None:
        p = self.db.one(f"SELECT * FROM papers p WHERE p.id=? AND {LIVE}", (pid,))
        if not p:
            return
        base = file_base(p["title"], jload(p["authors"], []), p["year"])
        for f in self.db.q("SELECT id, path FROM files WHERE paper_id=? ORDER BY main DESC, id", (pid,)):
            if self.store.exists(f["path"]):
                new_rel = self.store.rename(f["path"], base)
                if new_rel != f["path"]:
                    self.db.x("UPDATE files SET path=? WHERE id=?", (new_rel, f["id"]))

    # ------------------------------------------------------------------ change hooks (called by Edits)

    def paper_changed(self, pid: int, *, refile: bool = False, map: bool = True) -> None:
        if refile:
            self.refile_paper(pid)
        self.search.index_paper(pid)
        if map:
            self.db.bump("map_version")
            self.map_cache.clear()
        try:
            self.bus.publish({"type": "paper", "paper": self.lib.paper(pid, detail=False)})
        except NotFound:
            pass
        if refile:
            self.rebuild_topics_dir()

    def paper_gone(self, pid: int) -> None:
        self.search.unindex_paper(pid)
        self.pvec.drop([pid])
        self.passv.reset()
        mv = self.db.bump("map_version")
        self.map_cache.clear()
        self.rebuild_topics_dir()
        count = int(self.db.val(f"SELECT COUNT(*) FROM papers p WHERE {LIVE} AND p.x IS NOT NULL", default=0))
        self.bus.publish({"type": "paper.removed", "id": pid})
        self.bus.publish({"type": "map", "version": mv, "count": count})

    def paper_back(self, pid: int) -> None:
        self.search.index_paper(pid)
        row = self.db.one("SELECT blob FROM vec WHERE paper_id=? AND model=?", (pid, self.settings.embed_model))
        if row:
            self.pvec.put(pid, unpack(row["blob"]), pid)
        self.passv.reset()
        mv = self.db.bump("map_version")
        self.map_cache.clear()
        self.rebuild_topics_dir()
        count = int(self.db.val(f"SELECT COUNT(*) FROM papers p WHERE {LIVE} AND p.x IS NOT NULL", default=0))
        try:
            self.bus.publish({"type": "paper", "paper": self.lib.paper(pid, detail=False)})
        except NotFound:
            pass
        self.bus.publish({"type": "map", "version": mv, "count": count})

    def paper_merged(self, win: int, lose: int) -> None:
        self.search.unindex_paper(lose)
        self.pvec.drop([lose])
        self.search.index_paper(win)
        self.passv.reset()
        mv = self.db.bump("map_version")
        self.map_cache.clear()
        self.rebuild_topics_dir()
        count = int(self.db.val(f"SELECT COUNT(*) FROM papers p WHERE {LIVE} AND p.x IS NOT NULL", default=0))
        self.bus.publish({"type": "paper.removed", "id": lose})
        try:
            self.bus.publish({"type": "paper", "paper": self.lib.paper(win, detail=False)})
        except NotFound:
            pass
        self.bus.publish({"type": "map", "version": mv, "count": count})

    def paper_unmerged(self, win: int, other: int) -> None:
        self.search.index_paper(win)
        self.search.index_paper(other)
        row = self.db.one("SELECT blob FROM vec WHERE paper_id=? AND model=?", (other, self.settings.embed_model))
        if row:
            self.pvec.put(other, unpack(row["blob"]), other)
        self.passv.reset()
        mv = self.db.bump("map_version")
        self.map_cache.clear()
        self.rebuild_topics_dir()
        count = int(self.db.val(f"SELECT COUNT(*) FROM papers p WHERE {LIVE} AND p.x IS NOT NULL", default=0))
        for pid in (win, other):
            try:
                self.bus.publish({"type": "paper", "paper": self.lib.paper(pid, detail=False)})
            except NotFound:
                pass
        self.bus.publish({"type": "map", "version": mv, "count": count})

    def paper_split(self, pid: int, new: int) -> None:
        self.search.index_paper(pid)
        self.search.index_paper(new)
        self.passv.reset()
        for p in (pid, new):
            try:
                self.bus.publish({"type": "paper", "paper": self.lib.paper(p, detail=False)})
            except NotFound:
                pass
        self.pipeline.enqueue(new, "read", self.db.val("SELECT title FROM papers WHERE id=?", (new,), default=f"Paper {new}"))

    def recentre_topics(self) -> None:
        fields = self.db.q("SELECT id FROM fields")
        topics = self.db.q("SELECT id, field_id FROM topics")
        with self.db.tx():
            for t in topics:
                pts = self.db.q(f"SELECT x, y FROM papers p WHERE {LIVE} AND p.topic_id=? AND p.x IS NOT NULL", (t["id"],))
                if pts:
                    arr = [[p["x"], p["y"]] for p in pts]
                    cx = float(np.mean([p[0] for p in arr]))
                    cy = float(np.mean([p[1] for p in arr]))
                    hl = self.svc.hull(arr)
                    self.db.x("UPDATE topics SET x=?, y=?, hull=? WHERE id=?", (cx, cy, jdump(hl), t["id"]))
            for f in fields:
                pts = self.db.q(f"SELECT x, y FROM papers p WHERE {LIVE} AND p.field_id=? AND p.x IS NOT NULL", (f["id"],))
                if pts:
                    cx = float(np.mean([p["x"] for p in pts]))
                    cy = float(np.mean([p["y"] for p in pts]))
                    self.db.x("UPDATE fields SET x=?, y=? WHERE id=?", (cx, cy, f["id"]))

    def topics_changed(self) -> None:
        self.rebuild_topics_dir()
        mv = self.db.bump("map_version")
        tv = self.db.bump("topics_version")
        self.map_cache.clear()
        count = int(self.db.val(f"SELECT COUNT(*) FROM papers p WHERE {LIVE} AND p.x IS NOT NULL", default=0))
        self.bus.publish({"type": "topics", "version": tv})
        self.bus.publish({"type": "map", "version": mv, "count": count})

    def links_changed(self, pids: list[int]) -> None:
        mv = self.db.bump("map_version")
        self.map_cache.clear()
        for pid in dict.fromkeys(pids):
            try:
                self.bus.publish({"type": "paper", "paper": self.lib.paper(pid, detail=False)})
            except NotFound:
                pass
        count = int(self.db.val(f"SELECT COUNT(*) FROM papers p WHERE {LIVE} AND p.x IS NOT NULL", default=0))
        self.bus.publish({"type": "map", "version": mv, "count": count})

    def rebuild_topics_dir(self) -> None:
        fields, topics = self.lib.fields_topics()
        tree: dict[str, dict[str, list[str]]] = {}
        rows = self.db.q(
            f"SELECT p.field_id, p.topic_id, f.path FROM papers p "
            f"JOIN files f ON f.paper_id=p.id AND f.main=1 "
            f"WHERE {LIVE} AND p.topic_id IS NOT NULL AND p.field_id IS NOT NULL"
        )
        for r in rows:
            fld = fields.get(r["field_id"])
            top = topics.get(r["topic_id"])
            if not fld or not top or not self.store.exists(r["path"]):
                continue
            tree.setdefault(fld["name"], {}).setdefault(top["name"], []).append(r["path"])
        self.store.rebuild_topics(tree)

    # ------------------------------------------------------------------ settings, storage, engine, export

    def update_settings(self, patch: dict[str, Any]) -> dict[str, Any]:
        cur = self.lib.settings()
        for k, v in patch.items():
            if k not in ALLOWED_SETTINGS:
                raise Invalid(f"Unknown setting '{k}'.")
            if k in ("online", "summaries", "ocr"):
                cur[k] = bool(v)
            elif k == "contact":
                cur[k] = (str(v).strip()[:200] if v else None) or None
            elif k == "regroup_after_s":
                n = int(v)
                if not (5 <= n <= 3600):
                    raise Invalid("regroup_after_s must be between 5 and 3600.")
                cur[k] = n
            elif k == "theme":
                if v not in ("system", "dark", "light"):
                    raise Invalid("theme must be system, dark or light.")
                cur[k] = v
        self.db.set_meta("settings", cur)
        self.bus.publish({"type": "engine", "engine": self.engine_info()})
        return cur

    def engine_info(self) -> dict[str, Any]:
        waiting = int(self.db.val("SELECT COUNT(*) FROM jobs WHERE state='waiting'", default=0))
        running = int(self.db.val("SELECT COUNT(*) FROM jobs WHERE state='running'", default=0))
        ids, M = self.pvec.snapshot()
        loaded_dim = int(M.shape[1]) if ids and M.ndim == 2 else None
        return self.svc.engine_status(self.lib.settings(), waiting, running, loaded_dim)

    def storage_stats(self) -> dict[str, Any]:
        papers = int(self.db.val(f"SELECT COUNT(*) FROM papers p WHERE {LIVE}", default=0))
        files = int(self.db.val(f"SELECT COUNT(*) FROM files f JOIN papers p ON p.id=f.paper_id WHERE {LIVE}", default=0))
        pdf_bytes = int(self.db.val(f"SELECT COALESCE(SUM(f.bytes), 0) FROM files f JOIN papers p ON p.id=f.paper_id WHERE {LIVE}", default=0))
        return {
            "papers": papers,
            "files": files,
            "pdf_bytes": pdf_bytes,
            "data_bytes": _dir_bytes(self.settings.data),
            "free_bytes": self.store.free_bytes(),
            "folder": str(self.settings.store_dir),
        }

    def export_zip(self, include_pdfs: bool = False) -> Path:
        """The whole library as a zip in the temp folder (the caller deletes it): a library of PDFs doesn't fit in memory."""
        rows = self.db.q(f"SELECT p.* FROM papers p WHERE {LIVE} ORDER BY p.id")
        papers = self.lib.papers_out(rows, detail=True)
        tmp = self.store.tmp_file()
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("library.json", json.dumps({
                "papers": papers,
                "fields": self.lib.fields_out(covers=False),
            }, ensure_ascii=False, indent=2))
            zf.writestr("library.bib", self.svc.cite_render(papers, "bibtex"))
            for p in papers:
                note = (p.get("note") or "").strip()
                if note:
                    slug = safe_component(p["title"], 60, f"paper-{p['id']}")
                    zf.writestr(f"notes/{p['id']}-{slug}.md", f"# {p['title']}\n\n{note}\n")
            if include_pdfs:
                seen_names: set[str] = set()
                for f in self.db.q(f"SELECT f.path FROM files f JOIN papers p ON p.id=f.paper_id WHERE {LIVE} ORDER BY f.id"):
                    if self.store.exists(f["path"]):
                        src = self.store.abs(f["path"])
                        arc = f"papers/{src.name}"
                        if arc not in seen_names:
                            seen_names.add(arc)
                            zf.write(src, arc, compress_type=zipfile.ZIP_STORED)
        return tmp
