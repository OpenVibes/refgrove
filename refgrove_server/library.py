"""The read side of the library: papers, fields and topics, links, references, missing works, the map, home counts.

Everything here only reads. Changes are in edits.py, stages in pipeline.py.
"""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import numpy as np

from . import timewords
from .db import Invalid, NotFound, iso, jdump, jload, marks
from .store import surname

if TYPE_CHECKING:
    from .core import Core

PALETTE = ["#FF9DB0", "#7FC8F8", "#F2C14E", "#8FD694", "#C9A6FF", "#FF9F6B",
           "#5FD6C4", "#E6E08A", "#F58BD0", "#9DB2FF", "#B9C4A8", "#D9A07C"]
LIVE = "p.deleted_at IS NULL AND p.merged_into IS NULL"
STAGES = ("queued", "reading", "looking_up", "embedding", "ready", "failed")
STATUS_ORDER = {"reading": 0, "to_read": 1, "read": 2, "none": 3}


def authors_short(authors: list[dict[str, Any]]) -> str:
    names = [surname(a["name"]) for a in authors if a.get("name")]
    if not names:
        return ""
    if len(names) <= 2:
        return ", ".join(names)
    return f"{names[0]}, {names[1]} +{len(names) - 2}"


def ref_url(doi: str | None, arxiv: str | None, title: str | None) -> str | None:
    if doi:
        return f"https://doi.org/{doi}"
    if arxiv:
        return f"https://arxiv.org/abs/{arxiv}"
    if title:
        return "https://scholar.google.com/scholar?q=" + quote(title)
    return None


def page_after(rows: list[Any], limit: int, offset: int) -> tuple[list[Any], str | None]:
    more = len(rows) > offset + limit
    return rows[offset:offset + limit], str(offset + limit) if more else None


def offset_of(cursor: str | None) -> int:
    return int(cursor) if cursor and cursor.isdigit() else 0


