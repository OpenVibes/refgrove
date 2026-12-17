#!/usr/bin/env python3
"""Writes site/assets/data.js from the demo library, so the website shows the same made-up papers as `refgrove demo`.

    .venv/bin/python tools/site_data.py
"""
from __future__ import annotations

import json
import math
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from refgrove_server.demo import DemoData                      # noqa: E402
from refgrove_server.engine import cite, topics as etopics     # noqa: E402
from refgrove_server.library import PALETTE                    # noqa: E402

# ---- the few things a person picks; everything else is computed
EXAMPLE = "listening-for-rain"                                 # the paper in "What it does with a PDF"
THOUGHTS = ["street trees that cool a city", "birds at dawn", "how batteries age"]
MESSY = ["1-s2.0-S2949.pdf", "main(3).pdf", "final_v2_REALLY.pdf", "download.pdf", "{arxiv}v2.pdf", "paper (1) copy.pdf", "s41598-021.pdf",
         "Microsoft Word - camera_ready.pdf", "ms_revised_R2 (2).pdf", "document.pdf"]
QUESTIONS: list[int] = []                                      # which prepared answers (index); empty = the first two and the "don't know"


def stem(w: str) -> str:                                       # the same rule as stem() in site/assets/app.js
    return re.sub(r"(ations?|ings?|ies|es|ed|s)$", lambda m: "y" if m.group() == "ies" else "", w)


def short(authors: list[str]) -> str:
    last = [a.split()[-1] for a in authors]
    return last[0] if len(last) == 1 else " and ".join(last) if len(last) == 2 else f"{last[0]}, {last[1]} +{len(last) - 2}" if len(last) > 3 else f"{last[0]}, {last[1]} and {last[2]}"


