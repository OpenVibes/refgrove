"""GROBID: header, sections and bibliography of a PDF as TEI, parsed into plain dicts."""
from __future__ import annotations

import re
import time
import xml.etree.ElementTree as ET

import httpx

NS = {"t": "http://www.tei-c.org/ns/1.0"}
T = "{http://www.tei-c.org/ns/1.0}"
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"<>]+", re.I)
ARXIV_RE = re.compile(r"(?:arxiv[:\s/]*|abs/|pdf/)(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(?:v\d+)?", re.I)


def alive(url) -> str | None:
    try:
        r = httpx.get(url.rstrip("/") + "/api/version", timeout=5)
        if r.status_code == 200:
            return r.json().get("version") if r.headers.get("content-type", "").startswith("application/json") else r.text.strip()
    except (httpx.HTTPError, ValueError):
        pass
    return None


def process(url, pdf_bytes, timeout=240) -> str:
    """TEI XML of the full text. Retries while GROBID is busy (503); raises httpx.HTTPError otherwise."""
    data = {"consolidateHeader": "0", "consolidateCitations": "0", "includeRawCitations": "1",
            "teiCoordinates": ["ref", "head", "biblStruct"]}
    for attempt in range(6):
        r = httpx.post(url.rstrip("/") + "/api/processFulltextDocument", files={"input": ("paper.pdf", pdf_bytes)},
                       data=data, timeout=timeout)
        if r.status_code != 503:
            r.raise_for_status()
            return r.text
        time.sleep(2 + 3 * attempt)
    r.raise_for_status()
    return r.text


def parse(tei: str) -> dict:
    out = {"title": None, "authors": [], "abstract": None, "doi": None, "arxiv": None, "year": None, "venue": None,
           "keywords": [], "sections": [], "code": [], "data": [], "references": []}
    try:
        root = ET.fromstring(tei.encode("utf-8") if isinstance(tei, str) else tei)
    except ET.ParseError:
        return out
    header = root.find("t:teiHeader", NS)
    if header is not None:
        _header(header, out)
    body = root.find(".//t:text/t:body", NS)
    if body is not None:
        out["sections"] = _sections(body)
    text_el = root.find(".//t:text", NS)
    text_all = "".join(text_el.itertext()) if text_el is not None else ""
    out["code"], out["data"] = _repo_links(root, text_all)
    out["references"] = _references(root)
    return out


def _txt(el) -> str:
    if el is None:
        return ""
    return re.sub(r"\s+", " ", "".join(el.itertext())).strip()


def _header(h, out):
    title = h.find(".//t:titleStmt/t:title", NS)
    out["title"] = _txt(title) or None
    analytic = h.find(".//t:sourceDesc/t:biblStruct/t:analytic", NS)
    if analytic is not None:
        out["authors"] = [_person(a) for a in analytic.findall("t:author", NS) if a.find("t:persName", NS) is not None]
        out["authors"] = [a for a in out["authors"] if a["name"]]
    for idno in h.findall(".//t:sourceDesc//t:idno", NS):
        kind = (idno.get("type") or "").lower()
        val = _txt(idno)
        if kind == "doi" and not out["doi"]:
            out["doi"] = clean_doi(val)
        elif kind == "arxiv" and not out["arxiv"]:
            m = re.search(r"\d{4}\.\d{4,5}|[a-z\-]+/\d{7}", val)
            out["arxiv"] = m.group(0) if m else None
    monogr = h.find(".//t:sourceDesc/t:biblStruct/t:monogr", NS)
    if monogr is not None:
        venue = monogr.find("t:title", NS)
        out["venue"] = _txt(venue) or None
    date = h.find(".//t:publicationStmt/t:date", NS)
    if date is None:
        date = h.find(".//t:sourceDesc//t:imprint/t:date", NS)
    if date is not None:
        out["year"] = _year(date.get("when") or _txt(date))
    abstract = h.find(".//t:profileDesc/t:abstract", NS)
    if abstract is not None:
        paras = [_txt(p) for p in abstract.iter(T + "p")]
        out["abstract"] = "\n\n".join(p for p in paras if p) or _txt(abstract) or None
    out["keywords"] = [_txt(t) for t in h.findall(".//t:profileDesc/t:textClass/t:keywords/t:term", NS) if _txt(t)]
    if not out["keywords"]:
        kw = h.find(".//t:profileDesc/t:textClass/t:keywords", NS)
        if kw is not None and _txt(kw):
            out["keywords"] = [k.strip() for k in re.split(r"[;,·•]", _txt(kw)) if k.strip()][:12]


