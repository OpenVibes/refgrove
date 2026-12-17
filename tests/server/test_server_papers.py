import json
import os

import pytest

from refgrove_server.db import jload

INVALID = [("notes.txt", b"hello there", 422), ("empty.pdf", b"", 422)]


def test_a_new_pdf_becomes_a_paper(w):
    pid = w.add("Moss Gardens Under Changing Light: A Simple Growth Model", doi="10.5555/moss.1", name="scan_0012.pdf",
                origin=json.dumps({"computer": "Laptop", "path": "~/Downloads/scan_0012.pdf", "mine": True}))
    p = w.get(f"/papers/{pid}")["paper"]
    assert p["title"] == "Moss Gardens Under Changing Light: A Simple Growth Model" and p["title_source"] == "grobid"
    assert p["stage"] == "ready" and p["year"] == 2022 and p["authors_short"] == "Example, Sample" and p["mine"]
    assert p["published"] == "published" and p["tldr"].startswith("In short") and p["summary"]["problem"] == "p"
    assert p["pages"] == 4 and p["files"][0]["found"] == [{"computer": "Laptop", "path": "~/Downloads/scan_0012.pdf"}]
    assert p["cover_url"] and p["x"] is not None
    on_disk = os.listdir(w.settings.store_dir / "papers")
    assert on_disk == ["Moss Gardens Under Changing Light A Simple Growth Model (Example 2022).pdf"]
    assert w.get(f"/papers/{pid}/text?page=2")["text"].count("marker2") == 1


@pytest.mark.parametrize("name,data,status", INVALID)
def test_not_a_pdf(w, name, data, status):
    r = w.call("POST", "/papers", ok=False, files=[("file", (name, data, "application/pdf"))])
    assert r.status_code == status and not os.listdir(w.settings.store_dir / "papers")


def test_one_bad_file_does_not_sink_the_rest(w):
    good = w.svc.make("A Good Moss Paper Among Bad Files")
    r = w.call("POST", "/papers", files=[("file", ("good.pdf", good, "application/pdf")), ("file", ("bad.pdf", b"nope", "application/pdf"))])
    assert [j["state"] for j in r["jobs"]] == ["waiting", "failed"] and r["jobs"][1]["note"]


def test_hostile_names_never_become_paths(w):
    for i, name in enumerate(("../../etc/passwd.pdf", "..\\..\\x.pdf", "con.pdf", "a\x00b.pdf", "é" * 190 + ".pdf", "🌳 ütf.pdf")):
        w.svc.grobid_up = False
        w.add(f"Hostile Moss Name Case Number {i}", name=name)
    files = [p for p in w.settings.store_dir.rglob("*") if p.is_file()]
    assert len(files) == 6 and all(p.parent == w.settings.store_dir / "papers" for p in files)
    assert all(len(p.name.encode()) <= 150 for p in files)


def test_titles_with_any_letters_can_be_downloaded(w):
    pid = w.add("Moss Letters for Downloading: An Example")
    w.patch(f"/papers/{pid}", {"title": "Über „Moos“ – γ‑rays 苔"})
    r = w.get(f"/papers/{pid}/pdf?download=1", ok=False)
    assert r.status_code == 200 and "filename*=UTF-8''%C3%9Cber" in r.headers["content-disposition"]


def test_same_file_twice_and_known(w):
    data = w.svc.make("The Same Moss File Sent Twice Over")
    send = lambda o: w.call("POST", "/papers", files=[("file", ("x.pdf", data, "application/pdf"))], data={"origin": json.dumps(o)})["jobs"][0]  # noqa: E731
    first = send({"computer": "A", "path": "/a.pdf"})
    w.core.pipeline.drain()
    again = send({"computer": "B", "path": "/b.pdf"})
    assert again["state"] == "skipped" and again["paper_id"] == first["paper_id"]
    sha = w.get(f"/papers/{first['paper_id']}")["paper"]["files"][0]["sha"]
    known = w.post("/papers/known", {"shas": [sha, "0" * 64], "origins": {sha: {"computer": "C", "path": "/c.pdf"}}}, token=w.key("add"))
    assert known == {"known": {sha: first["paper_id"]}}
    found = w.get(f"/papers/{first['paper_id']}")["paper"]["files"][0]["found"]
    assert [f["computer"] for f in found] == ["A", "B", "C"]


