"""What the open catalogues add: checked identifiers, clean names, published versions, links for cited works."""
from fakes import record

OTHER = "A Completely Different Study of Harbour Bells"


def online(w):
    w.patch("/settings", {"online": True})


def sweep(w, most=50):
    """Run the cited-works lane until it has nothing left."""
    n = 0
    while n < most and w.core.sources.step():
        n += 1
    w.core.sources.flush()
    return n


def test_an_id_from_the_reference_list_is_not_the_papers_own(w):
    online(w)
    title = "Moss Guardrails Compared Under Changing Light"
    w.svc.online["2101.00001"] = record(OTHER, arxiv="2101.00001", published="preprint", year=2019)
    w.svc.online[title] = record(title, doi="10.5555/own.1", year=2023, authors=["Ada Example", "Bo Sample"])
    # GROBID reports an id that isn't printed on the first pages
    a = w.get(f"/papers/{w.add(title, arxiv='2101.00001', front='')}")["paper"]
    assert a["arxiv_id"] is None and a["doi"] == "10.5555/own.1" and a["year"] == 2023
    assert ("arxiv", "2101.00001") not in w.svc.looked_up
    # … and one that is printed there, but names another work
    b = w.get(f"/papers/{w.add('Tide Guardrails Compared Near a Harbour', 'tide', arxiv='2101.00001', front='see arXiv:2101.00001')}")["paper"]
    assert b["arxiv_id"] is None and not any("2101.00001" in x["url"] for x in b["links"]) and b["title"].startswith("Tide")


def test_the_stamp_beats_grobid(w):
    pid = w.add("Moss Growth Written Down Twice", arxiv="2101.00001", year=2020, front="arXiv:2406.01234v2 [cs.LG] 5 Jun 2025")
    p = w.get(f"/papers/{pid}")["paper"]
    assert p["arxiv_id"] == "2406.01234" and p["year"] == 2024 and p["published"] == "preprint"


def test_an_id_you_typed_stays(w):
    pid = w.add("Moss Notes Kept by Hand for Years")
    w.patch(f"/papers/{pid}", {"doi": "10.5555/mine.1", "authors": ["Cy Own"]})
    w.svc.online["10.5555/mine.1"] = record(OTHER, doi="10.5555/mine.1", venue="Pretend Letters")
    online(w)
    w.post(f"/papers/{pid}/again", {"step": "lookup"})
    w.core.pipeline.drain()
    p = w.get(f"/papers/{pid}")["paper"]
    assert p["doi"] == "10.5555/mine.1" and p["venue"] == "Pretend Letters" and p["authors_short"] == "Own"


def test_a_preprint_that_came_out_is_published_work(w):
    online(w)
    title = "Moss Patches That Learn to Grow"
    w.svc.online["2101.00002"] = record(title, arxiv="2101.00002", published="preprint", kind="preprint", year=2021)
    w.svc.online[title] = record(title + " Faster", doi="10.5555/out.1", year=2022, venue="Pretend Conference", kind="conference")
    pid = w.add(title, arxiv="2101.00002")
    p = w.get(f"/papers/{pid}")["paper"]
    assert (p["published"], p["year"], p["venue"], p["doi"], p["arxiv_id"]) == ("published", 2022, "Pretend Conference", "10.5555/out.1", "2101.00002")
    assert p["published_version"]["doi"] == "10.5555/out.1" and {x["kind"] for x in p["links"]} >= {"doi", "arxiv"}
    cited = w.get(f"/cite?ids={pid}&style=bibtex&published_only=1")
    assert cited["count"] == 1 and "Faster" in cited["text"] and "2101.00002" not in cited["text"]


def test_catalogue_names_win_and_orcids_stay(w):
    online(w)
    title = "Moss Names Spelled the Right Way"
    w.svc.online["10.5555/names.1"] = record(title, doi="10.5555/names.1", authors=["Adaline Example", "Bo Sample", "Cy Third"])
    pid = w.add(title, doi="10.5555/names.1")
    assert [a["name"] for a in w.get(f"/papers/{pid}")["paper"]["authors"]] == ["Adaline Example", "Bo Sample", "Cy Third"]


def test_busy_catalogues_are_tried_again(w):
    online(w)
    title = "Moss Looked Up on a Busy Day"
    w.svc.throttled = True
    pid = w.add(title, drain=False)
    w.core.pipeline.drain(max_steps=6)
    assert w.get(f"/papers/{pid}")["paper"]["doi"] is None
    w.svc.throttled = False
    w.svc.online[title] = record(title, doi="10.5555/busy.1")
    w.core.pipeline.drain()
    assert w.get(f"/papers/{pid}")["paper"]["doi"] == "10.5555/busy.1"


