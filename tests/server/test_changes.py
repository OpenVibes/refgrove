"""Times, `changes` and alerts (docs/CHANGES.md), and that nothing an older client reads has changed.

data/ holds a made-up library saved by the last release, and what that release answered for it.
"""
import asyncio
import json
import shutil
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest
from conftest import World
from fakes import FakeServices
from fastapi.testclient import TestClient

from refgrove_server.app import create_app
from refgrove_server.config import Settings
from refgrove_server.db import SYSTEM
from refgrove_server.mcp_tools import Tools
from refgrove_server.notify import Notifier

DATA = Path(__file__).parent / "data"
DAY = 86400


@pytest.fixture(scope="module")
def was():
    return json.loads((DATA / "refgrove-0.1.0-answers.json").read_text())


class Old(World):
    """The library of the last release, opened by this one."""

    def __init__(self, tmp):
        (tmp / "data").mkdir(parents=True)
        self.file = tmp / "data" / "refgrove.sqlite"
        shutil.copy(DATA / "refgrove-0.1.0.db", self.file)
        self.settings = Settings(data=tmp / "data", store_dir=tmp / "storage", run_background=False)
        self.svc = FakeServices(self.settings)
        self.app = create_app(self.settings, svc=self.svc)
        self.core, self.http = self.app.state.core, TestClient(self.app)
        self.token = self.core.auth.issue(1, "key", "reader", "read")[0]


@pytest.fixture
def old(tmp_path):
    return Old(tmp_path)


def added(was, now, where=""):
    """Everything old must still be there and equal; gives the names of the fields that came along."""
    if isinstance(was, dict):
        assert isinstance(now, dict) and set(was) <= set(now), where
        return (set(now) - set(was)).union(*(added(was[k], now[k], f"{where}.{k}") for k in was))
    if isinstance(was, list):
        assert isinstance(now, list) and len(was) == len(now), where
        return set().union(*(added(a, b, f"{where}[{i}]") for i, (a, b) in enumerate(zip(was, now))))
    if isinstance(was, str) and "&sig=" in was:            # signed links carry the time they end
        was, now = was.split("?")[0], now.split("?")[0]
    assert was == now, where
    return set()


# ---------------------------------------------------------------- older clients, older databases

def test_every_old_answer_is_still_there(old, was):
    for path, before in was["rest"].items():
        now = old.get(path)
        if path.startswith("/jobs"):                       # the waiting regroup is in memory, not in the database
            before.pop("regroup"), now.pop("regroup")
        if path.startswith("/map"):                        # which of several twins is a neighbour is up to the processor
            a, b = ({(s[0], s[1]): s[2] for s in m.pop("similar")} for m in (before, now))
            assert a and b and all(a[pair] == b[pair] for pair in a.keys() & b.keys())
        assert added(before, now, path) <= {"created_at", "updated_at"}, path
    for path in ("/activity", "/activity?limit=4&cursor=20", "/tags", "/papers/2/references"):
        assert old.get(path) == was["rest"][path]
    tools = Tools(old.core)
    for name, args, before in was["mcp"]:
        now = json.loads(json.dumps(getattr(tools, name)(*args)))
        if name == "passages":                             # so is the order of two equally good ones
            for m in (before, now):
                m["passages"].sort(key=lambda p: (p["paper_id"], p["page"]))
        assert added(before, now, name) <= {"created_at", "updated_at"}
    for scope, before in was["tools"].items():
        now = {t.name: set(t.inputSchema["properties"]) for t in asyncio.run(old.app.state.mcp[scope].list_tools())}
        assert set(now) - set(before) == {"changes"}
        assert all(set(args) <= now[name] <= set(args) | {"from", "to", "by"} for name, args in before.items())


def test_an_old_database_keeps_every_row(old):
    before, after = sqlite3.connect(DATA / "refgrove-0.1.0.db"), sqlite3.connect(old.file)
    for _ in range(2):                                     # opening it again changes nothing
        for (table,) in before.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall():
            columns = ", ".join(f'"{r[1]}"' for r in before.execute(f"PRAGMA table_info({table})"))
            ours = "WHERE name!='reader'" if table == "tokens" else ""
            rows = f"SELECT {columns} FROM {table} {ours}"
            if table != "sqlite_sequence":
                assert before.execute(rows).fetchall() == after.execute(rows).fetchall(), table
        create_app(old.settings, svc=FakeServices(old.settings))
    assert after.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    assert after.execute("SELECT version FROM schema_version").fetchall() == [(1,)]
    names = dict(after.execute("SELECT name, created_at IS NOT NULL FROM topics"))
    assert names.pop("Moss in low light") == 1 and set(names.values()) == {0}          # known from the log, or not at all


