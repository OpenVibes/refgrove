"""Stand-ins for GROBID, Ollama and the internet. PDF reading, matching, grouping and the map are the real engine."""
import copy
import hashlib
import importlib.util
import re
from pathlib import Path

import httpx
import numpy as np

from refgrove_server.engine import pdf as epdf
from refgrove_server.services import Services

_spec = importlib.util.spec_from_file_location("makepdf", Path(__file__).parent.parent / "engine" / "makepdf.py")
makepdf = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(makepdf)

WORDS = {
    "moss": "moss greenhouse light growth colour patches garden",
    "tide": "tide ocean buoy salinity current harbour waves",
    "bells": "bells tower acoustics ringing bronze metal sound",
}


def spec(title, theme="moss", authors=("Ada Example", "Bo Sample"), year=2022, refs=(), **kw):
    """What GROBID would read from the made-up paper."""
    return {"title": title, "authors": [{"name": a, "orcid": None} for a in authors], "abstract": f"{title}. We study {WORDS[theme]}. " * 4,
            "doi": None, "arxiv": None, "year": year, "venue": "Journal of Pretend Studies", "keywords": [theme], "sections": [{"title": "Results", "page": 2}],
            "code": [], "data": [],
            "references": [{"n": i, "raw": r.get("title", ""), "title": None, "authors": [], "year": None, "venue": None, "doi": None, "arxiv": None,
                            "pages_cited": [2], **r} for i, r in enumerate(refs, 1)], **kw}


def record(title, authors=("Ada Example",), year=2022, **kw):
    """What the online catalogues would say about a work."""
    doi, arxiv = kw.get("doi"), kw.get("arxiv")
    links = ([{"kind": "doi", "label": "DOI", "url": f"https://doi.org/{doi}"}] if doi else []) + (
        [{"kind": "arxiv", "label": "arXiv", "url": f"https://arxiv.org/abs/{arxiv}"}] if arxiv else [])
    return {"doi": None, "arxiv": None, "title": title, "authors": list(authors), "year": year, "venue": None, "kind": "journal",
            "published": "published", "world_citations": None, "open_pdf": None, "published_version": None, "references": [],
            "links": links, **kw}


def pdf(s, pages=4, salt=""):
    body = s["abstract"] + " " + salt
    first = [(s["title"], 18, 60, 90, True), (", ".join(a["name"] for a in s["authors"]), 11, 60, 125, False), ("Abstract", 11, 60, 175, True)]
    front = s.get("front", " ".join(x for x in (s["doi"] and f"https://doi.org/{s['doi']}", s["arxiv"] and f"arXiv:{s['arxiv']}v1 [cs.LG] 1 Jan 2021") if x))
    first += [(front, 9, 60, 50, False)] if front else []
    rest = [[(f"{p} Results", 12, 60, 72, True)] + makepdf.body_lines(body + f" Page {p} marker{p}.", top=95) for p in range(2, pages + 1)]
    return makepdf.make_pdf([first + makepdf.body_lines(body, top=192)] + rest)


class FakeLookup:
    def __init__(self, svc):
        self.svc, self.trouble = svc, False

    def by_doi(self, doi):
        return self._answer("doi", doi)

    def by_arxiv(self, a):
        return self._answer("arxiv", a)

    def by_title(self, title, first=None, year=None, full=True, page=""):
        return self._answer("title", title)

    def by_arxiv_title(self, title, first=None, year=None, page=""):
        return self._answer("arxiv title", "arxiv: " + title)

    def _answer(self, how, key):
        self.svc.looked_up.append((how, key))
        self.trouble = self.trouble or self.svc.throttled
        rec = None if self.svc.throttled else self.svc.online.get(key)
        return copy.deepcopy(rec)

    def resolve(self, text):
        return self.svc.open_copies.get(text, {"title": None, "pdf_url": None, "url": text, "why": "No open PDF copy is available."})


class FakeServices(Services):
    def __init__(self, settings, cache_dir=None):
        super().__init__(settings, cache_dir)
        self.specs, self.online, self.open_copies, self.looked_up, self.files = {}, {}, {}, [], {}
        self.grobid_up = self.ollama_up = self.llm_up = True
        self.grobid_chokes = False
        self.embeds, self.throttled = 0, False

    def make(self, title, theme="moss", pages=4, salt="", **kw):
        s = spec(title, theme, **kw)
        data = pdf(s, pages, salt)
        self.specs[hashlib.sha256(data).hexdigest()] = s
        return data

    def read_pdf(self, path):                   # in this process: quicker (test_server_real has the real way)
        return epdf.read(str(path))

    def cover_pdf(self, path, width=480):
        return epdf.cover(str(path), width=width)

    def grobid_alive(self):
        return "0.9.1" if self.grobid_up else None

    def grobid_process(self, pdf_bytes):
        if not self.grobid_up:
            raise OSError("down")
        if self.grobid_chokes:
            r = httpx.Response(500, request=httpx.Request("POST", "http://grobid/"))
            raise httpx.HTTPStatusError("500", request=r.request, response=r)
        return hashlib.sha256(pdf_bytes).hexdigest()

    def grobid_parse(self, tei):
        return dict(self.specs.get(tei) or spec("Untitled Example Paper")) if tei else spec(None)

    def lookup(self, *, openalex_key=None, contact=None):
        return FakeLookup(self)

    def download_pdf(self, url, dest, max_bytes=None):
        dest.write_bytes(self.files[url])
        return url, "application/pdf", len(self.files[url])

    def _vec(self, texts):
        if not self.ollama_up:
            raise OSError("down")
        out = np.zeros((len(texts), 96), dtype=np.float32)
        for k, t in enumerate(texts):
            for w in re.findall(r"[a-z]{3,}", t.lower()):
                out[k, int(hashlib.md5(w.encode()).hexdigest(), 16) % 96] += 1
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-6)

    def embed_papers(self, papers):
        self.embeds += len(papers)
        return self._vec([f"{p['title']} {p['abstract'] or p['text']}" for p in papers])

    def embed_queries(self, texts, kind="paper"):
        return self._vec(texts)

    def embed_passages(self, texts):
        return self._vec(texts)

    def ollama_models(self):
        return self.ollama_up, {self.settings.embed_model.lower(), self.settings.model.lower()}

    def llm_ask(self, prompt, schema=None, system=None, temperature=0):
        raise OSError("no local model in tests")

    def summarise(self, paper):
        if not self.llm_up:
            raise OSError("down")
        return {"tldr": f"In short: {paper['title']}.", "problem": "p", "approach": "a", "data": None, "findings": "f", "limits": None, "keywords": ["extra"]}

    def llm_stream(self, prompt, system=None, temperature=0):
        yield from ("It grows ", "with light ", "[1].")
