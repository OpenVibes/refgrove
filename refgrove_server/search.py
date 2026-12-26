"""Search (FTS5 words, page text with marks, embedding meaning), Ask (with streaming), Map locate & between."""

from __future__ import annotations

import re
import time
from typing import TYPE_CHECKING, Any, Callable, Iterator

import httpx
import numpy as np

from .db import Invalid, NotFound, Unavailable, jload, marks as sql_marks
from .engine.passages import is_table
from .library import LIVE, STATUS_ORDER, offset_of, page_after

if TYPE_CHECKING:
    from .core import Core

WORD_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9\-']*", re.U)
MODES = ("words", "meaning", "text")
SORTS = ("added", "title", "year", "cited", "relevance", "read")


def fts_query(q: str) -> str:
    """Turn free user text into a safe FTS5 prefix query that never raises syntax errors."""
    tokens = WORD_RE.findall((q or "").strip())
    if not tokens:
        return ""
    return " ".join('"' + t.replace('"', "") + '"*' for t in tokens[:16])


def snippet_marks(text: str, query: str, max_len: int = 260) -> tuple[str, list[list[int]]]:
    """Return a short excerpt of `text` around the first query match, plus [[start, end]] offsets."""
    clean = re.sub(r"\s+", " ", text or "").strip()
    terms = [t.lower() for t in WORD_RE.findall(query or "") if len(t) >= 2]
    if not clean:
        return "", []
    if not terms:
        return clean[:max_len], []
    pat = re.compile("|".join(re.escape(t) for t in dict.fromkeys(terms)), re.I)
    m = pat.search(clean)
    if not m:
        return clean[:max_len], []
    start = max(0, m.start() - 80)
    if start > 0:
        sp = clean.find(" ", start)
        if 0 < sp < m.start():
            start = sp + 1
    end = min(len(clean), start + max_len)
    if end < len(clean):
        sp = clean.rfind(" ", m.end(), end)
        if sp > m.end():
            end = sp
    excerpt = clean[start:end]
    spans = [[x.start(), x.end()] for x in pat.finditer(excerpt)]
    return excerpt, spans


def _word_overlap(q: str, text: str) -> float:
    qt = {w.lower() for w in WORD_RE.findall(q or "") if len(w) >= 2}
    if not qt:
        return 0.0
    tt = {w.lower() for w in WORD_RE.findall(text or "") if len(w) >= 2}
    if not tt:
        return 0.0
    hits = sum(1 for w in qt if w in tt or any(t.startswith(w) for t in tt))
    return hits / len(qt)