def test_changes_reads_the_old_log(old, was):
    ids = was["ids"]
    rows = old.get("/changes?limit=200")["changes"]
    by = {r["id"]: r for r in rows}
    assert [r["id"] for r in rows] == list(range(41, 0, -1))
    assert by[4] == {"id": 4, "at": "2026-12-01T05:10:00+00:00", "kind": "refgrove.paper.created", "object": "paper:4",
                     "title": "Tide Foundat", "summary": "New paper", "can_undo": True, "undone": False,
                     "actor": {"type": "agent", "name": "laptop", "via": "api"}}
    assert [by[i]["actor"]["type"] for i in (1, 5, 9)] == ["me", "agent", "me"] and by[9]["actor"]["via"] == "system"

    def said(i):
        return by[i]["kind"].removeprefix("refgrove."), by[i]["object"], by[i]["title"], by[i]["summary"]
    moss, two, topic = "Moss Foundations: An Example Study", "Bells Study Number 2 of Many Examples", f"topic:{ids['topic']}"
    assert said(10) == ("paper.updated", "paper:1", moss, "Starred")
    assert said(11) == ("paper.updated", "paper:1", moss, "Marked as reading")
    assert said(13) == ("paper.updated", "paper:6", "Tide Study Number 3, Renamed", "Renamed, was Tide Study Number 3 of Many Examples")
    assert said(14) == ("paper.updated", "", "3 papers", "Tagged garden") and by[14]["papers"] == ids["moss"]
    assert said(15) == ("paper.updated", "paper:4", "Tide Foundations: An Example Study", "Marked as read")
    assert said(17) == ("paper.deleted", f"paper:{ids['gone']}", "A Paper That Goes for Good", "Moved to the trash")
    assert said(24) == ("paper.merged", "paper:8", two, "Merged with Bells Study Number 9 of Many Examples"[:51])
    assert said(28) == ("topic.updated", topic, "Moss in low light", "Renamed, was Light and moss")
    assert said(29) == ("topic.updated", topic, "Moss in low light", "1 paper moved here")
    assert said(34)[:3] == ("field.updated", "field:1", "Growing things")
    assert said(37)[0] == "work.restored" and said(37)[2] == "A Second Outside Work on Walls" and by[36]["undone"]
    assert said(39) == ("paper.updated", "paper:7", "Bells Foundations: An Example Study", "Undid: Changed the tags")
    assert said(41)[:2] == ("paper.deleted", f"paper:{ids['undone']}")
    assert all(r["kind"].count(".") == 2 and r["title"] for r in rows)


# ---------------------------------------------------------------- ranges

def test_ranges_on_every_list(old, was):
    ids = was["ids"]

    def got(path, key="papers", field="id"):
        return [x[field] for x in old.get(path)[key]]

    assert got("/papers?from=2026-12-01T05:10&to=2026-12-01T05:30") == ids["tide"][::-1]
    assert got("/papers?q=study&to=2026-12-01T05:00&sort=title") == ids["moss"]
    assert got("/papers?mode=text&q=light&from=2026-12-01T04:55&to=2026-12-01T05:00") == ids["moss"][2:]
    page = old.get("/papers?from=2026-12-01&to=2026-12-01&limit=4")
    assert page["next_cursor"] == "4" and page["total"] == len(old.get("/papers?limit=200")["papers"])
    assert old.get("/papers?from=2026-12-02")["papers"] == [] == old.get("/papers?by=updated&to=2026-11-30")["papers"]
    changed = got("/papers?by=updated&from=2026-12-01T10:30&to=2026-12-01")
    assert ids["bells"][0] in changed and ids["tide"][1] not in changed
    assert got("/trash?by=updated&from=2026-12-01T07:50&to=2026-12-01T08:00", "items") == [ids["bin"]]
    assert got("/trash?from=2026-12-02", "items") == []
    assert [t["name"] for f in old.get("/topics?from=2026-12-01&to=2026-12-01")["fields"] for t in f["topics"]] == ["Moss in low light"]
    assert old.get("/topics?from=2026-12-02")["fields"] == []
    assert len(got("/jobs?to=2026-12-01T04:40", "jobs")) == 4 and got("/jobs?by=updated&from=2026-12-02", "jobs") == []
    assert got("/activity?to=2026-12-01T04:50", "activity") == [2, 1]
    assert got("/activity?paper_id=1&from=2026-12-01T06:10&to=2026-12-01", "activity") == [11, 10]
    found = old.get("/search?q=moss&to=2026-12-01T04:40")
    assert [p["id"] for p in found["papers"]] == [1] == list({p["paper"]["id"] for p in found["passages"]}) and found["topics"] == []
    for path in ("/papers", "/trash", "/topics", "/jobs", "/activity", "/changes", "/search"):
        r = old.get(f"{path}?from=someday", ok=False)
        assert r.status_code == 400 and "last 7 days" in r.json()["detail"], path
    assert old.get("/papers?by=price", ok=False).status_code == 400


