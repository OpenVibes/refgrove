"""The made-up demo library: shape, honesty (nothing real in it) and its PDFs. Fast: no server, no network, no Ollama."""
from __future__ import annotations

import importlib.util
import json
import re
from pathlib import Path

import numpy as np
import pypdfium2 as pdfium
import pytest

HERE = Path(__file__).resolve().parents[2] / "refgrove_server" / "demo_data"
norm = lambda s: re.sub(r"\s+", " ", s.replace("­", "")).strip().lower()  # noqa: E731


class Data:
    def __init__(self, lib: dict) -> None:
        self.__dict__.update(lib)
        self.by_id = {p["id"]: p for p in lib["papers"]}
        self.work_by_id = {w["id"]: w for w in lib["works"]}


@pytest.fixture(scope="module")
def lib() -> dict:
    return json.loads((HERE / "library.json").read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def data(lib) -> Data:
    return Data(lib)


@pytest.fixture(scope="module")
def pdfs():
    spec = importlib.util.spec_from_file_location("demo_pdfs", HERE / "pdfs.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_counts(lib):
    papers = lib["papers"]
    assert len(papers) == 150
    assert len(lib["fields"]) == 8
    assert all(2 <= len(f["topics"]) <= 4 for f in lib["fields"])
    assert min(p["year"] for p in papers) == 2011 and max(p["year"] for p in papers) <= 2026
    assert sum(p["mine"] for p in papers) == 2
    assert 10 <= sum(p["starred"] for p in papers) <= 14
    assert 6 <= sum(p["later"] for p in papers) <= 10
    assert sum(p["needs_check"] for p in papers) == 2
    assert sum(len(p["files"]) == 2 for p in papers) == 3
    assert len(lib["works"]) >= 200
    assert len(lib["answers"]) == 12 and sum(not a.get("enough", True) for a in lib["answers"]) == 1
    assert 8 <= len({t for p in papers for t in p["tags"]}) <= 12
    preprints = [p for p in papers if p["published"] != "published"]
    assert 0.10 <= len(preprints) / 150 <= 0.20 and any(p["published_version"] for p in preprints)


def test_ids_titles_and_names(lib):
    papers, works = lib["papers"], lib["works"]
    ids = [p["id"] for p in papers] + [w["id"] for w in works]
    assert len(ids) == len(set(ids))
    titles = [norm(p["title"]) for p in papers] + [norm(w["title"]) for w in works]
    assert len(titles) == len(set(titles))
    for f in lib["fields"]:
        assert f["name"][0].isupper() and f["name"].split(" ", 1)[1] == f["name"].split(" ", 1)[1].lower(), f["name"]
        for t in f["topics"]:
            assert t["name"][0].isupper() and t["name"][1:] == t["name"][1:].lower(), t["name"]
            assert 6 <= len(t["keywords"]) <= 8 and all(k == k.lower() for k in t["keywords"])
            assert t["about"][0].isupper() and t["about"].endswith("."), t["about"]


def test_fields_and_topics_match(lib):
    topics = {(f["name"], t["name"]) for f in lib["fields"] for t in f["topics"]}
    for p in lib["papers"]:
        assert (p["field"], p["topic"]) in topics, p["id"]
    for f in lib["fields"]:
        assert sum(p["field"] == f["name"] for p in lib["papers"]) >= 15


def test_abstracts(lib):
    for p in lib["papers"]:
        n = len(p["abstract"].split())
        assert 110 <= n <= 170, (p["id"], n)
        assert re.search(r"\d", p["abstract"]), p["id"]
        p["abstract"].encode("cp1252")
        p["title"].encode("cp1252")
        for a in p["authors"]:
            a.encode("cp1252")


def test_references(data):
    cited: dict[str, int] = {}
    for p in data.papers:
        refs = p["references"]
        assert 12 <= len(refs) <= 30, p["id"]
        lib_refs = [r for r in refs if r.get("paper")]
        assert len(lib_refs) <= 12, p["id"]
        for r in refs:
            assert bool(r.get("paper")) != bool(r.get("work")), (p["id"], r)
            if r.get("paper"):
                q = data.by_id[r["paper"]]                  # resolves
                assert q["year"] <= p["year"] and q["id"] != p["id"], (p["id"], q["id"])   # nobody cites the future
                assert not q["later"] or p["later"], (p["id"], q["id"])                   # held-back papers are not in the library yet
            else:
                w = data.work_by_id[r["work"]]
                assert w["year"] <= p["year"], (p["id"], w["id"])
                cited[w["id"]] = cited.get(w["id"], 0) + 1
    assert sum(1 for n in cited.values() if n >= 3) >= 40
    assert max(cited.values()) <= 12
    assert 0.2 <= sum(w["open_pdf"] for w in data.works) / len(data.works) <= 0.45
    assert sum(len([r for r in p["references"] if r.get("paper")]) for p in data.papers) / 150 >= 4


def test_nothing_real(lib):
    deny = ["google", "amazon", "microsoft", "apple inc", "openai", "anthropic", "facebook", "meta ai", "nvidia", "deepmind", "tesla", "samsung",
            "elsevier", "springer", "wiley", "ieee", "acm ", "pnas", "lancet", "plos", "sigmod", "neurips", "icml", "cvpr",
            "imagenet", "mnist", "cifar", "coco ", "wikipedia", "github", "kaggle", "raft", "paxos", "spanner", "cassandra", "postgres", "mysql",
            "kubernetes", "linux", "microsoft windows", "android", "iphone", "bert", "gpt", "llm", "transformer", "tensorflow", "pytorch", "arduino",
            "raspberry", "einstein", "turing", "darwin", "hinton", "bengio", "lecun", "united states", "europe", "india", "china",
            "london", "paris", "berlin", "tokyo", "new york", "california", "harvard", "stanford", "oxford", "cambridge", "mit ",
            # real people a made-up name once matched, and journals it once sounded like
            "abel tesfaye", "gareth pugh", "ravi sundaram", "radu ionescu", "cell letters", "cell reports"]
    blob = []
    for p in lib["papers"]:
        blob += [p["title"], p["venue"] or "", p["abstract"], p["tldr"], p.get("note") or "", *p["authors"], *p["keywords"], *p["tags"]]
        blob += [json.dumps(p["summary"])]
    for w in lib["works"]:
        blob += [w["title"], w["venue"] or "", *w["authors"]]
    for f in lib["fields"]:
        blob += [f["name"]] + [json.dumps(t) for t in f["topics"]]
    blob += [json.dumps(a) for a in lib["answers"]]
    text = " " + norm(" ".join(blob)) + " "
    for word in deny:
        hit = re.search(rf"(?<![a-z]){re.escape(word.strip())}(?![a-z])", text) if word.endswith(" ") or " " in word else re.search(rf"\b{re.escape(word)}\b", text)
        assert not hit, f"real-world name in the library: {word!r} near {text[max(0, hit.start() - 40):hit.end() + 40]!r}"


def test_venues_are_invented(lib):
    venues = {p["venue"] for p in lib["papers"] if p["venue"]} | {w["venue"] for w in lib["works"] if w["venue"]}
    venues |= {p["published_version"]["venue"] for p in lib["papers"] if p["published_version"]}
    assert len(venues) >= 15
    for v in venues:
        assert not re.search(r"\b(nature|science|lancet|pnas|journal of the american)\b", v.lower()), v


def test_identifiers(lib):
    for p in lib["papers"]:
        if p["doi"]:
            assert re.fullmatch(r"10\.5555/[\w.\-]+", p["doi"]), p["doi"]
        if p["arxiv"]:
            assert re.fullmatch(r"\d{4}\.9\d{4}", p["arxiv"]), p["arxiv"]
        assert "/" not in p["id"] and p["id"] == p["id"].lower()
    for w in lib["works"]:
        if w["doi"]:
            assert w["doi"].startswith("10.5555/"), w["doi"]
        if w["arxiv"]:
            assert re.fullmatch(r"\d{4}\.9\d{4}", w["arxiv"]), w["arxiv"]
    assert len({p["doi"] for p in lib["papers"] if p["doi"]}) == sum(bool(p["doi"]) for p in lib["papers"])


def test_answers_point_at_real_pages(data):
    for a in data.answers:
        marks = {int(m) for m in re.findall(r"\[(\d+)\]", a["answer"])}
        assert marks and marks <= set(range(1, len(a["sources"]) + 1)), a["question"]
        assert 2 <= len(re.findall(r"[.!?](?:\s|$)", a["answer"])) <= 4, a["question"]
        for s in a["sources"]:
            p = data.by_id[s["paper"]]
            assert 1 <= s["page"] <= p["pages"] - 1, (p["id"], s["page"])


def test_vectors_match(lib):
    z = np.load(HERE / "vectors.npz", allow_pickle=False)
    ids = [str(i) for i in z["ids"]]
    assert ids == [p["id"] for p in lib["papers"]] or sorted(ids) == sorted(p["id"] for p in lib["papers"])
    n = len(ids)
    assert z["vectors"].dtype == np.float16 and z["vectors"].shape[0] == n and z["vectors"].shape[1] >= 256
    norms = np.linalg.norm(z["vectors"].astype(np.float32), axis=1)
    assert np.allclose(norms, 1.0, atol=0.01)
    assert z["map2"].shape == (n, 2) and z["map3"].shape == (n, 3)
    for m in (z["map2"], z["map3"]):
        assert np.isfinite(m).all() and m.min() >= -1.0001 and m.max() <= 1.0001
        assert m.max() - m.min() > 1.6                       # the map fills its square
    assert str(z["model"]).strip()
    # papers of one field sit together on the map
    field = {p["id"]: p["field"] for p in lib["papers"]}
    f = np.array([field[i] for i in ids])
    d = np.linalg.norm(z["map2"][:, None] - z["map2"][None], axis=2)
    np.fill_diagonal(d, 9)
    near = np.argsort(d, axis=1)[:, :6]
    assert (f[near] == f[:, None]).mean() > 0.85


SAMPLE = ["listening-for-rain", "tree-pits-too-small", "counting-quorums-three-replicas", "hot-nights-fragmented-sleep", "pen-pressure-robot-hand-writes"]


def test_pdfs_open_with_the_right_pages_title_and_answers(data, pdfs, tmp_path):
    ids = list(dict.fromkeys(SAMPLE + [s["paper"] for a in data.answers for s in a["sources"]][:6]))
    looks = set()
    for pid in ids:
        p = data.by_id[pid]
        out = tmp_path / f"{pid}.pdf"
        pdfs.write_pdf(data, p, out)
        doc = pdfium.PdfDocument(str(out))
        assert len(doc) == p["pages"], pid
        text = [norm(doc[i].get_textpage().get_text_range()) for i in range(len(doc))]
        assert norm(p["title"]) in text[0][:1500], pid
        for s in p["sections"]:
            assert norm(s["title"]) in text[s["page"] - 1], (pid, s)
        looks.add(text[0][:40])
        for r in p["references"][:3]:
            o = data.by_id.get(r.get("paper")) or data.work_by_id.get(r.get("work"))
            assert norm(o["title"]) in " ".join(text), (pid, o["id"])
    for a in data.answers:
        for s in a["sources"]:
            if s["paper"] in ids:
                doc = pdfium.PdfDocument(str(tmp_path / f"{s['paper']}.pdf"))
                assert norm(s["text"]) in norm(doc[s["page"] - 1].get_textpage().get_text_range()), s
    assert len(looks) == len(ids)


def test_preprint_look_and_determinism(data, pdfs, tmp_path):
    p = data.by_id["hot-nights-fragmented-sleep"]
    a, b, c = tmp_path / "a.pdf", tmp_path / "b.pdf", tmp_path / "c.pdf"
    pdfs.write_pdf(data, p, a)
    pdfs.write_pdf(data, p, b)
    pdfs.write_pdf(data, p, c, layout="preprint")
    assert a.read_bytes() == b.read_bytes()
    assert c.read_bytes() != a.read_bytes()
    doc = pdfium.PdfDocument(str(c))
    assert len(doc) == p["pages"] and norm(p["title"]) in norm(doc[0].get_textpage().get_text_range())[:1500]
