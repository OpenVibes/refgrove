import asyncio
import json
import os
import zipfile

import pytest

from refgrove_server import cli


# ---------------------------------------------------------------- map and topics

def test_map_points_links_and_etag(w):
    ids = w.library()
    r = w.get("/map", ok=False)
    m = r.json()
    assert m["count"] == 9 == len(m["points"]) and m["built_at"] and m["waiting"] == 0
    assert all(-1 <= c <= 1 for p in m["points"] for c in (p["x"], p["y"], *p["p3"]))
    assert [ids["moss"][1], ids["moss"][0]] in m["cites"] and m["similar"]
    assert {p["topic"] for p in m["points"]} <= {t["id"] for f in m["fields"] for t in f["topics"]}
    assert w.get("/map", ok=False, headers={"If-None-Match": r.headers["etag"]}).status_code == 304
    new = w.add("Moss Study Number 4 of Many Examples", authors=("New Person",))
    after = w.get("/map").copy()
    assert after["version"] > m["version"] and new in {p["id"] for p in after["points"]}       # placed at once, before any regroup


def test_similar_papers_sit_together(w):
    ids = w.library()
    near = w.get(f"/papers/{ids['tide'][0]}/similar?limit=2")["near"]
    assert {n["paper"]["id"] for n in near} == set(ids["tide"][1:]) and near[0]["why"] and 0 <= near[0]["score"] <= 1
    here = w.post("/map/locate", {"text": "salinity of ocean waves near a harbour buoy"}, token=w.key("read"))
    assert here["near"][0]["id"] in ids["tide"] and len(here["p3"]) == 3
    path = w.get(f"/map/between?a={ids['moss'][0]}&b={ids['bells'][0]}")
    assert path["path"][0]["id"] == ids["moss"][0] and path["path"][-1]["id"] == ids["bells"][0] and len(path["points"]) == len(path["path"])


def test_names_and_moves_survive_a_regroup(w):
    ids = w.library()
    t1, t2 = (t["id"] for t in [t for f in w.get("/topics")["fields"] for t in f["topics"]][:2])
    w.patch(f"/topics/{t1}", {"name": "My Corner"})
    moved = next(i for th in ids.values() for i in th if w.get(f"/papers/{i}")["paper"]["topic"]["id"] != t1)
    w.post(f"/topics/{t1}/papers", {"paper_ids": [moved]})
    for n in range(3):
        w.add(f"Bells Extra Paper Number {n} for Regrouping", "bells", authors=(f"P{n} Q{n}",))
    w.core.pipeline.run_regroup()
    topics = {t["id"]: t for f in w.get("/topics")["fields"] for t in f["topics"]}
    assert topics[t1]["name"] == "My Corner" and topics[t1]["locked"]
    assert w.get(f"/papers/{moved}")["paper"]["topic"]["id"] == t1
    assert sum(t["papers"] for t in topics.values()) == 12 and t2 in topics
    d = w.get(f"/topics/{t1}")
    assert moved in {p["id"] for p in d["papers"]} and d["field"]["name"]


def test_topic_folders_are_links(w):
    w.library()
    links = [p for p in (w.settings.store_dir / "topics").rglob("*.pdf")]
    assert len(links) == 9 and all(p.is_symlink() and p.resolve().is_file() and not os.path.isabs(os.readlink(p)) for p in links)


# ---------------------------------------------------------------- search and ask

def test_search_modes(w):
    ids = w.library()
    assert {p["id"] for p in w.get("/papers?q=bells")["papers"]} == set(ids["bells"])
    assert w.get("/papers?q=ocean buoy harbour&mode=meaning&limit=3")["papers"][0]["id"] in ids["tide"]
    hit = w.get("/papers?q=marker3&mode=text")["papers"][0]["hits"][0]
    assert hit["page"] == 3 and hit["text"][slice(*hit["marks"][0])].lower() == "marker3"
    for nasty in ('"', "AND OR NOT", "a* NEAR(b", "'; DROP TABLE papers;--", "(((", "%_"):
        for mode in ("words", "text", "meaning"):
            w.call("GET", "/papers", params={"q": nasty, "mode": mode})
    j = w.get("/search?q=moss")
    assert j["papers"] and "passages" in j and "topics" in j


