import json

from refgrove_server.engine import lookup, refs

CROSSREF_WORK = {"message": {"DOI": "10.1234/MOSS.1", "title": ["Moss gardens under changing light"], "type": "journal-article",
                             "author": [{"given": "Ada", "family": "Example"}], "issued": {"date-parts": [[2023, 4]]},
                             "container-title": ["Journal of Pretend Botany"], "is-referenced-by-count": 12,
                             "reference": [{"DOI": "10.9/x", "article-title": "Light and moss", "year": "2019"}]}}
OPENALEX_WORK = {"id": "https://openalex.org/W1", "title": "Moss gardens under changing light", "doi": "https://doi.org/10.1234/moss.1",
                 "type": "article", "publication_year": 2023, "cited_by_count": 15,
                 "best_oa_location": {"pdf_url": "https://example.org/moss.pdf"}, "authorships": [], "locations": []}


class FakeWeb:
    def __init__(self, answers):
        self.answers, self.calls = answers, []

    def __call__(self, url, headers):
        self.calls.append((url, headers))
        for part, (status, body) in self.answers.items():
            if part in url:
                return status, json.dumps(body) if not isinstance(body, str) else body
        return 404, ""


def test_by_doi_merges_and_caches(monkeypatch):
    monkeypatch.setattr(lookup.time, "sleep", lambda s: None)
    web = FakeWeb({"api.crossref.org": (200, CROSSREF_WORK), "api.openalex.org": (200, OPENALEX_WORK)})
    lk = lookup.Lookup(web, cache={})
    rec = lk.by_doi("https://doi.org/10.1234/moss.1")
    assert rec["title"] == "Moss gardens under changing light" and rec["year"] == 2023 and rec["kind"] == "journal"
    assert rec["world_citations"] == 15 and rec["open_pdf"] == "https://example.org/moss.pdf"
    assert rec["references"][0]["doi"] == "10.9/x"
    n = len(web.calls)
    lk.by_doi("10.1234/moss.1")
    assert len(web.calls) == n  # answered from the cache
    ua = web.calls[0][1]["User-Agent"]
    assert ua.startswith("Refgrove/") and "mailto" not in ua and "@" not in ua


def test_throttled_answers_are_not_cached(monkeypatch):
    monkeypatch.setattr(lookup.time, "sleep", lambda s: None)
    web = FakeWeb({"api.crossref.org": (429, "slow down")})
    lk = lookup.Lookup(web, cache={})
    assert lk.by_doi("10.1234/abc") is None
    assert not any("crossref" in k for k in lk.cache)


def test_by_title_needs_author_or_year(monkeypatch):
    monkeypatch.setattr(lookup.time, "sleep", lambda s: None)
    items = {"message": {"items": [dict(CROSSREF_WORK["message"])]}}
    web = FakeWeb({"query.bibliographic": (200, items), "api.crossref.org/works/": (200, CROSSREF_WORK)})
    lk = lookup.Lookup(web, cache={})
    assert lk.by_title("Moss Gardens Under Changing Light", "A. Example", None)["doi"] == "10.1234/moss.1"
    assert lk.by_title("Moss Gardens Under Changing Light", "Someone Else", 2010) is None
    assert lk.by_title("Fern meadows in shade", "Ada Example", 2023) is None


def test_resolve():
    lk = lookup.Lookup(lambda url, headers: (404, ""), cache={})
    r = lk.resolve("https://arxiv.org/abs/2101.01234v2")
    assert r["pdf_url"] == "https://arxiv.org/pdf/2101.01234" and r["url"] == "https://arxiv.org/abs/2101.01234"
    assert lk.resolve("https://example.org/paper.pdf")["pdf_url"] == "https://example.org/paper.pdf"
    assert lk.resolve("hello")["why"]
    assert lk.resolve("10.1234/none")["pdf_url"] is None