def test_filters_and_pages(old):
    def ids(query):
        return [c["id"] for c in old.get("/changes?" + query)["changes"]]
    assert ids("kinds=paper.deleted") == [41, 21, 19, 17] == ids("kinds=refgrove.paper.deleted")
    assert ids("kinds=topic,field.updated") == [34, 33, 32, 31, 30, 29, 28, 27] and ids("kinds=pap") == []
    assert ids("actor=desk%20agent") == [39, 38, 28, 19, 15, 12, 5] and ids("actor=agent&limit=2") == [39, 38]
    assert ids("from=2026-12-01T04:40&to=2026-12-01T04:50") == [2, 1]
    seen, cursor = [], None
    while True:
        page = old.get("/changes?actor=me&limit=7" + (f"&cursor={cursor}" if cursor else ""))
        seen += [c["id"] for c in page["changes"]]
        cursor = page["next_cursor"]
        if not cursor:
            break
    assert seen == ids("actor=me&limit=200") and len(seen) == 33
    assert old.get("/changes?cursor=nope", ok=False).status_code == 422


# ---------------------------------------------------------------- new changes

def test_new_lines_say_who_what_and_the_whole_title(w):
    long = "A Study of Very Long Titles, Which Go On for More Than the Sixty Letters of a Label"
    pid = w.add(long)
    bot = w.key("full")
    w.patch(f"/papers/{pid}", {"year": 2001, "venue": "Moss Letters"}, token=bot)
    t = w.post("/topics", {"name": "Long ones", "paper_ids": [pid]})["topic"]
    assert t["created_at"] and t["updated_at"] >= t["created_at"]
    rows = w.get("/changes")["changes"]
    assert [(r["kind"], r["title"], r["summary"], r["actor"]["type"]) for r in rows] == [
        ("refgrove.topic.created", "Long ones", "New topic", "me"),
        ("refgrove.paper.updated", long, "Changed venue, year", "agent"),
        ("refgrove.paper.read", long, "Read and placed on the map", "app"),
        ("refgrove.paper.created", long[:12], "New paper", "me")]
    assert rows[2]["actor"] == {"type": "app", "name": "Refgrove", "via": "system"}
    assert [a["action"] for a in w.get("/activity")["activity"]] == ["topic.create", "paper.update", "paper.add"]
    paper = w.get(f"/papers/{pid}")["paper"]
    assert paper["created_at"] == paper["added_at"] and paper["updated_at"]


def test_a_paper_that_cannot_be_read(w):
    w.add("Moss Alone", drain=False)
    w.core.store.abs(w.core.db.val("SELECT path FROM files")).unlink()
    w.core.pipeline.drain()
    top = w.get("/changes?kinds=paper.failed")["changes"][0]
    assert top["summary"] == "PDF file is missing on disk." and top["actor"]["type"] == "app"
    assert len(w.get("/activity")["activity"]) == 1


