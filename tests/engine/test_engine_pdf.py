import subprocess

import pytest
from PIL import Image

from makepdf import make_pdf, paper_pdf
from refgrove_server.engine import ocr, pdf


def test_read_paper(tmp_path):
    f = tmp_path / "a.pdf"
    f.write_bytes(paper_pdf(meta_title="Microsoft Word - final2.docx"))
    r = pdf.read(f)
    assert r["problem"] is None
    assert r["pages"] == 6 and len(r["texts"]) == 6
    assert "Moss Gardens" in r["texts"][0]
    assert r["meta"]["title"] == "Microsoft Word - final2.docx"
    title_line = max(r["lines"], key=lambda l: l["size"])
    assert title_line["text"].startswith("Moss Gardens") and title_line["page"] == 1 and title_line["bold"]
    assert 0 <= title_line["y"] < 0.2
    assert not r["garbled"] and not r["scanned"]
    assert pdf.words(r["texts"]) > 300


def test_broken_and_cover(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf at all")
    r = pdf.read(bad)
    assert r["problem"] and r["pages"] == 0
    good = tmp_path / "g.pdf"
    good.write_bytes(make_pdf([[("Hello there", 12, 72, 72, False)]]))
    img = pdf.cover(good, width=200)
    assert img[:4] == b"RIFF" and img[8:12] == b"WEBP"
    assert pdf.page_image(good, 1, dpi=72).size == (612, 792)


def test_garbled():
    assert pdf.is_garbled("(cid:12)(cid:4)" * 40)
    assert not pdf.is_garbled("This is an ordinary sentence about moss and light. " * 10)


def test_ocr_command_and_fallbacks():
    cmd = ocr.command()
    assert cmd[0] == "tesseract" and cmd[1:3] == ["stdin", "stdout"] and "eng" in cmd
    img = Image.new("RGB", (40, 20), "white")
    seen = {}

    def fake_run(args, input, capture_output, timeout):
        seen["args"], seen["png"] = args, input[:8]
        return subprocess.CompletedProcess(args, 0, stdout=b"Some words\n", stderr=b"")

    assert ocr.text(img, run=fake_run).strip() == "Some words"
    assert seen["png"] == b"\x89PNG\r\n\x1a\n"

    def broken(*a, **k):
        raise OSError("missing")

    assert ocr.text(img, run=broken) == ""
    assert isinstance(ocr.ready(), bool)


@pytest.mark.skipif(not ocr.ready(), reason="tesseract is not installed")
def test_ocr_real():
    assert isinstance(ocr.text(Image.new("RGB", (100, 40), "white")), str)
