"""Is this PDF a research paper? Decided from plain text facts.

Shared with the gatherer, which bundles this file: standard library only, Python 3.9+.
"""
import re

PAPER_SIGNS = [
    ("abstract", r"(?im)^\s*(abstract|a b s t r a c t|summary)\b|\babstract\s*[—:.\-–]", 2.0),
    ("references", r"(?im)^\s*(\d+\.?\s*)?(references|bibliography|works cited|literature cited|referências|referencias|bibliografia)\s*$", 2.5),
    ("introduction", r"(?im)^\s*((\d+|[IVX]+)\.?\s*)?(introduction|introdução|introducción|background)\b", 1.5),
    ("conclusion", r"(?im)^\s*((\d+|[IVX]+)\.?\s*)?(conclusions?|concluding remarks|discussion|conclusão|conclusiones)\b", 1.0),
    ("method", r"(?im)^\s*((\d+|[IVX]+)\.?\s*)?(related work|methods?|methodology|materials and methods|experiments?|results|evaluation|literature review)\b", 1.0),
    ("keywords", r"(?i)\b(keywords|index terms|key words|palavras-chave)\s*[:—\-–]", 1.0),
    ("doi", r"(?i)\b(doi[:\s]*|doi\.org/)10\.\d{4,9}/", 1.0),
    ("arxiv", r"(?i)arxiv:\s*\d{4}\.\d{4,5}", 1.5),
    ("venue", r"(?i)\b(proceedings of|conference on|journal of|transactions on|symposium on|workshop on|ieee|acm|springer|elsevier|mdpi|"
              r"wiley|preprint|under review|accepted (for|at|in)|published in|issn)\b", 1.0),
    ("citations", r"\[\d{1,3}(?:[,–\-]\s*\d{1,3})*\]|\([A-Z][A-Za-z\-]+(?: et al\.)?,? (?:19|20)\d{2}[a-z]?\)", 0.0),
    ("et_al", r"\bet al\.", 0.0),
    ("affiliation", r"(?i)\b(university|institute|department|laboratory|school of|college of|universidade|universidad)\b", 0.5),
    ("figure", r"(?i)\b(fig\.|figure|table)\s*\d", 0.5),
]

NOT_SIGNS = [
    ("receipt", r"(?i)\b(invoice|receipt|subtotal|amount due|amount paid|order (number|no\.?|#)|bill to|ship to|payment method|"
                r"tax invoice|gstin|vat (no|number)|total amount|qty|unit price|thank you for your (order|purchase))\b", 3.0),
    ("tax", r"(?i)\b(form 1040|form w-?2|form 16|assessment year|income tax return|taxable income|tax return|itr-?\d|"
            r"permanent account number|social security number|employer identification)\b", 3.0),
    ("statement", r"(?i)\b(account statement|bank statement|statement period|opening balance|closing balance|account number|ifsc)\b", 3.0),
    ("ticket", r"(?i)\b(boarding pass|e-?ticket|pnr|booking reference|seat no|gate closes|itinerary|check-in)\b", 3.0),
    ("certificate", r"(?i)\b(this is to certify|certificate of (completion|participation|achievement|appreciation|excellence)|"
                    r"has successfully completed|is hereby awarded|in recognition of)\b", 3.0),
    ("template", r"(?i)\b(lorem ipsum|insert (your )?title here|template for|author guidelines|instructions for authors|"
                 r"type your text|replace this text|your name here|paper title \(use style)\b", 3.0),
    ("lecture", r"(?i)\b(lecture notes?|lecture \d+|course outline|syllabus|homework|assignment \d+|problem set|exam(ination)? (paper|questions)|"
                r"tutorial sheet|learning objectives|week \d+)\b", 2.0),
    ("slides", r"(?i)\b(slide \d+|thank you!?|questions\?|q\s*&\s*a|agenda|outline)\s*$", 1.0),
    ("cv", r"(?i)\b(curriculum vitae|work experience|professional experience|references available upon request)\b", 2.5),
    ("form", r"(?i)\b(application form|registration form|signature of (the )?applicant|date of birth|place of birth|"
             r"passport (no|number)|aadhaar|driving licen[cs]e)\b", 2.5),
    ("legal", r"(?i)\b(terms and conditions|privacy policy|hereinafter|lease agreement|non-disclosure agreement|power of attorney)\b", 2.0),
    ("manual", r"(?i)\b(user manual|user guide|installation guide|quick start guide|safety instructions|warranty)\b", 2.0),
]

