"""Measure the engine on a folder of PDFs: titles, links, same-work pairs, embeddings, topics, stability, map, gatherer.

    python tools/evaluate.py ~/Papers --cache ~/refgrove-eval [--online] [--truth titles.json] [--names] [--only titles,links]

Everything slow is cached in --cache (GROBID TEI, page text, online records, vectors, LLM answers); the PDF folder is only read.
Needs GROBID and Ollama for a first run (URLs below); later runs work from the cache.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import random
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from refgrove_server.engine import embed, grobid, kinds, layout, lookup, ocr, pdf, refs, titles, topics  # noqa: E402

SECTIONS = ("titles", "links", "pairs", "embed", "topics", "stability", "map", "gatherer")


# ---- reading the folder (cached)

def sha16(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()[:16]


def load(folder, cache, grobid_url):
    files = sorted(p for p in Path(folder).iterdir() if p.suffix.lower() == ".pdf")
    (cache / "read").mkdir(parents=True, exist_ok=True)
    (cache / "tei").mkdir(parents=True, exist_ok=True)
    out = []
    for k, path in enumerate(files, 1):
        sys.stderr.write(f"\rreading {k}/{len(files)}")
        sha = sha16(path)
        rc = cache / "read" / f"{sha}.json"
        if rc.exists():
            r = json.loads(rc.read_text())
        else:
            r = pdf.read(path)
            if (r["scanned"] or r["garbled"] or not "".join(r["texts"]).strip()) and ocr.ready():
                r["ocr"] = [ocr.text(pdf.page_image(path, i + 1, dpi=300)) for i in range(min(2, r["pages"]))]
            rc.write_text(json.dumps(r))
        tei_path = cache / "tei" / f"{sha}.xml"
        if not tei_path.exists() and not (cache / "tei" / f"{sha}.xml.err").exists() and grobid_url:
            try:
                tei_path.write_text(grobid.process(grobid_url, path.read_bytes()))
            except Exception as e:  # noqa: BLE001 - recorded, like the original run
                (cache / "tei" / f"{sha}.xml.err").write_text(str(e)[:300])
        g = grobid.parse(tei_path.read_text()) if tei_path.exists() else None
        out.append({"sha": sha, "file": path.name, "path": str(path), "pdf": r, "grobid": g})
    sys.stderr.write("\n")
    return out


def decide_titles(lib, ask=None):
    for p in lib:
        first = (p["pdf"]["texts"] or [""])[0]
        if not first.strip() and p["pdf"].get("ocr"):
            first = p["pdf"]["ocr"][0]
        cands = titles.candidates(p["pdf"], p["grobid"], p["file"])
        p["title"] = titles.decide(cands, first, ask=ask)
        g = p["grobid"] or {}
        p["doi"], p["arxiv"], p["year"] = g.get("doi"), g.get("arxiv"), g.get("year")
        p["first"] = (g.get("authors") or [{}])[0].get("name") if g.get("authors") else None


def library_rows(lib):
    return [{"id": i, "doi": p["doi"], "arxiv": p["arxiv"], "title": p["title"]["title"], "year": p["year"], "first": p["first"]}
            for i, p in enumerate(lib)]


def citation_links(lib):
    rows = library_rows(lib)
    links, matched = set(), []
    for i, p in enumerate(lib):
        rs = (p["grobid"] or {}).get("references") or []
        for n, hit in refs.match(rs, rows).items():
            if hit["paper_id"] != i:
                links.add((i, hit["paper_id"]))
                matched.append((i, n, hit))
    return links, matched


# ---- sections

def sec_titles(lib, args, cache):
    n = len(lib)
    needs = [p for p in lib if p["title"]["needs_check"]]
    by_source = {}
    for p in lib:
        by_source[p["title"]["source"]] = by_source.get(p["title"]["source"], 0) + 1
    res = {"papers": n, "needs_check": len(needs), "sources": by_source, "no_title": sum(1 for p in lib if not p["title"]["title"])}
    truth = json.loads(Path(args.truth).read_text()) if args.truth else {}
    if args.online:
        lk = lookup.Lookup(cache=lookup.DiskCache(str(cache / "online")))
        for p in lib:
            if p["doi"] and p["sha"] not in truth:
                rec = lk.by_doi(p["doi"])
                if rec and rec.get("title"):
                    truth.setdefault(p["sha"], {"title": rec["title"], "by": "doi"})
    if truth:
        right = wrong_flagged = wrong_silent = 0
        silent = []
        for p in lib:
            t = truth.get(p["sha"])
            if not t:
                continue
            ok = titles.same(p["title"]["title"], t["title"] if isinstance(t, dict) else t) >= 0.9
            if ok:
                right += 1
            elif p["title"]["needs_check"]:
                wrong_flagged += 1
            else:
                wrong_silent += 1
                silent.append((p["file"], p["title"]["title"], t["title"] if isinstance(t, dict) else t))
        checked = right + wrong_flagged + wrong_silent
        res.update({"checked": checked, "right": right, "right_pct": round(100 * right / max(checked, 1), 1),
                    "wrong_flagged": wrong_flagged, "wrong_unflagged": wrong_silent})
        if args.verbose:
            for s in silent:
                print("  wrong, not flagged:", s)
    return res


def sec_links(lib, args, cache):
    links, matched = citation_links(lib)
    by = {}
    for _, _, h in matched:
        by[h["matched_by"]] = by.get(h["matched_by"], 0) + 1
    all_refs = [dict(r, paper_id=i) for i, p in enumerate(lib) for r in ((p["grobid"] or {}).get("references") or [])]
    miss = refs.missing(all_refs, library_rows(lib), 2)
    res = {"references": len(all_refs), "matched_refs": len(matched), "links": len(links), "by": by,
           "linked_papers": len({a for a, b in links} | {b for a, b in links}), "missing_min2": len(miss),
           "missing_top_count": miss[0]["count"] if miss else 0}
    sample = [m for m in matched if m[2]["matched_by"] == "title"]
    random.Random(1).shuffle(sample)
    with open(cache / "title_match_sample.txt", "w") as f:
        for i, n, h in sample[:60]:
            ref = next(r for r in lib[i]["grobid"]["references"] if r["n"] == n)
            f.write(f"REF  {ref.get('title')} | {', '.join(ref.get('authors') or [])[:60]} | {ref.get('year')}\n"
                    f"LIB  {lib[h['paper_id']]['title']['title']} | {lib[h['paper_id']]['first']} | {lib[h['paper_id']]['year']}\n\n")
    with open(cache / "missing_top.txt", "w") as f:
        for m in miss[:80]:
            f.write(f"{m['count']:3d}  {m['key'][:40]:40s}  {m['title']}\n")
    return res


def sec_pairs(lib, args, cache):
    rows = library_rows(lib)
    pairs = refs.duplicates(rows)
    with open(cache / "pairs.txt", "w") as f:
        for a, b, why in pairs:
            f.write(f"{why:6s} {lib[a]['file'][:50]:50s} | {lib[b]['file'][:50]}\n       {rows[a]['title']}\n       {rows[b]['title']}\n")
    shas = {}
    for p in lib:
        shas.setdefault(p["sha"], []).append(p["file"])
    return {"pairs": len(pairs), "by": {w: sum(1 for *_, x in pairs if x == w) for w in {x for *_, x in pairs}},
            "identical_files": sum(len(v) - 1 for v in shas.values())}


def vectors(lib, args, cache, mode="title+abstract"):
    model = args.embed_model
    path = cache / "vectors" / (hashlib.sha1(f"{model}|{mode}".encode()).hexdigest()[:12] + ".npz")
    path.parent.mkdir(parents=True, exist_ok=True)
    have = dict(np.load(path)) if path.exists() else {}
    todo = [p for p in lib if p["sha"] not in have]
    if todo:
        e = embed.Embedder(args.ollama, model)
        items = [paper_item(p, mode) for p in todo]
        for k in range(0, len(items), 32):
            sys.stderr.write(f"\rembedding {k}/{len(items)}")
            for p, v in zip(todo[k:k + 32], e.papers(items[k:k + 32])):
                have[p["sha"]] = v
        sys.stderr.write("\n")
        np.savez(path, **have)
    return np.stack([have[p["sha"]] for p in lib]).astype(np.float32)


def paper_item(p, mode):
    g = p["grobid"] or {}
    item = {"title": p["title"]["title"] or "", "abstract": g.get("abstract") or "", "text": "\n".join(p["pdf"]["texts"][:3])}
    if mode == "title+abstract+intro":
        from refgrove_server.engine.llm import _section
        intro = _section("\n".join(p["pdf"]["texts"]), r"(?:^|\n)\s*(?:\d+\.?|I\.?)?\s*Introduction\b", 1500)
        item["abstract"] = (item["abstract"] + "\n\n" + intro).strip()
    return item


def citation_neighbours(v, links):
    """MRR and nDCG@10 of finding a paper's in-library citation neighbours among all others by cosine."""
    nb = {}
    for a, b in links:
        nb.setdefault(a, set()).add(b)
        nb.setdefault(b, set()).add(a)
    s = v @ v.T
    np.fill_diagonal(s, -9)
    rr, nd = [], []
    for i, rel in nb.items():
        order = np.argsort(-s[i])
        ranks = [int(np.where(order == j)[0][0]) + 1 for j in rel]
        rr.append(1 / min(ranks))
        dcg = sum(1 / np.log2(r + 1) for r in ranks if r <= 10)
        idcg = sum(1 / np.log2(r + 1) for r in range(1, min(len(rel), 10) + 1))
        nd.append(dcg / idcg)
    return {"queries": len(nb), "mrr": round(float(np.mean(rr)), 3), "ndcg10": round(float(np.mean(nd)), 3)}


