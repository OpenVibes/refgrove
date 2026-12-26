"""SQLite-backed job queue and lanes: read (3 workers), lookup (1), gpu (1: embed then summary), regroup (1, debounced).

Stages are rows in `jobs`, so restarts resume cleanly. GROBID or Ollama being down parks a job (`waiting` with
`not_before` and a readable `note`) and retries every `retry_s` seconds instead of failing.
"""

from __future__ import annotations

import hashlib
import logging
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import TYPE_CHECKING, Any

import httpx
import numpy as np

from . import timewords
from .db import SYSTEM, iso, jdump, jload, marks
from .engine import lookup as elookup
from .engine import refs as erefs
from .engine import titles as etitles
from .library import LIVE, PALETTE
from .store import InboxWatcher, sha256_file, surname
from .vectors import pack, unit

if TYPE_CHECKING:
    from .core import Core

log = logging.getLogger("refgrove.pipeline")

MAX_REGROUP_WAIT_S = 300       # the map catches up at least this often while papers keep coming
READ_STAGES = ("read", "header")
LOOKUP_STAGES = ("lookup",)
GPU_STAGES = ("embed", "summary")
ALL_STEPS = ("read", "header", "lookup", "embed", "summary", "all")


def _hash_key(*parts: Any) -> str:
    h = hashlib.sha256()
    for p in parts:
        h.update(str(p or "").encode("utf-8"))
        h.update(b"\x00")
    return h.hexdigest()[:24]


