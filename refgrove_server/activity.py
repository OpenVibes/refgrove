"""The activity log, with undo for every change that can be undone.

An undoable row carries `undo = {"op": …, …}`; the edit module registers a handler per op. A handler raises Conflict
(409) when the thing has changed again since, unless `force` is given.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, Callable

from .db import Actor, Conflict, NotFound, iso, jdump, jload

if TYPE_CHECKING:
    from .core import Core

Handler = Callable[[dict[str, Any], bool, Actor], Any]


class Activity:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self.handlers: dict[str, Handler] = {}

    def on(self, op: str, fn: Handler) -> None:
        self.handlers[op] = fn

    def log(self, a: Actor, action: str, label: str, paper_id: int | None = None, topic_id: int | None = None,
            detail: dict[str, Any] | None = None, undo: dict[str, Any] | None = None) -> int:
        aid = self.db.x("INSERT INTO activity(at, who, via, action, label, paper_id, topic_id, detail, undo) "
                        "VALUES(?,?,?,?,?,?,?,?,?)",
                        (time.time(), a.who[:80], a.via, action, label[:300], paper_id, topic_id,
                         jdump(detail or {}), jdump(undo) if undo else None)).lastrowid
        self.core.bus.publish({"type": "activity", "activity": self.get(aid)})
        return aid

    def get(self, aid: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM activity WHERE id=?", (aid,))
        if not r:
            raise NotFound("No such change.")
        return self.out(r)

    def list(self, limit: int, cursor: str | None, paper_id: int | None) -> dict[str, Any]:
        limit = max(1, min(200, limit))
        before = int(cursor) if cursor and cursor.isdigit() else None
        rows = self.db.q("SELECT * FROM activity WHERE (? IS NULL OR paper_id=?) AND (? IS NULL OR id<?) "
                         "ORDER BY id DESC LIMIT ?", (paper_id, paper_id, before, before, limit + 1))
        more = len(rows) > limit
        rows = rows[:limit]
        return {"activity": [self.out(r) for r in rows], "next_cursor": str(rows[-1]["id"]) if more and rows else None}

    @staticmethod
    def out(r: dict[str, Any]) -> dict[str, Any]:
        return {"id": r["id"], "at": iso(r["at"]), "who": r["who"], "via": r["via"], "action": r["action"],
                "label": r["label"], "paper_id": r["paper_id"], "topic_id": r["topic_id"],
                "detail": jload(r["detail"], {}), "can_undo": bool(r["undo"]) and not r["undone_at"],
                "undone": bool(r["undone_at"])}

    def undo(self, aid: int, a: Actor, force: bool = False) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM activity WHERE id=?", (aid,))
        if not r:
            raise NotFound("No such change.")
        u = jload(r["undo"])
        if r["undone_at"]:
            raise Conflict("That was already undone.")
        if not u or u.get("op") not in self.handlers:
            raise Conflict("That change can't be undone.")
        with self.db.tx():
            self.handlers[u["op"]](u, force, a)
            self.db.x("UPDATE activity SET undone_at=? WHERE id=?", (time.time(), aid))
        self.log(a, "undo", f"Undid: {r['label']}", r["paper_id"], r["topic_id"], {"undid": aid})
        out = self.get(aid)
        self.core.bus.publish({"type": "activity", "activity": out})
        return out
