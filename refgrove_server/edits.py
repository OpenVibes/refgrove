"""Every change you make to the library: edits, tags, moves between topics, merges and splits, the trash.

Each one is logged in the activity feed with what is needed to undo it. Fields you set are remembered in `edited`
and are never overwritten by a later pipeline stage (`auto` skips them).
"""

from __future__ import annotations

import re
import time
import uuid
from typing import TYPE_CHECKING, Any

from .changes import KEPT_DAYS
from .db import SYSTEM, Actor, Conflict, Invalid, NotFound, jdump, jload, marks
from .library import LIVE, PALETTE
from .store import file_base

if TYPE_CHECKING:
    from .core import Core

JSON_COLS = {"title_options", "authors", "published_version", "links", "keywords", "tags", "sections", "edited",
             "summary", "header"}
BOOL_COLS = {"needs_check", "starred", "mine", "pinned"}
# fields you can type: once set, stages leave them alone
EDITABLE = ("title", "authors", "year", "venue", "doi", "arxiv_id", "abstract", "kind", "published")
SIMPLE = ("mine", "starred", "status", "tags", "note")
SNAP = ("title", "title_source", "title_confidence", "needs_check", "title_options", "authors", "year", "venue", "doi",
        "arxiv_id", "abstract", "kind", "published", "mine", "starred", "status", "tags", "note", "topic_id", "field_id",
        "pinned", "edited")
KINDS = ("journal", "conference", "preprint", "thesis", "book", "report", "other")
STATUSES = ("none", "to_read", "reading", "read")
PUBLISHED = ("published", "preprint", "unknown")
TRASH_DAYS = 30


def enc(col: str, v: Any) -> Any:
    if col in JSON_COLS:
        return jdump(v) if v is not None else None
    if col in BOOL_COLS:
        return 1 if v else 0
    return v


def dec(col: str, v: Any) -> Any:
    if col in JSON_COLS:
        return jload(v)
    if col in BOOL_COLS:
        return bool(v)
    return v


def clean_tags(tags: Any) -> list[str]:
    if not isinstance(tags, list):
        raise Invalid("tags must be a list of words.")
    out: list[str] = []
    for t in tags:
        t = re.sub(r"\s+", " ", str(t)).strip()[:40]
        if t and t.lower() not in {x.lower() for x in out}:
            out.append(t)
    return out[:40]


