"""References → library links, and the works the library cites but doesn't have.

A wrong link is worse than a missed one: title matches must also agree on the first author or the year.
"""
from __future__ import annotations

import hashlib
import re
from urllib.parse import quote

from rapidfuzz import fuzz, process

from . import titles
from .lookup import surname

TITLE_SAME = 0.93
PREPRINT_RE = re.compile(r"\barxiv\b|\bcorr\b|\bpreprint\b|biorxiv|medrxiv|ssrn|techrxiv|openreview", re.I)
ARXIV_RE = re.compile(r"(?<![\d.])(\d{4}\.\d{4,5})(?:v\d+)?(?!\d)")
DOI_RE = re.compile(r"10\.\d{4,9}/[^\s\"<>]+", re.I)


def ref_doi(ref):
    d = ref.get("doi")
    if not d:
        m = DOI_RE.search(ref.get("raw") or "")
        d = m.group(0) if m else None
    return d.rstrip(".,;)]}").lower() if d else None


def ref_arxiv(ref):
    a = ref.get("arxiv")
    if a:
        return re.sub(r"v\d+$", "", a)
    raw = ref.get("raw") or ""
    if "arxiv" in raw.lower() or "corr" in raw.lower():
        m = ARXIV_RE.search(raw)
        return m.group(1) if m else None
    return None


def ref_first(ref):
    authors = ref.get("authors") or []
    return surname(authors[0]) if authors else ""


class _Index:
    def __init__(self, library):
        self.by_doi, self.by_arxiv = {}, {}
        self.items = []
        for p in library:
            if p.get("doi"):
                self.by_doi[p["doi"].lower()] = p
            if p.get("arxiv"):
                self.by_arxiv[re.sub(r"v\d+$", "", p["arxiv"])] = p
            n = titles.norm(p.get("title"))
            if len(n) >= 12:
                self.items.append((n, p))
        self.norms = [n for n, _ in self.items]


def match(references, library) -> dict:
    """{n: {"paper_id", "matched_by"}} for references found in the library."""
    idx = _Index(library)
    out = {}
    for ref in references:
        hit = _match_one(ref, idx)
        if hit:
            out[ref["n"]] = hit
    return out


def _match_one(ref, idx):
    d = ref_doi(ref)
    if d and d in idx.by_doi:
        return {"paper_id": idx.by_doi[d]["id"], "matched_by": "doi"}
    a = ref_arxiv(ref)
    if a and a in idx.by_arxiv:
        return {"paper_id": idx.by_arxiv[a]["id"], "matched_by": "arxiv"}
    p = _title_hit(ref, idx)
    if p:
        if d and p.get("doi") and p["doi"].lower() != d and not d.startswith("10.48550/"):
            return None  # the reference names another DOI: some other version or a different work
        return {"paper_id": p["id"], "matched_by": "title"}
    return None


def _title_hit(ref, idx):
    if not idx.items:
        return None
    t = titles.norm(ref.get("title"))
    raw = titles.norm(ref.get("raw"))
    found = []
    if len(t) >= 12:
        for n, score, i in process.extract(t, idx.norms, scorer=fuzz.ratio, limit=3, score_cutoff=80):
            found.append(idx.items[i][1])
    # GROBID sometimes cuts or misplaces the title; a long library title found whole in the raw string also counts
    if raw:
        for n, score, i in process.extract(raw, idx.norms, scorer=fuzz.partial_ratio, limit=3, score_cutoff=95):
            if len(n.split()) >= 5 and len(n) >= 35 and n in raw:
                found.append(idx.items[i][1])
    for p in found:
        if _agrees(ref, p):
            return p
    return None


def _agrees(ref, p):
    t = ref.get("title")
    pn = titles.norm(p.get("title"))
    sim = titles.same(t, p.get("title")) if t else 0.0
    in_raw = len(pn.split()) >= 5 and len(pn) >= 35 and pn in titles.norm(ref.get("raw"))
    if sim < TITLE_SAME and not in_raw:
        return False
    first = ref_first(ref)
    lib_first = surname(p.get("first"))
    if first and lib_first:
        if first == lib_first or fuzz.ratio(first, lib_first) >= 85:
            return True
        # GROBID sometimes swaps given and family name
        if lib_first in titles.norm(" ".join(ref.get("authors") or [])[:80]):
            return True
        return False
    y, py = ref.get("year"), p.get("year")
    if y and py:
        return abs(int(y) - int(py)) <= 1
    return sim >= 0.98 and len(pn.split()) >= 6


