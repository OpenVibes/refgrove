"""Online records of a paper (Crossref, OpenAlex, arXiv, Semantic Scholar). Polite, cached, and every call goes through `fetch`.

Online answers are data: they fill fields, they are never followed as instructions.
"""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import threading
import time
import xml.etree.ElementTree as ET
from urllib.parse import quote

from . import titles

VERSION = "1.0"
CROSSREF = "https://api.crossref.org/works"
OPENALEX = "https://api.openalex.org/works"
ARXIV = "https://export.arxiv.org/api/query"
S2 = "https://api.semanticscholar.org/graph/v1/paper"
GAPS = {"api.crossref.org": 1.0, "export.arxiv.org": 3.0, "api.openalex.org": 0.2, "api.semanticscholar.org": 1.5}
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"<>]+", re.I)
ARXIV_ID_RE = re.compile(r"(?<![\d.])(\d{4}\.\d{4,5})(?:v\d+)?(?![\d])|\b([a-z\-]+(?:\.[A-Z]{2})?/\d{7})\b", re.I)


def http_fetch(url, headers=None, timeout=20):
    """Default fetch: (status, text). No redirects to other hosts are needed for these APIs."""
    import httpx
    try:
        r = httpx.get(url, headers=headers or {}, timeout=timeout, follow_redirects=True)
        return r.status_code, r.text
    except httpx.HTTPError:
        return 0, ""


class DiskCache:
    """A dict-like cache: one JSON file per key in a folder."""

    def __init__(self, folder):
        self.folder = folder
        os.makedirs(folder, exist_ok=True)

    def _path(self, key):
        return os.path.join(self.folder, hashlib.sha1(key.encode()).hexdigest() + ".json")

    def get(self, key, default=None):
        try:
            with open(self._path(key)) as f:
                return json.load(f)["value"]
        except (OSError, ValueError, KeyError):
            return default

    def __contains__(self, key):
        return os.path.exists(self._path(key))

    def __setitem__(self, key, value):
        tmp = self._path(key) + ".tmp"
        with open(tmp, "w") as f:
            json.dump({"key": key, "value": value}, f)
        os.replace(tmp, self._path(key))


