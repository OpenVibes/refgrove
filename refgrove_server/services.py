"""Seam between the server and refgrove_server.engine, plus safe public HTTP fetching and Ollama/GROBID status."""

from __future__ import annotations

import ipaddress
import json
import math
import re
import socket
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator
from urllib.parse import urljoin, urlsplit
from urllib.request import getproxies

import httpx
import numpy as np

from . import __version__, pdfjob
from .config import Settings
from .db import Invalid, Unavailable

CGNAT = ipaddress.ip_network("100.64.0.0/10")
IPV6_ULA = ipaddress.ip_network("fc00::/7")
MAX_REDIRECTS = 6


# ------------------------------------------------------------------ safe public HTTP fetch

def _ip_allowed(ip_str: str) -> bool:
    ip = ipaddress.ip_address(ip_str.split("%")[0])
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if not ip.is_global or ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified:
        return False
    if isinstance(ip, ipaddress.IPv4Address) and ip in CGNAT:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip in IPV6_ULA:
        return False
    return True


def check_public_host(host: str, resolver: Callable[..., list[Any]] = socket.getaddrinfo) -> None:
    if not host:
        raise Invalid("Missing host name in link.")
    try:
        ip = ipaddress.ip_address(host.strip("[]"))
    except ValueError:
        ip = None
    if ip is not None:
        if not _ip_allowed(str(ip)):
            raise Invalid("That link points to a private or local network address.")
        return
    try:
        infos = resolver(host, None, proto=socket.IPPROTO_TCP)
    except OSError as e:
        raise Invalid(f"Couldn't find the address for {host}.") from e
    if not infos:
        raise Invalid(f"Couldn't find the address for {host}.")
    for info in infos:
        addr = info[4][0]
        if not _ip_allowed(addr):
            raise Invalid("That link points to a private or local network address.")


def _check_peer(r: httpx.Response) -> None:
    """The address that really answered: a name may resolve to something else the second time it is asked."""
    stream = r.extensions.get("network_stream")
    addr = stream.get_extra_info("server_addr") if stream is not None and not getproxies() else None
    if addr and not _ip_allowed(str(addr[0])):
        raise Invalid("That link points to a private or local network address.")


def safe_stream_to_file(
    url: str,
    dest: Path,
    *,
    max_bytes: int,
    timeout: float = 30.0,
    headers: dict[str, str] | None = None,
    client: httpx.Client | None = None,
    resolver: Callable[..., list[Any]] = socket.getaddrinfo,
) -> tuple[str, str, int]:
    """Download a public URL to `dest`, checking every redirect hop for private/CGNAT addresses.
    Returns (final_url, content_type, byte_count)."""
    own = client is None
    req_headers = {"User-Agent": f"Refgrove/{__version__}"}
    if headers:
        req_headers.update(headers)
    client = client or httpx.Client(timeout=timeout, follow_redirects=False, headers=req_headers)
    cur = url
    try:
        for _ in range(MAX_REDIRECTS + 1):
            parts = urlsplit(cur)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                raise Invalid("Only http and https links can be fetched.")
            check_public_host(parts.hostname, resolver=resolver)
            with client.stream("GET", cur, headers=req_headers) as r:
                _check_peer(r)
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    cur = urljoin(cur, r.headers["location"])
                    continue
                if r.status_code >= 400:
                    raise Invalid(f"The server answered HTTP {r.status_code}.")
                total = 0
                with open(dest, "wb") as f:
                    for chunk in r.iter_bytes(65536):
                        total += len(chunk)
                        if total > max_bytes:
                            raise Invalid(f"That file is larger than {max(1, max_bytes // (1 << 20))} MB.")
                        f.write(chunk)
                return str(r.url), r.headers.get("content-type", ""), total
        raise Invalid("Too many redirects.")
    except httpx.HTTPError as e:
        raise Invalid(f"Couldn't download that link ({type(e).__name__}).") from e
    finally:
        if own:
            client.close()