DRAFT_SIGNS = r"(?i)\b(thesis|dissertation|submitted in partial fulfil+ment|draft|work in progress|do not distribute|master'?s|ph\.?\s?d\.?)\b"


def facts(texts, pages=None, file_name="", meta_title=""):
    """Text facts of a PDF: texts = text per page."""
    texts = [t or "" for t in texts]
    pages = pages if pages is not None else len(texts)
    head = "\n".join(texts[:2])
    tail = "\n".join(texts[-4:]) if len(texts) > 2 else ""
    allt = "\n".join(texts)
    n_words = len(re.findall(r"\w+", allt))
    words_per_page = [len(re.findall(r"\w+", t)) for t in texts]
    signs = {}
    for name, pattern, _ in PAPER_SIGNS + NOT_SIGNS:
        where = tail + "\n" + head if name == "references" else (head if name in ("abstract", "keywords", "affiliation") else allt)
        signs[name] = len(re.findall(pattern, where))
    sparse = sum(1 for w in words_per_page if w < 90)
    return {
        "pages": pages, "words": n_words, "file_name": file_name or "", "meta_title": meta_title or "",
        "words_per_page": round(n_words / max(pages, 1), 1), "sparse_pages": sparse,
        "draft": bool(re.search(DRAFT_SIGNS, head + " " + (file_name or ""))),
        "signs": signs,
    }


def is_paper(f):
    """{"verdict": "paper|unsure|no", "why", "score"}."""
    signs = f.get("signs") or {}
    pages = f.get("pages") or 0
    words = f.get("words") or 0
    score, why_yes, why_no = 0.0, [], []
    for name, _, w in PAPER_SIGNS:
        if signs.get(name) and w:
            score += w
            why_yes.append(name)
    cites = signs.get("citations", 0) + signs.get("et_al", 0)
    if cites >= 8:
        score += 2.0
        why_yes.append("citations")
    elif cites >= 3:
        score += 0.5
    against = 0.0
    for name, _, w in NOT_SIGNS:
        hits = signs.get(name, 0)
        if hits:
            against += w * (1 if hits < 3 else 1.5)
            why_no.append(name)
    if pages and words / max(pages, 1) < 120 and pages >= 4:
        against += 2.0
        why_no.append("slides")
    if pages <= 1 and words < 250:
        against += 2.0
        why_no.append("too short")
    if words < 50:
        return {"verdict": "unsure" if pages >= 3 else "no", "why": "Almost no text (scanned?).", "score": 0.0}
    total = score - against
    if f.get("draft") and total >= 2:
        return {"verdict": "unsure" if total < 6 else "paper", "why": "Looks like a thesis or draft.", "score": round(total, 1)}
    if total >= 6:
        verdict = "paper"
    elif total >= 2.5:
        verdict = "unsure"
    else:
        verdict = "no"
    why = _why(verdict, why_yes, why_no)
    return {"verdict": verdict, "why": why, "score": round(total, 1)}


LABELS = {"abstract": "an abstract", "references": "a reference list", "introduction": "an introduction", "doi": "a DOI",
          "arxiv": "an arXiv id", "venue": "a venue", "citations": "citations", "keywords": "keywords", "method": "method sections",
          "receipt": "receipt words", "tax": "tax form words", "statement": "bank statement words", "ticket": "ticket words",
          "certificate": "certificate words", "template": "template text", "lecture": "course material words", "slides": "slide-like pages",
          "cv": "CV words", "form": "form fields", "legal": "legal text", "manual": "manual words", "too short": "too short"}


def _why(verdict, yes, no):
    if verdict == "paper":
        return "Has " + ", ".join(LABELS.get(x, x) for x in yes[:3]) + "."
    if no:
        return "Has " + ", ".join(LABELS.get(x, x) for x in no[:3]) + "."
    if yes:
        return "Only " + ", ".join(LABELS.get(x, x) for x in yes[:3]) + "."
    return "No signs of a paper."