LIB = [{"id": 1, "doi": "10.1111/aaa", "arxiv": None, "title": "Moss gardens under changing light", "year": 2023, "first": "Ada Example"},
       {"id": 2, "doi": None, "arxiv": "2101.01234", "title": "Growth curves for small patches of green", "year": 2021, "first": "Bo Sample"},
       {"id": 3, "doi": None, "arxiv": None, "title": "A field guide to imaginary ferns of the north", "year": 2020, "first": "Cy Writer"}]


def test_match():
    rs = [{"n": 1, "raw": "Example A. Something. doi:10.1111/AAA.", "title": "Something else", "authors": [], "year": None},
          {"n": 2, "raw": "B. Sample, Growth curves, arXiv:2101.01234v3", "title": "Growth curves", "authors": ["B. Sample"]},
          {"n": 3, "raw": "", "title": "A field guide to imaginary ferns of the North.", "authors": ["Cy Writer"], "year": 2020},
          {"n": 4, "raw": "", "title": "A field guide to imaginary ferns of the north", "authors": ["Dee Other"], "year": 2004},
          {"n": 5, "raw": "", "title": "Something unrelated entirely here", "authors": ["Ada Example"], "year": 2023}]
    m = refs.match(rs, LIB)
    assert m[1] == {"paper_id": 1, "matched_by": "doi"}
    assert m[2] == {"paper_id": 2, "matched_by": "arxiv"}
    assert m[3] == {"paper_id": 3, "matched_by": "title"}
    assert 4 not in m and 5 not in m


def test_missing_groups_variants():
    variants = [
        {"paper_id": 10, "title": "Deep moss networks for plant counting", "authors": ["A. Writer"], "year": 2019, "raw": "x"},
        {"paper_id": 11, "title": "Deep Moss Networks for Plant Counting.", "authors": ["Alice Writer"], "year": 2019, "raw": "y"},
        {"paper_id": 12, "title": "Deep moss networks for plant counting", "authors": ["Writer, A."], "year": 2020,
         "raw": "doi:10.5555/dmn", "doi": "10.5555/dmn"},
        {"paper_id": 13, "title": None, "authors": [], "year": None, "raw": "Writer. https://doi.org/10.5555/DMN", "doi": None},
        {"paper_id": 14, "title": "Moss gardens under changing light", "authors": ["Ada Example"], "year": 2023, "raw": ""},
        {"paper_id": 15, "title": "Only cited once in this library", "authors": ["Q. Q"], "year": 2001, "raw": ""},
    ]
    out = refs.missing(variants, LIB, min=2)
    assert len(out) == 1
    m = out[0]
    assert m["count"] == 4 and m["cited_by"] == [10, 11, 12, 13] and m["key"] == "doi:10.5555/dmn"
    assert refs.missing(list(reversed(variants)), LIB, min=2)[0]["key"] == m["key"]


def test_cited_urls():
    assert refs.cited_urls({"doi": "10.1111/X"}) == "https://doi.org/10.1111/x"
    assert refs.cited_urls({"raw": "arXiv preprint arXiv:2101.01234"}) == "https://arxiv.org/abs/2101.01234"
    assert refs.cited_urls({"raw": "nothing", "title": None}) is None


ARXIV_FEED = """<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom"><entry>
<id>http://arxiv.org/abs/2101.01234v2</id><published>2021-01-05T00:00:00Z</published><title>Moss gardens
 under changing light</title><author><name>Ada Example</name></author>{more}</entry></feed>"""