def test_the_publishers_list_fills_in_identifiers(w):
    online(w)
    title = "Moss With a Long List of Sources"
    refs = [{"title": "Light and Moss in Small Glass Houses", "authors": ["A. Writer"], "year": 2019, "raw": "A. Writer, Light and Moss in Small Glass Houses, 2019"},
            {"title": None, "authors": ["B. Author"], "year": 2018, "raw": "B. Author, 2018"},
            {"title": "Something Nobody Lists Anywhere Else", "authors": ["C. Third"], "year": 2017}]
    w.svc.online["10.5555/list.1"] = record(title, doi="10.5555/list.1", references=[
        {"doi": "10.5555/ref.1", "title": "Light and moss in small glass houses", "year": 2019, "raw": None, "author": "Writer"},
        {"doi": "10.5555/ref.2", "title": None, "year": 2018, "raw": None, "author": "Author"},
        {"doi": "10.5555/ref.9", "title": "Another work entirely in the list", "year": 2017, "raw": None, "author": "Third"}])
    pid = w.add(title, doi="10.5555/list.1", refs=refs)
    got = w.get(f"/papers/{pid}/references")["references"]
    assert [r["doi"] for r in got] == ["10.5555/ref.1", "10.5555/ref.2", None]
    assert got[0]["url"] == "https://doi.org/10.5555/ref.1"


def test_cited_works_get_real_links(w):
    online(w)
    known, gone = "Attention to Moss Is All You Need", "A Work the Catalogues Never Heard Of"
    w.svc.online["arxiv: " + known] = record(known, arxiv="2101.07777", published="preprint", authors=["Vera Moss", "Nik Fern"], open_pdf="https://arxiv.org/pdf/2101.07777")
    refs = [{"title": known, "authors": ["V. Moss"], "year": 2022}, {"title": gone, "authors": ["G. Gone"], "year": 2001}]
    for i in range(2):
        w.add(f"Moss Paper Number {'AB'[i]} That Cites Much", salt=str(i), authors=(f"Writer{i} Name{i}",), refs=refs)
    assert "scholar" in w.get("/missing?min=2")["missing"][0]["url"]
    assert sweep(w) == 2
    items = {m["title"]: m for m in w.get("/missing?min=2")["missing"]}
    m = items[known]
    assert m["url"] == "https://arxiv.org/abs/2101.07777" and m["open_pdf"] and m["preprint"] and m["authors_short"] == "Moss, Fern"
    assert items[gone]["doi"] is None and sweep(w) == 0, "asked once, not again and again"
    # a paper added later gets the link without asking again
    n = len(w.svc.looked_up)
    pid = w.add("Moss Paper Number C That Cites Much", salt="c", authors=("Writer9 Name9",), refs=refs[:1])
    asked = len(w.svc.looked_up)
    sweep(w)
    assert w.get(f"/papers/{pid}/references")["references"][0]["arxiv_id"] == "2101.07777" and len(w.svc.looked_up) == asked > n
    assert w.get("/jobs")["cited"] == {"waiting": 0, "known": 1}


def test_a_newly_known_id_links_papers_in_the_library(w):
    online(w)
    have = w.add("On the Slow Growth of Northern Moss", doi="10.5555/north.1", authors=("Una North",))
    # cited under a shortened title the title rules can't accept
    ref = [{"title": "Slow moss growth, northern edition", "authors": ["U. North"], "year": 2022}]
    w.svc.online["Slow moss growth, northern edition"] = record("On the Slow Growth of Northern Moss", doi="10.5555/north.1")
    src = w.add("Moss Paper That Cites the Northern One", authors=("Writer Name",), refs=ref)
    assert w.get(f"/papers/{src}/links")["cites"] == []
    sweep(w)
    assert [p["id"] for p in w.get(f"/papers/{src}/links")["cites"]] == [have]


def test_catalogues_that_say_slow_down(w):
    online(w)
    w.add("Moss Paper With One Plain Source", refs=[{"title": "A Plain Source About Green Things", "authors": ["P. Plain"], "year": 2000}])
    w.svc.throttled = True
    assert not w.core.sources.step() and w.core.sources.progress() == {"waiting": 1, "known": 0}
    w.svc.throttled = False
    assert not w.core.sources.step(), "rests before asking again"
    w.core.sources._rest_until = 0
    assert w.core.sources.step() and w.core.sources.progress()["waiting"] == 0


def test_offline_asks_nothing(w):
    w.add("Moss Paper Read Without a Network", refs=[{"title": "A Plain Source About Green Things", "authors": ["P. Plain"], "year": 2000}])
    assert not w.core.sources.step() and w.svc.looked_up == []


def test_the_title_of_your_own_paper_stays_home(w):
    online(w)
    title = "Moss Findings Nobody Has Seen Yet"
    w.svc.online[title] = record(title, doi="10.5555/leak.1")
    pid = w.add(title, origin='{"computer": "Laptop", "path": "~/draft.pdf", "mine": true}')
    assert w.get(f"/papers/{pid}")["paper"]["doi"] is None and not any(title in str(q) for q in w.svc.looked_up)
    # its DOI, once there is one, is public
    w.svc.online["10.5555/out.9"] = record(title, doi="10.5555/out.9", venue="Pretend Letters")
    w.patch(f"/papers/{pid}", {"doi": "10.5555/out.9"})
    w.post(f"/papers/{pid}/again", {"step": "lookup"})
    w.core.pipeline.drain()
    assert w.get(f"/papers/{pid}")["paper"]["venue"] == "Pretend Letters"