class Search:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self.prepared: Callable[[str], dict[str, Any] | None] | None = None     # the demo's ready-made answers
        self.prepared_pace = 0.02

    # ------------------------------------------------------------------ indexing

    def index_paper(self, pid: int) -> None:
        r = self.db.one("SELECT * FROM papers WHERE id=?", (pid,))
        self.db.x("DELETE FROM paper_fts WHERE pid=?", (pid,))
        if not r or r["deleted_at"] or r["merged_into"]:
            return
        authors = " ".join(a.get("name", "") for a in jload(r["authors"], []))
        extra = " ".join(filter(None, [
            r["venue"] or "",
            r["doi"] or "",
            r["arxiv_id"] or "",
            r["tldr"] or "",
            " ".join(jload(r["keywords"], [])),
            " ".join(jload(r["tags"], [])),
        ]))
        self.db.x(
            "INSERT INTO paper_fts(title, authors, abstract, note, extra, pid) VALUES(?,?,?,?,?,?)",
            (r["title"] or "", authors, r["abstract"] or "", r["note"] or "", extra, pid),
        )

    def unindex_paper(self, *pids: int) -> None:
        for pid in pids:
            self.db.x("DELETE FROM paper_fts WHERE pid=?", (pid,))

    def index_file_pages(self, file_id: int, texts: list[str]) -> None:
        self.db.x("DELETE FROM page_fts WHERE file_id=?", (file_id,))
        for page, text in enumerate(texts, start=1):
            if text and text.strip():
                self.db.x("INSERT INTO page_fts(text, file_id, page) VALUES(?,?,?)", (text, file_id, page))

    def unindex_file(self, file_id: int) -> None:
        self.db.x("DELETE FROM page_fts WHERE file_id=?", (file_id,))

    def rebuild_all_fts(self) -> None:
        self.db.x("DELETE FROM paper_fts")
        for pid in self.db.col(f"SELECT p.id FROM papers p WHERE {LIVE}"):
            self.index_paper(pid)
        self.db.x("DELETE FROM page_fts")
        for r in self.db.q("SELECT file_id, page, text FROM pagetext ORDER BY file_id, page"):
            if r["text"] and r["text"].strip():
                self.db.x("INSERT INTO page_fts(text, file_id, page) VALUES(?,?,?)", (r["text"], r["file_id"], r["page"]))

    # ------------------------------------------------------------------ paper listing & search

    def list_papers(
        self,
        *,
        q: str = "",
        mode: str = "words",
        field: int | None = None,
        topic: int | None = None,
        year_from: int | None = None,
        year_to: int | None = None,
        status: str | None = None,
        tag: str | None = None,
        published: str | None = None,
        mine: bool | None = None,
        starred: bool | None = None,
        needs_check: bool | None = None,
        stage: str | None = None,
        sort: str = "added",
        limit: int = 60,
        cursor: str | None = None,
        start: str | None = None,
        end: str | None = None,
        by: str = "",
    ) -> dict[str, Any]:
        if mode not in MODES:
            raise Invalid(f"mode must be one of {', '.join(MODES)}.")
        if sort not in SORTS:
            raise Invalid(f"sort must be one of {', '.join(SORTS)}.")
        limit = max(1, min(200, limit))
        offset = offset_of(cursor)

        where = [LIVE]
        args: list[Any] = []
        if field is not None:
            where.append("p.field_id=?")
            args.append(field)
        if topic is not None:
            where.append("p.topic_id=?")
            args.append(topic)
        if year_from is not None:
            where.append("p.year>=?")
            args.append(year_from)
        if year_to is not None:
            where.append("p.year<=?")
            args.append(year_to)
        if status:
            where.append("p.status=?")
            args.append(status)
        if published:
            where.append("p.published=?")
            args.append(published)
        if mine is not None:
            where.append("p.mine=?")
            args.append(1 if mine else 0)
        if starred is not None:
            where.append("p.starred=?")
            args.append(1 if starred else 0)
        if needs_check is not None:
            where.append("p.needs_check=?")
            args.append(1 if needs_check else 0)
        if stage:
            where.append("p.stage=?")
            args.append(stage)

        times, moments = self.core.lib.within(start, end, by)
        rows = self.db.q(f"SELECT p.* FROM papers p WHERE {' AND '.join(where + times)}", args + moments)
        if tag:
            tl = tag.strip().lower()
            rows = [r for r in rows if any(t.lower() == tl for t in jload(r["tags"], []))]

        by_id = {r["id"]: r for r in rows}
        rel_rank: dict[int, float] = {}
        hits_by_pid: dict[int, list[dict[str, Any]]] = {}

        q_clean = (q or "").strip()
        if q_clean:
            if mode == "words":
                rel_rank = self._search_words(q_clean, set(by_id))
                rows = [by_id[i] for i in rel_rank if i in by_id]
            elif mode == "meaning":
                rel_rank = self._search_meaning(q_clean, set(by_id))
                rows = [by_id[i] for i in rel_rank if i in by_id]
            elif mode == "text":
                rel_rank, hits_by_pid = self._search_text(q_clean, set(by_id))
                rows = [by_id[i] for i in rel_rank if i in by_id]

        # Sort
        if sort == "relevance" and q_clean:
            rows.sort(key=lambda r: (-rel_rank.get(r["id"], 0.0), -r["added_at"], -r["id"]))
        elif sort == "title":
            rows.sort(key=lambda r: ((r["title"] or "").lower(), r["id"]))
        elif sort == "year":
            rows.sort(key=lambda r: (-(r["year"] or 0), -r["added_at"], -r["id"]))
        elif sort == "cited":
            _, cited = self.core.lib.counts_for([r["id"] for r in rows])
            rows.sort(key=lambda r: (-cited.get(r["id"], 0), -(r["world_citations"] or 0), -r["id"]))
        elif sort == "read":
            rows.sort(key=lambda r: (STATUS_ORDER.get(r["status"], 9), -r["updated_at"], -r["id"]))
        else:
            if q_clean and sort == "added" and mode in ("meaning", "text"):
                rows.sort(key=lambda r: (-rel_rank.get(r["id"], 0.0), -r["added_at"], -r["id"]))
            else:
                rows.sort(key=lambda r: (-r["added_at"], -r["id"]))

        total = len(rows)
        page_rows, nxt = page_after(rows, limit, offset)
        papers = self.core.lib.papers_out(page_rows)
        if mode == "text" and q_clean:
            for p in papers:
                p["hits"] = hits_by_pid.get(p["id"], [])[:3]
        return {"papers": papers, "next_cursor": nxt, "total": total, "facets": self.core.lib.facets()}

    def _search_words(self, q: str, allowed: set[int]) -> dict[int, float]:
        if not allowed:
            return {}
        fq = fts_query(q)
        scores: dict[int, float] = {}
        if fq:
            try:
                for r in self.db.q("SELECT pid, bm25(paper_fts, 8.0, 4.0, 2.0, 2.0, 1.5) AS rank FROM paper_fts WHERE paper_fts MATCH ? ORDER BY rank LIMIT 500", (fq,)):
                    if r["pid"] in allowed:
                        scores[r["pid"]] = -float(r["rank"])
            except Exception:
                pass
        if not scores:
            ql = q.lower()
            for r in self.db.q(f"SELECT id, title, authors, abstract, note, doi, arxiv_id, venue FROM papers WHERE id IN ({sql_marks(len(allowed))})", list(allowed)):
                blob = " ".join(filter(None, [r["title"], r["authors"], r["abstract"], r["note"], r["doi"], r["arxiv_id"], r["venue"]])).lower()
                if ql in blob:
                    scores[r["id"]] = 1.0 if ql in (r["title"] or "").lower() else 0.5
        return scores

    def _search_meaning(self, q: str, allowed: set[int]) -> dict[int, float]:
        if not allowed:
            return {}
        try:
            qv = self.core.svc.embed_queries([q], kind="paper")[0]
        except (httpx.HTTPError, OSError, RuntimeError) as e:
            raise Unavailable("The embedding model isn't reachable right now.") from e
        hits = self.core.pvec.search(qv, k=max(200, len(allowed)), owners=allowed)
        return {pid: self.core.lib.score(cos) for pid, cos in hits if pid in allowed}

    def _search_text(self, q: str, allowed: set[int]) -> tuple[dict[int, float], dict[int, list[dict[str, Any]]]]:
        if not allowed:
            return {}, {}
        fq = fts_query(q)
        scores: dict[int, float] = {}
        hits: dict[int, list[dict[str, Any]]] = {}
        if fq:
            try:
                rows = self.db.q(
                    "SELECT pf.file_id, pf.page, pf.text, bm25(page_fts) AS rank, f.paper_id "
                    "FROM page_fts pf JOIN files f ON f.id=pf.file_id AND f.main=1 "
                    "WHERE page_fts MATCH ? ORDER BY rank LIMIT 600",
                    (fq,),
                )
            except Exception:
                rows = []
            for r in rows:
                pid = r["paper_id"]
                if pid not in allowed:
                    continue
                sc = -float(r["rank"])
                if pid not in scores or sc > scores[pid]:
                    scores[pid] = sc
                lst = hits.setdefault(pid, [])
                if len(lst) < 3:
                    excerpt, spans = snippet_marks(r["text"], q)
                    lst.append({"page": r["page"], "text": excerpt, "marks": spans})
        return scores, hits

    # ------------------------------------------------------------------ jump box (/search)

    def jump(self, q: str, limit: int = 8, start: str | None = None, end: str | None = None, by: str = "") -> dict[str, Any]:
        where, args = self.core.lib.within(start, end, by)
        limit = max(1, min(30, limit))
        q = (q or "").strip()
        if not q:
            return {"papers": [], "topics": [], "passages": []}
        live_ids = set(self.db.col(f"SELECT p.id FROM papers p WHERE {' AND '.join([LIVE, *where])}", args))
        p_scores = self._search_words(q, live_ids)
        top_pids = [pid for pid, _ in sorted(p_scores.items(), key=lambda kv: -kv[1])[:limit]]
        rows = {r["id"]: r for r in self.db.q(f"SELECT * FROM papers WHERE id IN ({sql_marks(len(top_pids))})", top_pids)} if top_pids else {}
        papers = self.core.lib.papers_out([rows[i] for i in top_pids if i in rows])

        ql = q.lower()
        all_topics = [t for f in self.core.lib.fields_out(start=start, end=end, by=by) for t in f["topics"]]
        topics = [
            t for t in all_topics
            if ql in (t["name"] or "").lower()
            or ql in (t.get("about") or "").lower()
            or any(ql in kw.lower() for kw in t.get("keywords") or [])
        ][:limit]

        passages = self.find_passages(q, limit=limit, allow_embed=False, start=start, end=end, by=by)
        brief_map = {b["id"]: b for b in self.core.lib.briefs(list({h["paper_id"] for h in passages}))}
        pass_out = [
            {"paper": brief_map[h["paper_id"]], "page": h["page"], "text": h["text"], "marks": h["marks"]}
            for h in passages if h["paper_id"] in brief_map
        ]
        return {"papers": papers, "topics": topics, "passages": pass_out}

    # ------------------------------------------------------------------ passages & ask

    def _scope_papers(self, paper_ids: list[int] | None, topic_id: int | None) -> set[int] | None:
        if paper_ids:
            live = set(self.db.col(f"SELECT p.id FROM papers p WHERE {LIVE} AND p.id IN ({sql_marks(len(paper_ids))})", paper_ids))
            return live
        if topic_id is not None:
            return set(self.db.col(f"SELECT p.id FROM papers p WHERE {LIVE} AND p.topic_id=?", (topic_id,)))
        return None

    def find_passages(
        self,
        query: str,
        *,
        paper_ids: list[int] | None = None,
        topic_id: int | None = None,
        limit: int = 8,
        allow_embed: bool = True,
        per_paper: int = 99,
        tables: bool = True,
        start: str | None = None,
        end: str | None = None,
        by: str = "",
    ) -> list[dict[str, Any]]:
        limit = max(1, min(30, limit))
        scoped = self._scope_papers(paper_ids, topic_id)
        where, moments = self.core.lib.within(start, end, by)
        if where:
            timed = set(self.db.col(f"SELECT p.id FROM papers p WHERE {' AND '.join([LIVE, *where])}", moments))
            scoped = timed if scoped is None else scoped & timed
        if scoped is not None and not scoped:
            return []

        results: list[dict[str, Any]] = []
        seen_keys: set[tuple[int, int]] = set()

        def skip(paper: int, page: int, text: str) -> bool:
            """Already have it, enough from this paper, or a table when tables don't help."""
            return (paper, page) in seen_keys or sum(p == paper for p, _ in seen_keys) >= per_paper or (not tables and is_table(text))

        # 1. Passage embeddings (when available and not in fake-AI mode)
        if allow_embed:
            try:
                if self.core.passv.snapshot()[0]:
                    qv = self.core.svc.embed_queries([query], kind="passage")[0]
                    vec_hits = self.core.passv.search(qv, k=limit * (2 if per_paper > 9 else 6), owners=scoped)
                    if vec_hits:
                        pids = [i for i, _ in vec_hits]
                        rows = {
                            r["id"]: r
                            for r in self.db.q(
                                f"SELECT ps.id, ps.page, ps.text, f.paper_id, p.title "
                                f"FROM passages ps JOIN files f ON f.id=ps.file_id JOIN papers p ON p.id=f.paper_id "
                                f"WHERE ps.id IN ({sql_marks(len(pids))})",
                                pids,
                            )
                        }
                        for psid, _sc in vec_hits:
                            r = rows.get(psid)
                            if not r:
                                continue
                            key = (r["paper_id"], r["page"])
                            if skip(*key, r["text"]):
                                continue
                            seen_keys.add(key)
                            excerpt, spans = snippet_marks(r["text"], query, max_len=420)
                            results.append({"paper_id": r["paper_id"], "title": r["title"], "page": r["page"],
                                            "text": excerpt, "full_text": r["text"], "marks": spans})
                            if len(results) >= limit:
                                return results
            except (httpx.HTTPError, OSError, RuntimeError):
                pass

        # 2. FTS5 page text fallback / supplement
        fq = fts_query(query)
        if fq and len(results) < limit:
            try:
                rows = self.db.q(
                    "SELECT pf.page, pf.text, f.paper_id, p.title, bm25(page_fts) AS rank "
                    "FROM page_fts pf JOIN files f ON f.id=pf.file_id AND f.main=1 "
                    f"JOIN papers p ON p.id=f.paper_id AND {LIVE} "
                    "WHERE page_fts MATCH ? ORDER BY rank LIMIT ?",
                    (fq, limit * 4),
                )
            except Exception:
                rows = []
            for r in rows:
                if scoped is not None and r["paper_id"] not in scoped:
                    continue
                key = (r["paper_id"], r["page"])
                excerpt, spans = snippet_marks(r["text"], query, max_len=420)
                if skip(*key, excerpt):
                    continue
                seen_keys.add(key)
                results.append({"paper_id": r["paper_id"], "title": r["title"], "page": r["page"],
                                "text": excerpt, "full_text": excerpt, "marks": spans})
                if len(results) >= limit:
                    return results

        # 3. Passages table / abstract word overlap fallback (useful for demo / papers without full page_fts hit)
        if len(results) < limit:
            where = [LIVE]
            args: list[Any] = []
            if scoped is not None:
                where.append(f"p.id IN ({sql_marks(len(scoped))})")
                args.extend(sorted(scoped))
            p_rows = self.db.q(
                f"SELECT p.id, p.title, p.abstract, p.tldr FROM papers p WHERE {' AND '.join(where)}",
                args,
            )
            scored = []
            for r in p_rows:
                txt = (r["abstract"] or r["tldr"] or "").strip()
                if not txt:
                    continue
                sc = _word_overlap(query, f"{r['title']} {txt}")
                if sc > 0:
                    scored.append((sc, r, txt))
            scored.sort(key=lambda x: -x[0])
            for _, r, txt in scored:
                key = (r["id"], 1)
                if key in seen_keys:
                    continue
                seen_keys.add(key)
                excerpt, spans = snippet_marks(txt, query, max_len=420)
                results.append({"paper_id": r["id"], "title": r["title"], "page": 1,
                                "text": excerpt, "full_text": txt, "marks": spans})
                if len(results) >= limit:
                    break
        return results

    def ask_stream(
        self,
        question: str,
        *,
        paper_ids: list[int] | None = None,
        topic_id: int | None = None,
    ) -> tuple[Iterator[dict[str, Any]], str]:
        q = (question or "").strip()
        if not q:
            raise Invalid("Ask a question first.")
        few = paper_ids is not None and len(paper_ids) <= 3
        hits = self.find_passages(q, paper_ids=paper_ids, topic_id=topic_id, limit=7, per_paper=99 if few else 2, tables=False)
        brief_map = {b["id"]: b for b in self.core.lib.briefs(list({h["paper_id"] for h in hits}))}
        model_name = self.core.settings.model

        def enrich_sources(raw_sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
            out = []
            for s in raw_sources:
                pid = s.get("paper_id")
                if pid in brief_map:
                    out.append({"n": s["n"], "paper": brief_map[pid], "page": s["page"], "quote": s["quote"]})
            return out

        if self.prepared:
            ready = self.prepared(q)

            def demo_gen() -> Iterator[dict[str, Any]]:
                if ready:
                    found, answer, enough = ready["sources"], ready["answer"], ready["enough"]
                else:                                # no prepared answer: show what the search found
                    found = [{"paper_id": h["paper_id"], "page": h["page"], "quote": " ".join(h["text"].split()[:40])} for h in hits[:3]]
                    answer = " ".join(f"**{h['title']}** writes about this on page {h['page']}. [{n}]" for n, h in enumerate(hits[:3], 1)) \
                        or "The papers given don't answer this."
                    enough = bool(hits)
                briefs = {b["id"]: b for b in self.core.lib.briefs([s["paper_id"] for s in found])}
                yield {"type": "sources", "sources": [{"n": n, "paper": briefs[s["paper_id"]], "page": s["page"], "quote": s["quote"]}
                                                      for n, s in enumerate(found, 1) if s["paper_id"] in briefs]}
                for word in re.findall(r"\S+\s*", answer):
                    time.sleep(self.prepared_pace)
                    yield {"type": "delta", "text": word}
                yield {"type": "done", "answer": answer, "enough": enough}

            return demo_gen(), model_name

        def real_gen() -> Iterator[dict[str, Any]]:
            def stream_fn(prompt: str, system: str) -> Iterator[str]:
                return self.core.svc.llm_stream(prompt, system=system)

            pass_hits = [{"paper_id": h["paper_id"], "title": h["title"], "page": h["page"], "text": h.get("full_text") or h["text"]} for h in hits]
            try:
                for ev in self.core.svc.answer_passages(q, pass_hits, stream_fn):
                    if ev["type"] == "sources":
                        yield {"type": "sources", "sources": enrich_sources(ev["sources"])}
                    else:
                        yield ev
            except (httpx.HTTPError, OSError, RuntimeError) as e:
                yield {"type": "error", "detail": f"The local language model isn't reachable ({e})."}

        return real_gen(), model_name

    def ask_once(
        self,
        question: str,
        *,
        paper_ids: list[int] | None = None,
        topic_id: int | None = None,
    ) -> dict[str, Any]:
        gen, model_name = self.ask_stream(question, paper_ids=paper_ids, topic_id=topic_id)
        sources: list[dict[str, Any]] = []
        answer = ""
        enough = False
        for ev in gen:
            if ev["type"] == "sources":
                sources = ev["sources"]
            elif ev["type"] == "done":
                answer = ev["answer"]
                enough = ev["enough"]
            elif ev["type"] == "error":
                raise Unavailable(ev["detail"])
        return {"answer": answer, "sources": sources, "model": model_name, "enough": enough}

    # ------------------------------------------------------------------ map locate & between

    def locate(self, text: str) -> dict[str, Any]:
        t = (text or "").strip()
        if not t:
            raise Invalid("Type a sentence or idea to locate on the map.")
        placed_rows = self.db.q(f"SELECT id, x, y, x3, y3, z3, topic_id FROM papers p WHERE {LIVE} AND p.x IS NOT NULL")
        if not placed_rows:
            return {"x": 0.0, "y": 0.0, "p3": [0.0, 0.0, 0.0], "near": [], "topic_id": None}

        by_id = {r["id"]: r for r in placed_rows}
        try:
            qv = self.core.svc.embed_queries([t], kind="paper")[0]
        except (httpx.HTTPError, OSError, RuntimeError) as e:
            raise Unavailable("The embedding model isn't reachable right now.") from e

        ids, M = self.core.pvec.snapshot()
        keep = [k for k, i in enumerate(ids) if i in by_id]
        if not keep:
            return {"x": 0.0, "y": 0.0, "p3": [0.0, 0.0, 0.0], "near": [], "topic_id": None}
        k_ids = [ids[k] for k in keep]
        k_M = M[keep]
        c2 = np.array([[by_id[i]["x"], by_id[i]["y"]] for i in k_ids], dtype=np.float32)
        c3 = np.array([[by_id[i]["x3"] or 0.0, by_id[i]["y3"] or 0.0, by_id[i]["z3"] or 0.0] for i in k_ids], dtype=np.float32)
        pt2 = self.core.svc.place_point(qv, k_M, c2, k=6)
        pt3 = self.core.svc.place_point(qv, k_M, c3, k=6)
        sims = k_M @ qv
        order = np.argsort(-sims)[:12]
        near = [{"id": k_ids[int(idx)], "score": round(self.core.lib.score(float(sims[int(idx)])), 4)} for idx in order]
        topic_id = by_id[near[0]["id"]]["topic_id"] if near else None
        return {
            "x": round(float(pt2[0]), 4),
            "y": round(float(pt2[1]), 4),
            "p3": [round(float(v), 4) for v in pt3],
            "near": near,
            "topic_id": topic_id,
        }

    def between(self, a: int, b: int, limit: int = 6) -> dict[str, Any]:
        self.core.lib.paper_row(a)
        self.core.lib.paper_row(b)
        limit = max(1, min(20, limit))
        ids, M = self.core.pvec.snapshot()
        pos = {pid: i for i, pid in enumerate(ids)}
        if a in pos and b in pos:
            seq = self.core.svc.between(pos[a], pos[b], M, limit=limit)
            pids = [ids[i] for i in seq]
        else:
            pids = [a] if a == b else [a, b]
        briefs = self.core.lib.briefs(pids)
        coords_rows = {
            r["id"]: [r["x"], r["y"]]
            for r in self.db.q(f"SELECT id, x, y FROM papers WHERE id IN ({sql_marks(len(pids))})", pids)
            if r["x"] is not None and r["y"] is not None
        }
        pts = [coords_rows.get(pid, [0.0, 0.0]) for pid in pids]
        return {"path": briefs, "points": pts}