def sec_embed(lib, args, cache):
    links, _ = citation_links(lib)
    out = {}
    for mode in args.embed_modes.split(","):
        out[mode] = citation_neighbours(vectors(lib, args, cache, mode), links)
    return out


def topic_stats(g, v, links, n):
    from sklearn.metrics import silhouette_score
    sizes = sorted((len(t["ids"]) for t in g["topics"]), reverse=True)
    lab = np.array([g["assign"][i] for i in range(n)])
    field_of = {t: f["key"] for f in g["fields"] for t in f["topics"]}
    fl = np.array([field_of[x] for x in lab])
    inside_t = sum(1 for a, b in links if lab[a] == lab[b]) / max(len(links), 1)
    inside_f = sum(1 for a, b in links if fl[a] == fl[b]) / max(len(links), 1)
    sil = silhouette_score(v, lab, metric="cosine") if 1 < len(set(lab)) < n else 0.0
    return {"fields": len(g["fields"]), "topics": len(g["topics"]), "largest_topic_pct": round(100 * sizes[0] / n, 1),
            "largest_field_pct": round(100 * max(np.unique(fl, return_counts=True)[1]) / n, 1),
            "singletons": sum(1 for s in sizes if s == 1), "sizes": sizes,
            "links_inside_topic": round(inside_t, 3), "links_inside_field": round(inside_f, 3), "silhouette": round(float(sil), 3)}


