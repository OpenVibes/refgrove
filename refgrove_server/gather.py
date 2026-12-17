# /// script
# requires-python = ">=3.9"
# dependencies = ["pypdfium2>=4.20"]
# ///
"""Refgrove gatherer: finds the research papers on this computer and sends them to your Refgrove.

    uv run gather.py ~/Papers ~/Downloads --server https://my-server:8960

It never changes or moves your files. Only PDFs you confirm are sent.
"""
import argparse
import hashlib
import json
import os
import re
import socket
import sys
import time
import urllib.error
import urllib.request
import uuid

VERSION = "1.0"
CONFIG = os.path.join(os.path.expanduser("~"), ".config", "refgrove", "gather.json")
STATE = os.path.join(os.path.expanduser("~"), ".config", "refgrove", "gather-cache.json")
SKIP_DIRS = {"node_modules", ".git", ".hg", ".svn", "__pycache__", ".cache", "caches", "cache", ".venv", "venv", ".tox", ".mypy_cache",
             ".pytest_cache", ".npm", ".cargo", ".rustup", ".gradle", ".m2", "site-packages", ".trash", ".trashes", "$recycle.bin",
             "dist-packages", ".conda", "anaconda3", "miniconda3", ".local", ".spotlight-v100", ".fseventsd", "build", "target"}
CHUNK_FILES = 8
CHUNK_BYTES = 60 * 1024 * 1024
MAX_BYTES = 200 * 1024 * 1024


# ---- kinds.py (bundled from refgrove_server/engine/kinds.py; edit it there) ----
# ---- end kinds.py ----

if "is_paper" not in globals():  # run from the source tree: use engine/kinds.py next door
    import importlib.util
    _spec = importlib.util.spec_from_file_location(
        "refgrove_kinds", os.path.join(os.path.dirname(os.path.abspath(__file__)), "engine", "kinds.py"))
    _kinds = importlib.util.module_from_spec(_spec)
    _spec.loader.exec_module(_kinds)
    facts, is_paper = _kinds.facts, _kinds.is_paper


def gather_source():
    """This file with the current kinds.py inlined: what the server serves at /gather.py."""
    here = os.path.abspath(__file__)
    with open(here, encoding="utf-8") as f:
        src = f.read()
    kinds_path = os.path.join(os.path.dirname(here), "engine", "kinds.py")
    if not os.path.exists(kinds_path):
        return src
    with open(kinds_path, encoding="utf-8") as f:
        kinds = f.read().strip("\n")
    start = src.index("# ---- kinds.py (bundled")
    start = src.index("\n", start) + 1
    end = src.index("# ---- end kinds.py ----")
    return src[:start] + kinds + "\n" + src[end:]


# ---- finding files

def skip_dir(path, name):
    low = name.lower()
    if low in SKIP_DIRS or low.endswith(".app") or low.endswith(".photoslibrary"):
        return True
    if low == "library" and os.path.dirname(path) == os.path.expanduser("~"):
        return True  # ~/Library, but iCloud Drive (~/Library/Mobile Documents) is reached when named directly
    if os.path.exists(os.path.join(path, "pyvenv.cfg")):
        return True
    return name.startswith(".") and name not in (".", "..")


def find_pdfs(roots):
    seen = set()
    for root in roots:
        root = os.path.abspath(os.path.expanduser(root))
        if os.path.isfile(root):
            if root.lower().endswith(".pdf"):
                yield root
            continue
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not skip_dir(os.path.join(dirpath, d), d))
            for fn in sorted(filenames):
                if fn.startswith("._") or not fn.lower().endswith(".pdf"):
                    continue
                full = os.path.join(dirpath, fn)
                real = os.path.realpath(full)
                if real in seen:
                    continue
                seen.add(real)
                yield full


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def read_pdf(path):
    """(texts of the pages that matter, page count, meta title) or a reason it can't be read."""
    import pypdfium2 as pdfium
    try:
        doc = pdfium.PdfDocument(path)
    except Exception as e:
        return None, "encrypted" if "password" in str(e).lower() else "can't be opened"
    try:
        n = len(doc)
        wanted = sorted(set(list(range(min(n, 3))) + list(range(max(0, n - 4), n))))
        texts = []
        for i in wanted:
            page = doc[i]
            tp = page.get_textpage()
            texts.append(tp.get_text_range())
            tp.close()
            page.close()
        title = (doc.get_metadata_dict().get("Title") or "").strip()
        return {"texts": texts, "pages": n, "title": title}, None
    except Exception:
        return None, "can't be read"
    finally:
        doc.close()


# ---- the cache of decisions (so --watch and reruns don't read files again)