def test_what_is_gone_for_good_stays_known_for_30_days(w):
    one, two = w.add("Moss One Example"), w.add("Moss Two Example")
    w.post("/papers/trash", {"ids": [one, two]})
    w.delete(f"/trash/{one}", token=w.key("full"))
    old_list = w.get("/activity")
    assert w.delete("/trash")["purged"] == 1 and w.get("/activity") == old_list
    rows = w.get("/changes?kinds=paper.purged")["changes"]
    assert [(r["object"], r["title"], r["actor"]["type"]) for r in rows] == [
        (f"paper:{two}", "Moss Two Example", "me"), (f"paper:{one}", "Moss One Example", "agent")]
    w.core.db.x("UPDATE activity SET at=? WHERE action='paper.purge' AND paper_id=?", (time.time() - 31 * DAY, one))
    assert [r["object"] for r in w.get("/changes?kinds=paper.purged")["changes"]] == [f"paper:{two}"]
    w.core.edits.sweep_trash()
    assert w.core.db.val("SELECT COUNT(*) FROM activity WHERE action='paper.purge'") == 1
    three = w.add("Moss Three Example")                    # and the trash empties itself
    w.post("/papers/trash", {"ids": [three]})
    w.core.db.x("UPDATE papers SET deleted_at=? WHERE id=?", (time.time() - 31 * DAY, three))
    w.core.edits.sweep_trash()
    top = w.get("/changes")["changes"][0]
    assert (top["kind"], top["object"], top["actor"]["type"]) == ("refgrove.paper.purged", f"paper:{three}", "app")


def test_who_may_read_changes(w):
    w.add("Moss Alone")
    assert w.get("/changes", token=w.key("read"))["changes"]
    assert w.get("/changes", token=w.key("add"), ok=False).status_code == 403
    assert w.get("/changes", token="rgk_nobody", ok=False).status_code == 401


def test_today_follows_the_apps_zone(make_world):
    w = make_world(tz="Asia/Kolkata")
    w.post("/topics", {"name": "Moss"})
    w.core.db.x("UPDATE activity SET at=1796151600")       # 1 December, 19:00 UTC
    assert w.get("/changes?from=2026-12-01&to=2026-12-01")["changes"] == []
    assert w.get("/changes?from=2026-12-02")["changes"][0]["at"] == "2026-12-02T00:30:00+05:30"