def main() -> None:
    d = DemoData()
    papers = [p for p in d.papers if not p.get("later")]
    at = {p["id"]: i for i, p in enumerate(papers)}
    fields = [{"name": f["name"], "color": f.get("color") or PALETTE[n % len(PALETTE)]} for n, f in enumerate(d.fields)]
    fi = {f["name"]: n for n, f in enumerate(d.fields)}
    ti = {(f["name"], t["name"]): k for k, (f, t) in enumerate((f, t) for f in d.fields for t in f["topics"])}
    cites = [[at[p["id"]], at[r["paper"]]] for p in papers for r in p["references"] if r.get("paper") in at]
    cited = Counter(b for _, b in cites)
    points = [[*(round(float(v), 3) for v in d.map3[p["id"]]), fi[p["field"]], ti[p["field"], p["topic"]], cited[i], p["title"], short(p["authors"])]
              for i, p in enumerate(papers)]

    bags = []
    for p in papers:
        text = f"{p['title']} {p['title']} {p['title']} {' '.join(p['keywords'])} {' '.join(p['keywords'])} {p['topic']} {p['field']} {p['abstract']}"
        bags.append(Counter(stem(w) for w in re.findall(r"[a-z]{3,}", text.lower()) if w not in etopics.STOP))
    df = Counter(w for b in bags for w in b)
    words: dict[str, list[list[float]]] = {}
    for i, b in enumerate(bags):
        score = {w: (1 + math.log(n)) * math.log(len(papers) / df[w]) for w, n in b.items() if len(w) > 2}
        for w, v in sorted(score.items(), key=lambda x: -x[1])[:45]:
            words.setdefault(w, []).append([i, round(v, 1)])

    works = Counter(r["work"] for p in papers for r in p["references"] if r.get("work"))
    missing = []
    for wid, n in works.most_common(6):
        w = d.work_by_id[wid]
        missing.append({"title": w["title"], "by": f"{short(w['authors'])}, {w['year']}", "n": n, "open": bool(w.get("open_pdf"))})
    missing = missing[:2] + [m for m in missing[2:] if m["open"] != missing[1]["open"]][:1] + missing[3:]
    missing = sorted({m["title"]: m for m in missing}.values(), key=lambda m: -m["n"])[:4]

    ex = d.by_id[EXAMPLE]
    i = at[EXAMPLE]
    sim = d.vectors @ d.vectors[d.row[EXAMPLE]]
    near = [d.by_id[k]["title"].split(":")[0] for k, r in sorted(d.row.items(), key=lambda x: -sim[x[1]]) if k in at and k != EXAMPLE][:6]
    own = [r for r in ex["references"] if r.get("paper") in at][:3]
    out = [r for r in ex["references"] if r.get("work")][:2]
    rows = [own[0], own[1], out[0], own[2], out[1]] if len(own) > 2 and len(out) > 1 else [*own, *out]
    refs = []
    for r in rows:
        w = d.by_id.get(r.get("paper")) or d.work_by_id[r["work"]]
        refs.append([f"{w['title'].split(':')[0]}. {w['year']}", 1 if r.get("paper") else 0])
    example = {"file": (ex.get("files") or [f"{ex['id']}.pdf"])[0], "title": ex["title"], "venue": f"{ex['venue']}, {ex['year']}", "by": ", ".join(ex["authors"]),
               "topic": ex["topic"], "refs": refs, "near": near,
               "candidates": [["GROBID", ex["title"], 1], ["Page layout", f"{ex['title'].split(':')[0]} {ex['authors'][0]}", 0], ["PDF metadata", "Microsoft Word - final2.doc", 0]]}

    by_venue = [p for p in papers if p["published"] == "published" and len(p["title"]) < 62 and p["id"] != EXAMPLE]
    picks = [ex, *(by_venue[k * len(by_venue) // (len(MESSY) - 1)] for k in range(len(MESSY) - 1))]
    names = [[m.format(arxiv=p.get("arxiv") or "2103.91234"), p["title"]] for m, p in zip(MESSY, picks)]

    qs = [d.answers[k] for k in QUESTIONS] if QUESTIONS else [*[a for a in d.answers if a["enough"]][:2], *[a for a in d.answers if not a["enough"]][:1]]
    answers = [{"q": a["question"], "answer": a["answer"], "none": "" if a["enough"] else "No passage fits, so it doesn't guess.",
                "sources": [{"text": s["text"], "paper": d.by_id[s["paper"]]["title"], "page": s["page"]} for s in a["sources"]] if a["enough"] else []} for a in qs]

    bib = {"key": cite.bibtex_keys([{"id": 1, "title": ex["title"], "authors": [{"name": a} for a in ex["authors"]], "year": ex["year"]}]), "title": ex["title"],
           "author": " and ".join(f"{a.split()[-1]}, {' '.join(a.split()[:-1])}" for a in ex["authors"]), "venue": ex["venue"], "year": str(ex["year"])}
    if isinstance(bib["key"], (list, dict)):
        bib["key"] = next(iter(bib["key"].values() if isinstance(bib["key"], dict) else bib["key"]))

    screens = [
        {"name": "Map", "src": "map.webp", "alt": "The map: papers as coloured dots in eight named groups", "say": "Distance is similarity, size is how often your own library cites a paper."},
        {"name": "3D", "src": "map3d.webp", "alt": "The same map turned in three dimensions", "say": "The same library in 3D. Drag to turn it."},
        {"name": "Paper", "src": "paper.webp", "alt": "A paper: its PDF on the left, summary, links and neighbours on the right", "say": "The PDF beside what it says, what it cites, and who cites it."},
        {"name": "Topics", "src": "topics.webp", "alt": "The Topics page: fields as sections, topics as cards with covers", "say": "Topics come from the papers. A local model names them; you can rename them."},
        {"name": "Missing", "src": "missing.webp", "alt": "The Missing page: works cited by several papers but not in the library", "say": "Works your papers keep citing that you don't have, most cited first."},
        {"name": "Ask", "src": "ask.webp", "alt": "The Ask page in the light theme, with an answer and its numbered sources", "say": "Answers with page numbers. This one is the light theme."},
        {"name": "Phone", "phones": [["map.webp", "The map on a phone"], ["paper.webp", "A paper and its summary on a phone"], ["papers.webp", "The list of papers on a phone"],
                                     ["ask.webp", "An answer with sources on a phone"]], "say": "The Android app has everything the web app has."},
    ]
    data = {"fields": fields, "points": points, "cites": cites, "words": words, "thoughts": THOUGHTS, "names": names, "example": example, "bib": bib,
            "screens": screens, "missing": missing, "answers": answers}
    path = ROOT / "site" / "assets" / "data.js"
    path.write_text("window.GROVE=" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + ";\n", encoding="utf-8")
    print(f"{path.relative_to(ROOT)}: {len(points)} papers, {len(cites)} links, {len(words)} words, {path.stat().st_size // 1024} KB; example #{i}")


if __name__ == "__main__":
    main()
