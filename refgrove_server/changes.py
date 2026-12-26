"""`changes`: what happened in the library, read from the activity log in the words of docs/CHANGES.md.

The log keeps Refgrove's own words (`paper.trash`, "Moved Moss Foundations to the trash"); here they become the ones
all our apps share. Lines from before 0.1.1 have the title only inside their label, cut after 40 to 60 letters.
"""

from __future__ import annotations

import re
import time
from typing import Any, Iterable

from . import timewords
from .db import DB, Actor, Invalid, jload, marks

APP = "refgrove"
KEPT_DAYS = 30                                      # how long a paper that was deleted for good stays known
CHUNK = 300
# action: (kind, [(what the label looks like, summary)]). The group `t` is the title.
EVENTS: dict[str, tuple[str, list[tuple[str, str]]]] = {
    "paper.add": ("paper.created", [(r"Added (?P<t>.*)", "New paper")]),
    "paper.update": ("paper.updated", [
        (r"Starred (?P<t>.*)", "Starred"), (r"Unstarred (?P<t>.*)", "Unstarred"),
        (r"Marked (?P<t>.*) as (?P<n>[a-z ]+)", "Marked as {n}"), (r"Changed tags on (?P<t>.*)", "Changed the tags"),
        (r"Wrote a note on (?P<t>.*)", "Wrote a note"), (r"Moved (?P<t>.*) to another topic", "Moved to another topic"),
        (r"Renamed (?P<t>.*)", "Renamed, was {t}"), (r"Edited (?P<t>.*)", "")]),
    "paper.batch": ("paper.updated", [(r"Changed (?P<t>.*)", "")]),
    "paper.trash": ("paper.deleted", [(r"Moved (?P<t>.*) to the trash", "Moved to the trash")]),
    "paper.restore": ("paper.restored", [(r"Restored (?P<t>.*)", "Back from the trash")]),
    "paper.purge": ("paper.purged", [(r"Deleted (?P<t>.*) for good", "Deleted for good")]),
    "paper.merge": ("paper.merged", [(r"Merged (?P<n>.*?) into (?P<t>.*)", "Merged with {n}")]),
    "paper.join": ("paper.merged", [(r"Joined two files of (?P<t>.*)", "Joined two files of the same work")]),
    "paper.split": ("paper.split", [(r"Split a file off (?P<t>.*)", "Split a file off")]),
    "paper.main": ("paper.updated", [(r"Chose another main file for (?P<t>.*)", "Chose another main file")]),
    "paper.read": ("paper.read", [(r"Read (?P<t>.*)", "Read and placed on the map")]),
    "paper.failed": ("paper.failed", [(r"Couldn't read (?P<t>.*)", "")]),
    "topic.create": ("topic.created", [(r"Made the topic (?P<t>.*)", "New topic")]),
    "topic.update": ("topic.updated", [(r"Changed topic (?P<t>.*)", "")]),
    "topic.move": ("topic.updated", [(r"Moved (?P<n>\d+ papers?) to (?P<t>.*)", "{n} moved here")]),
    "topic.merge": ("topic.merged", [(r"Merged (?P<n>\d+ topics?) into (?P<t>.*)", "{n} merged into it")]),
    "topic.unlock": ("topic.updated", [(r"Let Refgrove rename (?P<t>.*)", "Refgrove may rename it")]),
    "field.update": ("field.updated", [(r"Changed field (?P<t>.*)", "")]),
    "reference.fix": ("paper.updated", [(r"Fixed reference (?P<n>\d+) of (?P<t>.*)", "Fixed reference {n}")]),
    "missing.dismiss": ("work.dismissed", [("Dismissed \u201c(?P<t>.*)\u201d", "Dismissed from the missing works")]),
}
REVERSED = {"paper.created": "paper.deleted", "paper.deleted": "paper.restored", "paper.restored": "paper.deleted",
            "paper.merged": "paper.split", "paper.split": "paper.merged", "topic.created": "topic.deleted",
            "topic.merged": "topic.restored", "work.dismissed": "work.restored"}      # what undoing it does
VIA = {"gather": "api", "inbox": "system"}


def _set(to: dict[str, Any]) -> str:
    """What a change of several papers at once set."""
    said = [f"{word} {', '.join(map(str, to[k]))}" for k, word in (("add_tags", "tagged"), ("remove_tags", "untagged")) if to.get(k)]
    if to.get("status"):
        said.append(f"marked as {str(to['status']).replace('_', ' ')}")
    for k, on, off in (("starred", "starred", "unstarred"), ("mine", "marked as yours", "marked as not yours")):
        if to.get(k) is not None:
            said.append(on if to[k] else off)
    if to.get("topic_id") is not None:
        said.append("moved to another topic")
    text = ", ".join(said)
    return text[:1].upper() + text[1:]


def _edited(before: dict[str, Any], after: dict[str, Any], fields: list[str]) -> str:
    if before.get("name") and after.get("name"):
        return f"Renamed, was {before['name']}"
    names = [f for f in fields or after if f not in ("locked", "named_by")]
    return "Changed " + ", ".join(n.replace("_", " ") for n in names) if names else ""


