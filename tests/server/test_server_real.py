"""The parts the other tests replace: reading PDFs in their own process, several at once."""
from concurrent.futures import ThreadPoolExecutor

import pytest
from fakes import pdf, spec

from refgrove_server import pdfjob
from refgrove_server.config import Settings
from refgrove_server.engine.pdf import fix_text
from refgrove_server.services import Services


def test_many_pdfs_at_once(tmp_path):
    svc = Services(Settings())
    files = []
    for i in range(6):
        files.append(tmp_path / f"{i}.pdf")
        files[-1].write_bytes(pdf(spec(f"Parallel Moss Number {i}")))
    with ThreadPoolExecutor(6) as pool:
        got = list(pool.map(svc.read_pdf, files))
        covers = list(pool.map(svc.cover_pdf, files))
    assert [g["pages"] for g in got] == [4] * 6 and all(f"Number {i}" in g["texts"][0] for i, g in enumerate(got))
    assert all(c[:4] == b"RIFF" for c in covers)
    assert svc.page_image(files[0], 1, dpi=50).size[0] > 300


def test_a_crash_is_only_a_message(tmp_path, monkeypatch):
    monkeypatch.setattr(pdfjob.sys, "executable", "/usr/bin/false")
    with pytest.raises(pdfjob.PdfCrash):
        Services(Settings()).read_pdf(tmp_path / "x.pdf")


def test_half_characters_are_repaired():
    assert fix_text("a𝐀b\ud835c") == "a\U0001d400bc"