class Library:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self._works: tuple[Any, dict[str, Any]] | None = None
        self._works_lock = threading.Lock()

    # ------------------------------------------------------------------ small lookups

    def settings(self) -> dict[str, Any]:
        st = self.core.settings
        base = {"online": st.online, "contact": st.contact, "summaries": True, "ocr": True,
                "regroup_after_s": st.regroup_after_s, "theme": "system"}
        base.update(self.db.meta("settings", {}) or {})
        return base

    def paper_row(self, pid: int, any_state: bool = False) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM papers WHERE id=?", (pid,))
        if not r or (not any_state and (r["deleted_at"] or r["merged_into"])):
            raise NotFound("No such paper.")
        return r

    def resolve(self, ref: int | str) -> dict[str, Any]:
        """A paper by id, DOI, arXiv id or a unique case-insensitive title substring (for agents)."""
        s = str(ref).strip()
        if s.isdigit():
            return self.paper_row(int(s))
        low = s.lower()
        low = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)", "", low)
        low = re.sub(r"^(https?://arxiv\.org/(abs|pdf)/|arxiv:)", "", low).removesuffix(".pdf")
        row = self.db.one(f"SELECT p.* FROM papers p WHERE {LIVE} AND (lower(p.doi)=? OR lower(p.arxiv_id)=? "
                          f"OR lower(p.arxiv_id)=?)", (low, low, re.sub(r"v\d+$", "", low)))
        if row:
            return row
        rows = self.db.q(f"SELECT p.* FROM papers p WHERE {LIVE} AND lower(p.title)=?", (low,)) or \
            self.db.q(f"SELECT p.* FROM papers p WHERE {LIVE} AND instr(lower(p.title), ?)>0", (low,))
        if not rows:
            raise NotFound(f"No paper matching '{ref}'.")
        if len(rows) > 1:
            names = "; ".join(f"{r['id']}: {r['title'][:60]}" for r in rows[:5])
            raise Invalid(f"More than one paper matches '{ref}': {names}. Use the id.")
        return rows[0]

    def fields_topics(self) -> tuple[dict[int, dict[str, Any]], dict[int, dict[str, Any]]]:
        fields = {f["id"]: f for f in self.db.q("SELECT * FROM fields")}
        topics = {t["id"]: t for t in self.db.q("SELECT * FROM topics")}
        return fields, topics

    def within(self, start: str | None, end: str | None, by: str = "") -> tuple[list[str], list[float]]:
        """`from`, `to` and `by` as conditions on the papers `p` (docs/CHANGES.md)."""
        return timewords.within(start, end, by, self.core.changes.tz, "p.added_at", "p.updated_at")

    def topic_color(self, t: dict[str, Any], fields: dict[int, dict[str, Any]]) -> str:
        return t["color"] or fields[t["field_id"]]["color"]

    # ------------------------------------------------------------------ papers out

    def cover_url(self, pid: int, main_sha: str | None, has_cover: bool) -> str | None:
        if not main_sha or not has_cover:
            return None
        return self.core.auth.signed(f"/api/v1/papers/{pid}/cover", main_sha[:10])

    def counts_for(self, ids: list[int]) -> tuple[dict[int, int], dict[int, int]]:
        if not ids:
            return {}, {}
        q = marks(len(ids))
        cites = {r["k"]: r["n"] for r in self.db.q(f"SELECT src AS k, COUNT(*) AS n FROM links_v WHERE src IN ({q}) GROUP BY src", ids)}
        cited = {r["k"]: r["n"] for r in self.db.q(f"SELECT dst AS k, COUNT(*) AS n FROM links_v WHERE dst IN ({q}) GROUP BY dst", ids)}
        return cites, cited

    def papers_out(self, rows: list[dict[str, Any]], detail: bool = False, brief: bool = False) -> list[dict[str, Any]]:
        if not rows:
            return []
        ids = [r["id"] for r in rows]
        fields, topics = self.fields_topics()
        files: dict[int, list[dict[str, Any]]] = {}
        for f in self.db.q(f"SELECT * FROM files WHERE paper_id IN ({marks(len(ids))}) ORDER BY main DESC, id", ids):
            files.setdefault(f["paper_id"], []).append(f)
        cites, cited = ({}, {}) if brief else self.counts_for(ids)
        out = []
        for r in rows:
            fl = files.get(r["id"], [])
            main = fl[0] if fl else None
            meta = jload(main["meta"], {}) if main else {}
            fld = fields.get(r["field_id"]) if r["field_id"] else None
            top = topics.get(r["topic_id"]) if r["topic_id"] else None
            authors = jload(r["authors"], [])
            o: dict[str, Any] = {
                "id": r["id"], "title": r["title"], "authors_short": authors_short(authors), "year": r["year"],
                "venue": r["venue"],
                "field": {"id": fld["id"], "name": fld["name"], "color": fld["color"]} if fld else None,
                "topic": {"id": top["id"], "name": top["name"], "color": self.topic_color(top, fields)} if top and top["field_id"] in fields else None,
                "cover_url": self.cover_url(r["id"], main["sha"] if main else None, bool(meta.get("cover"))),
                "published": r["published"], "mine": bool(r["mine"]), "stage": r["stage"],
            }
            if not brief:
                pv = jload(r["published_version"])
                o.update({
                    "title_source": r["title_source"], "title_confidence": r["title_confidence"],
                    "needs_check": bool(r["needs_check"]), "title_options": jload(r["title_options"], []),
                    "authors": authors, "kind": r["kind"], "doi": r["doi"], "arxiv_id": r["arxiv_id"],
                    "published_version": pv, "links": self.links_of(r),
                    "abstract": r["abstract"], "tldr": r["tldr"], "keywords": jload(r["keywords"], []),
                    "language": r["language"], "pages": main["pages"] if main and main["pages"] else r["pages"],
                    "words": r["words"], "bytes": main["bytes"] if main else 0, "files_count": len(fl),
                    "file_name": Path(main["path"]).name if main else None,
                    "pdf_url": self.core.auth.signed(f"/api/v1/papers/{r['id']}/pdf", main["sha"][:10]) if main else None,
                    "starred": bool(r["starred"]), "status": r["status"], "tags": jload(r["tags"], []),
                    "note": r["note"], "cites": cites.get(r["id"], 0), "cited_by": cited.get(r["id"], 0),
                    "references": r["references_n"], "world_citations": r["world_citations"],
                    "x": r["x"], "y": r["y"], "stage_at": iso(r["stage_at"]), "problem": r["problem"],
                    "added_at": iso(r["added_at"]), "added_by": r["added_by"], "updated_at": iso(r["updated_at"]),
                    "created_at": iso(r["added_at"]),
                })
                if detail:
                    s = jload(r["summary"])
                    o["files"] = [{"id": f["id"], "name": f["name"], "sha": f["sha"], "bytes": f["bytes"],
                                   "pages": f["pages"], "main": bool(f["main"]),
                                   "pdf_url": self.core.auth.signed(f"/api/v1/files/{f['id']}/pdf", f["sha"][:10]),
                                   "found": jload(f["found"], [])} for f in fl]
                    o["sections"] = jload(r["sections"], [])
                    o["summary"] = ({k: s.get(k) for k in ("problem", "approach", "data", "findings", "limits")}
                                    if s else None)
                    o["summary_model"] = r["summary_model"]
            out.append(o)
        return out

    @staticmethod
    def links_of(r: dict[str, Any]) -> list[dict[str, Any]]:
        links = list(jload(r["links"], []))
        have = {x["url"] for x in links}
        extra = []
        if r["doi"]:
            extra.append({"kind": "doi", "label": "DOI", "url": f"https://doi.org/{r['doi']}"})
        if r["arxiv_id"]:
            extra.append({"kind": "arxiv", "label": "arXiv", "url": f"https://arxiv.org/abs/{r['arxiv_id']}"})
        links = [x for x in links if str(x["url"]).lower().startswith(("http://", "https://"))]        # some come out of PDFs
        return [x for x in extra if x["url"] not in have] + links

    def paper(self, pid: int, detail: bool = True) -> dict[str, Any]:
        return self.papers_out([self.paper_row(pid)], detail=detail)[0]

    def briefs(self, ids: list[int]) -> list[dict[str, Any]]:
        if not ids:
            return []
        rows = {r["id"]: r for r in self.db.q(f"SELECT * FROM papers p WHERE p.id IN ({marks(len(ids))})", ids)}
        return self.papers_out([rows[i] for i in ids if i in rows], brief=True)

    # ------------------------------------------------------------------ links and references

    def links(self, pid: int) -> dict[str, list[dict[str, Any]]]:
        self.paper_row(pid)
        cites = self.db.col("SELECT dst FROM links_v WHERE src=?", (pid,))
        cited = self.db.col("SELECT src FROM links_v WHERE dst=?", (pid,))
        return {"cites": self.briefs(cites), "cited_by": self.briefs(cited)}

    def references(self, pid: int) -> dict[str, Any]:
        self.paper_row(pid)
        rows = self.db.q("SELECT * FROM refs WHERE paper_id=? ORDER BY n", (pid,))
        if not rows:
            return {"references": [], "in_library": 0, "total": 0}
        canon = {r["id"]: r["merged_into"] or r["id"] for r in self.db.q(
            f"SELECT id, merged_into FROM papers WHERE id IN ({marks(len(rows))})", [r["matched_id"] or 0 for r in rows])}
        live = set(self.db.col(f"SELECT id FROM papers p WHERE {LIVE}"))
        works = self.works()
        keys, by_key = works["by_ref"], works["by_key"]
        out, hit = [], 0
        for r in rows:
            mid = canon.get(r["matched_id"]) if r["matched_id"] else None
            if mid not in live:
                mid = None
            hit += mid is not None
            authors = jload(r["authors"], [])
            r["authors_short"] = authors_short([{"name": a} for a in authors]) or None
            r["arxiv_id"] = r["arxiv"]
            r["preprint"] = True if (r["arxiv"] and not r["doi"]) else (False if r["doi"] else None)
            w = by_key.get(keys.get(r["id"], ""))
            if w and w.get("checked"):
                r.update({k: w[k] for k in ("title", "authors_short", "year", "venue", "doi", "arxiv_id", "preprint")})
            out.append({
                "n": r["n"], "raw": r["raw"], "title": r["title"], "authors_short": r["authors_short"], "year": r["year"],
                "venue": r["venue"], "doi": r["doi"], "arxiv_id": r["arxiv_id"], "preprint": r["preprint"],
                "paper_id": mid, "matched_by": r["matched_by"] if mid else None,
                "url": ref_url(r["doi"], r["arxiv_id"], r["title"]), "pages_cited": jload(r["pages_cited"], []),
                "missing_key": None if mid else keys.get(r["id"]),
            })
        return {"references": out, "in_library": hit, "total": len(out)}

    # ------------------------------------------------------------------ similar

    def score(self, cos: float) -> float:
        return self.core.svc.score(cos, self.db.meta("calibration"))

    def similar(self, pid: int, limit: int = 12) -> list[dict[str, Any]]:
        p = self.paper_row(pid)
        v = self.core.pvec.get(pid)
        if v is None:
            return []
        hits = [(i, c) for i, c in self.core.pvec.search(v, limit + 1) if i != pid][:limit]
        if not hits:
            return []
        ids = [i for i, _ in hits]
        keys = self.ref_keys([pid] + ids)
        mine = keys.get(pid, set())
        cites = set(self.db.col("SELECT dst FROM links_v WHERE src=?", (pid,)))
        cited = set(self.db.col("SELECT src FROM links_v WHERE dst=?", (pid,)))
        rows = {r["id"]: r for r in self.db.q(f"SELECT * FROM papers WHERE id IN ({marks(len(ids))})", ids)}
        briefs = {b["id"]: b for b in self.papers_out([rows[i] for i in ids if i in rows], brief=True)}
        _, topics = self.fields_topics()
        out = []
        for i, c in hits:
            if i not in briefs:
                continue
            shared = len(mine & keys.get(i, set()))
            linked = "cites" if i in cites else ("cited_by" if i in cited else None)
            why = []
            if shared:
                why.append(f"shares {shared} reference{'s' if shared != 1 else ''}")
            if linked:
                why.append("you cite it here" if linked == "cites" else "it cites this paper")
            common = [k for k in jload(p["keywords"], []) if k.lower() in {x.lower() for x in jload(rows[i]["keywords"], [])}]
            if common:
                why.append("both about " + " and ".join(common[:2]))
            elif p["topic_id"] and p["topic_id"] == rows[i]["topic_id"] and p["topic_id"] in topics:
                why.append("both in " + topics[p["topic_id"]]["name"])
            out.append({"paper": briefs[i], "score": round(self.score(c), 4), "shared_references": shared,
                        "linked": linked, "why": "; ".join(why) or None})
        return out

    # ------------------------------------------------------------------ cited works, missing

    def works(self) -> dict[str, Any]:
        """Every work the library cites, grouped across papers; rebuilt when references or papers change.
        {"list": [work], "by_ref": {reference id: key}, "by_paper": {paper id: {key}}, "by_key": {key: work}, "sig"}.
        A work the open catalogues know carries their title, authors, year and links."""
        refs = self.db.one("SELECT COUNT(*) AS n, MAX(id) AS top, TOTAL(matched_id) AS hits FROM refs")
        live = self.db.one(f"SELECT COUNT(*) AS n, TOTAL(p.id) AS ids FROM papers p WHERE {LIVE}")
        sig = (*refs.values(), *live.values(), self.db.meta("sources_version", 0))  # type: ignore[union-attr]
        with self._works_lock:
            if self._works and self._works[0] == sig:
                return self._works[1]
            ids = set(self.db.col(f"SELECT p.id FROM papers p WHERE {LIVE}"))
            canon = {r["id"]: r["merged_into"] or r["id"] for r in self.db.q("SELECT id, merged_into FROM papers")}
            rows = self.db.q(f"""SELECT r.id, r.paper_id, r.raw, r.doi, r.arxiv, r.title, r.year, r.venue, r.authors, r.matched_id
                                 FROM refs r JOIN papers p ON p.id=r.paper_id AND {LIVE}""")
            for r in rows:
                r["authors"] = jload(r["authors"], [])
            found = self.core.svc.ref_works(rows)
            by_ref: dict[int, str] = {}
            by_paper: dict[int, set[str]] = {}
            known = self.core.sources.known()
            for w in found:
                members = w.pop("members")
                w["have"] = any(canon.get(m["matched_id"]) in ids for m in members if m["matched_id"])
                w["refs"] = [m["id"] for m in members]
                w["first"] = next((m["authors"][0] for m in members if m["authors"]), None)
                w["bare"] = not w["doi"] and not w["arxiv_id"]
                rec = next((known[k] for k in w["keys"] if known.get(k)), None)
                if rec:
                    self._know(w, rec)
                for m in members:
                    by_ref[m["id"]] = w["key"]
                    by_paper.setdefault(m["paper_id"], set()).add(w["key"])
            self._works = (sig, {"list": found, "by_ref": by_ref, "by_paper": by_paper, "sig": sig,
                                 "by_key": {w["key"]: w for w in found}})
            return self._works[1]

    @staticmethod
    def _know(w: dict[str, Any], rec: dict[str, Any]) -> None:
        pv = rec.get("published_version") if rec.get("published") == "preprint" else None
        w["title"] = rec.get("title") or w["title"]
        w["authors_short"] = authors_short([{"name": a} for a in rec.get("authors") or []]) or w["authors_short"]
        for k in ("year", "venue", "doi"):
            w[k] = (pv or {}).get(k) or rec.get(k) or w[k]
        w["arxiv_id"] = rec.get("arxiv") or w["arxiv_id"]
        w["preprint"] = rec.get("published") == "preprint" and not pv
        w["url"] = ref_url(w["doi"], w["arxiv_id"], w["title"]) or w["url"]
        w["open_pdf"] = bool(rec.get("open_pdf") or w["arxiv_id"])
        w["checked"] = True

    def ref_keys(self, ids: list[int]) -> dict[int, set[str]]:
        by_paper = self.works()["by_paper"]
        return {i: by_paper.get(i, set()) for i in ids}

    def _missing_works(self, min_count: int) -> list[dict[str, Any]]:
        gone = set(self.db.col("SELECT key FROM dismissed"))
        return [w for w in self.works()["list"]
                if w["count"] >= min_count and not w["have"] and not gone.intersection(w["keys"])]

    def _missing_out(self, w: dict[str, Any]) -> dict[str, Any]:
        out = {k: w[k] for k in ("key", "title", "authors_short", "year", "venue", "doi", "arxiv_id", "preprint", "url", "count")}
        return {**out, "open_pdf": w["open_pdf"] if w.get("checked") else (True if w["arxiv_id"] else None), "cited_by": self.briefs(w["cited_by"][:8])}

    def missing(self, min_count: int = 2, limit: int = 60, cursor: str | None = None) -> dict[str, Any]:
        items = self._missing_works(min_count)
        page, nxt = page_after(items, max(1, min(200, limit)), offset_of(cursor))
        return {"missing": [self._missing_out(w) for w in page], "total": len(items), "next_cursor": nxt}

    def missing_work(self, key: str) -> dict[str, Any]:
        w = next((w for w in self._missing_works(1) if key in w["keys"]), None)
        if not w:
            raise NotFound("No such missing work.")
        return w

    def missing_item(self, key: str) -> dict[str, Any]:
        return self._missing_out(self.missing_work(key))

    # ------------------------------------------------------------------ fields and topics

    def years_of(self, ids: list[int]) -> list[int] | None:
        if not ids:
            return None
        ys = [y for y in self.db.col(f"SELECT year FROM papers WHERE id IN ({marks(len(ids))}) AND year IS NOT NULL", ids)]
        return [min(ys), max(ys)] if ys else None

    def fields_out(self, covers: bool = True, start: str | None = None, end: str | None = None,
                   by: str = "") -> list[dict[str, Any]]:
        """All fields with their topics. With a time range only the topics made or changed in it, and their fields."""
        where, args = timewords.within(start, end, by, self.core.changes.tz)
        wanted = set(self.db.col(f"SELECT id FROM topics WHERE {' AND '.join(where)}", args)) if where else None
        fields, topics = self.fields_topics()
        members: dict[int, list[dict[str, Any]]] = {}
        for p in self.db.q(f"SELECT p.id, p.field_id, p.topic_id, p.year, p.x, p.y FROM papers p WHERE {LIVE} AND p.topic_id IS NOT NULL"):
            members.setdefault(p["topic_id"], []).append(p)
        cover_of = self.cover_map() if covers else {}
        fcount: dict[int, int] = {}
        out = []
        for f in sorted(fields.values(), key=lambda f: f["id"]):
            fcount[f["id"]] = 0
            out.append({"id": f["id"], "name": f["name"], "color": f["color"], "papers": 0, "x": f["x"], "y": f["y"],
                        "named_by": f["named_by"], "topics": [], "created_at": iso(f["created_at"]),
                        "updated_at": iso(f["updated_at"])})
        by_id = {f["id"]: f for f in out}
        for t in sorted(topics.values(), key=lambda t: t["id"]):
            if t["field_id"] not in by_id:
                continue
            mem = members.get(t["id"], [])
            ys = [m["year"] for m in mem if m["year"]]
            central = sorted(mem, key=lambda m: ((m["x"] or 0) - t["x"]) ** 2 + ((m["y"] or 0) - t["y"]) ** 2)
            by_id[t["field_id"]]["topics"].append({
                "id": t["id"], "field_id": t["field_id"], "name": t["name"], "color": self.topic_color(t, fields),
                "about": t["about"], "keywords": jload(t["keywords"], []), "papers": len(mem),
                "years": [min(ys), max(ys)] if ys else None, "x": t["x"], "y": t["y"], "hull": jload(t["hull"], []),
                "covers": [cover_of[m["id"]] for m in central if m["id"] in cover_of][:3],
                "named_by": t["named_by"], "locked": bool(t["locked"]), "created_at": iso(t["created_at"]),
                "updated_at": iso(t["updated_at"])})
            by_id[t["field_id"]]["papers"] += len(mem)
        if wanted is None:
            return out
        for f in out:
            f["topics"] = [t for t in f["topics"] if t["id"] in wanted]
        return [f for f in out if f["topics"]]

    def cover_map(self) -> dict[int, str]:
        out = {}
        for r in self.db.q(f"SELECT p.id, f.sha, f.meta FROM papers p JOIN files f ON f.paper_id=p.id AND f.main=1 WHERE {LIVE}"):
            if jload(r["meta"], {}).get("cover"):
                out[r["id"]] = self.core.auth.signed(f"/api/v1/papers/{r['id']}/cover", r["sha"][:10])
        return out

    def topic_out(self, tid: int) -> dict[str, Any]:
        for f in self.fields_out():
            for t in f["topics"]:
                if t["id"] == tid:
                    return t
        raise NotFound("No such topic.")

    def topic_detail(self, tid: int) -> dict[str, Any]:
        t = self.db.one("SELECT * FROM topics WHERE id=?", (tid,))
        if not t:
            raise NotFound("No such topic.")
        fields_out = self.fields_out()
        topic = next(x for f in fields_out for x in f["topics"] if x["id"] == tid)
        field = next(f for f in fields_out if f["id"] == t["field_id"])
        rows = self.db.q(f"SELECT p.* FROM papers p WHERE {LIVE} AND p.topic_id=?", (tid,))
        rows.sort(key=lambda r: ((r["x"] or 0) - t["x"]) ** 2 + ((r["y"] or 0) - t["y"]) ** 2)
        # neighbouring topics by the centre of their papers' vectors
        near = []
        cent = self.centroids()
        mine = cent.get(tid)
        if mine is not None:
            others = sorted(((o, float(v @ mine)) for o, v in cent.items() if o != tid), key=lambda x: -x[1])[:6]
            tmap = {x["id"]: x for f in fields_out for x in f["topics"]}
            near = [{"topic": tmap[o], "score": round(self.score(c), 4)} for o, c in others if o in tmap]
        out_counts = self.db.q(f"""SELECT d.topic_id AS topic_id, COUNT(*) AS count FROM links_v l
                                   JOIN papers s ON s.id=l.src JOIN papers d ON d.id=l.dst
                                   WHERE s.topic_id=? AND d.topic_id IS NOT NULL AND d.topic_id!=? GROUP BY d.topic_id
                                   ORDER BY count DESC""", (tid, tid))
        return {"topic": topic, "field": field,
                "papers": self.papers_out(rows), "near": near, "cites_out": out_counts}

    def centroids(self) -> dict[int, np.ndarray]:
        ids, M = self.core.pvec.snapshot()
        if not ids:
            return {}
        topic_of = {r["id"]: r["topic_id"] for r in self.db.q(
            f"SELECT p.id, p.topic_id FROM papers p WHERE {LIVE} AND p.topic_id IS NOT NULL")}
        acc: dict[int, list[int]] = {}
        for k, i in enumerate(ids):
            if i in topic_of:
                acc.setdefault(topic_of[i], []).append(k)
        out = {}
        for t, ks in acc.items():
            c = M[ks].mean(axis=0)
            n = float(np.linalg.norm(c))
            out[t] = c / n if n else c
        return out

    # ------------------------------------------------------------------ the map

    def map_payload(self) -> dict[str, Any]:
        version = int(self.db.meta("map_version", 0) or 0)
        cache = self.core.map_cache
        if cache.get("version") == version:
            return {**cache["payload"], "waiting": self.waiting()}
        rows = self.db.q(f"SELECT p.* FROM papers p WHERE {LIVE} AND p.x IS NOT NULL")
        _, cited = self.counts_for([r["id"] for r in rows])
        points = []
        for r in rows:
            authors = jload(r["authors"], [])
            points.append({"id": r["id"], "x": r["x"], "y": r["y"], "p3": [r["x3"] or 0.0, r["y3"] or 0.0, r["z3"] or 0.0],
                           "field": r["field_id"], "topic": r["topic_id"], "year": r["year"],
                           "cited_by": cited.get(r["id"], 0), "title": r["title"],
                           "first": surname(authors[0]["name"]) if authors else None, "mine": bool(r["mine"]),
                           "status": r["status"], "published": r["published"]})
        ids, M = self.core.pvec.snapshot()
        placed = {p["id"] for p in points}
        keep = [k for k, i in enumerate(ids) if i in placed]
        similar: list[list[Any]] = []
        if len(keep) >= 3:
            for a, b, c in self.core.svc.neighbours(M[keep], k=5):
                similar.append([ids[keep[a]], ids[keep[b]], round(self.score(c), 3)])
        seen, uniq = set(), []
        for a, b, s in similar:
            key = (min(a, b), max(a, b))
            if key not in seen:
                seen.add(key)
                uniq.append([key[0], key[1], s])
        cites = [[r["src"], r["dst"]] for r in self.db.q("SELECT src, dst FROM links_v")]
        payload = {"version": version, "built_at": iso(self.db.meta("map_built_at")), "count": len(points),
                   "points": points, "similar": uniq, "cites": [c for c in cites if c[0] in placed and c[1] in placed],
                   "fields": self.fields_out()}
        self.core.map_cache.update(version=version, payload=payload)
        return {**payload, "waiting": self.waiting()}

    def waiting(self) -> int:
        return int(self.db.val("SELECT COUNT(*) FROM jobs WHERE state IN ('waiting','running')", default=0))

    # ------------------------------------------------------------------ home, tags, facets

    def tags(self) -> list[dict[str, Any]]:
        counts: dict[str, int] = {}
        for r in self.db.col(f"SELECT p.tags FROM papers p WHERE {LIVE}"):
            for t in jload(r, []):
                counts[t] = counts.get(t, 0) + 1
        return [{"name": k, "papers": v} for k, v in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0].lower()))]

    def facets(self) -> dict[str, Any]:
        rows = self.db.q(f"SELECT p.year, p.status, p.tags, p.published, p.mine, p.starred, p.needs_check, p.stage FROM papers p WHERE {LIVE}")
        years: dict[str, int] = {}
        statuses: dict[str, int] = {}
        tags: dict[str, int] = {}
        published: dict[str, int] = {}
        for r in rows:
            if r["year"]:
                years[str(r["year"])] = years.get(str(r["year"]), 0) + 1
            statuses[r["status"]] = statuses.get(r["status"], 0) + 1
            published[r["published"]] = published.get(r["published"], 0) + 1
            for t in jload(r["tags"], []):
                tags[t] = tags.get(t, 0) + 1
        return {"years": years, "statuses": statuses, "tags": tags, "published": published,
                "mine": sum(1 for r in rows if r["mine"]), "starred": sum(1 for r in rows if r["starred"]),
                "needs_check": sum(1 for r in rows if r["needs_check"]),
                "failed": sum(1 for r in rows if r["stage"] == "failed")}

    def home(self) -> dict[str, Any]:
        d = self.db
        live = f"FROM papers p WHERE {LIVE}"
        counts = {
            "papers": d.val(f"SELECT COUNT(*) {live}", default=0),
            "files": d.val(f"SELECT COUNT(*) FROM files f JOIN papers p ON p.id=f.paper_id WHERE {LIVE}", default=0),
            "fields": d.val("SELECT COUNT(*) FROM fields", default=0), "topics": d.val("SELECT COUNT(*) FROM topics", default=0),
            "links": d.val("SELECT COUNT(*) FROM links_v", default=0),
            "references": d.val(f"SELECT COUNT(*) FROM refs r JOIN papers p ON p.id=r.paper_id WHERE {LIVE}", default=0),
            "missing": len(self._missing_works(2)),
            "needs_check": d.val(f"SELECT COUNT(*) {live} AND p.needs_check=1", default=0),
            "failed": d.val(f"SELECT COUNT(*) {live} AND p.stage='failed'", default=0),
            "mine": d.val(f"SELECT COUNT(*) {live} AND p.mine=1", default=0),
            "published": d.val(f"SELECT COUNT(*) {live} AND p.published='published'", default=0),
            "preprints": d.val(f"SELECT COUNT(*) {live} AND p.published='preprint'", default=0),
        }
        recent = d.q(f"SELECT p.* {live} ORDER BY p.added_at DESC, p.id DESC LIMIT 8")
        reading = d.q(f"SELECT p.* {live} AND p.status='reading' ORDER BY p.updated_at DESC LIMIT 8")
        months: dict[str, int] = {}
        for t in d.col(f"SELECT p.added_at {live}"):
            m = time.strftime("%Y-%m", time.gmtime(t))
            months[m] = months.get(m, 0) + 1
        years = {str(r["y"]): r["n"] for r in d.q(f"SELECT p.year AS y, COUNT(*) AS n {live} AND p.year IS NOT NULL GROUP BY p.year ORDER BY p.year")}
        return {"counts": counts, "recent": self.papers_out(recent), "reading": self.papers_out(reading),
                "added_by_month": [{"month": m, "n": n} for m, n in sorted(months.items())], "years": years}
