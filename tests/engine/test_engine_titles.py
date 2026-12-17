from makepdf import paper_pdf
from refgrove_server.engine import grobid, pdf, titles

TEI = """<?xml version="1.0" encoding="UTF-8"?>
<TEI xmlns="http://www.tei-c.org/ns/1.0">
<teiHeader><fileDesc><titleStmt><title level="a" type="main">Moss Gardens Under Changing Light</title></titleStmt>
<publicationStmt><date type="published" when="2023-04-01">2023</date></publicationStmt>
<sourceDesc><biblStruct><analytic>
 <author><persName><forename type="first">Ada</forename><surname>Example</surname></persName><idno type="ORCID">0000-0002-1825-0097</idno></author>
 <author><persName><forename type="first">Bo</forename><surname>Sample</surname></persName></author>
 <idno type="DOI">10.1234/MOSS.2023.1</idno></analytic>
 <monogr><title level="j">Journal of Pretend Botany</title><imprint><date when="2023"/></imprint></monogr>
</biblStruct></sourceDesc></fileDesc>
<profileDesc><textClass><keywords><term>moss</term><term>light</term></keywords></textClass>
<abstract><div><p>We study moss.</p><p>It grows.</p></div></abstract></profileDesc></teiHeader>
<text><body>
 <div><head n="1" coords="2,1,1,1,1">Introduction</head><p>Moss is green <ref type="bibr" target="#b0" coords="2,3,3,3,3">[1]</ref>.
 Code at https://github.com/example/moss-light.</p></div>
</body><back><div type="references"><listBibl>
 <biblStruct xml:id="b0"><analytic><title level="a">Light and moss: a review</title>
  <author><persName><forename>Cy</forename><surname>Writer</surname></persName></author></analytic>
  <monogr><title level="j">Pretend Reviews</title><imprint><date when="2019"/></imprint></monogr>
  <note type="raw_reference">C. Writer, Light and moss: a review, Pretend Reviews, 2019. doi:10.9999/pr.2019.7.</note></biblStruct>
 <biblStruct xml:id="b1"><monogr><title level="m">A book about soil</title><imprint><date when="2010"/></imprint></monogr>
  <note type="raw_reference">D. Author. A book about soil. arXiv:2101.01234v2, 2010.</note></biblStruct>
</listBibl></div></back></text></TEI>"""


def test_grobid_parse():
    g = grobid.parse(TEI)
    assert g["title"] == "Moss Gardens Under Changing Light"
    assert g["authors"][0] == {"name": "Ada Example", "orcid": "0000-0002-1825-0097"}
    assert g["doi"] == "10.1234/moss.2023.1" and g["year"] == 2023 and g["venue"] == "Journal of Pretend Botany"
    assert g["abstract"] == "We study moss.\n\nIt grows." and g["keywords"] == ["moss", "light"]
    assert g["sections"] == [{"title": "1 Introduction", "page": 2}]
    assert g["code"] == ["https://github.com/example/moss-light"]
    r0, r1 = g["references"]
    assert r0["n"] == 1 and r0["title"] == "Light and moss: a review" and r0["authors"] == ["Cy Writer"]
    assert r0["doi"] == "10.9999/pr.2019.7" and r0["year"] == 2019 and r0["pages_cited"] == [2]
    assert r1["arxiv"] == "2101.01234" and r1["title"] == "A book about soil"
    assert grobid.parse("<not xml")["title"] is None


def test_grobid_process_retries(monkeypatch):
    calls = []

    class R:
        def __init__(self, code):
            self.status_code, self.text = code, "<TEI/>"

        def raise_for_status(self):
            pass

    def post(url, **kw):
        calls.append(url)
        return R(503 if len(calls) == 1 else 200)

    monkeypatch.setattr(grobid.httpx, "post", post)
    monkeypatch.setattr(grobid.time, "sleep", lambda s: None)
    assert grobid.process("http://grobid:8070", b"%PDF") == "<TEI/>" and len(calls) == 2