def test_two_copies_of_one_work_join_and_split(w):
    a = w.add("One Work About Moss in Two Files", doi="10.5555/same")
    b = w.add("One work about moss in two files", doi="10.5555/same", salt="the preprint copy")
    assert w.get(f"/papers/{b}", ok=False).status_code == 404
    p = w.get(f"/papers/{a}")["paper"]
    assert p["files_count"] == 2 and len(p["files"]) == 2
    other = next(f for f in p["files"] if not f["main"])
    new = w.post(f"/papers/{a}/split", {"file_id": other["id"]})["paper"]
    w.core.pipeline.drain()
    assert new["id"] != a and w.get(f"/papers/{a}")["paper"]["files_count"] == 1
    assert len(os.listdir(w.settings.store_dir / "papers")) == 2


def test_services_down_park_and_resume(w):
    w.svc.grobid_up = w.svc.ollama_up = False
    pid = w.add("Moss Waits for Its Helpers: An Example", drain=False)
    for _ in range(4):
        w.core.pipeline.step()
    p = w.get(f"/papers/{pid}")["paper"]
    assert p["title"] == "Moss Waits for Its Helpers: An Example" and p["stage"] != "failed"
    assert any(j["state"] == "waiting" and j["note"] for j in w.get("/jobs")["jobs"])
    w.svc.grobid_up = w.svc.ollama_up = True
    w.core.pipeline.drain()
    assert w.get(f"/papers/{pid}")["paper"]["stage"] == "ready"


def test_a_file_grobid_cannot_read_is_read_without_it(w):
    w.svc.grobid_chokes = True
    pid = w.add("Moss Pages That Upset the Reader: An Example")
    p = w.get(f"/papers/{pid}")["paper"]
    assert p["stage"] == "ready" and p["title"].startswith("Moss Pages That Upset")
    assert not w.get("/jobs")["waiting"]


def test_the_map_keeps_up_during_a_long_import(w):
    pl = w.core.pipeline
    pl.schedule_regroup(45)
    by = pl._regroup_by
    for _ in range(3):
        pl.schedule_regroup(9999)
    assert pl._regroup_at == by


@pytest.mark.parametrize("stage", ["read", "header", "embed", "summary"])
def test_a_crash_in_any_stage_is_picked_up_again(w, stage):
    pid = w.add(f"Moss Survives a Crash During {stage}", drain=False)
    while not w.core.db.one("SELECT 1 FROM jobs WHERE stage=? AND state='waiting'", (stage,)):
        assert w.core.pipeline.step()
    assert w.core.pipeline._claim((stage,))                     # running when the power goes
    w.core.pipeline.recover()
    w.core.pipeline.drain()
    p = w.get(f"/papers/{pid}")["paper"]
    assert p["stage"] == "ready" and p["tldr"]
    assert w.core.db.val("SELECT COUNT(*) FROM pagetext") == 4


def test_what_you_type_is_never_overwritten(w):
    pid = w.add("Moss Title From the Page Itself Again")
    w.patch(f"/papers/{pid}", {"title": "My Own Title", "year": 1999, "authors": ["Me Myself"]})
    w.post(f"/papers/{pid}/again", {"step": "all"})
    w.core.pipeline.drain()
    p = w.get(f"/papers/{pid}")["paper"]
    assert (p["title"], p["year"], p["authors_short"], p["title_source"]) == ("My Own Title", 1999, "Myself", "you")
    assert os.listdir(w.settings.store_dir / "papers") == ["My Own Title (Myself 1999).pdf"]
    for bad in ({"title": " "}, {"year": "soon"}, {"status": "eaten"}, {"nonsense": 1}):
        assert w.patch(f"/papers/{pid}", bad, ok=False).status_code == 422