def safe_fetch_text(
    url: str,
    headers: dict[str, str] | None = None,
    timeout: float = 20.0,
    max_bytes: int = 8 << 20,
    client: httpx.Client | None = None,
    resolver: Callable[..., list[Any]] = socket.getaddrinfo,
) -> tuple[int, str]:
    """Safe (status, text) fetcher for online lookup APIs, refusing private/CGNAT addresses on every hop."""
    own = client is None
    req_headers = {"User-Agent": f"Refgrove/{__version__}"}
    if headers:
        req_headers.update(headers)
    client = client or httpx.Client(timeout=timeout, follow_redirects=False, headers=req_headers)
    cur = url
    try:
        for _ in range(MAX_REDIRECTS + 1):
            parts = urlsplit(cur)
            if parts.scheme not in ("http", "https") or not parts.hostname:
                return 0, ""
            try:
                check_public_host(parts.hostname, resolver=resolver)
            except Invalid:
                return 0, ""
            with client.stream("GET", cur, headers=req_headers) as r:
                _check_peer(r)
                if r.status_code in (301, 302, 303, 307, 308) and r.headers.get("location"):
                    cur = urljoin(cur, r.headers["location"])
                    continue
                buf = bytearray()
                for chunk in r.iter_bytes(65536):
                    buf += chunk
                    if len(buf) > max_bytes:
                        break
                return r.status_code, buf.decode("utf-8", "replace")
        return 0, ""
    except (httpx.HTTPError, Invalid):
        return 0, ""
    finally:
        if own:
            client.close()


# ------------------------------------------------------------------ engine service facade

def _norm_title_fallback(title: str | None) -> str:
    if not title:
        return ""
    t = unicodedata.normalize("NFKD", str(title))
    t = "".join(c for c in t if not unicodedata.combining(c))
    t = t.lower().replace("&", " and ")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9]+", " ", t)).strip()


