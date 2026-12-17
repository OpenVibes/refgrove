import numpy as np

from refgrove_server.engine import cite, embed, kinds, llm, passages


def test_embedder_batches_and_normalises():
    sent = []

    def post(path, body):
        sent.append(body)
        return {"embeddings": [[3.0, 4.0, 0.0] for _ in body["input"]]}

    e = embed.Embedder("http://ollama:11434", post=post, batch=2)
    v = e.papers([{"title": "Moss", "abstract": "Green."}, {"title": "Fern", "abstract": ""}, {"title": "X", "text": "body " * 400}])
    assert v.shape == (3, 3) and v.dtype == np.float32 and np.allclose(np.linalg.norm(v, axis=1), 1)
    assert len(sent) == 2 and sent[0]["keep_alive"] == embed.KEEP_ALIVE and sent[0]["model"] == embed.DEFAULT_MODEL
    assert sent[0]["input"][0] == "Title: Moss\n\nAbstract: Green."
    assert len(sent[1]["input"][0].split()) == 303  # "Title: X", "Abstract:" and the first 300 words
    e.queries(["moss light"], kind="passage")
    assert sent[-1]["input"][0].startswith("Instruct: ") and "\nQuery: moss light" in sent[-1]["input"][0]


def test_calibrate_and_score():
    rng = np.random.default_rng(1)
    v = embed.normalise(rng.normal(size=(50, 16)).astype(np.float32))
    cal = embed.calibrate(v)
    assert embed.score(cal["typical"], cal) == 0.5 and embed.score(1.0, cal) == 1.0
    assert 0 <= embed.score(-1.0, cal) < 0.5


def test_llm_body_and_summary():
    bodies = []

    def post(path, body):
        bodies.append(body)
        return {"message": {"content": '{"tldr": "Moss grows.", "problem": "p", "approach": "a", "data": null, '
                                       '"findings": "f", "limits": "none", "keywords": ["moss"]}'}}

    m = llm.Llm("http://ollama:11434", post=post)
    s = llm.summarise({"title": "Moss", "abstract": "Moss grows.", "texts": ["1 Introduction\nMoss.\n5 Conclusion\nIt grew."]}, m.ask)
    b = bodies[0]
    assert b["think"] is False and b["keep_alive"] == "1m" and b["format"]["type"] == "object" and b["stream"] is False
    assert b["messages"][0]["role"] == "system" and "<paper>" in b["messages"][1]["content"]
    assert s["tldr"] == "Moss grows." and s["data"] is None and s["limits"] is None and s["keywords"] == ["moss"]
    assert llm.parse_json("<think>x</think> here {\"a\": 1} trailing") == {"a": 1}


def test_split_skips_references():
    body = "Moss grows in light. " * 60
    pages = [body, body + "\nReferences\n[1] Someone. A paper. 2020.", "[2] Another. 2021."]
    ps = passages.split(pages)
    assert ps and all("Someone" not in p["text"] for p in ps)
    assert {p["page"] for p in ps} == {1, 2}
    assert all(len(p["text"].split()) <= 300 for p in ps)


def _run(question, hits, chunks):
    return list(passages.answer(question, hits, lambda prompt, system: iter(chunks)))


def test_answer_cites_and_refuses():
    hits = [{"paper_id": 7, "page": 3, "text": "Moss doubles in size under blue light.", "title": "Moss"}]
    ev = _run("What does blue light do?", hits, ["Moss dou", "bles [1] and fern [4]."])
    assert ev[0]["type"] == "sources" and ev[0]["sources"][0]["page"] == 3
    done = ev[-1]
    assert done["type"] == "done" and done["enough"] and "[1]" in done["answer"] and "[4]" not in done["answer"]
    ev = _run("Who won the cup?", hits, ["NOT_IN", "_SOURCES"])
    assert ev[-1]["enough"] is False and ev[-1]["answer"] == passages.NO_ANSWER
    assert all("NOT_IN" not in e.get("text", "") for e in ev)
    assert _run("x", [], [])[-1]["enough"] is False
    assert _run("x", hits, ["[1] Moss doubles in size [1]."])[-1]["answer"] == "Moss doubles in size [1]."
    assert _run("x", hits, ["[1] reports that moss doubles [1]."])[-1]["answer"].startswith("[1] reports")


def test_tables_are_not_prose():
    assert passages.is_table("Method A B C PatchCore 99.1 98.0 97.2 PaDiM 95.3 97.5 90.1 Ours 99.6 98.9 98.0 Mean 98.0 98.1 95.1 Std 1 2 3 4")
    assert not passages.is_table("PatchCore reaches an AUROC of 99.1 on the 15 categories, and 98.0 when only 10 % of the memory bank is kept in use.")


PAPERS = [{"id": 1, "title": "Moss & Light: 50% of {Gardens}", "authors": [{"name": "Ada van Example"}, {"name": "Bo Sample"}],
           "year": 2023, "venue": "Journal of Pretend Botany", "doi": "10.1111/aaa", "kind": "journal", "published": "published"},
          {"id": 2, "title": "Growth curves", "authors": ["Bo Sample"], "year": 2021, "arxiv_id": "2101.01234",
           "kind": "preprint", "published": "preprint",
           "published_version": {"doi": "10.2/bbb", "title": "Growth curves for patches", "venue": "Pretend Letters", "year": 2022}},
          {"id": 3, "title": "Unpublished thing", "authors": [], "year": None, "kind": "preprint", "published": "preprint"}]


def test_cite_styles():
    bib = cite.render(PAPERS, "bibtex")
    assert "@article{vanexample2023moss," in bib.replace("van example", "vanexample") or "@article{example2023moss," in bib
    assert r"\&" in bib and r"50\%" in bib and r"\{Gardens\}" in bib
    assert cite.bibtex_keys(PAPERS) == cite.bibtex_keys(PAPERS)
    for style in cite.STYLES:
        out = cite.render(PAPERS, style)
        assert "Growth curves" in out
    assert cite.render(PAPERS[:1], "ieee").startswith("[1] A. van Example and B. Sample,")
    kept, left, swapped = cite.published_only(PAPERS)
    assert [p["title"] for p in kept] == [PAPERS[0]["title"], "Growth curves for patches"]
    assert left[0]["id"] == 3 and swapped[0]["id"] == 2


def test_kinds():
    paper = ["Moss Gardens\nAda Example, Example University\nAbstract\nWe study moss. Keywords: moss, light\n1 Introduction\n"
             + "Moss grows [1], [2] as shown by Example et al. (2020). " * 20,
             "2 Method\nWe measured. Figure 1 shows it. Table 2.\n3 Results\n" + "Values rose [3]. " * 50,
             "4 Conclusion\nIt works.\nReferences\n[1] A. Example. Moss. Journal of Pretend Botany, 2020. doi:10.1111/aaa\n" * 3]
    assert kinds.is_paper(kinds.facts(paper))["verdict"] == "paper"
    receipt = ["Tax Invoice\nOrder number 12345\nQty Unit price\nSubtotal 20.00\nTotal amount 23.00\nPayment method: card\n"
               "Thank you for your order"]
    r = kinds.is_paper(kinds.facts(receipt))
    assert r["verdict"] == "no" and r["why"]
    thesis = ["A Thesis submitted in partial fulfillment of the requirements for the degree of Master of Science\nAbstract\n"
              + "Moss grows [1]. " * 80] + paper[1:]
    assert kinds.is_paper(kinds.facts(thesis))["verdict"] in ("paper", "unsure")