def test_online_lookup_only_when_switched_on(w):
    rec = {"doi": "10.5555/pub", "title": "x", "authors": [], "year": 2023, "venue": "Journal of Found Things", "kind": "journal", "published": "published",
           "arxiv": None, "world_citations": 12, "links": [{"kind": "publisher", "label": "Publisher", "url": "https://example.org/p"}]}
    title = "Moss Looked Up Somewhere Online Today"
    w.svc.online[title] = rec
    pid = w.add(title, venue=None)
    assert w.svc.looked_up == [] and w.get(f"/papers/{pid}")["paper"]["doi"] is None
    w.patch("/settings", {"online": True})
    w.post(f"/papers/{pid}/again", {"step": "lookup"})
    w.core.pipeline.drain()
    p = w.get(f"/papers/{pid}")["paper"]
    assert p["doi"] == "10.5555/pub" and p["venue"] == "Journal of Found Things" and p["world_citations"] == 12
    assert any(x["url"] == "https://example.org/p" for x in p["links"])


def test_inbox_takes_files_in_with_their_origins(w):
    inbox = w.settings.store_dir / "inbox"
    for n in (1, 2):
        (inbox / f"in{n}.pdf").write_bytes(w.svc.make(f"Inbox Moss Paper Number {n} of Two"))
    (inbox / "notes.txt").write_text("leave me")
    (inbox / "half.pdf.part").write_bytes(b"%PDF-")
    (inbox / "origins.json").write_text(json.dumps({"in1.pdf": {"mine": True, "found": [{"computer": "Old PC", "path": "~/x.pdf"}]}, "gone.pdf": {}}))
    w.core.pipeline.poll_inbox(now=1)
    assert len(w.core.pipeline.poll_inbox(now=9)) == 2
    w.core.pipeline.drain()
    papers = {p["title"]: p for p in w.get("/papers")["papers"]}
    assert papers["Inbox Moss Paper Number 1 of Two"]["mine"] and not papers["Inbox Moss Paper Number 2 of Two"]["mine"]
    assert sorted(os.listdir(inbox)) == ["half.pdf.part", "notes.txt", "origins.json"]
    assert json.loads((inbox / "origins.json").read_text()) == {"gone.pdf": {}}


def test_links_by_hand_only_open_public_copies(w):
    w.svc.open_copies["2101.00001"] = {"title": "Linked Moss", "pdf_url": "https://example.org/a.pdf", "url": "u"}
    w.svc.files["https://example.org/a.pdf"] = w.svc.make("Linked Moss From the Open Web Example")
    r = w.post("/papers/link", {"text": "2101.00001\n10.1000/closed"})
    assert len(r["jobs"]) == 1 and r["not_open"][0]["text"] == "10.1000/closed"


def test_private_addresses_are_refused(tmp_path):
    import httpx

    from refgrove_server.db import Invalid
    from refgrove_server.services import check_public_host, safe_stream_to_file
    for host in ("127.0.0.1", "10.0.0.8", "192.168.1.1", "100.64.0.1", "169.254.169.254", "::1", "[fd00::1]", "::ffff:127.0.0.1", "0.0.0.0"):
        with pytest.raises(Invalid):
            check_public_host(host)
    names = {"good.example": "93.184.216.34", "bad.example": "100.64.0.1"}
    resolver = lambda h, *a, **k: [(2, 1, 6, "", (names[h], 0))]  # noqa: E731
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(302, headers={"location": "http://bad.example/x.pdf"})))
    with pytest.raises(Invalid):
        safe_stream_to_file("https://good.example/a.pdf", tmp_path / "x", max_bytes=9, client=client, resolver=resolver)

    class Turncoat:                                       # resolved to a public address, answered from a private one
        def get_extra_info(self, what):
            return ("192.168.1.7", 443) if what == "server_addr" else None
    client = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, content=b"%PDF", extensions={"network_stream": Turncoat()})))
    with pytest.raises(Invalid):
        safe_stream_to_file("https://good.example/a.pdf", tmp_path / "x", max_bytes=9, client=client, resolver=resolver)


def test_links_from_pdfs_are_web_links():
    from refgrove_server.library import Library
    row = {"doi": None, "arxiv_id": None, "links": json.dumps([{"kind": "code", "label": "Code", "url": u} for u in ("javascript:alert(1)", "https://example.org/x")])}
    assert [x["url"] for x in Library.links_of(row)] == ["https://example.org/x"]