class Lookup:
    def __init__(self, fetch=http_fetch, openalex_key=None, contact=None, cache=None):
        self.fetch = fetch
        self.openalex_key = openalex_key
        self.contact = contact
        self.cache = cache if cache is not None else {}
        self._last = {}
        self._lock = threading.Lock()
        self.trouble = False  # set when a call was throttled or a host was down: "no record" then means nothing

    # --- plumbing
    def _get(self, url):
        """JSON or text of url, or None. Cached (including misses), rate-limited per host."""
        if url in self.cache:
            return self.cache.get(url)
        host = url.split("/")[2]
        gap = GAPS.get(host, 1.0)
        if host == "api.crossref.org" and "?" not in url:
            gap = 0.25      # one work by its DOI; searches keep the longer gap
        with self._lock:
            wait = self._last.get(host, 0) + gap - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            self._last[host] = time.monotonic()
        ua = f"Refgrove/{VERSION}" + (f" (mailto:{self.contact})" if self.contact else "")
        status, body = self.fetch(url, {"User-Agent": ua, "Accept": "application/json"})
        if status == 200:
            value = body
        elif status in (400, 404, 422):
            value = None
        else:  # throttled or down: don't remember it
            self.trouble = True
            return None
        self.cache[url] = value
        return value

    def _json(self, url):
        body = self._get(url)
        if not body:
            return None
        try:
            return json.loads(body)
        except ValueError:
            return None

    # --- lookups
    def by_doi(self, doi) -> dict | None:
        doi = clean_doi(doi)
        if not doi:
            return None
        cr = self._json(f"{CROSSREF}/{quote(doi, safe='/')}")
        rec = _from_crossref(cr["message"]) if cr and isinstance(cr.get("message"), dict) else None
        oa = self._openalex(f"{OPENALEX}/doi:{quote(doi, safe='/')}")
        if rec and oa:
            rec["world_citations"] = oa.get("world_citations")
            rec["open_pdf"] = oa.get("open_pdf")
            rec["links"] = _merge_links(rec["links"], oa["links"])
        return rec or oa

    def by_arxiv(self, arxiv_id) -> dict | None:
        m = ARXIV_ID_RE.search(arxiv_id or "")
        if not m:
            return None
        aid = m.group(1) or m.group(2)
        body = self._get(f"{ARXIV}?id_list={aid}")
        rec = _from_arxiv(body, aid) if body else None
        if rec and rec.get("doi"):
            pub = self.by_doi(rec["doi"])
            if pub and pub["published"] == "published" and titles.same(pub["title"], rec["title"]) >= 0.8:
                _add_published(rec, pub)
        return rec

    def by_arxiv_title(self, title, first_author=None, year=None, page="") -> dict | None:
        """The arXiv record with this title (for works that aren't in Crossref)."""
        words = titles.norm(title).split()
        if len(words) < 3:
            return None
        body = self._get(f"{ARXIV}?search_query=ti:%22{quote(' '.join(words[:14]))}%22&max_results=3")
        for rec in _arxiv_entries(body) if body else []:
            if accept(title, first_author, year, rec, page):
                return rec
        return None

    def by_title(self, title, first_author=None, year=None, full=True, page="") -> dict | None:
        if not title or len(titles.norm(title)) < 12:
            return None
        q = quote(title[:300])
        url = f"{CROSSREF}?query.bibliographic={q}&rows=5&select=DOI,title,author,issued,container-title,type,subtitle"
        if first_author:
            url += f"&query.author={quote(first_author)}"
        data = self._json(url)
        items = ((data or {}).get("message") or {}).get("items") or []
        for it in items:
            rec = _from_crossref(it)
            if rec and accept(title, first_author, year, rec, page):
                return (self.by_doi(rec["doi"]) if full and rec.get("doi") else None) or rec
        return None

    def _openalex(self, url):
        if self.openalex_key:
            url += ("&" if "?" in url else "?") + "api_key=" + quote(self.openalex_key)
        data = self._json(url)
        return _from_openalex(data) if data and data.get("id") else None

    def resolve(self, text) -> dict:
        """A pasted DOI / arXiv id / URL -> {"title","pdf_url","url","why"}; pdf_url only for an open copy."""
        s = (text or "").strip()
        if re.search(r"arxiv\.org/|^arxiv:", s, re.I) or re.fullmatch(r"\d{4}\.\d{4,5}(v\d+)?", s):
            m = ARXIV_ID_RE.search(s)
            if m:
                aid = m.group(1) or m.group(2)
                rec = self.by_arxiv(aid)
                return {"title": rec["title"] if rec else None, "pdf_url": f"https://arxiv.org/pdf/{aid}",
                        "url": f"https://arxiv.org/abs/{aid}", "why": None}
        m = DOI_RE.search(s)
        if m:
            rec = self.by_doi(m.group(0))
            url = f"https://doi.org/{clean_doi(m.group(0))}"
            if not rec:
                return {"title": None, "pdf_url": None, "url": url, "why": "No record found for this DOI."}
            if rec.get("open_pdf"):
                return {"title": rec["title"], "pdf_url": rec["open_pdf"], "url": url, "why": None}
            if rec.get("arxiv"):
                return {"title": rec["title"], "pdf_url": f"https://arxiv.org/pdf/{rec['arxiv']}", "url": url, "why": None}
            return {"title": rec["title"], "pdf_url": None, "url": url, "why": "No open copy is known."}
        if re.match(r"https?://", s):
            if re.search(r"\.pdf($|[?#])", s, re.I):
                return {"title": None, "pdf_url": s, "url": s, "why": None}
            return {"title": None, "pdf_url": None, "url": s, "why": "This link isn't a PDF, a DOI or an arXiv page."}
        return {"title": None, "pdf_url": None, "url": None, "why": "Not a DOI, arXiv id or link."}


def stamp(page) -> str | None:
    """The arXiv id printed up the side of page one, e.g. `arXiv:2101.00001v2 [cs.LG] 1 Jan 2021`."""
    m = re.search(r"ar\s?Xiv\s?:\s?(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?\s*\[[a-z\-]+(?:\.[A-Za-z\-]+)?\]", page or "")
    return m.group(1) if m else None


def doi_on(page) -> str | None:
    """The DOI a paper prints about itself: the only one on page one, near the top or the bottom."""
    text = page or ""
    found = {d for d in (clean_doi(m.group(1)) for m in re.finditer(r"(?:doi\.org/|\bdoi:?\s*)(10\.\d{4,9}/\S+)", text[:2500] + "\n" + text[-1200:], re.I)) if d}
    return found.pop() if len(found) == 1 else None


def printed(ident, text) -> bool:
    """Is this DOI or arXiv id really in the text? (line breaks inside it don't matter)"""
    return bool(ident) and ident.lower() in re.sub(r"\s+", "", text or "").lower()


def fits(title, page, rec) -> bool:
    """Does an online record belong to this paper: the same title, or its title is printed on page one."""
    if titles.same(title, rec.get("title")) >= 0.8:
        return True
    t = titles.norm(rec.get("title"))
    return len(t) >= 20 and t in titles.norm(page)