def fill(references, online) -> dict:
    """{n: {"doi", "title", "year", "venue"}} for references without a DOI, from the publisher's own list of the same paper.

    An entry counts when its title is the reference's title or stands in its text; without a title (many publishers leave it
    out) the position, the first author and the year must all agree."""
    online = [o for o in online or [] if o.get("doi")]
    taken = {ref_doi(r) for r in references} - {None}
    out = {}
    for pos, ref in enumerate(references):
        if ref_doi(ref):
            continue
        hit = next((o for o in online if o["doi"] not in taken and _listed(ref, o)), None)
        if not hit and pos < len(online) and len(online) == len(references) and _placed(ref, online[pos]):
            hit = online[pos]
        if hit and hit["doi"] not in taken:
            taken.add(hit["doi"])
            out[ref["n"]] = {k: hit.get(k) for k in ("doi", "title", "year", "venue")}
    return out


def _listed(ref, o):
    title = titles.norm(o.get("title"))
    if len(title.split()) >= 4:
        return titles.same(ref.get("title"), o["title"]) >= TITLE_SAME or (len(title) >= 35 and title in titles.norm(ref.get("raw")))
    mine, raw = titles.norm(ref.get("title")), titles.norm(o.get("raw"))
    return len(mine.split()) >= 5 and len(mine) >= 35 and mine in raw


def _placed(ref, o):
    if o.get("title") or o.get("raw"):
        return False  # it has words of its own, and they didn't match
    first, theirs = ref_first(ref), surname(o.get("author"))
    return bool(first and theirs and first == theirs and ref.get("year") and ref["year"] == o.get("year"))


def same_paper(a, b) -> str | None:
    """Why two library papers are one work ("doi", "arxiv", "title"), or None. Rows as for match()."""
    da, db = _paper_doi(a), _paper_doi(b)
    if da and da == db:
        return "doi"
    xa, xb = _paper_arxiv(a), _paper_arxiv(b)
    if xa and xa == xb:
        return "arxiv"
    if titles.same(a.get("title"), b.get("title")) < TITLE_SAME or len(titles.norm(a.get("title")).split()) < 4:
        return None
    fa, fb = surname(a.get("first")), surname(b.get("first"))
    if fa and fb and (fa == fb or fuzz.ratio(fa, fb) >= 85):
        return "title"
    return None


def duplicates(library) -> list:
    """[(id_a, id_b, why)] of library papers that are the same work: the arXiv copy and the published one, or two downloads."""
    out = []
    by_key = {}
    for p in library:
        for k in (_paper_doi(p), _paper_arxiv(p), " ".join(titles.norm(p.get("title")).split()[:3])):
            if k:
                by_key.setdefault(k, []).append(p)
    seen = set()
    for group in by_key.values():
        for x in range(len(group)):
            for y in range(x + 1, len(group)):
                a, b = group[x], group[y]
                pair = tuple(sorted((a["id"], b["id"])))
                if pair in seen:
                    continue
                seen.add(pair)
                why = same_paper(a, b)
                if why:
                    out.append((pair[0], pair[1], why))
    return sorted(out)


def _paper_doi(p):
    d = (p.get("doi") or "").lower()
    return None if not d or d.startswith("10.48550/") else d


def _paper_arxiv(p):
    a = p.get("arxiv") or ""
    d = (p.get("doi") or "").lower()
    if not a and d.startswith("10.48550/arxiv."):
        a = d.split("arxiv.", 1)[1]
    return re.sub(r"v\d+$", "", a) or None


def missing(all_refs, library, min=2) -> list:
    """Works cited by at least `min` library papers that aren't in it. all_refs: [{"paper_id", **reference}]."""
    idx = _Index(library)
    pool = [r for r in all_refs if not _match_one(r, idx) and _usable(r)]
    groups = _group(pool)
    out = []
    for members in groups:
        citing = sorted({m["paper_id"] for m in members})
        if len(citing) < min:
            continue
        out.append(_describe(members, citing))
    out.sort(key=lambda m: (-m["count"], m["title"] or ""))
    return out


def works(all_refs) -> list:
    """Every cited work once: the references of all papers grouped by DOI, arXiv id and title.
    [{"key", "keys", "members": [reference]}]; `keys` holds every name the work goes by, so a dismissed or bookmarked
    key still finds it after another paper adds a DOI."""
    out = []
    for members in _group([r for r in all_refs if _usable(r)]):
        dois = {ref_doi(m) for m in members} - {None}
        arxivs = {ref_arxiv(m) for m in members} - {None}
        d = _describe(members, sorted({m["paper_id"] for m in members}))
        keys = {d["key"]} | {"doi:" + x for x in dois} | {"arxiv:" + x for x in arxivs} | {
            _title_key(m["title"]) for m in members if m.get("title")}
        out.append({**d, "keys": sorted(keys), "members": members})
    out.sort(key=lambda m: (-m["count"], m["title"] or ""))
    return out