class Edits:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        act = core.activity
        for op, fn in (("restore_fields", self._undo_fields), ("trash", self._undo_trash), ("untrash", self._undo_untrash),
                       ("unmerge", self._undo_merge), ("unsplit", self._undo_split), ("main", self._undo_main),
                       ("topic_fields", self._undo_topic), ("topic_made", self._undo_topic_made),
                       ("topic_merged", self._undo_topic_merged), ("ref", self._undo_ref),
                       ("undismiss", self._undo_dismiss),
                       ("field_fields", self._undo_field), ("untake", self._undo_untake)):
            act.on(op, fn)

    # ------------------------------------------------------------------ helpers

    def _snap(self, pid: int, cols: tuple[str, ...] = SNAP) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM papers WHERE id=?", (pid,)) or {}
        return {c: r.get(c) for c in cols}

    def _put(self, pid: int, cols: dict[str, Any]) -> None:
        if not cols:
            return
        sets = ", ".join(f"{c}=?" for c in cols)
        self.db.x(f"UPDATE papers SET {sets}, updated_at=? WHERE id=?", [*cols.values(), time.time(), pid])

    def _changed(self, pid: int, *, refile: bool = False, map: bool = True) -> None:
        self.core.paper_changed(pid, refile=refile, map=map)

    def _title_of(self, pid: int) -> str:
        return (self.db.val("SELECT title FROM papers WHERE id=?", (pid,), default="") or "")[:120]

    def _apart(self, a: int, b: int, yes: bool) -> None:
        a, b = sorted((a, b))
        self.db.x("INSERT OR IGNORE INTO apart(a, b) VALUES(?,?)" if yes else "DELETE FROM apart WHERE a=? AND b=?", (a, b))

    # ------------------------------------------------------------------ pipeline writes

    def auto(self, pid: int, fields: dict[str, Any]) -> dict[str, Any]:
        """Stage output: written unless you set that field yourself. Returns what was written (raw column values)."""
        row = self.db.one("SELECT * FROM papers WHERE id=?", (pid,))
        if not row:
            return {}
        edited = set(jload(row["edited"], []))
        cols: dict[str, Any] = {}
        for k, v in fields.items():
            if k in edited or (k.startswith("title") and "title" in edited) or (k in ("needs_check",) and "title" in edited):
                continue
            cols[k] = enc(k, v)
        self._put(pid, cols)
        return cols

    # ------------------------------------------------------------------ editing a paper

    def update(self, pid: int, patch: dict[str, Any], actor: Actor, log: bool = True) -> dict[str, Any]:
        row = self.core.lib.paper_row(pid)
        before = self._snap(pid)
        cols: dict[str, Any] = {}
        edited = set(jload(row["edited"], []))
        for k, v in patch.items():
            if k == "title":
                t = re.sub(r"\s+", " ", str(v or "")).strip()
                if not t:
                    raise Invalid("A title can't be empty.")
                cols.update(title=t[:500], title_source="you", title_confidence=1.0, needs_check=0)
            elif k == "authors":
                if not isinstance(v, list):
                    raise Invalid("authors must be a list of names.")
                old = {a["name"]: a.get("orcid") for a in jload(row["authors"], [])}
                names = [re.sub(r"\s+", " ", str(a)).strip() for a in v]
                cols["authors"] = jdump([{"name": n, "orcid": old.get(n)} for n in names if n][:200])
            elif k == "year":
                if v is not None and not (isinstance(v, int) and 1000 <= v <= 2200):
                    raise Invalid("year must be a number like 2024.")
                cols["year"] = v
            elif k in ("venue", "doi", "arxiv_id", "abstract"):
                s = (str(v).strip() if v is not None else None) or None
                if k == "doi" and s:
                    s = re.sub(r"^(https?://(dx\.)?doi\.org/|doi:)\s*", "", s, flags=re.I)
                if k == "arxiv_id" and s:
                    s = re.sub(r"^(https?://arxiv\.org/(abs|pdf)/|arxiv:)\s*", "", s, flags=re.I).removesuffix(".pdf")
                cols[k] = s
            elif k == "kind":
                if v not in KINDS:
                    raise Invalid("kind must be one of " + ", ".join(KINDS) + ".")
                cols["kind"] = v
            elif k == "published":
                if v not in PUBLISHED:
                    raise Invalid("published must be published, preprint or unknown.")
                cols["published"] = v
            elif k == "status":
                if v not in STATUSES:
                    raise Invalid("status must be none, to_read, reading or read.")
                cols["status"] = v
            elif k == "tags":
                cols["tags"] = jdump(clean_tags(v))
            elif k in ("mine", "starred"):
                cols[k] = 1 if v else 0
            elif k == "note":
                cols["note"] = str(v or "")[:100_000]
            elif k == "topic_id":
                cols.update(self._topic_cols(v))
            else:
                raise Invalid(f"Can't change '{k}'.")
        mark = [k for k in patch if k in EDITABLE]
        if mark:
            cols["edited"] = jdump(sorted(edited | set(mark)))
        with self.db.tx():
            self._put(pid, cols)
            after = {c: self._snap(pid)[c] for c in cols if c in SNAP}
            changed = {c: before[c] for c in after if before[c] != after[c]}
            if log and changed:
                self.core.activity.log(actor, "paper.update", self._label(patch, row["title"]), pid,
                                       detail={"fields": sorted(patch)},
                                       undo={"op": "restore_fields", "paper": pid, "before": changed,
                                             "after": {c: after[c] for c in changed}})
        self._changed(pid, refile=any(k in patch for k in ("title", "authors", "year")))
        if "topic_id" in patch:
            self.core.recentre_topics()
            self.core.topics_changed()
        return self.core.lib.paper(pid)

    @staticmethod
    def _label(patch: dict[str, Any], title: str) -> str:
        t = (title or "")[:60]
        keys = set(patch)
        if keys == {"starred"}:
            return f"{'Starred' if patch['starred'] else 'Unstarred'} {t}"
        if keys == {"status"}:
            return f"Marked {t} as {str(patch['status']).replace('_', ' ')}"
        if keys == {"tags"}:
            return f"Changed tags on {t}"
        if keys == {"note"}:
            return f"Wrote a note on {t}"
        if keys == {"topic_id"}:
            return f"Moved {t} to another topic"
        if keys == {"title"}:
            return f"Renamed {t}"
        return f"Edited {t}"

    def _topic_cols(self, tid: int | None) -> dict[str, Any]:
        if tid is None:
            return {"pinned": 0}
        t = self.db.one("SELECT * FROM topics WHERE id=?", (tid,))
        if not t:
            raise NotFound("No such topic.")
        return {"topic_id": t["id"], "field_id": t["field_id"], "pinned": 1}

    def _undo_fields(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        if u.get("many"):
            items = [(int(pid), d) for pid, d in u["many"].items()]
            for pid, d in items:
                if not self.db.one("SELECT 1 FROM papers WHERE id=?", (pid,)):
                    raise Conflict("One of those papers is gone.")
                now = self._snap(pid)
                if not force and any(now[c] != v for c, v in d["after"].items()):
                    raise Conflict("One of those papers was changed again since. Undo the newer change first.")
            for pid, d in items:
                self._put(pid, {c: v for c, v in d["before"].items()})
                self._changed(pid, refile=any(c in d["before"] for c in ("title", "authors", "year")))
            if any("topic_id" in d["before"] for _, d in items):
                self.core.recentre_topics()
                self.core.topics_changed()
            return
        pid = u["paper"]
        if not self.db.one("SELECT 1 FROM papers WHERE id=?", (pid,)):
            raise Conflict("That paper is gone.")
        now = self._snap(pid)
        if not force and any(now[c] != v for c, v in u["after"].items()):
            raise Conflict("This paper was changed again since. Undo the newer change first.")
        self._put(pid, {c: v for c, v in u["before"].items()})
        self._changed(pid, refile=any(c in u["before"] for c in ("title", "authors", "year")))
        if "topic_id" in u["before"]:
            self.core.recentre_topics()
            self.core.topics_changed()

    def batch(self, ids: list[int], to_set: dict[str, Any], actor: Actor) -> list[dict[str, Any]]:
        if not ids:
            raise Invalid("Pick at least one paper.")
        ids = list(dict.fromkeys(ids))
        rows = [self.core.lib.paper_row(i) for i in ids]
        add, rem = to_set.get("add_tags") or [], to_set.get("remove_tags") or []
        cols_for: dict[int, dict[str, Any]] = {}
        for r in rows:
            c: dict[str, Any] = {}
            for k in ("starred", "mine"):
                if to_set.get(k) is not None:
                    c[k] = 1 if to_set[k] else 0
            if to_set.get("status") is not None:
                if to_set["status"] not in STATUSES:
                    raise Invalid("status must be none, to_read, reading or read.")
                c["status"] = to_set["status"]
            if to_set.get("topic_id") is not None:
                c.update(self._topic_cols(to_set["topic_id"]))
            if add or rem:
                tags = [t for t in jload(r["tags"], []) if t.lower() not in {x.lower() for x in clean_tags(rem)}]
                c["tags"] = jdump(clean_tags(tags + clean_tags(add)))
            cols_for[r["id"]] = c
        if not any(cols_for.values()):
            raise Invalid("Nothing to change.")
        undo: dict[str, Any] = {"op": "restore_fields", "papers": {}}
        with self.db.tx():
            for pid, c in cols_for.items():
                b = self._snap(pid)
                self._put(pid, c)
                a_ = self._snap(pid)
                ch = {k: b[k] for k in c if b[k] != a_[k]}
                if ch:
                    undo["papers"][str(pid)] = {"before": ch, "after": {k: a_[k] for k in ch}}
            self.core.activity.log(actor, "paper.batch", f"Changed {len(ids)} paper{'s' if len(ids) != 1 else ''}", None,
                                   detail={"ids": ids, "set": {k: v for k, v in to_set.items() if v is not None}},
                                   undo={"op": "restore_fields", "paper": 0, "before": {}, "after": {}, "many": undo["papers"]}
                                   if undo["papers"] else None)
        for pid in ids:
            self._changed(pid)
        if to_set.get("topic_id") is not None:
            self.core.recentre_topics()
            self.core.topics_changed()
        return [self.core.lib.paper(i, detail=False) for i in ids]

    # ------------------------------------------------------------------ trash

    def trash(self, ids: list[int], actor: Actor) -> None:
        ids = list(dict.fromkeys(ids))
        for pid in ids:
            self.core.lib.paper_row(pid)
        if not ids:
            raise Invalid("Pick at least one paper.")
        title = self._title_of(ids[0])
        with self.db.tx():
            for pid in ids:
                self._trash_one(pid)
            self.core.activity.log(actor, "paper.trash", f"Moved {title[:60] if len(ids) == 1 else f'{len(ids)} papers'} to the trash",
                                   ids[0] if len(ids) == 1 else None, detail={"ids": ids}, undo={"op": "trash", "papers": ids})
        for pid in ids:
            self.core.paper_gone(pid)

    def _trash_one(self, pid: int) -> None:
        store = self.core.store
        for f in self.db.q("SELECT * FROM files WHERE paper_id=?", (pid,)):
            if store.exists(f["path"]):
                self.db.x("UPDATE files SET path=? WHERE id=?", (store.to_trash(f["path"], str(pid)), f["id"]))
        self.db.x("UPDATE papers SET deleted_at=?, updated_at=? WHERE id=?", (time.time(), time.time(), pid))
        self.db.x("UPDATE jobs SET state='skipped', note='in the trash' WHERE paper_id=? AND state IN ('waiting','running')", (pid,))

    def _undo_trash(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        there = self.db.col(f"SELECT id FROM papers WHERE deleted_at IS NOT NULL AND id IN ({marks(len(u['papers']))})", u["papers"])
        if not there:
            raise Conflict("Nothing from that change is in the trash any more.")
        for pid in there:
            self._restore_one(pid)

    def restore(self, pid: int, actor: Actor) -> dict[str, Any]:
        row = self.db.one("SELECT * FROM papers WHERE id=?", (pid,))
        if not row or not row["deleted_at"]:
            raise NotFound("That paper isn't in the trash.")
        with self.db.tx():
            self._restore_one(pid)
            self.core.activity.log(actor, "paper.restore", f"Restored {row['title'][:60]}", pid,
                                   undo={"op": "untrash", "paper": pid})
        return self.core.lib.paper(pid)

    def _restore_one(self, pid: int) -> None:
        row = self.db.one("SELECT * FROM papers WHERE id=?", (pid,))
        if not row or not row["deleted_at"]:
            raise Conflict("That paper isn't in the trash.")
        store = self.core.store
        base = file_base(row["title"], jload(row["authors"], []), row["year"])
        for f in self.db.q("SELECT * FROM files WHERE paper_id=? ORDER BY main DESC, id", (pid,)):
            if store.exists(f["path"]):
                self.db.x("UPDATE files SET path=? WHERE id=?", (store.from_trash(f["path"], base), f["id"]))
        self.db.x("UPDATE papers SET deleted_at=NULL, updated_at=? WHERE id=?", (time.time(), pid))
        self.core.paper_back(pid)

    def _undo_untrash(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        if not self.db.one("SELECT 1 FROM papers WHERE id=? AND deleted_at IS NULL", (u["paper"],)):
            raise Conflict("That paper isn't in the library any more.")
        self._trash_one(u["paper"])
        self.core.paper_gone(u["paper"])

    def trash_list(self, start: str | None = None, end: str | None = None, by: str = "") -> list[dict[str, Any]]:
        where, args = self.core.lib.within(start, end, by)
        rows = self.db.q(f"SELECT * FROM papers p WHERE {' AND '.join(['deleted_at IS NOT NULL', 'merged_into IS NULL', *where])} "
                         "ORDER BY deleted_at DESC", args)
        out = []
        for r in rows:
            fs = self.db.q("SELECT bytes FROM files WHERE paper_id=?", (r["id"],))
            out.append({"id": r["id"], "title": r["title"], "files": len(fs), "bytes": sum(f["bytes"] for f in fs),
                        "deleted_at": _iso(r["deleted_at"]), "expires_at": _iso(r["deleted_at"] + TRASH_DAYS * 86400),
                        "created_at": _iso(r["added_at"]), "updated_at": _iso(r["updated_at"])})
        return out

    def purge(self, pid: int, actor: Actor = SYSTEM) -> None:
        row = self.db.one("SELECT * FROM papers WHERE id=?", (pid,))
        if not row or not row["deleted_at"]:
            raise NotFound("That paper isn't in the trash.")
        ids = [pid] + self.db.col("SELECT id FROM papers WHERE merged_into=?", (pid,))
        with self.db.tx():
            self.core.activity.log(actor, "paper.purge", f"Deleted {row['title'][:60]} for good", pid, title=row["title"], quiet=True)
            for i in ids:
                for f in self.db.q("SELECT * FROM files WHERE paper_id=?", (i,)):
                    self.db.x("INSERT OR REPLACE INTO removed(sha, at) VALUES(?,?)", (f["sha"].lower(), time.time()))
                    self.core.store.purge(f["path"])
                    self.core.search.unindex_file(f["id"])
            self.core.search.unindex_paper(*ids)
            for i in ids:
                self.db.x("DELETE FROM papers WHERE id=?", (i,))
        self.core.passv.reset()
        self.core.pvec.drop(ids)

    def purge_all(self, actor: Actor = SYSTEM) -> int:
        ids = self.db.col("SELECT id FROM papers WHERE deleted_at IS NOT NULL AND merged_into IS NULL")
        for i in ids:
            self.purge(i, actor)
        return len(ids)

    def sweep_trash(self) -> int:
        old = self.db.col("SELECT id FROM papers WHERE deleted_at IS NOT NULL AND merged_into IS NULL AND deleted_at<?",
                          (time.time() - TRASH_DAYS * 86400,))
        for i in old:
            self.purge(i)
        self.db.x("DELETE FROM activity WHERE action='paper.purge' AND at<?", (time.time() - KEPT_DAYS * 86400,))
        return len(old) + self.core.store.sweep_duplicates(TRASH_DAYS)

    # ------------------------------------------------------------------ same work: merge, split, main file

    def merge(self, pid: int, other: int, actor: Actor, auto: bool = False) -> dict[str, Any]:
        if pid == other:
            raise Invalid("That's the same paper.")
        win, lose = self.core.lib.paper_row(pid), self.core.lib.paper_row(other)
        before = self._snap(pid, SNAP + ("published_version", "links", "world_citations", "keywords"))
        files = self.db.q("SELECT id, main FROM files WHERE paper_id=?", (other,))
        with self.db.tx():
            self._apart(pid, other, False)
            self._merge_rows(win, lose)
            after = self._snap(pid, tuple(before))
            changed = {c: before[c] for c in before if before[c] != after[c]}
            label = (f"Joined two files of {win['title'][:60]}" if auto else f"Merged {lose['title'][:40]} into {win['title'][:40]}")
            self.core.activity.log(actor, "paper.join" if auto else "paper.merge", label, pid,
                                   detail={"other": other, "auto": auto},
                                   undo={"op": "unmerge", "winner": pid, "other": other,
                                         "files": {str(f["id"]): f["main"] for f in files}, "before": changed})
        self.core.paper_merged(pid, other)
        return self.core.lib.paper(pid)

    def _merge_rows(self, win: dict[str, Any], lose: dict[str, Any]) -> None:
        pid, other = win["id"], lose["id"]
        self.db.x("UPDATE files SET paper_id=?, main=0 WHERE paper_id=?", (pid, other))
        edited = set(jload(win["edited"], []))
        cols: dict[str, Any] = {}
        for k in ("doi", "arxiv_id", "venue", "year", "abstract", "world_citations"):
            if win[k] in (None, "") and lose[k] not in (None, "") and k not in edited:
                cols[k] = lose[k]
        links = jload(win["links"], [])
        have = {x["url"] for x in links}
        links += [x for x in jload(lose["links"], []) if x["url"] not in have]
        cols["links"] = jdump(links)
        if win["published"] == "preprint" and lose["published"] == "published" and not win["published_version"]:
            cols["published_version"] = jdump({"doi": lose["doi"], "title": lose["title"], "venue": lose["venue"],
                                               "year": lose["year"],
                                               "url": f"https://doi.org/{lose['doi']}" if lose["doi"] else None})
        elif win["published"] == "unknown" and lose["published"] != "unknown" and "published" not in edited:
            cols["published"] = lose["published"]
        cols["tags"] = jdump(clean_tags(jload(win["tags"], []) + jload(lose["tags"], [])))
        if lose["note"] and lose["note"] not in win["note"]:
            cols["note"] = (win["note"] + "\n\n" + lose["note"]).strip()
        cols["starred"] = 1 if win["starred"] or lose["starred"] else 0
        cols["mine"] = 1 if win["mine"] or lose["mine"] else 0
        if win["status"] == "none":
            cols["status"] = lose["status"]
        self._put(pid, cols)
        self.db.x("UPDATE papers SET merged_into=?, updated_at=? WHERE id=?", (pid, time.time(), other))
        self.db.x("UPDATE jobs SET state='skipped', note=? WHERE paper_id=? AND state IN ('waiting','running')",
                  (f"Joined with paper {pid}", other))

    def _undo_merge(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        win, other = u["winner"], u["other"]
        r = self.db.one("SELECT * FROM papers WHERE id=?", (other,))
        if not r or r["merged_into"] != win:
            raise Conflict("They were already separated.")
        for fid, main in u["files"].items():
            self.db.x("UPDATE files SET paper_id=?, main=? WHERE id=?", (other, main, int(fid)))
        self.db.x("UPDATE papers SET merged_into=NULL, updated_at=? WHERE id=?", (time.time(), other))
        self._put(win, u["before"])
        self._apart(win, other, True)
        self.core.paper_unmerged(win, other)

    def split(self, pid: int, file_id: int, actor: Actor) -> dict[str, Any]:
        row = self.core.lib.paper_row(pid)
        files = self.db.q("SELECT * FROM files WHERE paper_id=? ORDER BY main DESC, id", (pid,))
        f = next((x for x in files if x["id"] == file_id), None)
        if not f:
            raise NotFound("That file isn't part of this paper.")
        if len(files) < 2:
            raise Conflict("This paper has only one file; there is nothing to split off.")
        with self.db.tx():
            new = self.core.new_paper(Actor(actor.who, actor.via), title=re.sub(r"\.pdf$", "", f["name"], flags=re.I),
                                      mine=bool(row["mine"]))
            self._apart(pid, new, True)
            self.db.x("UPDATE files SET paper_id=?, main=1 WHERE id=?", (new, file_id))
            if f["main"]:
                rest = next(x for x in files if x["id"] != file_id)
                self.db.x("UPDATE files SET main=1 WHERE id=?", (rest["id"],))
            self.core.activity.log(actor, "paper.split", f"Split a file off {row['title'][:60]}", pid,
                                   detail={"new": new, "file": file_id},
                                   undo={"op": "unsplit", "paper": pid, "new": new, "file": file_id, "was_main": f["main"]})
        self.core.paper_split(pid, new)
        return self.core.lib.paper(new)

    def _undo_split(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        new, pid = u["new"], u["paper"]
        if not self.db.one("SELECT 1 FROM papers WHERE id=? AND merged_into IS NULL AND deleted_at IS NULL", (new,)):
            raise Conflict("The split-off paper is gone.")
        self.core.lib.paper_row(pid)
        self._apart(pid, new, False)
        self.db.x("UPDATE files SET paper_id=?, main=? WHERE id=?", (pid, u["was_main"], u["file"]))
        if u["was_main"]:
            self.db.x("UPDATE files SET main=0 WHERE paper_id=? AND id!=?", (pid, u["file"]))
        self.db.x("UPDATE papers SET merged_into=?, updated_at=? WHERE id=?", (pid, time.time(), new))
        self.db.x("UPDATE jobs SET state='skipped', note='joined back' WHERE paper_id=? AND state IN ('waiting','running')", (new,))
        self.core.paper_merged(pid, new)

    def main_file(self, pid: int, file_id: int, actor: Actor) -> dict[str, Any]:
        row = self.core.lib.paper_row(pid)
        files = self.db.q("SELECT * FROM files WHERE paper_id=?", (pid,))
        if not any(f["id"] == file_id for f in files):
            raise NotFound("That file isn't part of this paper.")
        old = next((f["id"] for f in files if f["main"]), None)
        if old == file_id:
            return self.core.lib.paper(pid)
        with self.db.tx():
            self.db.x("UPDATE files SET main=(id=?) WHERE paper_id=?", (file_id, pid))
            self.core.activity.log(actor, "paper.main", f"Chose another main file for {row['title'][:60]}", pid,
                                   undo={"op": "main", "paper": pid, "was": old, "now": file_id})
        self._changed(pid, refile=True)
        self.core.pipeline.main_changed(pid)
        return self.core.lib.paper(pid)

    def _undo_main(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        if u["was"] is None:
            return
        self.db.x("UPDATE files SET main=(id=?) WHERE paper_id=?", (u["was"], u["paper"]))
        self._changed(u["paper"], refile=True)
        self.core.pipeline.main_changed(u["paper"])

    # ------------------------------------------------------------------ adding (undo = trash it)

    def added(self, pid: int, actor: Actor, label: str = "Added") -> None:
        self.core.activity.log(actor, "paper.add", f"{label} {self._title_of(pid)[:60]}", pid,
                               undo={"op": "untake", "paper": pid})

    def _undo_untake(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        if self.db.one("SELECT 1 FROM papers WHERE id=? AND deleted_at IS NULL AND merged_into IS NULL", (u["paper"],)):
            self._trash_one(u["paper"])
            self.core.paper_gone(u["paper"])

    # ------------------------------------------------------------------ topics and fields

    def topic_update(self, tid: int, patch: dict[str, Any], actor: Actor) -> dict[str, Any]:
        t = self.db.one("SELECT * FROM topics WHERE id=?", (tid,))
        if not t:
            raise NotFound("No such topic.")
        cols: dict[str, Any] = {}
        for k, v in patch.items():
            if k == "name":
                name = re.sub(r"\s+", " ", str(v or "")).strip()
                if not name:
                    raise Invalid("A topic needs a name.")
                cols.update(name=name[:120], locked=1, named_by="you")
            elif k == "about":
                cols["about"] = (str(v).strip() if v else None) or None
            elif k == "color":
                if v is not None and not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(v)):
                    raise Invalid("A colour looks like #FF9DB0.")
                cols["color"] = str(v).upper() if v else None
            elif k == "field_id":
                if not self.db.one("SELECT 1 FROM fields WHERE id=?", (v,)):
                    raise NotFound("No such field.")
                cols["field_id"] = v
            else:
                raise Invalid(f"Can't change '{k}'.")
        if not cols:
            return self.core.lib.topic_out(tid)
        before = {c: t[c] for c in cols}
        with self.db.tx():
            self._set_topic(tid, cols)
            self.core.activity.log(actor, "topic.update", f"Changed topic {t['name'][:60]}", None, tid,
                                   undo={"op": "topic_fields", "topic": tid, "before": before, "after": cols})
        self.core.topics_changed()
        return self.core.lib.topic_out(tid)

    def _set_topic(self, tid: int, cols: dict[str, Any]) -> None:
        if not cols:
            return
        self.db.x(f"UPDATE topics SET {', '.join(f'{c}=?' for c in cols)}, updated_at=? WHERE id=?", [*cols.values(), time.time(), tid])
        if "field_id" in cols:
            self.db.x("UPDATE papers SET field_id=? WHERE topic_id=?", (cols["field_id"], tid))

    def _undo_topic(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        t = self.db.one("SELECT * FROM topics WHERE id=?", (u["topic"],))
        if not t:
            raise Conflict("That topic is gone.")
        if not force and any(t[c] != v for c, v in u["after"].items()):
            raise Conflict("This topic was changed again since. Undo the newer change first.")
        self._set_topic(u["topic"], u["before"])
        self.core.topics_changed()

    def field_update(self, fid: int, patch: dict[str, Any], actor: Actor) -> dict[str, Any]:
        f = self.db.one("SELECT * FROM fields WHERE id=?", (fid,))
        if not f:
            raise NotFound("No such field.")
        cols: dict[str, Any] = {}
        for k, v in patch.items():
            if k == "name":
                name = re.sub(r"\s+", " ", str(v or "")).strip()
                if not name:
                    raise Invalid("A field needs a name.")
                cols.update(name=name[:120], named_by="you")
            elif k == "color":
                if not re.fullmatch(r"#[0-9A-Fa-f]{6}", str(v or "")):
                    raise Invalid("A colour looks like #FF9DB0.")
                cols["color"] = str(v).upper()
            else:
                raise Invalid(f"Can't change '{k}'.")
        if not cols:
            return next(x for x in self.core.lib.fields_out() if x["id"] == fid)
        before = {c: f[c] for c in cols}
        with self.db.tx():
            self.db.x(f"UPDATE fields SET {', '.join(f'{c}=?' for c in cols)}, updated_at=? WHERE id=?", [*cols.values(), time.time(), fid])
            self.core.activity.log(actor, "field.update", f"Changed field {f['name'][:60]}", None, None,
                                   undo={"op": "field_fields", "field": fid, "before": before, "after": cols})
        self.core.topics_changed()
        return next(x for x in self.core.lib.fields_out() if x["id"] == fid)

    def _undo_field(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        f = self.db.one("SELECT * FROM fields WHERE id=?", (u["field"],))
        if not f:
            raise Conflict("That field is gone.")
        if not force and any(f[c] != v for c, v in u["after"].items()):
            raise Conflict("This field was changed again since. Undo the newer change first.")
        self.db.x(f"UPDATE fields SET {', '.join(f'{c}=?' for c in u['before'])}, updated_at=? WHERE id=?",
                  [*u["before"].values(), time.time(), u["field"]])
        self.core.topics_changed()

    def _move_snapshot(self, ids: list[int]) -> dict[str, dict[str, Any]]:
        return {str(i): self._snap(i, ("topic_id", "field_id", "pinned")) for i in ids}

    def _restore_moves(self, moves: dict[str, dict[str, Any]]) -> None:
        for pid, c in moves.items():
            self._put(int(pid), c)

    def topic_papers(self, tid: int, ids: list[int], actor: Actor) -> dict[str, Any]:
        t = self.db.one("SELECT * FROM topics WHERE id=?", (tid,))
        if not t:
            raise NotFound("No such topic.")
        ids = [self.core.lib.paper_row(i)["id"] for i in dict.fromkeys(ids)]
        if not ids:
            raise Invalid("Pick at least one paper.")
        before = self._move_snapshot(ids)
        with self.db.tx():
            for i in ids:
                self._put(i, {"topic_id": tid, "field_id": t["field_id"], "pinned": 1})
            self.db.x("UPDATE topics SET updated_at=? WHERE id=?", (time.time(), tid))
            self.core.activity.log(actor, "topic.move", f"Moved {len(ids)} paper{'s' if len(ids) != 1 else ''} to {t['name'][:60]}",
                                   None, tid, detail={"ids": ids}, undo={"op": "topic_made", "moves": before, "topic": None})
        for i in ids:
            self._changed(i)
        self.core.recentre_topics()
        self.core.topics_changed()
        return self.core.lib.topic_out(tid)

    def topic_create(self, name: str, field_id: int | None, ids: list[int], actor: Actor) -> dict[str, Any]:
        name = re.sub(r"\s+", " ", name or "").strip()
        if not name:
            raise Invalid("A topic needs a name.")
        ids = [self.core.lib.paper_row(i)["id"] for i in dict.fromkeys(ids)]
        now = time.time()
        with self.db.tx():
            made_field = None
            if field_id is None:
                field_id = (self.db.val("SELECT field_id FROM papers WHERE id=?", (ids[0],)) if ids else None) or \
                    self.db.val("SELECT id FROM fields ORDER BY id LIMIT 1")
            if field_id is None or not self.db.one("SELECT 1 FROM fields WHERE id=?", (field_id,)):
                if field_id is not None:
                    raise NotFound("No such field.")
                color = PALETTE[0]
                field_id = made_field = self.db.x("INSERT INTO fields(key,name,color,named_by,created_at,updated_at) VALUES(?,?,?,'you',?,?)",
                                                  (f"u{uuid.uuid4().hex[:8]}", "My topics", color, now, now)).lastrowid
            before = self._move_snapshot(ids)
            tid = self.db.x("INSERT INTO topics(field_id,key,name,locked,named_by,created_at,updated_at) VALUES(?,?,?,1,'you',?,?)",
                            (field_id, f"u{uuid.uuid4().hex[:8]}", name[:120], now, now)).lastrowid
            for i in ids:
                self._put(i, {"topic_id": tid, "field_id": field_id, "pinned": 1})
            self.core.activity.log(actor, "topic.create", f"Made the topic {name[:60]}", None, tid,
                                   undo={"op": "topic_made", "moves": before, "topic": tid, "field": made_field})
        for i in ids:
            self._changed(i)
        self.core.recentre_topics()
        self.core.topics_changed()
        return self.core.lib.topic_out(tid)

    def _undo_topic_made(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        self._restore_moves(u["moves"])
        if u.get("topic"):
            self.db.x("DELETE FROM topics WHERE id=?", (u["topic"],))
        if u.get("field"):
            self.db.x("DELETE FROM fields WHERE id=? AND NOT EXISTS (SELECT 1 FROM topics WHERE field_id=fields.id)", (u["field"],))
        for pid in u["moves"]:
            self._changed(int(pid))
        self.core.recentre_topics()
        self.core.topics_changed()

    def topic_merge(self, ids: list[int], into: int, actor: Actor) -> dict[str, Any]:
        dst = self.db.one("SELECT * FROM topics WHERE id=?", (into,))
        if not dst:
            raise NotFound("No such topic.")
        srcs = [self.db.one("SELECT * FROM topics WHERE id=?", (i,)) for i in dict.fromkeys(ids) if i != into]
        if not srcs or any(s is None for s in srcs):
            raise Invalid("Pick the topics to merge and the one to merge them into.")
        moved = self.db.col(f"SELECT id FROM papers WHERE topic_id IN ({marks(len(srcs))})", [s["id"] for s in srcs])
        before = self._move_snapshot(moved)
        with self.db.tx():
            for i in moved:
                self._put(i, {"topic_id": into, "field_id": dst["field_id"], "pinned": 1})
            for s in srcs:
                self.db.x("DELETE FROM topics WHERE id=?", (s["id"],))
            self.db.x("UPDATE topics SET updated_at=? WHERE id=?", (time.time(), into))
            self.core.activity.log(actor, "topic.merge", f"Merged {len(srcs)} topic{'s' if len(srcs) != 1 else ''} into {dst['name'][:60]}",
                                   None, into, undo={"op": "topic_merged", "topics": srcs, "moves": before})
        for i in moved:
            self._changed(i)
        self.core.recentre_topics()
        self.core.topics_changed()
        return self.core.lib.topic_out(into)

    def _undo_topic_merged(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        for s in u["topics"]:
            if not self.db.one("SELECT 1 FROM fields WHERE id=?", (s["field_id"],)):
                raise Conflict("The field of that topic is gone.")
            cols = list(s)
            self.db.x(f"INSERT INTO topics({','.join(cols)}) VALUES({marks(len(cols))})", [s[c] for c in cols])
        self._restore_moves(u["moves"])
        for pid in u["moves"]:
            self._changed(int(pid))
        self.core.recentre_topics()
        self.core.topics_changed()

    def topic_unlock(self, tid: int, actor: Actor) -> dict[str, Any]:
        t = self.db.one("SELECT * FROM topics WHERE id=?", (tid,))
        if not t:
            raise NotFound("No such topic.")
        before = {"locked": t["locked"], "named_by": t["named_by"]}
        with self.db.tx():
            self.db.x("UPDATE topics SET locked=0, named_by='words', updated_at=? WHERE id=?", (time.time(), tid))
            self.core.activity.log(actor, "topic.unlock", f"Let Refgrove rename {t['name'][:60]}", None, tid,
                                   undo={"op": "topic_fields", "topic": tid, "before": before,
                                         "after": {"locked": 0, "named_by": "words"}})
        self.core.topics_changed()
        return self.core.lib.topic_out(tid)

    # ------------------------------------------------------------------ references and missing works

    def fix_reference(self, pid: int, n: int, paper_id: int | None, actor: Actor) -> dict[str, Any]:
        self.core.lib.paper_row(pid)
        r = self.db.one("SELECT * FROM refs WHERE paper_id=? AND n=?", (pid, n))
        if not r:
            raise NotFound("No such reference.")
        if paper_id is not None:
            self.core.lib.paper_row(paper_id)
        with self.db.tx():
            self.db.x("UPDATE refs SET matched_id=?, matched_by='you' WHERE id=?", (paper_id, r["id"]))
            self.core.activity.log(actor, "reference.fix", f"Fixed reference {n} of {self._title_of(pid)[:50]}", pid,
                                   undo={"op": "ref", "id": r["id"], "was": [r["matched_id"], r["matched_by"]], "now": paper_id})
        self.core.links_changed([pid] + ([paper_id] if paper_id else []))
        return self.core.lib.references(pid)

    def _undo_ref(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        self.db.x("UPDATE refs SET matched_id=?, matched_by=? WHERE id=?", (*u["was"], u["id"]))
        r = self.db.one("SELECT paper_id FROM refs WHERE id=?", (u["id"],))
        if r:
            self.core.links_changed([r["paper_id"]])

    def dismiss(self, key: str, actor: Actor) -> None:
        w = self.core.lib.missing_work(key)
        keys = w["keys"][:40]
        with self.db.tx():
            for k in keys:
                self.db.x("INSERT OR IGNORE INTO dismissed(key, at) VALUES(?,?)", (k, time.time()))
            self.core.activity.log(actor, "missing.dismiss", f"Dismissed \u201c{(w['title'] or key)[:120]}\u201d", None, None,
                                   {"key": w["key"]}, undo={"op": "undismiss", "keys": keys})

    def _undo_dismiss(self, u: dict[str, Any], force: bool, a: Actor) -> None:
        for k in u["keys"]:
            self.db.x("DELETE FROM dismissed WHERE key=?", (k,))


def _iso(ts: float) -> str:
    from .db import iso
    return iso(ts) or ""