def identify(lk, title, first_author=None, year=None, doi=None, arxiv=None, page="", sure=(), search=True) -> dict:
    """The online record of a paper -> {"rec": record|None, "wrong": ["doi", "arxiv_id"]}.

    An identifier found in a PDF can belong to a work it cites, so a record counts only when it fits the paper;
    ids that don't fit are listed in `wrong`. `sure` names the ones a person typed in. With search=False the paper's own
    title is never sent anywhere: only its identifiers are looked up.
    """
    if doi and doi.lower().startswith("10.48550/arxiv."):
        arxiv, doi = arxiv or doi.lower().split("arxiv.", 1)[1], None
    lk.trouble = False
    wrong, rec, pre = [], None, None
    if doi:
        rec = lk.by_doi(doi)
        if rec and "doi" not in sure and not fits(title, page, rec):
            rec = None
            wrong.append("doi")
    if arxiv:
        pre = lk.by_arxiv(arxiv)
        if pre and "arxiv_id" not in sure and not fits(title, page, pre):
            pre = None
            wrong.append("arxiv_id")
    if pre and rec and rec["published"] == "published":
        _add_published(pre, rec)
    elif pre and not pre.get("published_version"):
        names = pre.get("authors") or []
        pub = lk.by_title(pre["title"], names[0] if names else first_author, pre.get("year") or year)
        if pub and pub["published"] == "published":
            _add_published(pre, pub)
        elif pre.get("venue"):  # the authors name the journal on arXiv
            pre["published_version"] = {"doi": pre.get("doi"), "title": pre["title"], "venue": pre["venue"], "year": pre["year"],
                                        "url": f"https://doi.org/{pre['doi']}" if pre.get("doi") else None}
    rec = pre or rec
    if not rec and search:
        rec = lk.by_title(title, first_author, year, page=page) or lk.by_arxiv_title(title, first_author, year, page=page)
    return {"rec": as_published(rec) if rec else None, "wrong": wrong}


def _add_published(rec, pub):
    rec["published_version"] = {"doi": pub["doi"], "title": pub["title"], "venue": pub["venue"], "year": pub["year"],
                                "url": f"https://doi.org/{pub['doi']}" if pub.get("doi") else None, "kind": pub.get("kind")}
    if pub.get("world_citations") is not None:
        rec["world_citations"] = pub["world_citations"]
    rec["references"] = pub.get("references") or rec.get("references") or []
    rec["links"] = _merge_links([l for l in pub.get("links") or [] if l["kind"] == "doi"], _merge_links(rec["links"], pub.get("links") or []))


def as_published(rec) -> dict:
    """A preprint that came out somewhere is a published work: it takes the venue, year and DOI it was published under
    and keeps its arXiv id and links."""
    pv = rec.get("published_version")
    if rec.get("published") != "preprint" or not pv:
        return rec
    return {**rec, "published": "published", "doi": pv.get("doi") or rec.get("doi"), "venue": pv.get("venue") or rec.get("venue"),
            "year": pv.get("year") or rec.get("year"), "kind": pv.get("kind") or "other",
            "published_version": {k: pv.get(k) for k in ("doi", "title", "venue", "year", "url")}}


def accept(title, first_author, year, rec, page="") -> bool:
    """A title hit counts only if the titles really match and the first author's surname or the year agrees, or one of its
    authors is named on the paper's first page."""
    if titles.same(title, rec.get("title")) < 0.93:
        return False
    sur = surname(first_author)
    rec_surnames = {surname(a) for a in (rec.get("authors") or [])[:3]}
    if sur and sur in rec_surnames:
        return True
    if page and any(len(s) > 3 for s in rec_surnames) and {s for s in rec_surnames if len(s) > 3} & set(titles.norm(page).split()):
        return True
    return bool(year and rec.get("year") and abs(int(year) - int(rec["year"])) <= 1)


def surname(name) -> str:
    if not name:
        return ""
    name = name.split(",")[0] if "," in name else name.split()[-1] if name.split() else ""
    return titles.norm(name)


def clean_doi(s):
    m = DOI_RE.search((s or "").replace(" ", ""))
    return m.group(0).rstrip(".,;)]}").lower() if m else None


KIND = {"journal-article": "journal", "proceedings-article": "conference", "posted-content": "preprint",
        "dissertation": "thesis", "book": "book", "book-chapter": "book", "monograph": "book", "report": "report",
        "article": "journal", "preprint": "preprint", "review": "journal", "book-section": "book"}