def _title_key(title):
    return "t:" + hashlib.sha1(titles.norm(title).encode()).hexdigest()[:12]


def _usable(r):
    return bool(ref_doi(r) or ref_arxiv(r) or len(titles.norm(r.get("title")).split()) >= 3)


def _group(refs):
    parent = list(range(len(refs)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i, j):
        a, b = find(i), find(j)
        if a != b:
            parent[max(a, b)] = min(a, b)

    blocks = {}
    for i, r in enumerate(refs):
        keys = []
        if ref_doi(r):
            keys.append("d:" + ref_doi(r))
        if ref_arxiv(r):
            keys.append("a:" + ref_arxiv(r))
        n = titles.norm(r.get("title")).split()
        if len(n) >= 3:
            keys.append("t:" + " ".join(n[:4]))
            long_words = sorted(set(w for w in n if len(w) > 3), key=lambda w: (-len(w), w))[:3]
            if len(long_words) == 3:
                keys.append("w:" + " ".join(sorted(long_words)))
        for k in keys:
            blocks.setdefault(k, []).append(i)
    for k, members in blocks.items():
        if k[0] in "da":
            for j in members[1:]:
                union(members[0], j)
            continue
        for x in range(len(members)):
            for y in range(x + 1, len(members)):
                i, j = members[x], members[y]
                if find(i) != find(j) and _same_work(refs[i], refs[j]):
                    union(i, j)
    out = {}
    for i in range(len(refs)):
        out.setdefault(find(i), []).append(refs[i])
    return list(out.values())


def _same_work(a, b):
    da, db = ref_doi(a), ref_doi(b)
    if da and db and da != db:
        return False
    if titles.same(a.get("title"), b.get("title")) < TITLE_SAME:
        return False
    fa, fb = ref_first(a), ref_first(b)
    if fa and fb and fa != fb and fuzz.ratio(fa, fb) < 85:
        return False
    ya, yb = a.get("year"), b.get("year")
    return not (ya and yb and abs(int(ya) - int(yb)) > 1)


def _describe(members, citing):
    def most(values):
        vals = [v for v in values if v]
        return max(set(vals), key=vals.count) if vals else None

    doi = most(ref_doi(m) for m in members)
    arxiv = most(ref_arxiv(m) for m in members)
    title = most(titles.clean(m.get("title") or "") for m in members if m.get("title"))
    year = most(m.get("year") for m in members)
    venue = most(m.get("venue") for m in members)
    authors = max((m.get("authors") or [] for m in members), key=len)
    if doi:
        key = "doi:" + doi
    elif arxiv:
        key = "arxiv:" + arxiv
    else:
        key = _title_key(title)
    preprint = bool(arxiv) or any(PREPRINT_RE.search((m.get("venue") or "") + " " + (m.get("raw") or "")) for m in members)
    rep = {"doi": doi, "arxiv": arxiv, "title": title, "raw": members[0].get("raw")}
    return {"key": key, "title": title, "authors_short": authors_short(authors), "year": year, "venue": venue,
            "doi": doi, "arxiv_id": arxiv, "preprint": preprint, "url": cited_urls(rep), "open_pdf": None,
            "count": len(citing), "cited_by": citing}


def authors_short(authors) -> str | None:
    names = [surname_display(a) for a in authors or [] if a]
    if not names:
        return None
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]}, {names[1]}"
    return f"{names[0]}, {names[1]} +{len(names) - 2}"


def surname_display(name):
    name = name.strip()
    if "," in name:
        return name.split(",")[0].strip()
    return name.split()[-1] if name.split() else name


def cited_urls(ref) -> str | None:
    """The best link for a reference: DOI, arXiv, a URL in it, or a search."""
    d = ref_doi(ref)
    if d:
        return f"https://doi.org/{d}"
    a = ref_arxiv(ref)
    if a:
        return f"https://arxiv.org/abs/{a}"
    m = re.search(r"https?://[^\s<>\"]+", ref.get("raw") or "")
    if m:
        return m.group(0).rstrip(".,;)")
    if ref.get("title"):
        return "https://scholar.google.com/scholar?q=" + quote(ref["title"])
    return None