def test_references_links_and_missing(w):
    ids = w.library()
    first, second, third = ids["moss"]
    refs = w.get(f"/papers/{second}/references")
    assert refs["in_library"] == 1 and refs["references"][0]["paper_id"] == first
    links = w.get(f"/papers/{first}/links")
    assert {p["id"] for p in links["cited_by"]} == {second, third} and links["cites"] == []
    miss = w.get("/missing")
    assert miss["total"] == 1 and miss["missing"][0]["count"] == 6 and miss["missing"][0]["doi"] == "10.5555/out.1"
    key = miss["missing"][0]["key"]
    assert refs["references"][1]["missing_key"] == key            # one key, with or without a DOI in the reference
    assert w.get("/home")["counts"]["missing"] == 1 and w.get("/home")["counts"]["links"] == 6
    assert w.post(f"/missing/{key}/get", ok=False).json()["code"] == "not_open"
    w.post(f"/missing/{key}/dismiss")
    assert w.get("/missing")["total"] == 0
    w.post(f"/activity/{w.get('/activity')['activity'][0]['id']}/undo")
    assert w.get("/missing")["total"] == 1
    # the missing work arrives: it's linked at once and no longer missing
    got = w.add("An Outside Work Everybody Cites Often", "bells", authors=("Zed Other",), year=2015)
    assert w.get("/missing")["total"] == 0 and w.get(f"/papers/{got}")["paper"]["cited_by"] == 6
    w.patch(f"/papers/{second}/references/1", {"paper_id": None})
    assert w.get(f"/papers/{second}/references")["references"][0]["paper_id"] is None


def test_more_than_200_missing_works_are_counted_and_found(w):
    refs = [{"title": f"Outside Work Title Number {n} on Topic {n}", "authors": ["Zed Other"], "year": 2015, "doi": f"10.5555/many.{n}"} for n in range(230)]
    w.add("Moss With a Very Long Bibliography One", refs=refs)
    w.add("Moss With a Very Long Bibliography Two", refs=refs, authors=("Cy Writer",))
    assert w.get("/home")["counts"]["missing"] == 230 and w.get("/missing?limit=500")["total"] == 230
    assert w.post("/missing/doi:10.5555/many.229/dismiss")["ok"]


def test_trash_restore_purge(w):
    pid = w.add("Moss Goes to the Trash and Back")
    w.delete(f"/papers/{pid}")
    assert w.get("/papers")["total"] == 0 and os.listdir(w.settings.store_dir / "papers") == []
    assert w.get("/trash")["items"][0]["id"] == pid
    w.post(f"/trash/{pid}/restore")
    assert w.get("/papers")["total"] == 1 and len(os.listdir(w.settings.store_dir / "papers")) == 1
    w.delete(f"/papers/{pid}")
    sha = w.get("/trash")["items"] and w.core.db.val("SELECT sha FROM files WHERE paper_id=?", (pid,))
    add = w.key("add")
    assert w.post("/papers/known", {"shas": [sha]}, token=add) == {"known": {sha: 0}}     # in the trash: the gatherer keeps it
    w.delete(f"/trash/{pid}")
    assert w.get("/trash")["items"] == [] and not [p for p in w.settings.store_dir.rglob("*.pdf")]
    # deleted for good: the gatherer and the inbox don't bring it back, but you can add it yourself
    assert w.post("/papers/known", {"shas": [sha]}, token=add) == {"known": {sha: 0}}
    data = w.svc.make("Moss Goes to the Trash and Back")
    job = w.call("POST", "/papers", files=[("file", ("again.pdf", data, "application/pdf"))], token=add)["jobs"][0]
    assert job["state"] == "skipped" and w.get("/papers")["total"] == 0
    w.add("Moss Goes to the Trash and Back")
    assert w.get("/papers")["total"] == 1 and w.post("/papers/known", {"shas": [sha]}, token=add)["known"][sha] > 0