def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path, data, private=False):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600 if private else 0o644)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    if private:
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def look(path, cache):
    st = os.stat(path)
    sig = f"{st.st_size}:{int(st.st_mtime)}"
    hit = cache.get(path)
    if hit and hit.get("sig") == sig:
        return hit
    item = {"sig": sig, "bytes": st.st_size, "path": path}
    if st.st_size > MAX_BYTES:
        item.update(verdict="skip", why="larger than 200 MB")
    elif st.st_size < 1024:
        item.update(verdict="skip", why="empty or broken")
    else:
        pdf, problem = read_pdf(path)
        if problem:
            item.update(verdict="skip", why=problem)
        else:
            res = is_paper(facts(pdf["texts"], pdf["pages"], os.path.basename(path), pdf["title"]))
            item.update(verdict=res["verdict"], why=res["why"], pages=pdf["pages"])
        if item["verdict"] != "skip" or problem == "can't be read":
            item["sha"] = sha256(path)
    cache[path] = item
    return item


# ---- talking to the server

class Server:
    def __init__(self, url, key):
        self.url = url.rstrip("/")
        self.key = key

    def _req(self, method, path, body=None, headers=None, timeout=60):
        h = {"Authorization": "Bearer " + self.key, "User-Agent": "refgrove-gather/" + VERSION}
        h.update(headers or {})
        req = urllib.request.Request(self.url + "/api/v1" + path, data=body, method=method, headers=h)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                detail = json.loads(e.read().decode("utf-8")).get("detail")
            except ValueError:
                detail = None
            raise SystemExit(f"Server said {e.code}: {detail or e.reason}")
        except urllib.error.URLError as e:
            raise SystemExit(f"Can't reach {self.url}: {e.reason}")

    def me(self):
        return self._req("GET", "/auth/me")

    def known(self, shas, origins=None):
        body = {"shas": shas}
        if origins:
            body["origins"] = origins
        return self._req("POST", "/papers/known", json.dumps(body).encode(), {"Content-Type": "application/json"}).get("known", {})

    def send(self, items, computer):
        boundary = "refgrove-" + uuid.uuid4().hex
        parts = []
        for it in items:
            origin = json.dumps({"computer": computer, "path": tilde(it["path"])})
            parts.append(_field(boundary, "origin", origin))
        for it in items:
            with open(it["path"], "rb") as f:
                data = f.read()
            name = os.path.basename(it["path"]).replace('"', "'")
            parts.append((f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{name}\"\r\n"
                          "Content-Type: application/pdf\r\n\r\n").encode("utf-8") + data + b"\r\n")
        body = b"".join(parts) + f"--{boundary}--\r\n".encode()
        return self._req("POST", "/papers", body, {"Content-Type": "multipart/form-data; boundary=" + boundary}, timeout=600)


def _field(boundary, name, value):
    return f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{value}\r\n".encode("utf-8")