def test_identify_checks_the_title(monkeypatch):
    monkeypatch.setattr(lookup.time, "sleep", lambda s: None)
    web = FakeWeb({"query.bibliographic": (200, {"message": {"items": []}}), "api.crossref.org/works/": (200, CROSSREF_WORK),
                   "id_list=2101.01234": (200, ARXIV_FEED.format(more=""))})
    lk = lookup.Lookup(web, cache={})
    title = "Moss gardens under changing light"
    assert lookup.identify(lk, "Harbour bells at night", "Bo Sample", 2020, doi="10.1234/moss.1", arxiv="2101.01234") == {
        "rec": None, "wrong": ["doi", "arxiv_id"]}
    assert lookup.identify(lk, "Harbour bells at night", doi="10.1234/moss.1", sure={"doi"})["rec"]["doi"] == "10.1234/moss.1"
    assert lookup.identify(lk, "misread t1tle", doi="10.1234/moss.1", page=f"Journal 4\n{title}\nAda Example")["rec"]["title"] == title
    both = lookup.identify(lk, title, "Ada Example", 2021, doi="10.1234/moss.1", arxiv="2101.01234")["rec"]
    assert both["published"] == "published" and both["arxiv"] == "2101.01234" and both["venue"] == "Journal of Pretend Botany" and both["year"] == 2023
    alone = lookup.identify(lk, title, "Ada Example", 2021, doi="10.48550/arXiv.2101.01234")["rec"]
    assert alone["published"] == "preprint" and alone["year"] == 2021 and alone["venue"] is None


def test_a_journal_named_on_arxiv_counts(monkeypatch):
    monkeypatch.setattr(lookup.time, "sleep", lambda s: None)
    more = '<arxiv:journal_ref>Pretend Letters 4 (2022)</arxiv:journal_ref>'
    lk = lookup.Lookup(FakeWeb({"id_list=2101.01234": (200, ARXIV_FEED.format(more=more))}), cache={})
    rec = lookup.identify(lk, "Moss gardens under changing light", arxiv="2101.01234")["rec"]
    assert rec["published"] == "published" and rec["venue"] == "Pretend Letters 4 (2022)"


def test_arxiv_title_search_and_stamp(monkeypatch):
    monkeypatch.setattr(lookup.time, "sleep", lambda s: None)
    lk = lookup.Lookup(FakeWeb({"search_query=ti:": (200, ARXIV_FEED.format(more=""))}), cache={})
    assert lk.by_arxiv_title("Moss Gardens under Changing Light", "A. Example")["arxiv"] == "2101.01234"
    assert lk.by_arxiv_title("Harbour bells at night", "A. Example") is None
    assert lookup.stamp("text\narXiv:2101.01234v2 [cs.LG] 5 Jan 2021\nmore") == "2101.01234"
    assert lookup.stamp("[12] A. Example. Moss. arXiv:2101.01234, 2021.") is None
    assert lookup.printed("10.1234/moss.1", "doi 10.1234/\nmoss.1") and not lookup.printed("10.1234/x", "nothing")


def test_trouble_is_not_no_record(monkeypatch):
    monkeypatch.setattr(lookup.time, "sleep", lambda s: None)
    lk = lookup.Lookup(FakeWeb({"crossref": (429, "")}), cache={})
    assert lookup.identify(lk, "Moss gardens under changing light", "A. Example")["rec"] is None and lk.trouble
    lk = lookup.Lookup(FakeWeb({}), cache={})
    assert lookup.identify(lk, "Moss gardens under changing light", "A. Example")["rec"] is None and not lk.trouble


def test_names_and_dois_printed_on_page_one():
    rec = {"title": "Counting Moss on Quiet Walls", "authors": ["Ada Example", "Bo Li"], "year": 2018}
    assert not lookup.accept(rec["title"], None, None, rec)
    assert not lookup.accept(rec["title"], None, None, rec, "Counting Moss on Quiet Walls, by somebody else, li")
    assert lookup.accept(rec["title"], None, None, rec, "COUNTING MOSS ON QUIET WALLS\nA. Example and B. Li")
    assert lookup.doi_on("JOURNAL OF MOSS\nhttps://doi.org/10.5555/moss.7\nCounting Moss") == "10.5555/moss.7"
    assert lookup.doi_on("doi: 10.5555/a.1 and also doi.org/10.5555/b.2") is None       # which one is its own?
    assert lookup.doi_on("as shown in [3]") is None