def test_cite(w):
    a = w.add("Published Moss Work for Citing", doi="10.5555/c.1")
    b = w.add("Preprint Moss Work for Citing", arxiv="2101.00009", salt="b", authors=("Cy Pre",))
    r = w.get(f"/cite?ids={a},{b}&style=bibtex&published_only=1")
    assert r["count"] == 1 and r["left_out"][0]["id"] == b and "10.5555/c.1" in r["text"]
    assert w.get(f"/cite?ids={a},{b}&style=apa")["count"] == 2
    assert "attachment" in w.get(f"/cite?ids={a}&style=ris&download=1").headers["content-disposition"]
    assert w.get(f"/cite?ids={a}&style=latex", ok=False).status_code == 422


def test_every_undo(w):
    ids = w.library()
    a, b, c = ids["moss"]
    tid = w.get(f"/papers/{a}")["paper"]["topic"]["id"]
    other = next(t["id"] for f in w.get("/topics")["fields"] for t in f["topics"] if t["id"] != tid)
    fid = w.get("/topics")["fields"][0]["id"]
    state = lambda: (w.core.db.q("SELECT id, title, year, starred, status, tags, note, topic_id, field_id, pinned, deleted_at IS NULL AS live, merged_into "  # noqa: E731
                                 "FROM papers ORDER BY id"), w.core.db.q("SELECT id, name, color, locked, field_id FROM topics ORDER BY id"),
                     w.core.db.q("SELECT id, name, color FROM fields ORDER BY id"), w.core.db.q("SELECT key FROM dismissed"),
                     w.core.db.q("SELECT id, matched_id, matched_by FROM refs ORDER BY id"))
    steps = [lambda: w.patch(f"/papers/{a}", {"title": "Changed", "year": 1900, "note": "hm"}),
             lambda: w.post("/papers/batch", {"ids": [a, b], "set": {"starred": True, "status": "read", "add_tags": ["x"]}}),
             lambda: w.delete(f"/papers/{a}"), lambda: w.post("/papers/trash", {"ids": [a, b]}),
             lambda: w.post(f"/papers/{a}/merge", {"other_id": b}), lambda: w.patch(f"/topics/{tid}", {"name": "Mine", "color": "#112233"}),
             lambda: w.patch(f"/fields/{fid}", {"name": "Field of mine"}), lambda: w.post(f"/topics/{other}/papers", {"paper_ids": [a]}),
             lambda: w.post("/topics", {"name": "New topic", "paper_ids": [a, b]}), lambda: w.post("/topics/merge", {"ids": [tid], "into": other}),
             lambda: w.patch(f"/papers/{b}/references/1", {"paper_id": c}), lambda: w.post(f"/missing/{w.get('/missing')['missing'][0]['key']}/dismiss")]
    for n, step in enumerate(steps):
        before = state()
        step()
        assert state() != before, n
        act = w.get("/activity")["activity"][0]
        assert act["can_undo"], (n, act)
        w.post(f"/activity/{act['id']}/undo")
        after = state()
        assert after == before, (n, act["label"])
        assert w.post(f"/activity/{act['id']}/undo", ok=False).status_code == 409


def test_undo_warns_when_changed_since(w):
    pid = w.add("Moss Changed Twice by Two People")
    w.patch(f"/papers/{pid}", {"year": 2001})
    aid = w.get("/activity")["activity"][0]["id"]
    w.patch(f"/papers/{pid}", {"year": 2002})
    assert w.post(f"/activity/{aid}/undo", ok=False).status_code == 409
    w.post(f"/activity/{aid}/undo", {"force": True})
    assert w.get(f"/papers/{pid}")["paper"]["year"] == 2022


def test_manual_header_survives_rerun_of_references(w):
    ids = w.library()
    b = ids["tide"][1]
    w.patch(f"/papers/{b}/references/2", {"paper_id": ids["bells"][0]})
    w.post(f"/papers/{b}/again", {"step": "header"})
    w.core.pipeline.drain()
    r = w.get(f"/papers/{b}/references")["references"][1]
    assert r["paper_id"] == ids["bells"][0] and r["matched_by"] == "you"
    assert jload(w.core.db.val("SELECT edited FROM papers WHERE id=?", (b,)), []) == []