def tilde(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


def chunks(items):
    cur, size = [], 0
    for it in items:
        if cur and (len(cur) >= CHUNK_FILES or size + it["bytes"] > CHUNK_BYTES):
            yield cur
            cur, size = [], 0
        cur.append(it)
        size += it["bytes"]
    if cur:
        yield cur


# ---- the run

def progress(text, quiet):
    if not quiet:
        sys.stderr.write("\r\033[K" + text)
        sys.stderr.flush()


def scan(roots, cache, quiet):
    found = list(find_pdfs(roots))
    out = []
    for i, path in enumerate(found, 1):
        progress(f"Reading {i}/{len(found)}  {os.path.basename(path)[:60]}", quiet)
        try:
            out.append(look(path, cache))
        except OSError as e:
            out.append({"path": path, "verdict": "skip", "why": e.strerror or "can't be read", "bytes": 0})
    progress("", quiet)
    return out


def print_lists(items, known):
    groups = {"paper": [], "unsure": [], "skip": []}
    for it in items:
        if it.get("sha") in known:
            continue
        groups["skip" if it["verdict"] in ("no", "skip") else it["verdict"]].append(it)
    for label, key in (("Papers", "paper"), ("Not sure", "unsure"), ("Skipped", "skip")):
        print(f"\n{label} ({len(groups[key])})")
        for it in groups[key]:
            extra = f"  ({it['why']})" if key != "paper" else ""
            print(f"  {tilde(it['path'])}{extra}")
    if known:
        n = sum(1 for it in items if known.get(it.get("sha")))
        gone = sum(1 for it in items if it.get("sha") in known and not known[it["sha"]])
        if n:
            print(f"\nAlready in your library: {n} (only where they were found is added)")
        if gone:
            print(f"Deleted from your library before, so not sent again: {gone}")
    return groups


def confirm(question, default):
    if not sys.stdin.isatty():
        return default
    ans = input(f"{question} [{'Y/n' if default else 'y/N'}] ").strip().lower()
    return default if not ans else ans.startswith("y")


def run_once(args, server, cache, computer):
    items = scan(args.folders, cache, args.json)
    save_json(STATE, cache)
    shas = sorted({it["sha"] for it in items if it.get("sha") and it["verdict"] in ("paper", "unsure")})
    known = {}
    if server and shas:
        origins = {}
        for it in items:
            if it.get("sha") in shas:
                origins[it["sha"]] = {"computer": computer, "path": tilde(it["path"])}
        known = server.known(shas) if args.dry_run else server.known(shas, origins)
    if args.json:
        groups = {"paper": [], "unsure": [], "skip": []}
        for it in items:
            if it.get("sha") not in known:
                groups["skip" if it["verdict"] in ("no", "skip") else it["verdict"]].append(it)
    else:
        groups = print_lists(items, known)
    send = list(groups["paper"])
    if groups["unsure"] and (args.yes is False and not args.json) and not args.dry_run:
        if confirm(f"Also send the {len(groups['unsure'])} not-sure files?", False):
            send += groups["unsure"]
    sent = []
    if send and not args.dry_run and server:
        if args.yes or args.json or confirm(f"Send {len(send)} files to {server.url}?", True):
            total = sum(it["bytes"] for it in send)
            done = 0
            for part in chunks(send):
                progress(f"Sending {len(sent) + len(part)}/{len(send)}  {done / 1e6:.0f} of {total / 1e6:.0f} MB", args.json)
                server.send(part, computer)
                sent += part
                done += sum(it["bytes"] for it in part)
            progress("", args.json)
    unique_sent = {it.get("sha") for it in sent}
    for it in sent:
        known[it.get("sha")] = True
    if args.json:
        print(json.dumps({"papers": [_pub(it) for it in groups["paper"]], "unsure": [_pub(it) for it in groups["unsure"]],
                          "skipped": [_pub(it) for it in groups["skip"]], "known": len(known), "sent": len(unique_sent)}, indent=1))
    elif not args.dry_run:
        print(f"\nSent {len(sent)} files." if sent else "\nNothing sent.")
    return known


def _pub(it):
    return {"path": tilde(it["path"]), "why": it.get("why"), "sha": it.get("sha"), "bytes": it.get("bytes")}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Find research papers on this computer and send them to Refgrove.")
    ap.add_argument("folders", nargs="*", help="folders to look in (saved for next time)")
    ap.add_argument("--server", help="your Refgrove, e.g. https://my-server:8960")
    ap.add_argument("--key", help="an API key with scope 'add' (saved, readable only by you)")
    ap.add_argument("--watch", action="store_true", help="keep looking for new PDFs")
    ap.add_argument("--dry-run", action="store_true", help="show what would be sent, send nothing")
    ap.add_argument("--yes", action="store_true", help="send the papers without asking")
    ap.add_argument("--json", action="store_true", help="print the result as JSON")
    ap.add_argument("--every", type=int, default=120, help="seconds between looks with --watch")
    args = ap.parse_args(argv)
    cfg = load_json(CONFIG, {})
    args.server = args.server or cfg.get("server")
    args.key = args.key or cfg.get("key") or os.environ.get("REFGROVE_KEY")
    args.folders = args.folders or cfg.get("folders") or []
    if not args.folders:
        raise SystemExit("Name the folders to look in, e.g.  uv run gather.py ~/Papers ~/Downloads")
    server = None
    if args.server and args.key:
        server = Server(args.server, args.key)
        server.me()
    elif not args.dry_run:
        raise SystemExit("Give --server and --key (an API key with scope 'add', made in Settings › AI access).")
    save_json(CONFIG, {"server": args.server, "key": args.key, "folders": [tilde(os.path.abspath(os.path.expanduser(f))) for f in args.folders]},
              private=True)
    computer = socket.gethostname().split(".")[0] or "computer"
    cache = load_json(STATE, {})
    run_once(args, server, cache, computer)
    while args.watch:
        try:
            time.sleep(args.every)
        except KeyboardInterrupt:
            break
        before = {p: c.get("sig") for p, c in cache.items()}
        current = list(find_pdfs(args.folders))
        changed = [p for p in current if p not in before or _sig(p) != before[p]]
        if changed:
            args.yes = True  # in watch mode, new papers go in on their own; not-sure ones wait for a manual run
            run_once(args, server, cache, computer)


def _sig(path):
    try:
        st = os.stat(path)
        return f"{st.st_size}:{int(st.st_mtime)}"
    except OSError:
        return None


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
