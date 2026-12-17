"""Citations in BibTeX, RIS, IEEE, APA, MLA, Chicago and CSL-JSON."""
from __future__ import annotations

import json
import re
import unicodedata

from .titles import SMALL

STYLES = ("bibtex", "ris", "ieee", "apa", "mla", "chicago", "csl")
BIB_TYPE = {"journal": "article", "conference": "inproceedings", "preprint": "misc", "thesis": "phdthesis", "book": "book",
            "report": "techreport", "other": "misc"}
RIS_TYPE = {"journal": "JOUR", "conference": "CPAPER", "preprint": "UNPB", "thesis": "THES", "book": "BOOK", "report": "RPRT", "other": "GEN"}
CSL_TYPE = {"journal": "article-journal", "conference": "paper-conference", "preprint": "article", "thesis": "thesis", "book": "book",
            "report": "report", "other": "article"}
TEX_ESCAPE = {"&": r"\&", "%": r"\%", "$": r"\$", "#": r"\#", "_": r"\_", "{": r"\{", "}": r"\}", "~": r"\textasciitilde{}",
              "^": r"\textasciicircum{}", "\\": r"\textbackslash{}"}


def render(papers, style) -> str:
    if style not in STYLES:
        raise ValueError(f"Unknown style: {style}")
    if style == "csl":
        return json.dumps([_csl(p) for p in papers], ensure_ascii=False, indent=2)
    if style == "bibtex":
        keys = bibtex_keys(papers)
        return "\n\n".join(_bibtex(p, k) for p, k in zip(papers, keys)) + ("\n" if papers else "")
    if style == "ris":
        return "\n".join(_ris(p) for p in papers)
    fn = {"ieee": _ieee, "apa": _apa, "mla": _mla, "chicago": _chicago}[style]
    lines = [fn(p) for p in papers]
    if style == "ieee":
        lines = [f"[{i}] {l}" for i, l in enumerate(lines, start=1)]
    return "\n\n".join(lines)


def published_only(papers):
    """(kept, left_out, swapped): only work known to be published. A preprint that came out somewhere is cited as published;
    other preprints, and papers nobody has confirmed as published, are left out."""
    kept, left_out, swapped = [], [], []
    for p in papers:
        pv = p.get("published_version")
        if p.get("published") == "published":
            kept.append({**p, "title": (pv or {}).get("title") or p.get("title"), "arxiv_id": None} if p.get("doi") or pv else p)
            continue
        if p.get("published") != "preprint":
            left_out.append({"id": p.get("id"), "title": p.get("title"),
                             "why": "Not confirmed as published. Mark it published on its page if it is."})
            continue
        if pv and pv.get("title"):
            q = dict(p)
            q.update({"title": pv["title"], "doi": pv.get("doi"), "venue": pv.get("venue"), "year": pv.get("year") or p.get("year"),
                      "kind": "journal" if p.get("kind") in (None, "preprint", "other") else p["kind"], "published": "published",
                      "arxiv_id": None})
            kept.append(q)
            swapped.append({"id": p.get("id"), "title": p.get("title"), "venue": pv.get("venue")})
        else:
            left_out.append({"id": p.get("id"), "title": p.get("title"), "why": "Preprint with no known published version."})
    return kept, left_out, swapped


# --- names

def _names(p):
    out = []
    for a in p.get("authors") or []:
        name = a.get("name") if isinstance(a, dict) else a
        if name and name.strip():
            out.append(_split_name(name.strip()))
    return out


def _split_name(name):
    """(given, family). 'Family, Given' or 'Given Family'; particles stay with the family name."""
    if "," in name:
        fam, given = [x.strip() for x in name.split(",", 1)]
        return given, fam
    parts = name.split()
    if len(parts) == 1:
        return "", parts[0]
    i = len(parts) - 1
    while i > 1 and parts[i - 1].lower() in ("van", "von", "der", "de", "da", "di", "la", "le", "del", "den", "dos", "du"):
        i -= 1
    return " ".join(parts[:i]), " ".join(parts[i:])