def test_filters_sorting_and_pages(w):
    ids = w.library()
    w.patch(f"/papers/{ids['moss'][0]}", {"starred": True, "status": "reading", "tags": ["thesis"]})
    for q in ("starred=true", "status=reading", "tag=thesis"):
        assert [p["id"] for p in w.get(f"/papers?{q}")["papers"]] == [ids["moss"][0]]
    assert w.get("/papers?year_from=2021&year_to=2021")["total"] == 3
    r = w.get("/papers?sort=cited&limit=4")
    assert r["papers"][0]["cited_by"] == 2 and r["total"] == 9
    seen = [p["id"] for p in r["papers"]]
    while r["next_cursor"]:
        r = w.get(f"/papers?sort=cited&limit=4&cursor={r['next_cursor']}")
        seen += [p["id"] for p in r["papers"]]
    assert len(seen) == len(set(seen)) == 9
    assert w.get("/tags")["tags"] == [{"name": "thesis", "papers": 1}]


def test_ask(w):
    ids = w.library()
    r = w.post("/ask", {"question": "How does moss grow with light?", "paper_ids": [ids["moss"][0]]}, token=w.key("read"))
    assert r["answer"].endswith("[1].") and r["enough"] and {s["paper"]["id"] for s in r["sources"]} == {ids["moss"][0]}
    raw = w.call("POST", "/ask", json={"question": "How does moss grow?", "stream": True}).text
    events = [json.loads(ln[6:]) for ln in raw.splitlines() if ln.startswith("data: ")]
    assert [events[0]["type"], events[-1]["type"]] == ["sources", "done"]
    w.svc.llm_stream = lambda *a, **k: (_ for _ in ()).throw(OSError("down"))
    assert w.post("/ask", {"question": "Anything?"}, ok=False).status_code == 503


# ---------------------------------------------------------------- the rest

def test_settings_storage_and_engine(w):
    s = w.get("/settings")
    assert s["settings"]["online"] is False and s["engine"]["grobid"]["ready"] and s["engine"]["embed"]["ready"]
    assert w.patch("/settings", {"summaries": False, "regroup_after_s": 60})["settings"]["regroup_after_s"] == 60
    for bad in ({"nope": 1}, {"regroup_after_s": 1}, {"theme": "pink"}):
        assert w.patch("/settings", bad, ok=False).status_code == 422
    pid = w.add("Moss Without a Summary: An Example")
    assert w.get(f"/papers/{pid}")["paper"]["tldr"] is None


def test_export(w, tmp_path):
    ids = w.library()
    w.patch(f"/papers/{ids['moss'][0]}", {"note": "Read again."})
    f = tmp_path / "x.zip"
    f.write_bytes(w.call("GET", "/export?pdfs=1").content)
    z = zipfile.ZipFile(f)
    names = z.namelist()
    assert len([n for n in names if n.startswith("papers/")]) == 9 and len(json.loads(z.read("library.json"))["papers"]) == 9
    assert [n for n in names if n.startswith("notes/")] and b"@" in z.read("library.bib")
    assert not list((w.settings.store_dir / ".refgrove-tmp").glob("*.part"))


def test_events_reach_listeners(w):
    async def go():
        w.core.bus.bind(asyncio.get_running_loop())
        sub = w.core.bus.subscribe()
        await asyncio.to_thread(w.add, "Moss Seen Live by Someone Listening")
        await asyncio.sleep(0.05)
        kinds = []
        while not sub.queue.empty():
            kinds.append(sub.queue.get_nowait())
        return kinds
    events = asyncio.run(go())
    assert {"paper", "job", "map", "activity"} <= {e["type"] for e in events}
    assert [e["paper"]["stage"] for e in events if e["type"] == "paper"][-1] == "ready"


def test_pages_and_gatherer(w):
    r = w.http.get("/app/papers/12")
    assert r.status_code == 200 and "script-src 'self'" in r.headers["content-security-policy"]
    assert w.http.get("/").status_code == 200 and w.http.get("/app/nothing.js").status_code == 404
    src = w.http.get("/gather.py").text
    compile(src, "gather.py", "exec")
    assert "def is_paper" in src and w.http.get("/api/v1/health").json()["app"] == "refgrove"