def sec_topics(lib, args, cache):
    from sklearn.metrics import adjusted_rand_score
    v = vectors(lib, args, cache)
    links, _ = citation_links(lib)
    n = len(lib)
    ids = list(range(n))
    g = topics.group(v, ids, sorted(links))
    res = topic_stats(g, v, links, n)
    aris = []
    for seed in range(5):
        keep = sorted(random.Random(seed).sample(ids, int(0.9 * n)))
        g2 = topics.group(v[keep], keep, [(a, b) for a, b in links if a in set(keep) and b in set(keep)])
        aris.append(adjusted_rand_score([g["assign"][i] for i in keep], [g2["assign"][i] for i in keep]))
    res["ari_drop10_mean"] = round(float(np.mean(aris)), 3)
    if args.names:
        res["names"] = name_groups(lib, g, v, args, cache)
    with open(cache / "topics.txt", "w") as f:
        names = res.get("names") or {}
        for fd in g["fields"]:
            f.write(f"\n## {names.get(fd['key'], fd['key'])}\n")
            for tk in fd["topics"]:
                members = next(t["ids"] for t in g["topics"] if t["key"] == tk)
                f.write(f"  - {names.get(tk, tk)} ({len(members)})\n")
                for i in members[:6]:
                    f.write(f"      {lib[i]['title']['title']}\n")
    if "names" in res:
        res["names"] = list(res["names"].values())
    return res