class Pipeline:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self._stop = threading.Event()
        self._wake_read = threading.Event()
        self._wake_lookup = threading.Event()
        self._wake_gpu = threading.Event()
        self._wake_regroup = threading.Event()
        self._regroup_lock = threading.Lock()
        self._regroup_at: float | None = None
        self._regroup_by = 0.0
        self._regroup_names: bool = False
        self._regroup_fresh: bool = False
        self._regroup_running: bool = False
        self._threads: list[threading.Thread] = []
        self._inbox = InboxWatcher(core.store, stable_s=core.settings.inbox_stable_s)
        self._last_sweep = 0.0

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> None:
        self._stop.clear()
        self.recover()
        targets = [
            ("rg-read", self._read_loop),
            ("rg-lookup", self._lookup_loop),
            ("rg-gpu", self._gpu_loop),
            ("rg-regroup", self._regroup_loop),
            ("rg-inbox", self._inbox_loop),
        ]
        for name, fn in targets:
            t = threading.Thread(target=fn, name=name, daemon=True)
            t.start()
            self._threads.append(t)

    def stop(self) -> None:
        self._stop.set()
        for ev in (self._wake_read, self._wake_lookup, self._wake_gpu, self._wake_regroup):
            ev.set()
        for t in self._threads:
            t.join(timeout=3.0)
        self._threads.clear()

    def recover(self) -> None:
        """Reset any jobs interrupted mid-run back to waiting so restarts resume."""
        now = time.time()
        with self.db.tx():
            self.db.x("UPDATE jobs SET state='waiting', not_before=0, at=? WHERE state='running'", (now,))
            # Re-enqueue stranded papers that were in progress with no waiting job
            stranded = self.db.q(
                f"SELECT p.id, p.title, p.stage FROM papers p WHERE {LIVE} "
                "AND p.stage IN ('queued','reading','looking_up','embedding') "
                "AND NOT EXISTS (SELECT 1 FROM jobs j WHERE j.paper_id=p.id AND j.state IN ('waiting','running'))"
            )
            for p in stranded:
                st = {"queued": "read", "reading": "read", "looking_up": "lookup", "embedding": "embed"}.get(p["stage"], "read")
                self._enqueue_raw(p["id"], st, p["title"] or f"Paper {p['id']}")

    # ------------------------------------------------------------------ job table helpers

    @staticmethod
    def job_out(r: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": r["id"],
            "name": r["name"],
            "paper_id": r["paper_id"],
            "stage": r["stage"],
            "state": r["state"],
            "note": r["note"],
            "at": iso(r["at"]),
            "created_at": iso(r["created_at"]),
            "updated_at": iso(r["at"]),
        }

    def list_jobs(self, limit: int = 100, start: str | None = None, end: str | None = None, by: str = "") -> dict[str, Any]:
        limit = max(1, min(500, limit))
        where, args = timewords.within(start, end, by, self.core.changes.tz, "created_at", "at")
        rows = self.db.q(f"SELECT * FROM jobs {'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY id DESC LIMIT ?",
                         (*args, limit))
        waiting = int(self.db.val("SELECT COUNT(*) FROM jobs WHERE state='waiting'", default=0))
        running = int(self.db.val("SELECT COUNT(*) FROM jobs WHERE state='running'", default=0))
        return {
            "jobs": [self.job_out(r) for r in rows],
            "waiting": waiting,
            "running": running,
            "regroup": self.regroup_state(),
            "cited": self.core.sources.progress(),
        }

    def regroup_state(self) -> dict[str, Any]:
        with self._regroup_lock:
            if self._regroup_running:
                return {"state": "running", "at": iso(time.time())}
            if self._regroup_at is not None:
                return {"state": "waiting", "at": iso(self._regroup_at)}
            return {"state": "idle", "at": None}

    def _wake_for(self, stage: str) -> None:
        if stage in READ_STAGES:
            self._wake_read.set()
        elif stage in LOOKUP_STAGES:
            self._wake_lookup.set()
        elif stage in GPU_STAGES:
            self._wake_gpu.set()
        elif stage == "regroup":
            self._wake_regroup.set()

    def _enqueue_raw(self, paper_id: int | None, stage: str, name: str, *,
                     force: bool = False, not_before: float = 0.0, state: str = "waiting",
                     note: str | None = None) -> dict[str, Any]:
        now = time.time()
        if state == "waiting" and paper_id is not None:
            existing = self.db.one(
                "SELECT * FROM jobs WHERE paper_id=? AND stage=? AND state='waiting' ORDER BY id DESC LIMIT 1",
                (paper_id, stage),
            )
            if existing:
                self.db.x(
                    "UPDATE jobs SET force=MAX(force, ?), not_before=MIN(not_before, ?), at=? WHERE id=?",
                    (1 if force else 0, not_before, now, existing["id"]),
                )
                return self.db.one("SELECT * FROM jobs WHERE id=?", (existing["id"],)) or existing
        jid = self.db.x(
            "INSERT INTO jobs(paper_id, stage, state, note, name, not_before, force, created_at, at) "
            "VALUES(?,?,?,?,?,?,?,?,?)",
            (paper_id, stage, state, note, (name or "")[:200], not_before, 1 if force else 0, now, now),
        ).lastrowid
        return self.db.one("SELECT * FROM jobs WHERE id=?", (jid,))  # type: ignore[return-value]

    def enqueue(self, paper_id: int | None, stage: str, name: str = "", *,
                force: bool = False, not_before: float = 0.0) -> dict[str, Any]:
        if not name and paper_id is not None:
            name = self.db.val("SELECT title FROM papers WHERE id=?", (paper_id,), default=f"Paper {paper_id}")
        with self.db.tx():
            row = self._enqueue_raw(paper_id, stage, name, force=force, not_before=not_before)
        out = self.job_out(row)
        self.core.bus.publish({"type": "job", "job": out})
        self._wake_for(stage)
        return out

    def record_skipped(self, paper_id: int | None, name: str, note: str) -> dict[str, Any]:
        with self.db.tx():
            row = self._enqueue_raw(paper_id, "read", name, state="skipped", note=note)
        out = self.job_out(row)
        self.core.bus.publish({"type": "job", "job": out})
        return out

    def record_failed(self, name: str, note: str) -> dict[str, Any]:
        """A file that never became a paper (not a PDF, too large)."""
        with self.db.tx():
            row = self._enqueue_raw(None, "read", name, state="failed", note=note)
        out = self.job_out(row)
        self.core.bus.publish({"type": "job", "job": out})
        return out

    def run_again(self, pid: int, step: str = "all") -> dict[str, Any]:
        p = self.core.lib.paper_row(pid)
        step = (step or "all").strip().lower()
        if step not in ALL_STEPS:
            from .db import Invalid
            raise Invalid(f"step must be one of {', '.join(ALL_STEPS)}.")
        first = "read" if step == "all" else step
        if step in ("all", "read"):
            self.db.x("UPDATE papers SET stage='queued', problem=NULL, stage_at=? WHERE id=?", (time.time(), pid))
        return self.enqueue(pid, first, p["title"] or f"Paper {pid}", force=True)

    def main_changed(self, pid: int) -> None:
        self.run_again(pid, "read")

    def schedule_regroup(self, delay_s: float | None = None, *, names: bool = False, fresh: bool = False) -> dict[str, Any]:
        if delay_s is None:
            delay_s = float(self.core.lib.settings().get("regroup_after_s", 45))
        target = time.time() + max(0.0, delay_s)
        with self._regroup_lock:
            if self._regroup_at is None:
                self._regroup_by = time.time() + max(delay_s, MAX_REGROUP_WAIT_S)       # a long import doesn't put it off for ever
            self._regroup_at = min(target, self._regroup_by)
            self._regroup_names |= names
            self._regroup_fresh |= fresh
        self._wake_regroup.set()
        return self.regroup_state()

    def regroup_now(self, names: bool = False) -> dict[str, Any]:
        """Asked for by a person: group the library from scratch. Regrouping on its own starts from the topics there are."""
        if not self.core.settings.run_background:
            self.run_regroup(force_names=names, fresh=True)
            return self.regroup_state()
        return self.schedule_regroup(0.0, names=names, fresh=True)

    # ------------------------------------------------------------------ claiming & finishing

    def _claim(self, stages: tuple[str, ...], limit: int = 1) -> list[dict[str, Any]]:
        now = time.time()
        with self.db.tx():
            rows = self.db.q(
                f"SELECT * FROM jobs WHERE state='waiting' AND stage IN ({marks(len(stages))}) "
                f"AND not_before<=? ORDER BY CASE stage WHEN 'embed' THEN 0 ELSE 1 END, id LIMIT ?",
                [*stages, now, limit],
            )
            if not rows:
                return []
            for r in rows:
                self.db.x("UPDATE jobs SET state='running', attempts=attempts+1, at=? WHERE id=?", (now, r["id"]))
        claimed = []
        for r in rows:
            nr = self.db.one("SELECT * FROM jobs WHERE id=?", (r["id"],))
            if nr:
                claimed.append(nr)
                self.core.bus.publish({"type": "job", "job": self.job_out(nr)})
        return claimed

    def _finish(self, jid: int, state: str, note: str | None = None, not_before: float = 0.0) -> None:
        now = time.time()
        self.db.x("UPDATE jobs SET state=?, note=?, not_before=?, at=? WHERE id=?", (state, note, not_before, now, jid))
        r = self.db.one("SELECT * FROM jobs WHERE id=?", (jid,))
        if r:
            self.core.bus.publish({"type": "job", "job": self.job_out(r)})

    def _park(self, jid: int, note: str) -> None:
        self._finish(jid, "waiting", note=note, not_before=time.time() + self.core.settings.retry_s)

    def _fail(self, jid: int, pid: int | None, problem: str) -> None:
        self._finish(jid, "failed", note=problem[:300])
        if pid is not None:
            now = time.time()
            with self.db.tx():
                self.db.x("UPDATE papers SET stage='failed', problem=?, stage_at=?, updated_at=? WHERE id=?",
                          (problem[:500], now, now, pid))
                self._note(pid, "paper.failed", "Couldn't read", {"problem": problem[:200]})
            self._publish_paper(pid)

    def _note(self, pid: int, action: str, did: str, detail: dict[str, Any] | None = None) -> None:
        """Refgrove did this by itself: only `changes` shows it, not the activity list."""
        title = self.db.val("SELECT title FROM papers WHERE id=?", (pid,), default="")
        self.core.activity.log(SYSTEM, action, f"{did} {title[:60]}", pid, detail=detail, quiet=True)

    def _publish_paper(self, pid: int) -> None:
        try:
            self.core.bus.publish({"type": "paper", "paper": self.core.lib.paper(pid, detail=False)})
        except Exception:
            pass

    def _live_paper(self, pid: int | None) -> dict[str, Any] | None:
        if pid is None:
            return None
        return self.db.one(f"SELECT p.* FROM papers p WHERE p.id=? AND {LIVE}", (pid,))

    # ------------------------------------------------------------------ background loops

    def _read_loop(self) -> None:
        with ThreadPoolExecutor(max_workers=3, thread_name_prefix="rg-read") as pool:
            active: set[Any] = set()
            while not self._stop.is_set():
                active = {f for f in active if not f.done()}
                free = 3 - len(active)
                claimed = self._claim(READ_STAGES, limit=free) if free > 0 else []
                for job in claimed:
                    active.add(pool.submit(self._run_job_safe, job))
                if not claimed:
                    self._wake_read.wait(timeout=2.0)
                    self._wake_read.clear()

    def _lookup_loop(self) -> None:
        while not self._stop.is_set():
            claimed = self._claim(LOOKUP_STAGES, limit=1)
            if claimed:
                self._run_job_safe(claimed[0])
                continue
            try:
                busy = self.core.sources.step()     # nothing waits: learn about the works your papers cite
            except Exception:
                log.exception("looking up cited works failed")
                busy = False
            if not busy:
                self._wake_lookup.wait(timeout=2.0)
                self._wake_lookup.clear()

    def _gpu_loop(self) -> None:
        while not self._stop.is_set():
            # Prefer batching embed jobs before running summary jobs
            embeds = self._claim(("embed",), limit=8)
            if embeds:
                self._run_embed_batch(embeds)
                continue
            sums = self._claim(("summary",), limit=1)
            if sums:
                self._run_job_safe(sums[0])
                continue
            self._wake_gpu.wait(timeout=2.0)
            self._wake_gpu.clear()

    def _regroup_loop(self) -> None:
        while not self._stop.is_set():
            run_now = force_names = fresh = False
            wait_s = 2.0
            with self._regroup_lock:
                if self._regroup_at is not None:
                    rem = self._regroup_at - time.time()
                    if rem <= 0:
                        run_now = True
                        force_names, fresh = self._regroup_names, self._regroup_fresh
                        self._regroup_at = None
                        self._regroup_names = self._regroup_fresh = False
                    else:
                        wait_s = min(rem, 2.0)
            if run_now:
                try:
                    self.run_regroup(force_names=force_names, fresh=fresh)
                except Exception:
                    log.exception("regroup failed")
            else:
                self._wake_regroup.wait(timeout=wait_s)
                self._wake_regroup.clear()

    def _inbox_loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.poll_inbox()
                now = time.time()
                if now - self._last_sweep > 3600:
                    self._last_sweep = now
                    self.core.edits.sweep_trash()
                    self.core.store.clean_tmp()
            except Exception:
                log.exception("inbox poll failed")
            self._stop.wait(timeout=1.0)

    # ------------------------------------------------------------------ deterministic test helpers

    def step(self, stages: tuple[str, ...] = ("read", "header", "lookup", "embed", "summary")) -> bool:
        """Run one waiting job synchronously (for tests when run_background=False). Returns True if work ran."""
        for st in stages:
            if st == "embed":
                jobs = self._claim(("embed",), limit=8)
                if jobs:
                    self._run_embed_batch(jobs)
                    return True
            else:
                jobs = self._claim((st,), limit=1)
                if jobs:
                    self._run_job_safe(jobs[0])
                    return True
        return False

    def drain(self, max_steps: int = 200) -> int:
        """Run all runnable jobs synchronously until none are ready now."""
        n = 0
        while n < max_steps and self.step():
            n += 1
        return n

    # ------------------------------------------------------------------ inbox polling

    def poll_inbox(self, now: float | None = None) -> list[dict[str, Any]]:
        ready = self._inbox.poll(now=now)
        if not ready:
            return []
        origins = self.core.store.origins()
        jobs = []
        for p in ready:
            if not p.is_file():
                self._inbox.forget(p)
                continue
            key = self._inbox.origin_key(p)
            orig = origins.get(key) or origins.get(p.name) or {}
            mine = bool(orig.get("mine", False))
            found = orig.get("found") if isinstance(orig.get("found"), list) else []
            try:
                job = self.core.ingest_local_file(p, p.name, actor_who="Inbox", via="inbox",
                                                  mine=mine, found=found, from_inbox=True, actor_type="me")
                jobs.append(job)
                self._inbox.forget(p)
                if key in origins:
                    self.core.store.drop_origin(key)
                elif p.name in origins:
                    self.core.store.drop_origin(p.name)
            except Exception:
                log.exception("inbox ingest failed for %s", p)
                self._inbox.forget(p)
        return jobs

    # ------------------------------------------------------------------ stage dispatch

    def _run_job_safe(self, job: dict[str, Any]) -> None:
        stage = job["stage"]
        try:
            if stage == "read":
                self._stage_read(job)
            elif stage == "header":
                self._stage_header(job)
            elif stage == "lookup":
                self._stage_lookup(job)
            elif stage == "embed":
                self._run_embed_batch([job])
            elif stage == "summary":
                self._stage_summary(job)
            else:
                self._finish(job["id"], "skipped", note=f"Unknown stage {stage}")
        except Exception as e:
            log.exception("stage %s failed for job %s", stage, job["id"])
            self._fail(job["id"], job["paper_id"], str(e) or type(e).__name__)

    # ------------------------------------------------------------------ stage: read

    def _stage_read(self, job: dict[str, Any]) -> None:
        pid = job["paper_id"]
        p = self._live_paper(pid)
        if not p:
            self._finish(job["id"], "skipped", note="Paper no longer in library")
            return
        f = self.db.one("SELECT * FROM files WHERE paper_id=? ORDER BY main DESC, id LIMIT 1", (pid,))
        if not f or not self.core.store.exists(f["path"]):
            self._fail(job["id"], pid, "PDF file is missing on disk.")
            return

        now = time.time()
        self.db.x("UPDATE papers SET stage='reading', problem=NULL, stage_at=? WHERE id=?", (now, pid))
        self._publish_paper(pid)

        path = self.core.store.abs(f["path"])
        res = self.core.svc.read_pdf(path)
        texts: list[str] = list(res.get("texts") or [])
        pages = int(res.get("pages") or len(texts) or 0)
        if res.get("problem") and not pages and not any(t.strip() for t in texts):
            self._fail(job["id"], pid, str(res["problem"]))
            return

        # OCR scanned or garbled pages if enabled
        ocr_used = False
        st = self.core.lib.settings()
        if (res.get("scanned") or res.get("garbled")) and st.get("ocr", True) and self.core.svc.ocr_ready():
            new_texts = list(texts)
            for idx in range(min(pages, 40)):
                cur = new_texts[idx] if idx < len(new_texts) else ""
                if len(cur.strip()) < 40 or res.get("garbled"):
                    try:
                        img = self.core.svc.page_image(path, idx + 1)
                        txt = self.core.svc.ocr_text(img)
                        if txt and len(txt.strip()) > len(cur.strip()):
                            if idx < len(new_texts):
                                new_texts[idx] = txt
                            else:
                                new_texts.append(txt)
                            ocr_used = True
                    except Exception:
                        pass
            texts = new_texts

        # Cover image
        cover_ok = False
        cov = self.core.svc.cover_pdf(path)
        if cov:
            cpath = self.core.cover_path(f["sha"])
            cpath.parent.mkdir(parents=True, exist_ok=True)
            tmp = cpath.with_suffix(".webp.tmp")
            tmp.write_bytes(cov)
            tmp.replace(cpath)
            cover_ok = True

        words = self.core.svc.word_count(texts)
        meta = jload(f["meta"], {})
        meta.update({
            "cover": cover_ok or bool(meta.get("cover")),
            "pdf_meta": res.get("meta") or {},
            "lines": (res.get("lines") or [])[:200],
            "ocr": ocr_used,
            "garbled": bool(res.get("garbled")),
            "scanned": bool(res.get("scanned")),
        })

        # Preliminary title from layout/metadata/filename so paper is immediately usable even if GROBID is off
        first_page = texts[0] if texts else ""
        cands = self.core.svc.title_candidates(
            {"meta": meta["pdf_meta"], "lines": meta["lines"], "texts": texts[:2]}, None, f["name"]
        )
        decided = self.core.svc.decide_title(cands, first_page, ask=None)
        passages = self.core.svc.split_passages(texts)

        with self.db.tx():
            self.db.x("UPDATE files SET pages=?, meta=?, read_at=? WHERE id=?", (pages, jdump(meta), time.time(), f["id"]))
            self.db.x("DELETE FROM pagetext WHERE file_id=?", (f["id"],))
            for pg, txt in enumerate(texts, start=1):
                self.db.x("INSERT INTO pagetext(file_id, page, text) VALUES(?,?,?)", (f["id"], pg, txt or ""))
            self.core.search.index_file_pages(f["id"], texts)
            self.db.x("DELETE FROM passages WHERE file_id=?", (f["id"],))
            for ps in passages:
                self.db.x("INSERT INTO passages(file_id, page, text) VALUES(?,?,?)", (f["id"], ps["page"], ps["text"]))
            auto_cols: dict[str, Any] = {"pages": pages, "words": words}
            if decided.get("title"):
                auto_cols.update({
                    "title": decided["title"],
                    "title_source": "ocr" if (ocr_used and decided.get("source") == "layout") else decided.get("source", "filename"),
                    "title_confidence": float(decided.get("confidence", 0.5)),
                    "needs_check": bool(decided.get("needs_check", False)),
                    "title_options": list(decided.get("options") or [])[:4],
                })
            self.core.edits.auto(pid, auto_cols)
            self.core.search.index_paper(pid)

        self.core.passv.reset()
        self._publish_paper(pid)
        self._finish(job["id"], "done")
        self.enqueue(pid, "header", self.db.val("SELECT title FROM papers WHERE id=?", (pid,), default=job["name"]),
                     force=bool(job["force"]))

    # ------------------------------------------------------------------ stage: header (GROBID + title + refs)

    def _stage_header(self, job: dict[str, Any]) -> None:
        pid = job["paper_id"]
        p = self._live_paper(pid)
        if not p:
            self._finish(job["id"], "skipped", note="Paper no longer in library")
            return
        f = self.db.one("SELECT * FROM files WHERE paper_id=? ORDER BY main DESC, id LIMIT 1", (pid,))
        if not f or not self.core.store.exists(f["path"]):
            self._fail(job["id"], pid, "PDF file is missing on disk.")
            return

        if not self.core.svc.grobid_alive():
            # Paper stays usable: let embedding run even while GROBID is down, and park header to retry
            if not self.db.one("SELECT 1 FROM vec WHERE paper_id=?", (pid,)):
                self.enqueue(pid, "embed", p["title"] or job["name"])
            self._park(job["id"], "Waiting for GROBID")
            return

        pdf_bytes = self.core.store.abs(f["path"]).read_bytes()
        try:
            tei = self.core.svc.grobid_process(pdf_bytes)
        except httpx.HTTPStatusError as e:
            if e.response.status_code == 503 or job["attempts"] < 2:            # busy, or worth a second try
                self._park(job["id"], "GROBID is busy; retrying")
                return
            log.warning("GROBID can't read file %s (HTTP %s); going on without it", f["id"], e.response.status_code)
            tei = ""
        except (httpx.HTTPError, OSError):
            if not self.db.one("SELECT 1 FROM vec WHERE paper_id=?", (pid,)):
                self.enqueue(pid, "embed", p["title"] or job["name"])
            self._park(job["id"], "GROBID unreachable; retrying")
            return

        g = dict(self.core.svc.grobid_parse(tei))
        meta = jload(f["meta"], {})
        first_page = self.db.val("SELECT text FROM pagetext WHERE file_id=? AND page=1", (f["id"],), default="") or ""
        second_page = self.db.val("SELECT text FROM pagetext WHERE file_id=? AND page=2", (f["id"],), default="") or ""
        pdf_info = {"meta": meta.get("pdf_meta") or {}, "lines": meta.get("lines") or [], "texts": [first_page, second_page]}

        # An identifier GROBID reports can come from the reference list: trust the arXiv stamp, or an id printed up front
        front = first_page + second_page
        if len(front) > 400 and not meta.get("garbled"):
            g["arxiv"] = elookup.stamp(first_page) or (g.get("arxiv") if elookup.printed(g.get("arxiv"), front) else None)
            if not elookup.printed(g.get("doi"), front + str(pdf_info["meta"])):
                g["doi"] = None
            g["doi"] = g.get("doi") or elookup.doi_on(first_page)
        if g.get("arxiv") and not g.get("doi"):
            m = re.match(r"(\d{2})(\d{2})\.", g["arxiv"])
            g["year"] = 2000 + int(m.group(1)) if m else g.get("year")

        cands = self.core.svc.title_candidates(pdf_info, g, f["name"])

        def _llm_ask_safe(prompt: str, schema: Any = None) -> Any:
            try:
                return self.core.svc.llm_ask(prompt, schema=schema)
            except Exception:
                return None

        decided = self.core.svc.decide_title(cands, first_page, ask=_llm_ask_safe)

        auto_fields: dict[str, Any] = {}
        if decided.get("title"):
            auto_fields.update({
                "title": decided["title"],
                "title_source": decided.get("source", "grobid"),
                "title_confidence": float(decided.get("confidence", 0.7)),
                "needs_check": bool(decided.get("needs_check", False)),
                "title_options": list(decided.get("options") or [])[:4],
            })
        if g.get("authors"):
            auto_fields["authors"] = g["authors"]
        if g.get("abstract"):
            auto_fields["abstract"] = g["abstract"]
        auto_fields["doi"] = g.get("doi") or p["doi"]
        auto_fields["arxiv_id"] = g.get("arxiv") or p["arxiv_id"]
        if g.get("year"):
            auto_fields["year"] = g["year"]
        if g.get("venue"):
            auto_fields["venue"] = g["venue"]
        if g.get("keywords"):
            auto_fields["keywords"] = g["keywords"]
        if g.get("sections"):
            auto_fields["sections"] = g["sections"]

        # Published heuristic before online lookup
        if g.get("doi") and not str(g["doi"]).startswith("10.48550/"):
            auto_fields["published"] = "published"
        elif g.get("arxiv"):
            auto_fields["published"] = "preprint"
            auto_fields["kind"] = "preprint"

        # Repo/data links from GROBID
        links = list(jload(p["links"], []))
        seen_urls = {x["url"] for x in links}
        for u in g.get("code") or []:
            if u not in seen_urls:
                links.append({"kind": "code", "label": "Code", "url": u})
                seen_urls.add(u)
        for u in g.get("data") or []:
            if u not in seen_urls:
                links.append({"kind": "data", "label": "Data", "url": u})
                seen_urls.add(u)
        auto_fields["links"] = links

        header_slim = {k: v for k, v in g.items() if k != "references"}
        auto_fields["header"] = header_slim

        refs_list = list(g.get("references") or [])
        with self.db.tx():
            self.core.edits.auto(pid, auto_fields)
            # Preserve any manual matched_by='you' fixes on references
            manual = {
                r["n"]: (r["matched_id"], r["matched_by"])
                for r in self.db.q("SELECT n, matched_id, matched_by FROM refs WHERE paper_id=? AND matched_by='you'", (pid,))
            }
            self.db.x("DELETE FROM refs WHERE paper_id=?", (pid,))
            for idx, r in enumerate(refs_list, start=1):
                n = int(r.get("n") or idx)
                mid, mby = manual.get(n, (None, None))
                self.db.x(
                    "INSERT OR REPLACE INTO refs(paper_id, n, raw, title, authors, year, venue, doi, arxiv, pages_cited, matched_id, matched_by) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    (pid, n, r.get("raw") or "", r.get("title"), jdump(r.get("authors") or []),
                     r.get("year"), r.get("venue"), r.get("doi"), r.get("arxiv"),
                     jdump(r.get("pages_cited") or []), mid, mby),
                )
            self.db.x("UPDATE papers SET references_n=?, updated_at=? WHERE id=?", (len(refs_list), time.time(), pid))
            self.core.search.index_paper(pid)

        # Match references in both directions
        self.core.rematch_refs(pid)

        # Same-work check: may join this paper into an existing one
        joined_into = self.core.maybe_join_same_work(pid)
        if joined_into is not None:
            self._finish(job["id"], "done", note=f"Joined with paper {joined_into}")
            return

        # Rename file on disk when title is confident
        fresh = self.db.one("SELECT * FROM papers WHERE id=?", (pid,))
        if fresh and (fresh["title_confidence"] >= 0.7 or "title" in jload(fresh["edited"], [])):
            self.core.refile_paper(pid)

        self._publish_paper(pid)
        self._finish(job["id"], "done")

        st = self.core.lib.settings()
        title_now = (fresh["title"] if fresh else None) or job["name"]
        if st.get("online"):
            if fresh and fresh["stage"] != "ready":
                self.db.x("UPDATE papers SET stage='looking_up', stage_at=? WHERE id=?", (time.time(), pid))
                self._publish_paper(pid)
            self.enqueue(pid, "lookup", title_now, force=bool(job["force"]))
        self.enqueue(pid, "embed", title_now, force=bool(job["force"]))

    # ------------------------------------------------------------------ stage: lookup

    def _stage_lookup(self, job: dict[str, Any]) -> None:
        pid = job["paper_id"]
        p = self._live_paper(pid)
        if not p:
            self._finish(job["id"], "skipped", note="Paper no longer in library")
            return
        st = self.core.lib.settings()
        if not st.get("online"):
            self._finish(job["id"], "skipped", note="Online lookups are off")
            return

        authors = jload(p["authors"], [])
        first_author = authors[0]["name"] if authors else ""
        lk_key = _hash_key(p["doi"], p["arxiv_id"], p["title"], first_author, p["year"])
        if not job["force"] and p["lookup_key"] == lk_key:
            self._finish(job["id"], "done", note="Unchanged")
            return

        lk = self.core.svc.lookup(openalex_key=self.core.settings.openalex_key, contact=st.get("contact"))
        page = self.db.val("SELECT t.text FROM pagetext t JOIN files f ON f.id=t.file_id WHERE f.paper_id=? AND t.page=1 "
                           "ORDER BY f.main DESC, f.id LIMIT 1", (pid,), default="") or ""
        edited = set(jload(p["edited"], []))
        found = elookup.identify(lk, p["title"], first_author, p["year"], p["doi"], p["arxiv_id"], page, sure=edited,
                                 search=not p["mine"])   # your own title may be unpublished: it stays here
        rec = found["rec"]
        if rec is None and lk.trouble:
            if job["attempts"] < 12:
                self._park(job["id"], "The online catalogues are busy; trying again")
            else:
                self._finish(job["id"], "failed", note="The online catalogues didn't answer. Run this step again later.")
            return

        auto: dict[str, Any] = {}
        links = list(jload(p["links"], []))
        for field, host in (("doi", "doi.org/"), ("arxiv_id", "arxiv.org/")):
            if field in found["wrong"]:
                auto[field] = None
                links = [x for x in links if not (host in x["url"] and p[field].lower() in x["url"].lower())]
        changed_text = False
        if rec:
            changed_text = self._take_record(p, rec, links, auto)
        auto["links"] = links
        with self.db.tx():
            self.core.edits.auto(pid, auto)
            now_p = self.db.one("SELECT * FROM papers WHERE id=?", (pid,)) or p
            names = jload(now_p["authors"], [])
            self.db.x("UPDATE papers SET lookup_key=? WHERE id=?", (_hash_key(
                now_p["doi"], now_p["arxiv_id"], now_p["title"], names[0]["name"] if names else "", now_p["year"]), pid))
            self.core.search.index_paper(pid)
            if rec:
                self._fill_refs(pid, rec.get("references") or [])

        self.core.rematch_refs(pid)
        joined_into = self.core.maybe_join_same_work(pid)
        if joined_into is not None:
            self._finish(job["id"], "done", note=f"Joined with paper {joined_into}")
            return
        self.core.refile_paper(pid)
        self._publish_paper(pid)
        self._finish(job["id"], "done")
        if changed_text:
            self.enqueue(pid, "embed", self.db.val("SELECT title FROM papers WHERE id=?", (pid,), default=job["name"]), force=True)

    @staticmethod
    def _take_record(p: dict[str, Any], rec: dict[str, Any], links: list[dict[str, Any]], auto: dict[str, Any]) -> bool:
        """Fill `auto` and `links` from a record that fits the paper. The catalogues' names, years and venues beat what was
        read off the page. Returns True when the title changed."""
        new_title = False
        title = etitles.without_authors(etitles.clean(rec.get("title") or ""), rec.get("authors"))
        mine, theirs = etitles.norm(p["title"]), etitles.norm(title)
        sure = etitles.same(p["title"], title) >= 0.93 or (len(theirs) >= 30 and mine.startswith(theirs))  # … with the authors run on
        if title and (p["needs_check"] or p["title_confidence"] < 0.7 or sure):
            new_title = etitles.norm(title) != etitles.norm(p["title"])
            auto.update({"title": title, "title_source": "online", "title_confidence": 0.97 if sure else 0.9, "needs_check": False})
        names = [a for a in rec.get("authors") or [] if a]
        if names:
            orcid = {surname(a["name"]): a.get("orcid") for a in jload(p["authors"], [])}
            auto["authors"] = [{"name": a, "orcid": orcid.get(surname(a))} for a in names]
        for field, value in (("doi", rec.get("doi")), ("arxiv_id", rec.get("arxiv")), ("year", rec.get("year")),
                             ("venue", rec.get("venue")), ("published_version", rec.get("published_version"))):
            if value:
                auto[field] = value
        if rec.get("published") == "preprint" and not rec.get("venue"):
            auto["venue"] = None
        if rec.get("kind") and (rec["kind"] != "other" or p["kind"] == "other"):
            auto["kind"] = rec["kind"]
        if rec.get("published"):
            auto["published"] = rec["published"]
        if rec.get("world_citations") is not None:
            auto["world_citations"] = rec["world_citations"]
        have = {x["url"] for x in links}
        links.extend(x for x in rec.get("links") or [] if x.get("url") and x["url"] not in have)
        return new_title

    def _fill_refs(self, pid: int, online: list[dict[str, Any]]) -> None:
        """Identifiers from the publisher's own reference list, for references the PDF gives none for."""
        if not online:
            return
        rows = self.db.q("SELECT id, n, raw, title, authors, year, doi, arxiv FROM refs WHERE paper_id=? ORDER BY n", (pid,))
        for r in rows:
            r["authors"] = jload(r["authors"], [])
        by_n = {r["n"]: r["id"] for r in rows}
        for n, got in erefs.fill(rows, online).items():
            self.db.x("UPDATE refs SET doi=?, title=COALESCE(title, ?), year=COALESCE(year, ?), venue=COALESCE(venue, ?) WHERE id=?",
                      (got["doi"], got["title"], got["year"], got["venue"], by_n[n]))
        if not rows:  # GROBID read no list at all
            for n, o in enumerate(online, 1):
                words = [o.get("author"), f"({o['year']})" if o.get("year") else None, o.get("title"), o.get("venue")]
                self.db.x("INSERT INTO refs(paper_id, n, raw, title, authors, year, venue, doi) VALUES(?,?,?,?,?,?,?,?)",
                          (pid, n, o.get("raw") or ". ".join(str(w) for w in words if w), o.get("title"),
                           jdump([o["author"]] if o.get("author") else []), o.get("year"), o.get("venue"), o.get("doi")))
            self.db.x("UPDATE papers SET references_n=? WHERE id=?", (len(online), pid))

    # ------------------------------------------------------------------ stage: embed (batched)

    def _run_embed_batch(self, jobs: list[dict[str, Any]]) -> None:
        todo: list[tuple[dict[str, Any], dict[str, Any], str, str]] = []
        model = self.core.settings.embed_model
        for job in jobs:
            pid = job["paper_id"]
            p = self._live_paper(pid)
            if not p:
                self._finish(job["id"], "skipped", note="Paper no longer in library")
                continue
            f = self.db.one("SELECT id FROM files WHERE paper_id=? ORDER BY main DESC, id LIMIT 1", (pid,))
            body = ""
            if f:
                body = " ".join(self.db.col("SELECT text FROM pagetext WHERE file_id=? ORDER BY page LIMIT 3", (f["id"],)))
            ekey = _hash_key(model, p["title"], p["abstract"], body[:2000])
            has_vec = bool(self.db.one("SELECT 1 FROM vec WHERE paper_id=? AND model=?", (pid, model)))
            if not job["force"] and p["embed_key"] == ekey and has_vec and p["stage"] == "ready" and p["x"] is not None:
                self._finish(job["id"], "done", note="Unchanged")
                continue
            if p["stage"] != "ready":
                self.db.x("UPDATE papers SET stage='embedding', stage_at=? WHERE id=?", (time.time(), pid))
                self._publish_paper(pid)
            todo.append((job, p, body, ekey))

        if not todo:
            return

        payload = [{"title": p["title"], "abstract": p["abstract"], "text": body} for _, p, body, _ in todo]
        try:
            vecs = self.core.svc.embed_papers(payload)
        except (httpx.HTTPError, OSError, RuntimeError):
            for job, _, _, _ in todo:
                self._park(job["id"], "Waiting for Ollama")
            return

        st = self.core.lib.settings()
        placed_any = False
        for (job, p, _, ekey), v in zip(todo, vecs):
            pid = p["id"]
            v = unit(v)
            # Place onto existing map immediately
            x, y, x3, y3, z3, tid, fid = self._place_paper(pid, v, p)
            now = time.time()
            with self.db.tx():
                self.db.x(
                    "INSERT INTO vec(paper_id, model, dim, blob) VALUES(?,?,?,?) "
                    "ON CONFLICT(paper_id) DO UPDATE SET model=excluded.model, dim=excluded.dim, blob=excluded.blob",
                    (pid, model, int(v.shape[0]), pack(v)),
                )
                self.db.x(
                    "UPDATE papers SET x=?, y=?, x3=?, y3=?, z3=?, topic_id=?, field_id=?, "
                    "embed_key=?, stage='ready', problem=NULL, stage_at=?, updated_at=? WHERE id=?",
                    (x, y, x3, y3, z3, tid, fid, ekey, now, now, pid),
                )
                if p["stage"] != "ready":
                    self._note(pid, "paper.read", "Read")
            self.core.pvec.put(pid, v, pid)
            placed_any = True

            # Embed passages for this paper's main file
            f = self.db.one("SELECT id FROM files WHERE paper_id=? ORDER BY main DESC, id LIMIT 1", (pid,))
            if f:
                ps_rows = self.db.q(
                    "SELECT id, text FROM passages WHERE file_id=? AND (vec IS NULL OR model!=?)",
                    (f["id"], model),
                )
                if ps_rows:
                    try:
                        pvecs = self.core.svc.embed_passages([r["text"] for r in ps_rows])
                        with self.db.tx():
                            for r, pv in zip(ps_rows, pvecs):
                                pv = unit(pv)
                                self.db.x("UPDATE passages SET vec=?, model=? WHERE id=?", (pack(pv), model, r["id"]))
                                self.core.passv.put(r["id"], pv, pid)
                    except (httpx.HTTPError, OSError, RuntimeError):
                        pass

            self._publish_paper(pid)
            self._finish(job["id"], "done")
            if st.get("summaries", True) and (job["force"] or not p["summary"]):
                self.enqueue(pid, "summary", p["title"] or job["name"], force=bool(job["force"]))

        if placed_any:
            mv = self.db.bump("map_version")
            self.core.map_cache.clear()
            count = int(self.db.val(f"SELECT COUNT(*) FROM papers p WHERE {LIVE} AND p.x IS NOT NULL", default=0))
            self.core.bus.publish({"type": "map", "version": mv, "count": count})
            self.schedule_regroup()

    def _place_paper(self, pid: int, v: np.ndarray, p: dict[str, Any]) -> tuple[float, float, float, float, float, int | None, int | None]:
        rows = self.db.q(
            f"SELECT id, x, y, x3, y3, z3, topic_id, field_id FROM papers p "
            f"WHERE {LIVE} AND p.id!=? AND p.x IS NOT NULL",
            (pid,),
        )
        by_id = {r["id"]: r for r in rows}
        ids, M = self.core.pvec.snapshot()
        keep = [k for k, i in enumerate(ids) if i in by_id]
        tid, fid = p["topic_id"], p["field_id"]
        if not keep:
            return 0.0, 0.0, 0.0, 0.0, 0.0, tid, fid
        k_ids = [ids[k] for k in keep]
        k_M = M[keep]
        c2 = np.array([[by_id[i]["x"], by_id[i]["y"]] for i in k_ids], dtype=np.float32)
        c3 = np.array([[by_id[i]["x3"] or 0.0, by_id[i]["y3"] or 0.0, by_id[i]["z3"] or 0.0] for i in k_ids], dtype=np.float32)
        p2 = self.core.svc.place_point(v, k_M, c2, k=6)
        p3 = self.core.svc.place_point(v, k_M, c3, k=6)
        if not p["pinned"]:
            sims = k_M @ v
            best_i = k_ids[int(np.argmax(sims))]
            if by_id[best_i]["topic_id"] is not None:
                tid = by_id[best_i]["topic_id"]
                fid = by_id[best_i]["field_id"]
        return float(p2[0]), float(p2[1]), float(p3[0]), float(p3[1]), float(p3[2]), tid, fid

    # ------------------------------------------------------------------ stage: summary

    def _stage_summary(self, job: dict[str, Any]) -> None:
        pid = job["paper_id"]
        p = self._live_paper(pid)
        if not p:
            self._finish(job["id"], "skipped", note="Paper no longer in library")
            return
        st = self.core.lib.settings()
        if not st.get("summaries", True) and not job["force"]:
            self._finish(job["id"], "skipped", note="Summaries are off")
            return
        f = self.db.one("SELECT id FROM files WHERE paper_id=? ORDER BY main DESC, id LIMIT 1", (pid,))
        texts = self.db.col("SELECT text FROM pagetext WHERE file_id=? ORDER BY page", (f["id"],)) if f else []
        skey = _hash_key(self.core.settings.model, p["title"], p["abstract"], len(texts))
        if not job["force"] and p["summary_key"] == skey and p["summary"]:
            self._finish(job["id"], "done", note="Unchanged")
            return
        try:
            res = self.core.svc.summarise({"title": p["title"], "abstract": p["abstract"], "texts": texts})
        except (httpx.HTTPError, OSError, RuntimeError):
            self._park(job["id"], "Waiting for Ollama")
            return

        summary_obj = {k: res.get(k) for k in ("problem", "approach", "data", "findings", "limits")}
        kws = list(jload(p["keywords"], []))
        for k in res.get("keywords") or []:
            if k and k.lower() not in {x.lower() for x in kws}:
                kws.append(k)
        with self.db.tx():
            self.db.x(
                "UPDATE papers SET tldr=?, summary=?, summary_model=?, summary_key=?, keywords=?, updated_at=? WHERE id=?",
                (res.get("tldr"), jdump(summary_obj), self.core.settings.model, skey, jdump(kws[:10]), time.time(), pid),
            )
            self.core.search.index_paper(pid)
        self._publish_paper(pid)
        self._finish(job["id"], "done")

    # ------------------------------------------------------------------ stage: regroup

    def run_regroup(self, force_names: bool = False, fresh: bool = False) -> dict[str, Any]:
        with self._regroup_lock:
            if self._regroup_running:
                return self.regroup_state()
            self._regroup_running = True
        try:
            ids, M = self.core.pvec.snapshot()
            if not ids:
                return self.regroup_state()
            live_rows = {
                r["id"]: r
                for r in self.db.q(f"SELECT p.* FROM papers p WHERE {LIVE} AND p.id IN ({marks(len(ids))})", ids)
            }
            keep = [k for k, i in enumerate(ids) if i in live_rows]
            if not keep:
                return self.regroup_state()
            ids = [ids[k] for k in keep]
            M = M[keep]
            id_to_idx = {pid: idx for idx, pid in enumerate(ids)}

            # Calibration
            cal = self.core.svc.calibrate(M)
            self.db.set_meta("calibration", cal)

            # Previous layout positions
            prev2 = {i: (live_rows[i]["x"], live_rows[i]["y"]) for i in ids if live_rows[i]["x"] is not None and live_rows[i]["y"] is not None}
            prev3 = {
                i: (live_rows[i]["x3"], live_rows[i]["y3"], live_rows[i]["z3"])
                for i in ids if live_rows[i]["x3"] is not None and live_rows[i]["y3"] is not None and live_rows[i]["z3"] is not None
            }
            c2 = self.core.svc.fit_layout(M, (None if fresh else prev2) or None, ids, dims=2, seed=7)
            c3 = self.core.svc.fit_layout(M, (None if fresh else prev3) or None, ids, dims=3, seed=7)

            # Previous fields/topics and pinned papers
            old_fields = {f["key"]: f for f in self.db.q("SELECT * FROM fields")}
            old_fields_by_id = {f["id"]: f for f in old_fields.values()}
            old_topics = {t["key"]: t for t in self.db.q("SELECT * FROM topics")}
            old_topics_by_id = {t["id"]: t for t in old_topics.values()}

            prev_groups: dict[str, Any] | None = None
            if old_fields and old_topics:
                f_to_t: dict[str, list[str]] = {f["key"]: [] for f in old_fields.values()}
                t_to_p: dict[str, list[int]] = {t["key"]: [] for t in old_topics.values()}
                for t in old_topics.values():
                    fk = old_fields_by_id.get(t["field_id"], {}).get("key")
                    if fk in f_to_t:
                        f_to_t[fk].append(t["key"])
                for pid in ids:
                    tid = live_rows[pid]["topic_id"]
                    if tid in old_topics_by_id:
                        t_to_p[old_topics_by_id[tid]["key"]].append(pid)
                prev_groups = {
                    "fields": [{"key": fk, "topics": tks} for fk, tks in f_to_t.items() if tks],
                    "topics": [{"key": tk, "ids": pids} for tk, pids in t_to_p.items() if pids],
                }

            pinned = {
                pid: old_topics_by_id[live_rows[pid]["topic_id"]]["key"]
                for pid in ids
                if live_rows[pid]["pinned"] and live_rows[pid]["topic_id"] in old_topics_by_id
            }
            links = [(r["src"], r["dst"]) for r in self.db.q("SELECT src, dst FROM links_v")]
            grouped = self.core.svc.group_topics(M, ids, links=links, previous=prev_groups, pinned=pinned, fresh=fresh)

            # Keywords for topics and fields
            texts = [
                " ".join(filter(None, [
                    live_rows[i]["title"], live_rows[i]["abstract"], live_rows[i]["tldr"],
                    " ".join(jload(live_rows[i]["keywords"], [])),
                ]))
                for i in ids
            ]
            t_members_idx = {t["key"]: [id_to_idx[i] for i in t["ids"] if i in id_to_idx] for t in grouped["topics"]}
            t_kws = self.core.svc.topic_keywords(t_members_idx, texts, top=8)

            f_members_idx = {}
            for f in grouped["fields"]:
                idxs = []
                for tk in f["topics"]:
                    idxs.extend(t_members_idx.get(tk, []))
                f_members_idx[f["key"]] = idxs
            f_kws = self.core.svc.topic_keywords(f_members_idx, texts, top=8)

            # Name unlocked topics and fields
            def _ask_llm(prompt: str, schema: Any = None, system: Any = None) -> Any:
                try:
                    return self.core.svc.llm_ask(prompt, schema=schema, system=system)
                except Exception:
                    return None

            llm_ok = self.core.svc.ollama_models()[0]
            ask_fn = _ask_llm if llm_ok else None

            # Central titles for each group
            def _central(m_idxs: list[int]) -> dict[str, list[str]]:
                if not m_idxs:
                    return {"titles": [], "texts": []}
                cent = M[m_idxs].mean(axis=0)
                nrm = float(np.linalg.norm(cent))
                if nrm:
                    cent /= nrm
                ordered = sorted(m_idxs, key=lambda idx: -float(M[idx] @ cent))
                rows = [live_rows[ids[idx]] for idx in ordered[:8]]
                return {"titles": [r["title"] for r in rows if r["title"]], "texts": [r["abstract"] for r in rows if r["abstract"]]}

            def _keeps_name(old: dict[str, Any] | None) -> bool:
                """Yours stay; the AI's stay until you ask for new ones; plain-word names are replaced once a model is there."""
                return bool(old) and (old["named_by"] == "you" or bool(old.get("locked"))
                                      or (not force_names and (old["named_by"] == "ai" or not llm_ok)))

            topic_specs = {
                tk: {"keywords": t_kws.get(tk, []), **_central(t_members_idx.get(tk, [])), "level": "topic",
                     "siblings": [k for k in f["topics"] if k != tk], "size": len(t_members_idx.get(tk, []))}
                for f in grouped["fields"] for tk in f["topics"] if not _keeps_name(old_topics.get(tk))
            }
            named_topics = self.core.svc.name_topics(topic_specs, ask=ask_fn) if topic_specs else {}

            def _topic_name(tk: str) -> str:
                return (named_topics.get(tk) or {}).get("name") or old_topics[tk]["name"]

            field_specs = {
                f["key"]: {"keywords": f_kws.get(f["key"], []), **_central(f_members_idx.get(f["key"], [])), "level": "field",
                           "siblings": [g["key"] for g in grouped["fields"] if g is not f], "size": len(f_members_idx.get(f["key"], [])),
                           "topics": [_topic_name(tk) for tk in f["topics"]]}
                for f in grouped["fields"] if not _keeps_name(old_fields.get(f["key"]))
            }
            named_fields = self.core.svc.name_topics(field_specs, ask=ask_fn) if field_specs else {}

            # Write to DB preserving locked topics & ids
            used_colors = {f["color"] for f in old_fields.values()}
            color_i = 0

            def _next_color() -> str:
                nonlocal color_i
                for c in PALETTE:
                    if c not in used_colors:
                        used_colors.add(c)
                        return c
                c = PALETTE[color_i % len(PALETTE)]
                color_i += 1
                return c

            now = time.time()
            with self.db.tx():
                fkey_to_id: dict[str, int] = {}
                kept_fids: set[int] = set()
                for f in grouped["fields"]:
                    fk = f["key"]
                    pts = [c2[idx] for idx in f_members_idx.get(fk, [])]
                    fx = float(np.mean([p[0] for p in pts])) if pts else 0.0
                    fy = float(np.mean([p[1] for p in pts])) if pts else 0.0
                    old = old_fields.get(fk)
                    if old:
                        fid = old["id"]
                        nf = named_fields.get(fk)
                        if nf and old["named_by"] != "you":
                            self.db.x("UPDATE fields SET updated_at=CASE WHEN name=? THEN updated_at ELSE ? END, "
                                      "name=?, named_by=?, x=?, y=? WHERE id=?",
                                      (nf["name"], now, nf["name"], nf.get("by", "words"), fx, fy, fid))
                        else:
                            self.db.x("UPDATE fields SET x=?, y=? WHERE id=?", (fx, fy, fid))
                    else:
                        nf = named_fields.get(fk) or {"name": "Research", "by": "words"}
                        fid = self.db.x(
                            "INSERT INTO fields(key, name, color, named_by, x, y, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
                            (fk, nf["name"], _next_color(), nf.get("by", "words"), fx, fy, now, now),
                        ).lastrowid
                    fkey_to_id[fk] = fid
                    kept_fids.add(fid)

                tkey_to_id: dict[str, int] = {}
                tkey_to_fid: dict[str, int] = {}
                kept_tids: set[int] = set()
                for f in grouped["fields"]:
                    fid = fkey_to_id[f["key"]]
                    for tk in f["topics"]:
                        pts = [c2[idx] for idx in t_members_idx.get(tk, [])]
                        tx = float(np.mean([p[0] for p in pts])) if pts else 0.0
                        ty = float(np.mean([p[1] for p in pts])) if pts else 0.0
                        hl = self.core.svc.hull(pts) if pts else []
                        kws = t_kws.get(tk, [])
                        old = old_topics.get(tk)
                        if old:
                            tid = old["id"]
                            nt = named_topics.get(tk)
                            if nt and not old["locked"] and old["named_by"] != "you":
                                self.db.x(
                                    "UPDATE topics SET updated_at=CASE WHEN field_id=? AND name=? THEN updated_at ELSE ? END, "
                                    "field_id=?, name=?, about=?, keywords=?, named_by=?, x=?, y=?, hull=? WHERE id=?",
                                    (fid, nt["name"], now, fid, nt["name"], nt.get("about"), jdump(kws), nt.get("by", "words"), tx, ty, jdump(hl), tid),
                                )
                            else:
                                self.db.x(
                                    "UPDATE topics SET updated_at=CASE WHEN field_id=? THEN updated_at ELSE ? END, "
                                    "field_id=?, keywords=?, x=?, y=?, hull=? WHERE id=?",
                                    (fid, now, fid, jdump(kws), tx, ty, jdump(hl), tid),
                                )
                        else:
                            nt = named_topics.get(tk) or {"name": "Topic", "about": None, "by": "words"}
                            tid = self.db.x(
                                "INSERT INTO topics(field_id, key, name, about, keywords, named_by, x, y, hull, created_at, updated_at) "
                                "VALUES(?,?,?,?,?,?,?,?,?,?,?)",
                                (fid, tk, nt["name"], nt.get("about"), jdump(kws), nt.get("by", "words"), tx, ty, jdump(hl), now, now),
                            ).lastrowid
                        tkey_to_id[tk] = tid
                        tkey_to_fid[tk] = fid
                        kept_tids.add(tid)

                # Update papers' coordinates and assignments
                assign = grouped.get("assign") or {}
                for idx, pid in enumerate(ids):
                    tk = assign.get(pid)
                    tid = tkey_to_id.get(tk) if tk else live_rows[pid]["topic_id"]
                    fid = tkey_to_fid.get(tk) if tk else live_rows[pid]["field_id"]
                    self.db.x(
                        "UPDATE papers SET x=?, y=?, x3=?, y3=?, z3=?, topic_id=?, field_id=? WHERE id=?",
                        (float(c2[idx, 0]), float(c2[idx, 1]), float(c3[idx, 0]), float(c3[idx, 1]), float(c3[idx, 2]),
                         tid, fid, pid),
                    )

                # Keep locked topics even if empty; remove obsolete unlocked empty topics and unused fields
                for t in old_topics.values():
                    if t["id"] not in kept_tids and not t["locked"]:
                        cnt = self.db.val("SELECT COUNT(*) FROM papers WHERE topic_id=? AND deleted_at IS NULL AND merged_into IS NULL",
                                          (t["id"],), default=0)
                        if not cnt:
                            self.db.x("DELETE FROM topics WHERE id=?", (t["id"],))
                for f in old_fields.values():
                    if f["id"] not in kept_fids:
                        has_t = self.db.val("SELECT COUNT(*) FROM topics WHERE field_id=?", (f["id"],), default=0)
                        if not has_t:
                            self.db.x("DELETE FROM fields WHERE id=?", (f["id"],))

            self.core.rebuild_topics_dir()
            now = time.time()
            self.db.set_meta("map_built_at", now)
            mv = self.db.bump("map_version")
            tv = self.db.bump("topics_version")
            self.core.map_cache.clear()
            self.core.bus.publish({"type": "map", "version": mv, "count": len(ids)})
            self.core.bus.publish({"type": "topics", "version": tv})
            return self.regroup_state()
        finally:
            with self._regroup_lock:
                self._regroup_running = False
