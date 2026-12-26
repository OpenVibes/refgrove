"""The activity log, with undo for every change that can be undone.

An undoable row carries `undo = {"op": …, …}`; the edit module registers a handler per op. A handler raises Conflict
(409) when the thing has changed again since, unless `force` is given.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any, Callable

from . import changes, timewords
from .db import Actor, Conflict, NotFound, iso, jdump, jload

if TYPE_CHECKING:
    from .core import Core

INBOX_WAIT_S = 15                                   # papers dropped into the inbox closer together than this are one alert
INBOX_MOST_S = 600                                  # but the first of them doesn't wait longer than this
Handler = Callable[[dict[str, Any], bool, Actor], Any]


class Activity:
    def __init__(self, core: "Core"):
        self.core, self.db = core, core.db
        self.handlers: dict[str, Handler] = {}

    def on(self, op: str, fn: Handler) -> None:
        self.handlers[op] = fn

    def log(self, a: Actor, action: str, label: str, paper_id: int | None = None, topic_id: int | None = None,
            detail: dict[str, Any] | None = None, undo: dict[str, Any] | None = None, title: str | None = None,
            quiet: bool = False) -> int:
        """Every change passes here, in the transaction that makes it: a line in the log, and an alert when they are
        switched on. What Refgrove does by itself with a paper is `quiet`: only `changes` lists it."""
        with self.db.tx():
            aid = self.db.x("INSERT INTO activity(at, who, via, action, label, paper_id, topic_id, detail, undo, actor_type, "
                            "title, quiet) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                            (time.time(), a.who[:80], a.via, action, label[:300], paper_id, topic_id, jdump(detail or {}),
                             jdump(undo) if undo else None, a.kind, title or self._title(paper_id, topic_id, detail, undo),
                             1 if quiet else None)).lastrowid
            if not quiet and self.core.notifier.enabled:
                self._alert(aid, a)
        if not quiet:
            self.db.after(lambda: self.core.bus.publish({"type": "activity", "activity": self.get(aid)}))
        return aid

    def _title(self, paper_id: int | None, topic_id: int | None, detail: dict[str, Any] | None,
               undo: dict[str, Any] | None) -> str | None:
        """The whole title at this moment; the label only has the start of it."""
        ids = (detail or {}).get("ids") or []
        paper_id = paper_id or (ids[0] if len(ids) == 1 and not topic_id else None)
        if paper_id:
            return self.db.val("SELECT title FROM papers WHERE id=?", (paper_id,))
        if topic_id:
            return self.db.val("SELECT name FROM topics WHERE id=?", (topic_id,))
        return self.db.val("SELECT name FROM fields WHERE id=?", (undo["field"],)) if undo and undo.get("field") else None

    def _alert(self, aid: int, a: Actor) -> None:
        r = self.db.one("SELECT * FROM activity WHERE id=?", (aid,)) or {}
        undid = jload(r["detail"], {}).get("undid")
        said = changes.describe(r, self.db.one("SELECT * FROM activity WHERE id=?", (undid,)) if undid else None)
        inbox = r["action"] == "paper.add" and r["via"] == "inbox"       # a new paper in the inbox folder
        if inbox and self._joined(r["at"]):
            return
        oid = self.core.notifier.enqueue(self.db.conn(), kind=said["kind"], object=said["object"],
                                         summary=f"{said['title']}: {said['summary']}" if said["summary"] else said["title"],
                                         actor=changes.actor(a), needs="agent" if inbox else "info",
                                         priority="normal" if inbox else "low", fetch=changes.fetch(said["kind"], said["object"]),
                                         at=timewords.iso(r["at"], self.core.changes.tz))
        if inbox:
            self.db.x("UPDATE notify_outbox SET created_at=?, next_try_at=? WHERE id=?", (r["at"], r["at"] + INBOX_WAIT_S, oid))
        self.db.after(self.core.notifier.wake)

    def _joined(self, at: float) -> bool:
        """Many papers dropped into the inbox are one alert: it waits a moment in the outbox, and the next ones join it
        there. Only inbox alerts that were never tried have a time to come, and the sender doesn't touch those."""
        w = self.db.one("SELECT id, payload, created_at FROM notify_outbox WHERE status='pending' AND attempts=0 "
                        "AND next_try_at>? AND created_at>? ORDER BY id DESC LIMIT 1", (time.time(), at - INBOX_MOST_S))
        if not w:
            return False
        n = self.db.val("SELECT COUNT(*) FROM activity WHERE action='paper.add' AND via='inbox' AND at>=?", (w["created_at"],))
        alert = jload(w["payload"], {})
        alert |= {"object": "", "summary": f"{n} new papers in the inbox",
                  "fetch": {"tool": "search_papers", "arguments": {"query": "", "from": alert["at"], "limit": 50}}}
        self.db.x("UPDATE notify_outbox SET payload=?, next_try_at=? WHERE id=?", (jdump(alert), at + INBOX_WAIT_S, w["id"]))
        return True

    def get(self, aid: int) -> dict[str, Any]:
        r = self.db.one("SELECT * FROM activity WHERE id=?", (aid,))
        if not r:
            raise NotFound("No such change.")
        return self.out(r)

    def list(self, limit: int, cursor: str | None, paper_id: int | None, start: str | None = None,
             end: str | None = None) -> dict[str, Any]:
        limit = max(1, min(200, limit))
        before = int(cursor) if cursor and cursor.isdigit() else None
        where, args = timewords.within(start, end, tz=self.core.changes.tz, created="at")
        where = ["quiet IS NULL", "(? IS NULL OR paper_id=?)", "(? IS NULL OR id<?)", *where]
        rows = self.db.q(f"SELECT * FROM activity WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT ?",
                         (paper_id, paper_id, before, before, *args, limit + 1))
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
