"""What the open catalogues know about the works your papers cite: real links, clean titles, open copies.

Runs in the lookup lane when no paper is waiting, one work at a time, the most cited first. Answers are kept in `sources`
under every name a work goes by, and the DOI or arXiv id found is written to the references that lack one.
"""

from __future__ import annotations

import logging
import threading
import time
from typing import TYPE_CHECKING, Any

from .db import jdump, jload, marks

if TYPE_CHECKING:
    from .core import Core

log = logging.getLogger("refgrove.sources")

AGAIN_S = 45 * 86400          # ask again about a work nothing was known of
BACKOFF_S = 600               # a catalogue said "slow down"
FLUSH = 40                    # show what was found every so many works
PAUSE_ONE_S = 1.0             # extra rest between works only one paper cites: there are thousands, and no hurry
FIELDS = ("doi", "arxiv", "title", "authors", "year", "venue", "kind", "published", "published_version", "open_pdf")


class Sources:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self._lock = threading.Lock()
        self._queue: list[dict[str, Any]] = []
        self._sig: Any = None
        self._touched: set[int] = set()     # papers whose references got an identifier
        self._fresh = 0
        self._rest_until = 0.0

    # ------------------------------------------------------------------ what is known

    def known(self) -> dict[str, dict[str, Any] | None]:
        """{key: record or None (asked, nothing found)}"""
        old = time.time() - AGAIN_S
        return {r["key"]: jload(r["record"]) for r in self.db.q(
            "SELECT key, record FROM sources WHERE record IS NOT NULL OR at>?", (old,))}

    def progress(self) -> dict[str, Any]:
        with self._lock:
            left = len(self._queue)
        return {"waiting": left, "known": int(self.db.val("SELECT COUNT(*) FROM sources WHERE record IS NOT NULL AND main=1", default=0))}

    # ------------------------------------------------------------------ the lane

    def step(self) -> bool:
        """Look up one cited work. False when there is nothing to do now."""
        if time.time() < self._rest_until or not self.core.lib.settings().get("online"):
            return False
        if self.db.one("SELECT 1 FROM jobs WHERE state IN ('waiting','running') AND stage IN ('read','header','lookup') "
                       "AND not_before<=? LIMIT 1", (time.time(),)):
            return False
        self._refill()
        with self._lock:
            work = self._queue.pop(0) if self._queue else None
        if work is None:
            self.flush()
            return False
        rec, trouble = self._ask(work)
        if rec is None and trouble:
            self._rest_until = time.time() + BACKOFF_S
            with self._lock:
                self._queue.insert(0, work)
            self.flush()
            return False
        self._keep(work, rec)
        self._fresh += 1
        if self._fresh >= FLUSH:
            self.flush()
        if work["count"] < 2 and PAUSE_ONE_S:
            time.sleep(PAUSE_ONE_S)
        return True

    def _refill(self) -> None:
        works = self.core.lib.works()
        with self._lock:
            if self._sig == works["sig"]:
                return
            self._sig = works["sig"]
            known = self.known()
            todo = []
            for w in works["list"]:
                hit = next((known[k] for k in w["keys"] if known.get(k)), None)
                if hit:
                    if w["bare"]:
                        self._fill(w["refs"], hit)   # the same work in a newly added paper
                    continue
                if w["have"] or any(k in known for k in w["keys"]):
                    continue
                if w["count"] < 2 and (w["doi"] or w["arxiv_id"] or not w["title"]):
                    continue                        # one paper cites it and its link is already there
                todo.append({k: w[k] for k in ("keys", "doi", "arxiv_id", "title", "first", "year", "count", "refs")})
            self._queue = todo

    def _ask(self, w: dict[str, Any]) -> tuple[dict[str, Any] | None, bool]:
        lk = self.core.svc.lookup(openalex_key=self.core.settings.openalex_key, contact=self.core.lib.settings().get("contact"))
        lk.trouble = False
        often = w["count"] >= 2
        rec = None
        try:
            if w["doi"]:
                rec = lk.by_doi(w["doi"])
            if not rec and w["arxiv_id"]:
                rec = lk.by_arxiv(w["arxiv_id"])
            if not rec and w["title"]:
                rec = lk.by_title(w["title"], w["first"], w["year"], full=often)
                if not rec and often:
                    rec = lk.by_arxiv_title(w["title"], w["first"], w["year"])
        except Exception:
            log.exception("looking up a cited work failed")
            return None, False
        return rec, bool(getattr(lk, "trouble", False))

    def _keep(self, w: dict[str, Any], rec: dict[str, Any] | None) -> None:
        slim = {k: rec.get(k) for k in FIELDS} if rec else None
        if slim:
            slim["authors"] = [a for a in slim["authors"] or [] if a][:12]
        keys = list(w["keys"])
        if rec:
            keys += ["doi:" + rec["doi"]] if rec.get("doi") else []
            keys += ["arxiv:" + rec["arxiv"]] if rec.get("arxiv") else []
        now = time.time()
        with self.db.tx():
            for i, k in enumerate(dict.fromkeys(keys)):
                self.db.x("INSERT INTO sources(key, record, main, at) VALUES(?,?,?,?) ON CONFLICT(key) DO UPDATE SET "
                          "record=excluded.record, at=excluded.at", (k, jdump(slim) if slim else None, 1 if i == 0 else 0, now))
            if slim:
                self._fill(w["refs"], slim)

    def _fill(self, refs: list[int], rec: dict[str, Any]) -> None:
        for i in range(0, len(refs), 400):
            part = refs[i:i + 400]
            rows = self.db.q(f"SELECT id, paper_id FROM refs WHERE id IN ({marks(len(part))}) AND doi IS NULL AND arxiv IS NULL", part)
            for r in rows:
                self.db.x("UPDATE refs SET doi=?, arxiv=? WHERE id=?", (rec.get("doi"), rec.get("arxiv"), r["id"]))
                self._touched.add(r["paper_id"])

    def flush(self) -> None:
        """Match the newly identified references and let the pages know."""
        if not self._fresh and not self._touched:
            return
        touched, self._touched, self._fresh = self._touched, set(), 0
        self.db.bump("sources_version")
        for pid in touched:
            self.core.rematch_refs(pid)
        self.core.bus.publish({"type": "missing", "total": self.core.lib.missing(limit=1)["total"]})