def describe(r: dict[str, Any], undone: dict[str, Any] | None = None,
             titles: dict[int, str] | None = None) -> dict[str, Any]:
    """Kind, object, title and summary of a log line, and the papers it is about when it names several.

    `undone` is the line an `undo` took back, `titles` those of the papers still there (to complete a cut one)."""
    action, detail = r["action"], jload(r["detail"], {})
    if action == "undo":
        if not undone:
            return {"kind": f"{APP}.{action}", "object": "", "title": r["label"], "summary": "", "papers": []}
        was = describe(undone, None, titles)
        kind = was["kind"].removeprefix(APP + ".")
        back = REVERSED.get(kind, kind.partition(".")[0] + ".updated")
        return {**was, "kind": f"{APP}.{back}", "summary": f"Undid: {was['summary']}"[:200]}
    undo = jload(r["undo"], {}) or {}
    before, after = undo.get("before") or {}, undo.get("after") or {}
    kind, shapes = EVENTS.get(action, (action, []))
    title, summary = r["label"], ""
    for shape, says in shapes:
        m = re.fullmatch(shape, r["label"], re.S)
        if m:
            title, summary = m["t"], says.format(**m.groupdict())
            break
    papers = detail.get("ids") or []
    pid = r["paper_id"] or (papers[0] if len(papers) == 1 and action.startswith("paper.") else None)
    if pid:
        obj = f"paper:{pid}"
    elif r["topic_id"]:
        obj = f"topic:{r['topic_id']}"
    else:
        obj = f"field:{undo['field']}" if undo.get("field") else f"work:{detail['key']}" if detail.get("key") else ""
    now = (titles or {}).get(pid) or ""
    if action == "paper.batch":
        summary = _set(detail.get("set") or {})
        title = now or title if pid else title
    elif action == "paper.failed":
        summary = str(detail.get("problem") or "")
    elif not summary and after:
        summary = _edited(before, after, detail.get("fields") or [])
    if len(title) >= 40 and now.startswith(title):
        title = now
    return {"kind": f"{APP}.{kind}", "object": obj, "title": r["title"] or after.get("title") or after.get("name") or title,
            "summary": " ".join(summary.split())[:200], "papers": papers}


def fetch(kind: str, obj: str) -> dict[str, Any] | None:
    """Refgrove's own MCP tool that shows more about an object; none for what is gone."""
    what, _, i = obj.partition(":")
    if not i or kind.endswith((".deleted", ".purged")):
        return None
    return {"paper": {"tool": "get_paper", "arguments": {"paper": i}}, "topic": {"tool": "get_topic", "arguments": {"topic": i}},
            "field": {"tool": "list_topics", "arguments": {}}}.get(what)


def actor(a: Actor, people: set[str] | None = None) -> dict[str, str]:
    """Signed in is `me`, an API key an agent. The inbox is a folder of yours, so what appears in it counts as you.

    `people` are the names of the accounts: older lines say `api` for the phone as well as for a key."""
    kind = a.kind
    if not kind:
        kind = "me" if a.via in ("web", "app", "inbox") or (a.via == "api" and a.who in (people or ())) else "agent"
    return {"type": kind, "name": a.who, "via": "system" if kind == "app" else VIA.get(a.via, a.via)}


def wanted(kinds: str | Iterable[str] | None) -> list[str]:
    names = kinds.split(",") if isinstance(kinds, str) else kinds or []
    clean = [k.strip().lower().removeprefix(APP + ".") for k in names if k and k.strip()]
    return [f"{APP}.{k}" for k in clean if k != APP]


class Changes:
    def __init__(self, db: DB, tz: str = "UTC") -> None:
        self.db, self.tz = db, timewords.zone(tz)

    def list(self, start: str | None = None, end: str | None = None, kinds: str | Iterable[str] | None = None,
             who: str | None = None, limit: int = 50, cursor: str | None = None) -> dict[str, Any]:
        where, args = timewords.within(start, end, tz=self.tz, created="at")
        if cursor and not str(cursor).isdigit():
            raise Invalid("That cursor isn't one of ours. Start from the first page.")
        where.append("NOT (action='paper.purge' AND at<?)")
        args.append(time.time() - KEPT_DAYS * 86400)
        below = int(cursor) if cursor else 1 << 62
        limit, names, who = max(1, min(200, limit)), wanted(kinds), (who or "").strip().lower()
        found: list[dict[str, Any]] = []
        while len(found) <= limit:
            rows = self.db.q(f"SELECT * FROM activity WHERE {' AND '.join(where)} AND id<? ORDER BY id DESC LIMIT ?",
                             (*args, below, CHUNK))
            for c in self._out(rows):
                if names and not any(c["kind"] == k or c["kind"].startswith(k + ".") for k in names):
                    continue
                if who and who not in (c["actor"]["type"], c["actor"]["name"].lower()):
                    continue
                found.append(c)
            if len(rows) < CHUNK:
                break
            below = rows[-1]["id"]
        page = found[:limit]
        return {"changes": page, "next_cursor": str(page[-1]["id"]) if len(found) > limit else None}

    def _out(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        details = [jload(r["detail"], {}) for r in rows]
        back = [d["undid"] for d in details if d.get("undid")]
        undone = {r["id"]: r for r in self.db.q(f"SELECT * FROM activity WHERE id IN ({marks(len(back))})", back or [None])}
        ids = list({i for r in (*rows, *undone.values()) for i in (r["paper_id"], *(jload(r["detail"], {}).get("ids") or [])[:1]) if i})
        titles = {r["id"]: r["title"] for r in self.db.q(f"SELECT id, title FROM papers WHERE id IN ({marks(len(ids))})", ids or [None])}
        people = {r["name"] or r["email"].split("@")[0] for r in self.db.q("SELECT name, email FROM users")}
        people -= set(self.db.col("SELECT name FROM tokens WHERE kind='key'"))
        out = []
        for r, d in zip(rows, details):
            said = describe(r, undone.get(d.get("undid")), titles)
            papers = said.pop("papers")
            out.append({"id": r["id"], "at": timewords.iso(r["at"], self.tz), **said,
                        "actor": actor(Actor(r["who"], r["via"], r["actor_type"]), people),
                        "can_undo": bool(r["undo"]) and not r["undone_at"], "undone": bool(r["undone_at"]),
                        **({"papers": papers} if len(papers) > 1 else {})})
        return out