def test_cli(w, monkeypatch, capsys):
    monkeypatch.setenv("REFGROVE_DATA", str(w.settings.data))
    monkeypatch.setenv("REFGROVE_STORE_DIR", str(w.settings.store_dir))
    assert cli.main(["create-key", "--email", "owner@example.com", "--scope", "read"]) == 0
    assert w.get("/papers", token=capsys.readouterr().out.strip())["total"] == 0
    assert cli.main(["reset-password", "--email", "owner@example.com"]) == 0
    assert w.get("/auth/me", ok=False).status_code == 401
    assert cli.main(["create-key", "--email", "nobody@example.com"]) == 2


# ---------------------------------------------------------------- MCP

@pytest.fixture
def mcp(w):
    with w.http:                                # the MCP session managers live in the app's lifespan
        def call(token, method, **params):
            r = w.http.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params},
                            headers={"Authorization": f"Bearer {token}", "Accept": "application/json, text/event-stream"})
            if r.status_code != 200:
                return r
            return json.loads(next(ln[6:] for ln in r.text.splitlines() if ln.startswith("data: ")))["result"]

        def tool(token, name, /, **args):
            res = call(token, "tools/call", name=name, arguments=args)
            text = res["content"][0]["text"]
            return {"error": text} if res.get("isError") else json.loads(text)
        yield call, tool


def test_mcp(w, mcp):
    call, tool = mcp
    ids = w.library()
    full, read, add = w.key("full"), w.key("read"), w.key("add")
    assert call("nope", "tools/list").status_code == 401 and call(add, "tools/list").status_code == 403
    r, f = ({t["name"] for t in call(k, "tools/list")["tools"]} for k in (read, full))
    assert len(r) == 15 and len(f) == 24 and not r & {"trash_paper", "update_paper", "undo"}
    a = ids["moss"][0]
    title = "Moss Foundations: An Example Study"
    assert tool(read, "library_overview")["counts"]["papers"] == 9
    assert tool(read, "search_papers", query="bells")["total"] == 3
    got = tool(read, "get_paper", paper="moss foundations", include_text_pages=[2])
    assert got["id"] == a and "marker2" in got["text"]["2"]
    assert "More than one paper" in tool(read, "get_paper", paper="Study Number")["error"]
    assert len(tool(read, "paper_links", paper=title)["cited_by"]) == 2
    assert tool(read, "similar_papers", paper=str(a))["similar"] and tool(read, "list_references", paper=str(ids["moss"][1]))["total"] == 2
    topic = tool(read, "list_topics")["fields"][0]["topics"][0]
    assert tool(read, "get_topic", topic=topic["name"])["papers"]
    assert tool(read, "find_passages", query="moss light")["passages"][0]["page"] and tool(read, "ask_library", question="moss?")["sources"]
    assert tool(read, "locate_idea", text="tide salinity ocean")["nearest"] and tool(read, "papers_between", a=str(a), b=str(ids["bells"][0]))["path"]
    assert tool(read, "missing_papers")["total"] == 1 and tool(read, "cite", papers=[title])["count"] in (0, 1)
    assert "error" in tool(read, "trash_paper", paper=str(a))
    assert tool(full, "set_status", papers=[str(a)], status="read")["papers"][0]["status"] == "read"
    assert tool(full, "tag_papers", papers=[str(a)], add=["x"])["papers"][0]["tags"] == ["x"]
    assert tool(full, "write_note", paper=str(a), text="one")["note"] == "one"
    assert tool(full, "write_note", paper=str(a), text="two")["note"] == "one\n\ntwo"
    act = tool(read, "recent_activity")["activity"][0]
    assert act["via"] == "mcp" and act["who"] == "full key"
    tool(full, "undo")
    assert w.get(f"/papers/{a}")["paper"]["note"] == "one"
    assert tool(full, "rename_topic", topic=str(topic["id"]), name="Named by an agent")["name"] == "Named by an agent"
    tool(full, "move_papers", papers=[str(a)], topic="Named by an agent")
    tool(full, "update_paper", paper=str(a), year=2001)
    assert w.get(f"/papers/{a}")["paper"]["year"] == 2001
    tool(full, "trash_paper", paper=str(a))
    assert w.get("/papers")["total"] == 8
    tool(full, "undo")
    assert w.get("/papers")["total"] == 9
    assert tool(full, "add_paper", link="10.1000/closed")["not_open"]
