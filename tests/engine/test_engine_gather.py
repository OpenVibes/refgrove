import json
import os
import stat
import subprocess
import sys

from makepdf import make_pdf, paper_pdf
from refgrove_server import gather


def _tree(root):
    paper = paper_pdf()
    receipt = make_pdf([[("Tax Invoice", 14, 72, 72, True), ("Order number 12345   Qty 2   Unit price 10.00", 10, 72, 100, False),
                         ("Subtotal 20.00   Total amount 23.00", 10, 72, 115, False), ("Payment method: card", 10, 72, 130, False),
                         ("Thank you for your order", 10, 72, 145, False)]])
    (root / "papers").mkdir()
    (root / "papers" / "moss.pdf").write_bytes(paper)
    (root / "papers" / "._moss.pdf").write_bytes(b"\0" * 4096)
    (root / "papers" / "receipt.pdf").write_bytes(receipt)
    for skip in ("node_modules", ".git", "venv", "__pycache__"):
        (root / skip).mkdir()
        (root / skip / "hidden.pdf").write_bytes(paper)
    (root / "env").mkdir()
    (root / "env" / "pyvenv.cfg").write_text("home = /usr\n")
    (root / "env" / "inside.pdf").write_bytes(paper)


def test_find_pdfs_skips(tmp_path):
    _tree(tmp_path)
    found = sorted(os.path.relpath(p, tmp_path) for p in gather.find_pdfs([str(tmp_path)]))
    assert found == ["papers/moss.pdf", "papers/receipt.pdf"]


def test_dry_run_json(tmp_path, monkeypatch, capsys):
    _tree(tmp_path)
    monkeypatch.setattr(gather, "CONFIG", str(tmp_path / "cfg" / "gather.json"))
    monkeypatch.setattr(gather, "STATE", str(tmp_path / "cfg" / "cache.json"))
    gather.main([str(tmp_path / "papers"), "--dry-run", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert [os.path.basename(p["path"]) for p in out["papers"]] == ["moss.pdf"]
    assert [os.path.basename(p["path"]) for p in out["skipped"]] == ["receipt.pdf"] and out["sent"] == 0
    assert stat.S_IMODE(os.stat(tmp_path / "cfg" / "gather.json").st_mode) == 0o600


def test_chunks():
    items = [{"bytes": 10}] * 20
    parts = list(gather.chunks(items))
    assert sum(len(p) for p in parts) == 20 and all(len(p) <= gather.CHUNK_FILES for p in parts)


def test_gather_source_is_self_contained(tmp_path):
    src = gather.gather_source()
    assert "def is_paper(" in src and src.startswith("# /// script")
    compile(src, "gather.py", "exec")
    f = tmp_path / "gather.py"
    f.write_text(src)
    r = subprocess.run([sys.executable, str(f), "--help"], capture_output=True, text=True, timeout=60)
    assert r.returncode == 0 and "--dry-run" in r.stdout