def test_junk_and_cleaning():
    for junk in ["Microsoft Word - final2.docx", "Accepted: 30 May 2025", "Journal of Pretend Botany",
                 "Contents lists available at ScienceDirect", "IEEE Transactions on Moss", "Research Article", "arXiv:2101.01234v2"]:
        assert titles.is_junk(titles.clean(junk)), junk
    assert not titles.is_junk("Moss Gardens Under Changing Light")
    assert titles.clean("MOSS GARDENS UNDER CHANGING LIGHT WITH LED", "We use LED lamps.") == "Moss Gardens under Changing Light with LED"
    assert titles.clean("Moss gar- dens and ﬁelds∗") == "Moss gardens and fields"
    assert titles.clean("Moss Gardens Under Changing Light 1") == "Moss Gardens Under Changing Light"
    for kept in ("What Children Forget Overnight at Ages 5 to 9", "Fine-Tuning Llama 3", "Moss Growth, Part 2", "Moss Gardens 2"):
        assert titles.clean(kept) == kept


def test_norm_and_same():
    assert titles.norm("Mössé: Gardens & Light!") == "mosse gardens and light"
    a = "Moss gardens under changing light"
    assert titles.same(a, a.upper()) == 1.0
    assert titles.same(a, a + ": a simple growth model") >= 0.93
    assert titles.same(a, "Fern gardens under steady shade") < 0.8


def test_candidates_and_decide(tmp_path):
    f = tmp_path / "x.pdf"
    f.write_bytes(paper_pdf(meta_title="Microsoft Word - final2.docx"))
    r = pdf.read(f)
    g = {"title": "Moss Gardens Under Changing Light: A Simple Growth Model"}
    cands = titles.candidates(r, g, "2301.00001v1.pdf")
    assert all(c["source"] != "metadata" for c in cands)
    d = titles.decide(cands, r["texts"][0])
    assert d["title"] == g["title"] and not d["needs_check"] and d["confidence"] >= 0.7
    only_file = titles.decide(titles.candidates({"texts": [""], "lines": [], "meta": {}}, None, "moss_light_paper_final.pdf"), "")
    assert only_file["needs_check"] and only_file["source"] == "filename"
    assert titles.decide([], "")["title"] is None


def test_decide_asks_when_unsure():
    cands = [{"title": "Banner Words of Some Kind", "source": "layout", "score": 0.5},
             {"title": "Moss Gardens Under Changing Light", "source": "grobid", "score": 0.55}]
    page = "Banner Words of Some Kind\nMoss Gardens Under Changing Light\nAda Example"
    seen = []

    def ask(prompt, schema):
        seen.append(prompt)
        return {"title": "Moss Gardens Under Changing Light"}

    d = titles.decide(cands, page, ask=ask)
    assert seen and "<page>" in seen[0]
    assert d["title"] == "Moss Gardens Under Changing Light" and d["source"] == "ai"


def test_titles_that_differ_by_a_number_are_different_works():
    for a, b in (("Moss Growth Under Lamps, Part 1", "Moss Growth Under Lamps, Part 2"), ("Moss Growth Under Lamps", "Moss Growth Under Lamps II"),
                 ("MossNet-3: Larger Gardens Learn Faster", "MossNet-4: Larger Gardens Learn Faster")):
        assert titles.same(a, b) < 0.9
    assert titles.same("Moss Growth Under Lamps in 2020", "Moss growth under lamps in 2020: a longer subtitle here") >= 0.93


def test_authors_run_onto_a_title_come_off():
    names = ["Ada Example", "B.C. Sample", "Dana Pretend"]
    t = "Counting Moss on Quiet Walls: A Survey"
    assert titles.without_authors(f"{t} Ada Example Dr. B.C. Sample Dr. Dana Pretend", names) == t
    assert titles.without_authors(t, names) == t
    assert titles.without_authors("What Walls Taught Us About the Moss of Dana", names) == "What Walls Taught Us About the Moss of Dana"