def _same_title_fallback(a: str | None, b: str | None) -> float:
    na, nb = _norm_title_fallback(a), _norm_title_fallback(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    sa, sb = set(na.split()), set(nb.split())
    return len(sa & sb) / max(1, len(sa | sb))


def _model_present(want: str, have: set[str]) -> bool:
    w = want.strip().lower()
    if w in have:
        return True
    if ":" not in w and f"{w}:latest" in have:
        return True
    if w.endswith(":latest") and w[:-7] in have:
        return True
    return False


class Services:
    """Adapter around refgrove_server.engine so the server has one place to call (and tests can override)."""

    def __init__(self, settings: Settings, cache_dir: Path | None = None):
        self.settings = settings
        self.cache_dir = cache_dir
        self._lookup_inst: Any = None
        self._lookup_key: tuple[str | None, str | None] | None = None
        self.resolver: Callable[..., list[Any]] = socket.getaddrinfo
        self.http_client: httpx.Client | None = None

    # --- PDF & OCR

    def read_pdf(self, path: Path | str) -> dict[str, Any]:
        return pdfjob.run("read", str(path))

    def cover_pdf(self, path: Path | str, width: int = 480) -> bytes | None:
        try:
            return pdfjob.run("cover", str(path), width)
        except pdfjob.PdfCrash:
            return None

    def page_image(self, path: Path | str, page: int, dpi: int = 200) -> Any:
        return pdfjob.run("page", str(path), page, dpi)

    def word_count(self, texts: list[str]) -> int:
        try:
            from .engine import pdf as epdf
            return epdf.words(texts)
        except ImportError:
            return sum(len(re.findall(r"\S+", t or "")) for t in texts)

    def ocr_ready(self) -> bool:
        try:
            from .engine import ocr as eocr
            return bool(eocr.ready())
        except Exception:
            return False

    def ocr_text(self, image: Any) -> str:
        from .engine import ocr as eocr
        return eocr.text(image, lang=self.settings.ocr_lang)

    # --- GROBID

    def grobid_alive(self) -> str | None:
        try:
            from .engine import grobid as egrobid
            return egrobid.alive(self.settings.grobid)
        except Exception:
            return None

    def grobid_process(self, pdf_bytes: bytes) -> str:
        from .engine import grobid as egrobid
        return egrobid.process(self.settings.grobid, pdf_bytes)

    def grobid_parse(self, tei: str) -> dict[str, Any]:
        from .engine import grobid as egrobid
        return egrobid.parse(tei)

    # --- Titles

    def title_candidates(self, pdf: dict[str, Any], grobid: dict[str, Any] | None, filename: str) -> list[dict[str, Any]]:
        try:
            from .engine import titles as etitles
            return etitles.candidates(pdf, grobid, filename)
        except ImportError:
            cands = []
            if grobid and grobid.get("title"):
                cands.append({"title": grobid["title"], "source": "grobid", "score": 0.9})
            meta_t = (pdf.get("meta") or {}).get("title")
            if meta_t:
                cands.append({"title": meta_t, "source": "metadata", "score": 0.6})
            fn = re.sub(r"\.pdf$", "", filename or "", flags=re.I).replace("_", " ").strip()
            if fn:
                cands.append({"title": fn, "source": "filename", "score": 0.3})
            return cands

    def decide_title(self, cands: list[dict[str, Any]], first_page: str, ask: Callable[..., Any] | None = None) -> dict[str, Any]:
        try:
            from .engine import titles as etitles
            return etitles.decide(cands, first_page, ask=ask)
        except ImportError:
            if not cands:
                return {"title": "Untitled", "source": "filename", "confidence": 0.1, "options": [], "needs_check": True}
            best = max(cands, key=lambda c: c.get("score", 0))
            opts = [c["title"] for c in cands if c["title"] != best["title"]][:4]
            conf = float(best.get("score", 0.5))
            return {"title": best["title"], "source": best["source"], "confidence": conf,
                    "options": opts, "needs_check": conf < 0.7}

    def title_norm(self, title: str | None) -> str:
        try:
            from .engine import titles as etitles
            return etitles.norm(title)
        except ImportError:
            return _norm_title_fallback(title)

    def title_same(self, a: str | None, b: str | None) -> float:
        try:
            from .engine import titles as etitles
            return float(etitles.same(a, b))
        except ImportError:
            return _same_title_fallback(a, b)

    # --- Lookup & safe download

    def lookup(self, *, openalex_key: str | None = None, contact: str | None = None) -> Any:
        from .engine import lookup as elookup
        key = (openalex_key, contact)
        if self._lookup_inst is None or self._lookup_key != key:
            cache = elookup.DiskCache(str(self.cache_dir / "lookup_cache")) if self.cache_dir else {}
            self._lookup_inst = elookup.Lookup(
                fetch=lambda url, headers=None: safe_fetch_text(
                    url, headers=headers, client=self.http_client, resolver=self.resolver
                ),
                openalex_key=openalex_key,
                contact=contact,
                cache=cache,
            )
            self._lookup_key = key
        return self._lookup_inst

    def download_pdf(self, url: str, dest: Path, max_bytes: int | None = None) -> tuple[str, str, int]:
        limit = max_bytes if max_bytes is not None else self.settings.max_upload_mb * (1 << 20)
        return safe_stream_to_file(
            url, dest, max_bytes=limit, client=self.http_client, resolver=self.resolver
        )

    # --- References

    def match_refs(self, references: list[dict[str, Any]], library: list[dict[str, Any]]) -> dict[int, dict[str, Any]]:
        try:
            from .engine import refs as erefs
            return erefs.match(references, library)
        except ImportError:
            by_doi = {p["doi"].lower(): p["id"] for p in library if p.get("doi")}
            by_arx = {re.sub(r"v\d+$", "", p["arxiv"].lower()): p["id"] for p in library if p.get("arxiv")}
            by_title = {_norm_title_fallback(p.get("title")): p["id"] for p in library if len(_norm_title_fallback(p.get("title"))) >= 12}
            out = {}
            for r in references:
                d = (r.get("doi") or "").lower().strip()
                a = re.sub(r"v\d+$", "", (r.get("arxiv") or "").lower().strip())
                t = _norm_title_fallback(r.get("title"))
                if d and d in by_doi:
                    out[r["n"]] = {"paper_id": by_doi[d], "matched_by": "doi"}
                elif a and a in by_arx:
                    out[r["n"]] = {"paper_id": by_arx[a], "matched_by": "arxiv"}
                elif t and t in by_title:
                    out[r["n"]] = {"paper_id": by_title[t], "matched_by": "title"}
            return out

    def same_paper(self, a: dict[str, Any], b: dict[str, Any]) -> str | None:
        from .engine import refs as erefs
        return erefs.same_paper(a, b)

    def ref_works(self, references: list[dict[str, Any]]) -> list[dict[str, Any]]:
        from .engine import refs as erefs
        return erefs.works(references)

    # --- Embeddings & calibration

    def embed_papers(self, papers: list[dict[str, Any]]) -> np.ndarray:
        from .engine.embed import Embedder
        return Embedder(self.settings.ollama, self.settings.embed_model).papers(papers)

    def embed_queries(self, texts: list[str], kind: str = "paper") -> np.ndarray:
        from .engine.embed import Embedder
        return Embedder(self.settings.ollama, self.settings.embed_model).queries(texts, kind=kind)

    def embed_passages(self, texts: list[str]) -> np.ndarray:
        from .engine.embed import Embedder
        return Embedder(self.settings.ollama, self.settings.embed_model).passages(texts)

    def calibrate(self, vectors: np.ndarray) -> dict[str, float]:
        from .engine.embed import calibrate
        return calibrate(vectors)

    def score(self, cos: float, cal: dict[str, float] | None) -> float:
        from .engine.embed import score
        return score(cos, cal or {"typical": 0.5, "close": 0.9})

    # --- Layout

    def fit_layout(self, vectors: np.ndarray, previous: dict[int, tuple[float, ...]] | None,
                   ids: list[int], dims: int = 2, seed: int = 7) -> np.ndarray:
        try:
            from .engine import layout as elayout
            return elayout.fit(vectors, previous=previous, ids=ids, dims=dims, seed=seed)
        except ImportError:
            v = np.asarray(vectors, dtype=np.float32)
            n = len(v)
            if n == 0:
                return np.zeros((0, dims), dtype=np.float32)
            if n == 1:
                return np.zeros((1, dims), dtype=np.float32)
            d = np.clip(1.0 - v @ v.T, 0.0, 2.0)
            j = np.eye(n) - 1.0 / n
            b = -0.5 * j @ (d ** 2) @ j
            w, u = np.linalg.eigh(b)
            order = np.argsort(w)[::-1][:dims]
            y = u[:, order] * np.sqrt(np.clip(w[order], 1e-9, None))
            m = float(np.abs(y).max())
            return (y / m * 0.9 if m > 0 else y).astype(np.float32)

    def place_point(self, vector: np.ndarray, vectors: np.ndarray, coords: np.ndarray, k: int = 6) -> np.ndarray:
        try:
            from .engine import layout as elayout
            return elayout.place(vector, vectors, coords, k=k)
        except ImportError:
            c = np.asarray(coords, dtype=np.float64)
            if len(c) == 0:
                return np.zeros(c.shape[1] if c.ndim == 2 else 2, dtype=np.float32)
            sims = np.asarray(vectors, dtype=np.float32) @ np.asarray(vector, dtype=np.float32)
            top = np.argsort(-sims)[:min(k, len(c))]
            w = np.clip(sims[top], 1e-3, None) ** 4
            p = (c[top] * w[:, None]).sum(0) / w.sum()
            return np.clip(p, -1.0, 1.0).astype(np.float32)

    def neighbours(self, vectors: np.ndarray, k: int = 8) -> list[tuple[int, int, float]]:
        try:
            from .engine import layout as elayout
            return elayout.neighbours(vectors, k=k)
        except ImportError:
            v = np.asarray(vectors, dtype=np.float32)
            n = len(v)
            if n < 2:
                return []
            k = min(k, n - 1)
            sims = v @ v.T
            np.fill_diagonal(sims, -2.0)
            out: dict[tuple[int, int], float] = {}
            for i in range(n):
                top = np.argsort(-sims[i])[:k]
                for j in top:
                    a, b = (i, int(j)) if i < int(j) else (int(j), i)
                    out[(a, b)] = float(sims[i, j])
            return sorted(((a, b, c) for (a, b), c in out.items()), key=lambda t: (t[0], -t[2]))

    def between(self, a: int, b: int, vectors: np.ndarray, limit: int = 6) -> list[int]:
        try:
            from .engine import layout as elayout
            return elayout.between(a, b, vectors, limit=limit)
        except ImportError:
            if a == b:
                return [a]
            v = np.asarray(vectors, dtype=np.float32)
            n = len(v)
            edges = self.neighbours(v, k=min(10, max(1, n - 1)))
            adj: dict[int, list[tuple[int, float]]] = {i: [] for i in range(n)}
            for i, j, c in edges:
                w = max(1e-6, 1.0 - c) ** 2
                adj[i].append((j, w))
                adj[j].append((i, w))
            dist = [math.inf] * n
            prev = [-1] * n
            dist[a] = 0.0
            seen: set[int] = set()
            for _ in range(n):
                u = min((i for i in range(n) if i not in seen), key=lambda i: dist[i], default=-1)
                if u < 0 or dist[u] == math.inf or u == b:
                    break
                seen.add(u)
                for nxt, w in adj[u]:
                    nd = dist[u] + w
                    if nd < dist[nxt]:
                        dist[nxt] = nd
                        prev[nxt] = u
            if prev[b] < 0:
                return [a, b]
            path = [b]
            while path[-1] != a:
                path.append(prev[path[-1]])
            path.reverse()
            if len(path) > limit + 2:
                keep = np.linspace(0, len(path) - 1, limit + 2).round().astype(int)
                path = [path[i] for i in keep]
            return path

    def hull(self, points: list[list[float]] | np.ndarray) -> list[list[float]]:
        try:
            from .engine import layout as elayout
            return elayout.hull(points)
        except ImportError:
            p = np.asarray(points, dtype=np.float64)
            if len(p) == 0:
                return []
            c = p.mean(0)
            r = max(0.03, float(np.linalg.norm(p - c, axis=1).max()) + 0.03)
            ang = np.linspace(0, 2 * np.pi, 16, endpoint=False)
            return np.round(np.c_[c[0] + r * np.cos(ang), c[1] + r * np.sin(ang)], 4).tolist()

    # --- Topics

    def group_topics(self, vectors: np.ndarray, ids: list[int], links: Iterable[tuple[int, int]] = (),
                     previous: dict[str, Any] | None = None, pinned: dict[int, str] | None = None, fresh: bool = False) -> dict[str, Any]:
        from .engine import topics as etopics
        return etopics.group(vectors, ids, links=list(links), previous=previous, pinned=pinned, fresh=fresh)

    def topic_keywords(self, groups: dict[str, list[int]], texts: list[str], top: int = 8) -> dict[str, list[str]]:
        from .engine import topics as etopics
        return etopics.keywords(groups, texts, top=top)

    def name_topics(self, groups: dict[str, dict[str, Any]], ask: Callable[..., Any] | None = None) -> dict[str, dict[str, Any]]:
        from .engine import topics as etopics
        return etopics.name(groups, ask=ask)

    # --- LLM, passages, citations

    def llm_ask(self, prompt: str, schema: dict[str, Any] | None = None, system: str | None = None,
                temperature: float = 0) -> Any:
        from .engine.llm import Llm
        return Llm(self.settings.ollama, self.settings.model).ask(prompt, schema=schema, system=system, temperature=temperature)

    def llm_stream(self, prompt: str, system: str | None = None, temperature: float = 0) -> Iterator[str]:
        from .engine.llm import Llm
        return Llm(self.settings.ollama, self.settings.model).stream(prompt, system=system, temperature=temperature)

    def summarise(self, paper: dict[str, Any]) -> dict[str, Any]:
        from .engine import llm as ellm
        return ellm.summarise(paper, self.llm_ask)

    def split_passages(self, texts: list[str]) -> list[dict[str, Any]]:
        from .engine import passages as epass
        return epass.split(texts)

    def answer_passages(self, question: str, hits: list[dict[str, Any]], stream: Callable[[str, str], Iterator[str]]) -> Iterator[dict[str, Any]]:
        from .engine import passages as epass
        return epass.answer(question, hits, stream)

    def cite_render(self, papers: list[dict[str, Any]], style: str) -> str:
        try:
            from .engine import cite as ecite
            return ecite.render(papers, style)
        except ImportError:
            if style == "csl":
                return json.dumps([{"id": str(p.get("id", "")), "title": p.get("title")} for p in papers], indent=2)
            return "\n\n".join(f"{p.get('title') or ''} ({p.get('year') or 'n.d.'})" for p in papers)

    def cite_published_only(self, papers: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
        try:
            from .engine import cite as ecite
            return ecite.published_only(papers)
        except ImportError:
            kept, left, swapped = [], [], []
            for p in papers:
                if p.get("published") != "preprint":
                    kept.append(p)
                elif p.get("published_version") and p["published_version"].get("title"):
                    q = dict(p)
                    pv = p["published_version"]
                    q.update({"title": pv["title"], "doi": pv.get("doi"), "venue": pv.get("venue"),
                              "year": pv.get("year") or p.get("year"), "published": "published", "arxiv_id": None})
                    kept.append(q)
                    swapped.append({"id": p.get("id"), "title": p.get("title"), "venue": pv.get("venue")})
                else:
                    left.append({"id": p.get("id"), "title": p.get("title"), "why": "Preprint with no known published version."})
            return kept, left, swapped

    # --- Engine health & pull

    def ollama_models(self) -> tuple[bool, set[str]]:
        try:
            r = httpx.get(f"{self.settings.ollama}/api/tags", timeout=3.0)
            if r.status_code != 200:
                return False, set()
            models = {str(m.get("name") or "").lower() for m in r.json().get("models") or []}
            return True, models
        except (httpx.HTTPError, ValueError):
            return False, set()

    def engine_status(self, settings_dict: dict[str, Any], waiting: int, running: int,
                      loaded_dim: int | None) -> dict[str, Any]:
        gv = self.grobid_alive()
        ol_ok, models = self.ollama_models()
        return {
            "grobid": {"ready": gv is not None, "version": gv},
            "ollama": {"ready": ol_ok},
            "embed": {"model": self.settings.embed_model, "ready": ol_ok and _model_present(self.settings.embed_model, models),
                      "loaded_dim": loaded_dim},
            "llm": {"model": self.settings.model, "ready": ol_ok and _model_present(self.settings.model, models)},
            "ocr": self.ocr_ready() and bool(settings_dict.get("ocr", True)),
            "online": bool(settings_dict.get("online", False)),
            "queue": {"waiting": waiting, "running": running},
        }

    def pull_model(self, which: str, on_progress: Callable[[dict[str, Any]], None] | None = None) -> None:
        if which not in ("embed", "llm"):
            raise Invalid("which must be 'embed' or 'llm'.")
        model = self.settings.embed_model if which == "embed" else self.settings.model
        try:
            with httpx.stream("POST", f"{self.settings.ollama}/api/pull", json={"name": model, "stream": True},
                              timeout=None) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    if not line:
                        continue
                    try:
                        msg = json.loads(line)
                    except ValueError:
                        continue
                    if on_progress:
                        on_progress({"which": which, "model": model, **msg})
        except httpx.HTTPError as e:
            raise Unavailable(f"Couldn't reach Ollama to pull {model}: {e}") from e
