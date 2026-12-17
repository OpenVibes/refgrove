#!/usr/bin/env python3
"""Screenshots of the web app for the README (docs/shots/*.png) and the site (site/assets/shots/*.webp), from a demo server.

    .venv/bin/refgrove demo --port 8961 &
    python tools/shots.py [--url http://127.0.0.1:8961]          # needs Playwright and Chrome

Only ever point it at `refgrove demo`: every paper in the pictures must be made up.
"""
from __future__ import annotations

import argparse
import json
import urllib.parse
import urllib.request
from pathlib import Path

from PIL import Image
from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parent.parent
DOCS, SITE = ROOT / "docs" / "shots", ROOT / "site" / "assets" / "shots"
EMAIL, PASSWORD = "demo@example.com", "demo-password-1"
PAPER = "Listening for Rain"                 # the paper on the Paper screen
QUESTION = 0                                 # which prepared answer to ask (index into the demo's answers)


def api(base: str, path: str, token: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(base + "/api/v1" + path, data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://127.0.0.1:8961")
    a = ap.parse_args()
    base = a.url.rstrip("/")
    login = json.load(urllib.request.urlopen(urllib.request.Request(base + "/api/v1/auth/login", json.dumps(
        {"email": EMAIL, "password": PASSWORD}).encode(), {"Content-Type": "application/json"}), timeout=30))
    token = login["token"]
    if login["user"]["email"] != EMAIL:
        raise SystemExit("That isn't a demo server.")
    paper = api(base, "/search?q=" + urllib.parse.quote(PAPER), token)["papers"][0]
    question = json.loads((ROOT / "refgrove_server" / "demo_data" / "library.json").read_text())["answers"][QUESTION]["question"]
    DOCS.mkdir(parents=True, exist_ok=True)
    SITE.mkdir(parents=True, exist_ok=True)

    shots: list[tuple[str, str]] = []
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="chrome")
        ctx = b.new_context(viewport={"width": 1440, "height": 900}, device_scale_factor=2)
        ctx.add_cookies([{"name": "rgs", "value": token, "url": base}])
        pg = ctx.new_page()
        errors: list[str] = []
        pg.on("pageerror", lambda e: errors.append(str(e)))

        def go(hash_: str, theme: str = "dark", wait: int = 1500) -> None:
            pg.emulate_media(color_scheme=theme)          # the demo's theme setting is "system"
            pg.goto(f"{base}/app/{hash_}")
            pg.wait_for_load_state("networkidle")
            pg.wait_for_timeout(wait)

        def shot(name: str, docs: str | None = None) -> None:
            path = SITE / f"{name}.png"
            pg.screenshot(path=str(path))
            shots.append((name, docs or ""))

        go("#/map", wait=3500)
        shot("map", "map-dark")
        pg.get_by_role("button", name="2D").click()
        pg.wait_for_timeout(1200)
        pg.mouse.move(900, 450)
        pg.mouse.down()
        pg.mouse.move(760, 420, steps=12)
        pg.mouse.up()
        pg.wait_for_timeout(1200)
        shot("map3d")
        go(f"#/paper/{paper['id']}", wait=3000)
        shot("paper", "paper-dark")
        go("#/topics", wait=2000)
        shot("topics", "topics-dark")
        go("#/missing", wait=2000)
        shot("missing", "missing-dark")
        go("#/ask", theme="light")
        pg.fill("textarea[aria-label='Question']", question)
        pg.keyboard.press("Enter")
        pg.wait_for_selector("text=Check the sources before you rely on it", timeout=60000)
        pg.wait_for_timeout(600)
        shot("ask", "ask-light")
        b.close()
        if errors:
            raise SystemExit(f"errors on the page: {errors}")

    for name, docs in shots:
        png = SITE / f"{name}.png"
        im = Image.open(png).convert("RGB")
        if docs:
            im.resize((1600, 1000), Image.LANCZOS).save(DOCS / f"{docs}.png", optimize=True)
        im.resize((2000, 1250), Image.LANCZOS).save(SITE / f"{name}.webp", quality=82, method=6)
        png.unlink()
        print(name, docs)


if __name__ == "__main__":
    main()