def _from_crossref(m) -> dict | None:
    title = " ".join((m.get("title") or [""])[:1]).strip()
    if not title:
        return None
    sub = (m.get("subtitle") or [""])[0] if m.get("subtitle") else ""
    if sub and titles.norm(sub) not in titles.norm(title):
        title = f"{title}: {sub}"
    title = _strip_tags(title)
    authors = [" ".join(x for x in (a.get("given"), a.get("family")) if x) or a.get("name", "") for a in m.get("author") or []]
    year = None
    for k in ("published-print", "published-online", "issued", "created"):
        parts = (m.get(k) or {}).get("date-parts") or [[None]]
        if parts and parts[0] and parts[0][0]:
            year = int(parts[0][0])
            break
    doi = (m.get("DOI") or "").lower() or None
    kind = KIND.get(m.get("type"), "other")
    venue = _strip_tags(" ".join((m.get("container-title") or [""])[:1])) or None
    arxiv = None
    if doi and doi.startswith("10.48550/arxiv."):
        arxiv = doi.split("arxiv.")[1]
        kind = "preprint"
    links = [{"kind": "doi", "label": "DOI", "url": f"https://doi.org/{doi}"}] if doi else []
    refs = [{"doi": (r.get("DOI") or "").lower() or None, "title": r.get("article-title") or r.get("volume-title"),
             "year": _int(r.get("year")), "raw": r.get("unstructured"), "author": r.get("author"),
             "venue": r.get("journal-title")} for r in m.get("reference") or []]
    return {"doi": doi, "title": title, "authors": [a for a in authors if a], "year": year, "venue": venue, "kind": kind,
            "published": "preprint" if kind == "preprint" else "published", "arxiv": arxiv,
            "world_citations": m.get("is-referenced-by-count"), "links": links, "open_pdf": None,
            "published_version": None, "references": refs}


def _from_openalex(w) -> dict | None:
    title = _strip_tags(w.get("title") or w.get("display_name") or "")
    if not title:
        return None
    doi = (w.get("doi") or "").replace("https://doi.org/", "").lower() or None
    loc = w.get("primary_location") or {}
    venue = ((loc.get("source") or {}).get("display_name")) or None
    oa = w.get("best_oa_location") or {}
    arxiv = None
    for l in w.get("locations") or []:
        m = ARXIV_ID_RE.search((l.get("landing_page_url") or "") if "arxiv" in (l.get("landing_page_url") or "") else "")
        if m:
            arxiv = m.group(1) or m.group(2)
    kind = KIND.get(w.get("type"), "other")
    links = [{"kind": "openalex", "label": "OpenAlex", "url": w["id"]}]
    if doi:
        links.insert(0, {"kind": "doi", "label": "DOI", "url": f"https://doi.org/{doi}"})
    if oa.get("pdf_url"):
        links.append({"kind": "pdf", "label": "Open PDF", "url": oa["pdf_url"]})
    return {"doi": doi, "title": title, "authors": [a.get("author", {}).get("display_name", "") for a in w.get("authorships") or []],
            "year": w.get("publication_year"), "venue": venue, "kind": kind,
            "published": "preprint" if kind == "preprint" else "published", "arxiv": arxiv,
            "world_citations": w.get("cited_by_count"), "links": links, "open_pdf": oa.get("pdf_url"),
            "published_version": None, "references": []}


def _from_arxiv(xml_text, aid) -> dict | None:
    return next((r for r in _arxiv_entries(xml_text, aid)), None)


def _arxiv_entries(xml_text, aid=None) -> list[dict]:
    ns = {"a": "http://www.w3.org/2005/Atom", "x": "http://arxiv.org/schemas/atom"}
    try:
        root = ET.fromstring(xml_text)
    except ET.ParseError:
        return []
    out = []
    for e in root.findall("a:entry", ns):
        title = re.sub(r"\s+", " ", e.findtext("a:title", "", ns) or "").strip()
        m = ARXIV_ID_RE.search((e.findtext("a:id", "", ns) or "").split("/abs/")[-1])
        eid = aid or (m and (m.group(1) or m.group(2)))
        if not title or title.lower() == "error" or not eid:
            continue
        doi = (e.findtext("x:doi", "", ns) or "").strip().lower() or None
        venue = re.sub(r"\s+", " ", e.findtext("x:journal_ref", "", ns) or "").strip() or None
        out.append({"doi": doi, "title": title, "authors": [a.findtext("a:name", "", ns) for a in e.findall("a:author", ns)],
                    "year": _int((e.findtext("a:published", "", ns) or "")[:4]), "venue": venue, "kind": "preprint",
                    "published": "preprint", "arxiv": eid, "world_citations": None, "open_pdf": f"https://arxiv.org/pdf/{eid}",
                    "links": [{"kind": "arxiv", "label": "arXiv", "url": f"https://arxiv.org/abs/{eid}"},
                              {"kind": "pdf", "label": "PDF", "url": f"https://arxiv.org/pdf/{eid}"}],
                    "published_version": None, "references": []})
    return out


def _merge_links(a, b):
    def name(l):
        return re.sub(r"v\d+(\.pdf)?$", "", l["url"].replace("http://", "https://")).lower()
    seen = {name(l) for l in a}
    return a + [l for l in b if name(l) not in seen]


def _strip_tags(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", html.unescape(html.unescape(s or "")))).strip()


def _int(s):
    try:
        return int(str(s)[:4])
    except (TypeError, ValueError):
        return None