def test_over_mcp_the_argument_is_called_from(w):
    pid = w.add("Moss Alone")
    head = {"Accept": "application/json, text/event-stream"}

    def rpc(method, params, token):
        r = w.http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                        headers={**head, "Authorization": f"Bearer {token}"})
        text = r.text
        return json.loads(text.split("data: ", 1)[1] if "data: " in text else text)["result"]
    with w.http:
        read, full = w.key("read"), w.key("full")

        def call(name, _token=read, **args):
            r = rpc("tools/call", {"name": name, "arguments": args}, _token)
            return r if r.get("isError") else json.loads(r["content"][0]["text"])
        schema = {t["name"]: t["inputSchema"]["properties"] for t in rpc("tools/list", {}, read)["tools"]}
        assert not any("from_" in p for p in schema.values())
        assert all({"from", "to"} <= set(schema[n]) for n in ("search_papers", "list_topics", "find_passages", "changes"))
        assert [c["object"] for c in call("changes", **{"from": "today", "kinds": ["paper.created"]})["changes"]] == [f"paper:{pid}"]
        assert call("search_papers", query="moss", **{"from": "today"})["papers"][0]["created_at"]
        assert call("search_papers", query="moss", **{"from": "yesterday"})["papers"] == []
        assert call("find_passages", query="light growth", **{"to": "2020-01-01"})["passages"] == []
        assert "last 7 days" in call("changes", **{"from": "whenever"})["content"][0]["text"]
        call("set_status", full, papers=[str(pid)], status="read")
        assert call("changes", limit=1)["changes"][0]["actor"] == {"type": "agent", "name": "full key", "via": "mcp"}
        said = rpc("initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}, read)
        assert "call `changes` with a time range such as `yesterday` or `last 7 days`." in said["instructions"]


# ---------------------------------------------------------------- alerts

class Pingdesk:
    def __init__(self):
        self.got = got = []

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_POST(self):
                alerts = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["alerts"]
                got.extend(alerts)
                body = json.dumps({"accepted": [{"key": a["key"], "id": 1, "folded": False} for a in alerts], "rejected": []}).encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = HTTPServer(("127.0.0.1", 0), H)
        self.url = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()


def test_alerts(make_world):
    desk = Pingdesk()
    w = make_world(notify_url=desk.url, notify_key="k")
    pid = w.add("Moss Alone")
    (w.settings.store_dir / "inbox" / "tide.pdf").write_bytes(w.svc.make("Tide Alone", "tide"))
    while not w.core.pipeline.poll_inbox():
        pass
    w.core.pipeline.drain()
    w.delete(f"/papers/{pid}")
    w.post(f"/activity/{w.get('/activity?limit=1')['activity'][0]['id']}/undo", {})
    w.delete(f"/papers/{pid}", token=w.key("full"))
    w.delete(f"/trash/{pid}")
    assert w.core.notifier.flush_once()["sent"] == 4       # the inbox waits a moment: more may come
    w.core.db.x("UPDATE notify_outbox SET next_try_at=0")
    assert w.core.notifier.flush_once()["sent"] == 1
    desk.server.shutdown()
    desk.got.insert(1, desk.got.pop())
    assert [(a["kind"], a["needs"], a["actor"]["type"]) for a in desk.got] == [
        ("refgrove.paper.created", "info", "me"), ("refgrove.paper.created", "agent", "me"), ("refgrove.paper.deleted", "info", "me"),
        ("refgrove.paper.restored", "info", "me"), ("refgrove.paper.deleted", "info", "agent")]
    assert desk.got[1]["actor"] == {"type": "me", "name": "Inbox", "via": "system"}
    assert desk.got[1]["fetch"] == {"tool": "get_paper", "arguments": {"paper": str(pid + 1)}} and not desk.got[2].get("fetch")
    assert desk.got[1]["summary"] == "tide: New paper"


def test_papers_dropped_together_are_one_alert(make_world):
    desk = Pingdesk()
    w = make_world(notify_url=desk.url, notify_key="k")
    inbox, db = w.settings.store_dir / "inbox", w.core.db

    def drop(*names):
        for n in names:
            (inbox / f"{n}.pdf").write_bytes(w.svc.make(f"{n} Study Alone", "tide"))
        while not w.core.pipeline.poll_inbox():
            pass

    drop(*(f"Tide {i}" for i in range(8)))
    drop(*(f"Moss {i}" for i in range(4)))                 # the slower end of the same copy
    w.add("Bells Alone")                                   # not from the inbox: an alert of its own, at once
    assert w.core.notifier.flush_once()["sent"] == 1 and desk.got[0]["needs"] == "info"
    assert db.val("SELECT COUNT(*) FROM notify_outbox") == 1
    db.x("UPDATE notify_outbox SET next_try_at=0")
    drop("Late")                                           # the first alert is on its way, so this is the next one
    db.x("UPDATE notify_outbox SET next_try_at=0")
    assert w.core.notifier.flush_once()["sent"] == 2
    desk.server.shutdown()
    many, late = desk.got[1:]
    assert (many["kind"], many["object"], many["needs"], many["summary"]) == (
        "refgrove.paper.created", "", "agent", "12 new papers in the inbox")
    assert many["actor"] == {"type": "me", "name": "Inbox", "via": "system"}
    assert late["summary"] == "Late: New paper" and late["object"]
    listed = [c for c in w.get("/changes?limit=200")["changes"] if c["kind"] == "refgrove.paper.created"]
    assert len([c for c in listed if c["actor"]["name"] == "Inbox"]) == 13 and all(c["object"] for c in listed)
    ask = many["fetch"]
    assert ask["tool"] == "search_papers"                  # Pingdesk only passes on tools that read by their name
    with w.http:
        got = w.http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": ask["tool"], "arguments": ask["arguments"]}},
                          headers={"Accept": "application/json, text/event-stream", "Authorization": f"Bearer {w.key('read')}"}).text
    assert all(name in got for name in ("Tide 0", "Tide 7", "Moss 0", "Moss 3"))


def test_no_alert_without_settings_or_without_the_change(w):
    pid = w.add("Moss Alone")
    db, act = w.core.db, w.core.activity
    assert db.val("SELECT COUNT(*) FROM notify_outbox") == 0
    w.core.notifier = Notifier("refgrove", db.path, "http://127.0.0.1:9", "k")
    lines, heard = db.val("SELECT COUNT(*) FROM activity"), []
    w.core.bus.publish = heard.append
    db.x("CREATE TRIGGER broken BEFORE INSERT ON notify_outbox BEGIN SELECT RAISE(ABORT, 'full'); END")
    with pytest.raises(sqlite3.Error):
        w.core.edits.topic_create("Lost", None, [pid], SYSTEM)
    with pytest.raises(sqlite3.Error):
        act.undo(1, SYSTEM)                                # its line, its mark and what it did go together
    assert db.val("SELECT COUNT(*) FROM topics WHERE name='Lost'") == 0 and db.val("SELECT COUNT(*) FROM activity") == lines
    assert not db.val("SELECT undone_at FROM activity WHERE id=1") and not db.val("SELECT deleted_at FROM papers WHERE id=?", (pid,))
    assert not [e for e in heard if e["type"] == "activity"]