def _person(a) -> dict:
    p = a.find("t:persName", NS)
    first = " ".join(_txt(f) for f in p.findall("t:forename", NS))
    last = _txt(p.find("t:surname", NS))
    orcid = None
    for idno in a.findall("t:idno", NS):
        if (idno.get("type") or "").upper() == "ORCID":
            m = re.search(r"\d{4}-\d{4}-\d{4}-\d{3}[\dX]", _txt(idno))
            orcid = m.group(0) if m else None
    return {"name": " ".join(x for x in (first, last) if x).strip(), "orcid": orcid}


def _page(el):
    c = el.get("coords")
    if not c:
        return None
    try:
        return int(c.split(";")[0].split(",")[0])
    except ValueError:
        return None


def _sections(body):
    out = []
    for div in body.findall("t:div", NS):
        head = div.find("t:head", NS)
        if head is None or not _txt(head):
            continue
        title = (head.get("n", "") + " " + _txt(head)).strip()
        out.append({"title": title, "page": _page(head)})
    return out


def _repo_links(root, text):
    urls = set()
    for ptr in root.iter(T + "ptr"):
        if ptr.get("target"):
            urls.add(ptr.get("target"))
    for ref in root.iter(T + "ref"):
        if ref.get("type") == "url" and ref.get("target"):
            urls.add(ref.get("target"))
    urls |= set(re.findall(r"https?://[^\s)\]>,;\"']+", text))
    code, data = [], []
    for u in sorted(urls):
        u = u.rstrip(".")
        low = u.lower()
        if re.search(r"github\.com/[^/]+/[^/]+|gitlab\.com/[^/]+/[^/]+|bitbucket\.org/|codeberg\.org/", low):
            code.append(u)
        elif re.search(r"kaggle\.com/datasets|zenodo\.org|figshare|huggingface\.co/datasets|archive\.ics\.uci\.edu|physionet|dataverse", low):
            data.append(u)
    return code[:6], data[:6]


def _references(root):
    cited = {}
    for ref in root.iter(T + "ref"):
        if ref.get("type") == "bibr" and ref.get("target"):
            page = _page(ref)
            for tgt in ref.get("target").split():
                if page:
                    cited.setdefault(tgt.lstrip("#"), set()).add(page)
    refs = []
    lst = root.find(".//t:back//t:listBibl", NS)
    if lst is None:
        return refs
    for i, b in enumerate(lst.findall("t:biblStruct", NS)):
        raw = ""
        for note in b.findall("t:note", NS):
            if note.get("type") == "raw_reference":
                raw = _txt(note)
        analytic = b.find("t:analytic", NS)
        monogr = b.find("t:monogr", NS)
        title = _txt(analytic.find("t:title", NS)) if analytic is not None else ""
        venue = ""
        if monogr is not None:
            mt = monogr.find("t:title", NS)
            if not title and mt is not None:
                title = _txt(mt)
            elif mt is not None:
                venue = _txt(mt)
        authors_el = (analytic if analytic is not None and analytic.find("t:author", NS) is not None else monogr)
        authors = []
        if authors_el is not None:
            for a in authors_el.findall("t:author", NS):
                p = a.find("t:persName", NS)
                if p is not None:
                    last = _txt(p.find("t:surname", NS))
                    first = " ".join(_txt(f) for f in p.findall("t:forename", NS))
                    if last:
                        authors.append((first + " " + last).strip())
        doi = arxiv = None
        for idno in b.iter(T + "idno"):
            kind = (idno.get("type") or "").lower()
            if kind == "doi":
                doi = clean_doi(_txt(idno))
            elif kind == "arxiv":
                m = re.search(r"\d{4}\.\d{4,5}|[a-z\-]+/\d{7}", _txt(idno))
                arxiv = m.group(0) if m else None
        if not doi:
            m = DOI_RE.search(raw)
            doi = clean_doi(m.group(0)) if m else None
        if not arxiv:
            m = ARXIV_RE.search(raw)
            arxiv = m.group(1) if m else None
        year = None
        d = b.find(".//t:imprint/t:date", NS)
        if d is not None:
            year = _year(d.get("when") or _txt(d))
        xml_id = b.get("{http://www.w3.org/XML/1998/namespace}id") or f"b{i}"
        refs.append({"n": i + 1, "raw": raw or ", ".join(filter(None, [", ".join(authors), title, venue, str(year or "")])),
                     "title": title or None, "authors": authors, "year": year, "venue": venue or None, "doi": doi,
                     "arxiv": arxiv, "pages_cited": sorted(cited.get(xml_id, ()))})
    return refs


def clean_doi(s) -> str | None:
    if not s:
        return None
    m = DOI_RE.search(s.replace(" ", ""))
    if not m:
        return None
    return m.group(0).rstrip(".,;)]}").lower()


def _year(s) -> int | None:
    m = re.search(r"(19|20)\d{2}", s or "")
    return int(m.group(0)) if m else None