def _initials(given, dots=True, space=True):
    bits = []
    for g in re.split(r"[\s]+", given):
        if not g:
            continue
        hy = [h[0].upper() + ("." if dots else "") for h in g.split("-") if h]
        bits.append("-".join(hy))
    return (" " if space else "").join(bits)


def _plain(s):
    s = unicodedata.normalize("NFKD", s or "")
    return "".join(c for c in s if not unicodedata.combining(c))


# --- BibTeX

def bibtex_keys(papers):
    keys, seen = [], {}
    for p in papers:
        names = _names(p)
        fam = re.sub(r"[^a-z]", "", _plain(names[0][1]).lower()) if names else "anon"
        words = [w for w in re.findall(r"[a-z0-9]+", _plain(p.get("title") or "").lower()) if w not in SMALL and len(w) > 2]
        base = f"{fam or 'anon'}{p.get('year') or ''}{words[0] if words else ''}"
        n = seen.get(base, 0)
        seen[base] = n + 1
        keys.append(base if n == 0 else base + "abcdefghijklmnopqrstuvwxyz"[min(n - 1, 25)])
    return keys


def _tex(s):
    s = "".join(TEX_ESCAPE.get(c, c) for c in str(s))
    return s


def _protect_title(t):
    """Braces keep acronyms and capitalised words from being lowercased by BibTeX styles."""
    out = []
    for w in _tex(t).split(" "):
        out.append("{" + w + "}" if re.search(r"[A-Z].*[A-Z]|[a-z][A-Z]|\d[A-Za-z]|[A-Za-z]\d", w) else w)
    return " ".join(out)


def _bibtex(p, key):
    kind = p.get("kind") or ("preprint" if p.get("published") == "preprint" else "other")
    typ = BIB_TYPE.get(kind, "misc")
    names = _names(p)
    fields = [("title", "{" + _protect_title(p.get("title") or "") + "}")]
    if names:
        fields.append(("author", "{" + " and ".join(_tex(f"{fam}, {giv}" if giv else fam) for giv, fam in names) + "}"))
    if p.get("year"):
        fields.append(("year", "{" + str(p["year"]) + "}"))
    venue = p.get("venue")
    if venue:
        fields.append(({"article": "journal", "inproceedings": "booktitle", "phdthesis": "school", "techreport": "institution",
                        "book": "publisher"}.get(typ, "howpublished"), "{" + _tex(venue) + "}"))
    if p.get("doi"):
        fields.append(("doi", "{" + _tex(p["doi"]) + "}"))
    if p.get("arxiv_id"):
        fields += [("eprint", "{" + p["arxiv_id"] + "}"), ("archivePrefix", "{arXiv}")]
    if p.get("url"):
        fields.append(("url", "{" + p["url"] + "}"))
    body = ",\n".join(f"  {k} = {v}" for k, v in fields)
    return f"@{typ}{{{key},\n{body}\n}}"


# --- RIS

def _ris(p):
    kind = p.get("kind") or "other"
    lines = [f"TY  - {RIS_TYPE.get(kind, 'GEN')}", f"TI  - {p.get('title') or ''}"]
    for giv, fam in _names(p):
        lines.append(f"AU  - {fam}, {giv}" if giv else f"AU  - {fam}")
    if p.get("year"):
        lines.append(f"PY  - {p['year']}")
    if p.get("venue"):
        lines.append(f"{'T2' if kind == 'conference' else 'JO'}  - {p['venue']}")
    if p.get("doi"):
        lines.append(f"DO  - {p['doi']}")
    if p.get("arxiv_id"):
        lines.append(f"UR  - https://arxiv.org/abs/{p['arxiv_id']}")
    if p.get("abstract"):
        lines.append("AB  - " + re.sub(r"\s+", " ", p["abstract"]))
    lines.append("ER  - ")
    return "\n".join(lines) + "\n"


# --- text styles

def _where(p):
    if p.get("doi"):
        return f"https://doi.org/{p['doi']}"
    if p.get("arxiv_id"):
        return f"https://arxiv.org/abs/{p['arxiv_id']}"
    return p.get("url") or ""