def name_groups(lib, g, v, args, cache):
    from refgrove_server.engine.llm import Llm
    texts = [(p["title"]["title"] or "") + ". " + ((p["grobid"] or {}).get("abstract") or "") for p in lib]
    tgroups = {t["key"]: t["ids"] for t in g["topics"]}
    fgroups = {f["key"]: [i for tk in f["topics"] for i in tgroups[tk]] for f in g["fields"]}
    kw = topics.keywords({**tgroups, **fgroups}, texts)
    llm = Llm(args.ollama, args.llm_model)
    ask = cached_ask(llm, cache)

    def central(ids):
        c = v[ids].mean(0)
        return [lib[i]["title"]["title"] for i in np.array(ids)[np.argsort(-(v[ids] @ c))][:8]]

    finfo = {fk: {"keywords": kw[fk], "titles": central(m), "siblings": list(fgroups), "level": "field", "size": len(m)}
             for fk, m in fgroups.items()}
    names = {k: x["name"] for k, x in topics.name(finfo, ask=ask).items()}
    for f in g["fields"]:
        tinfo = {tk: {"keywords": kw[tk], "titles": central(tgroups[tk]), "siblings": f["topics"], "level": "topic",
                      "parent": names[f["key"]], "size": len(tgroups[tk])} for tk in f["topics"]}
        names.update({k: x["name"] for k, x in topics.name(tinfo, ask=ask).items()})
    return names


def cached_ask(llm, cache):
    folder = cache / "llm"
    folder.mkdir(parents=True, exist_ok=True)

    def ask(prompt, schema=None, system=None):
        key = hashlib.sha1(json.dumps([llm.model, prompt, schema, system]).encode()).hexdigest()
        f = folder / f"{key}.json"
        if f.exists():
            return json.loads(f.read_text())
        r = llm.ask(prompt, schema, system)
        f.write_text(json.dumps(r))
        return r

    return ask


def sec_stability(lib, args, cache):
    v = vectors(lib, args, cache)
    links, _ = citation_links(lib)
    n = len(lib)
    order = list(range(n))
    random.Random(7).shuffle(order)
    base = sorted(order[: n - 60])
    out = {}

    def run(ids, previous=None, prev_xy=None):
        sub = [(a, b) for a, b in links if a in set(ids) and b in set(ids)]
        g = topics.group(v[ids], ids, sub, previous=previous)
        xy = layout.fit(v[ids], prev_xy, ids)
        return g, {i: tuple(xy[k]) for k, i in enumerate(ids)}

    g0, xy0 = run(base)
    for add in (1, 10, 60):
        ids = sorted(base + order[n - 60: n - 60 + add])
        g1, xy1 = run(ids, g0, xy0)
        old_topics = {t["key"]: set(t["ids"]) for t in g0["topics"]}
        new_topics = {t["key"]: set(t["ids"]) for t in g1["topics"]}
        survive = [k for k, m in old_topics.items() if any(len(m & nm) > 0.5 * len(m) for nm in new_topics.values())]
        kept = [k for k in survive if k in new_topics and len(old_topics[k] & new_topics[k]) > 0.5 * len(old_topics[k])]
        moved = np.array([np.linalg.norm(np.array(xy1[i]) - np.array(xy0[i])) for i in base])
        out[f"add{add}"] = {"topics_surviving": len(survive), "kept_key": len(kept),
                            "papers_same_topic_pct": round(100 * np.mean([g1["assign"][i] == g0["assign"][i] for i in base]), 1),
                            "median_move": round(float(np.median(moved)), 4), "p90_move": round(float(np.percentile(moved, 90)), 4)}
    return out