def _venue(p):
    if p.get("venue"):
        return p["venue"]
    if p.get("arxiv_id"):
        return f"arXiv:{p['arxiv_id']}"
    return ""


def _ieee(p):
    names = [f"{_initials(g)} {f}".strip() for g, f in _names(p)]
    if len(names) > 6:
        who = names[0] + " et al."
    elif len(names) > 2:
        who = ", ".join(names[:-1]) + ", and " + names[-1]
    else:
        who = " and ".join(names)
    v = _venue(p)
    parts = [who + "," if who else "", f"“{p.get('title') or ''},”"]
    tail = ", ".join(x for x in [(("in " if p.get("kind") == "conference" else "") + v) if v else "", str(p.get("year") or "")] if x)
    s = " ".join(x for x in parts if x) + (" " + tail if tail else "") + "."
    if p.get("doi"):
        s += f" doi: {p['doi']}."
    return s


def _apa(p):
    names = [f"{f}, {_initials(g)}".strip(", ") for g, f in _names(p)]
    if len(names) > 20:
        who = ", ".join(names[:19]) + ", … " + names[-1]
    elif len(names) > 1:
        who = ", ".join(names[:-1]) + ", & " + names[-1]
    else:
        who = "".join(names)
    year = f"({p['year']})" if p.get("year") else "(n.d.)"
    s = f"{who} {year}. {_sentence_case(p.get('title') or '')}."
    if _venue(p):
        s += f" *{_venue(p)}*."
    if _where(p):
        s += f" {_where(p)}"
    return s.strip()


def _mla(p):
    names = _names(p)
    if not names:
        who = ""
    elif len(names) == 1:
        who = f"{names[0][1]}, {names[0][0]}".strip(", ") + "."
    elif len(names) == 2:
        who = f"{names[0][1]}, {names[0][0]}, and {names[1][0]} {names[1][1]}."
    else:
        who = f"{names[0][1]}, {names[0][0]}, et al."
    s = f"{who} “{p.get('title') or ''}.”"
    if _venue(p):
        s += f" *{_venue(p)}*,"
    if p.get("year"):
        s += f" {p['year']},"
    if _where(p):
        s += f" {_where(p).replace('https://', '')}"
    return s.rstrip(",") + "."


def _chicago(p):
    names = _names(p)
    if not names:
        who = ""
    else:
        first = f"{names[0][1]}, {names[0][0]}".strip(", ")
        rest = [f"{g} {f}".strip() for g, f in names[1:]]
        if len(names) > 10:
            who = first + ", et al."
        elif rest:
            who = first + ", " + (", ".join(rest[:-1]) + ", and " if len(rest) > 1 else "and ") + rest[-1] + "."
        else:
            who = first + "."
    s = f"{who} {p.get('year') or 'n.d.'}. “{p.get('title') or ''}.”"
    if _venue(p):
        s += f" *{_venue(p)}*."
    if _where(p):
        s += f" {_where(p)}."
    return s.strip()


def _sentence_case(t):
    words = t.split(" ")
    out = []
    after_colon = True
    for w in words:
        if after_colon:
            out.append(w)
        elif re.search(r"[A-Z].*[A-Z]|\d|[a-z][A-Z]", w):
            out.append(w)
        else:
            out.append(w.lower())
        after_colon = w.endswith(":")
    return " ".join(out)


def _csl(p):
    item = {"id": str(p.get("id") or ""), "type": CSL_TYPE.get(p.get("kind") or "other", "article"), "title": p.get("title")}
    names = _names(p)
    if names:
        item["author"] = [{"family": f, "given": g} if g else {"literal": f} for g, f in names]
    if p.get("year"):
        item["issued"] = {"date-parts": [[int(p["year"])]]}
    if p.get("venue"):
        item["container-title"] = p["venue"]
    if p.get("doi"):
        item["DOI"] = p["doi"]
    if _where(p):
        item["URL"] = _where(p)
    return item