def map_stats(v, y, k=10):
    from sklearn.manifold import trustworthiness
    n = len(v)
    k = min(k, n - 2)
    hi = np.argsort(-(v @ v.T), axis=1)[:, 1:k + 1]
    d2 = ((y[:, None, :] - y[None, :, :]) ** 2).sum(-1)
    lo = np.argsort(d2, axis=1)[:, 1:k + 1]
    recall = np.mean([len(set(hi[i]) & set(lo[i])) / k for i in range(n)])
    np.fill_diagonal(d2, np.inf)
    nn = np.sqrt(d2.min(1))
    gap = layout.min_gap(n, y.shape[1])
    return {"trust": round(float(trustworthiness(v, y, n_neighbors=k, metric="cosine")), 3), "recall10": round(float(recall), 3),
            "overlapping_pct": round(100 * float(np.mean(nn < 0.5 * gap)), 1)}


def sec_map(lib, args, cache):
    v = vectors(lib, args, cache)
    ids = list(range(len(v)))
    t = time.time()
    y = layout.fit(v, None, ids)
    secs = time.time() - t
    res = {"2d": map_stats(v, y), "seconds": round(secs, 1), "deterministic": bool(np.array_equal(y, layout.fit(v, None, ids)))}
    res["3d"] = map_stats(v, layout.fit(v, None, ids, dims=3))
    for n in (5, 7, 30, 100):
        sub = ids[:n]
        res[f"n{n}"] = map_stats(v[sub], layout.fit(v[sub], None, sub)) if n > 3 else None
    return res


def sec_gatherer(lib, args, cache):
    counts = {"paper": 0, "unsure": 0, "no": 0}
    wrong = []
    for p in lib:
        texts = p["pdf"]["texts"]
        n = len(texts)
        want = sorted(set(list(range(min(n, 3))) + list(range(max(0, n - 4), n))))
        r = kinds.is_paper(kinds.facts([texts[i] for i in want], n, p["file"], p["pdf"]["meta"]["title"] or ""))
        counts[r["verdict"]] += 1
        if r["verdict"] != "paper":
            wrong.append((r["verdict"], r["score"], r["why"], p["file"]))
    res = {"library": counts}
    if args.negatives:
        neg = {"paper": 0, "unsure": 0, "no": 0}
        for f in sorted(Path(args.negatives).glob("*.pdf")):
            r = pdf.read(f)
            texts = r["texts"]
            n = len(texts)
            want = sorted(set(list(range(min(n, 3))) + list(range(max(0, n - 4), n))))
            v = kinds.is_paper(kinds.facts([texts[i] for i in want], n, f.name, r["meta"]["title"] or ""))
            neg[v["verdict"]] += 1
            if v["verdict"] != "no":
                wrong.append((v["verdict"], v["score"], v["why"], "NEG " + f.name))
        res["negatives"] = neg
    with open(cache / "gatherer_misses.txt", "w") as f:
        for w in wrong:
            f.write(f"{w}\n")
    return res


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("folder")
    ap.add_argument("--cache", default=os.path.expanduser("~/.cache/refgrove-evaluate"))
    ap.add_argument("--grobid", default="http://127.0.0.1:8070")
    ap.add_argument("--ollama", default="http://127.0.0.1:11434")
    ap.add_argument("--embed-model", default=embed.DEFAULT_MODEL)
    ap.add_argument("--embed-modes", default="title+abstract", help="comma list: title+abstract, title+abstract+intro")
    ap.add_argument("--llm-model", default="qwen2.5:7b")
    ap.add_argument("--online", action="store_true", help="check titles against Crossref by DOI (1 request/s, cached)")
    ap.add_argument("--truth", help="JSON {sha16: title or {title}} of checked titles")
    ap.add_argument("--negatives", help="a folder of PDFs that are not papers, for the gatherer")
    ap.add_argument("--names", action="store_true", help="name topics with the local LLM")
    ap.add_argument("--only", default=",".join(SECTIONS))
    ap.add_argument("-v", "--verbose", action="store_true")
    args = ap.parse_args()
    cache = Path(args.cache).expanduser()
    cache.mkdir(parents=True, exist_ok=True)
    lib = load(args.folder, cache, args.grobid)
    decide_titles(lib)
    report = {}
    for s in args.only.split(","):
        t = time.time()
        report[s] = globals()["sec_" + s](lib, args, cache)
        print(f"== {s} ({time.time() - t:.0f}s)\n{json.dumps(report[s], indent=1, default=str)}", flush=True)
    (cache / "report.json").write_text(json.dumps(report, indent=1, default=str))


if __name__ == "__main__":
    main()
