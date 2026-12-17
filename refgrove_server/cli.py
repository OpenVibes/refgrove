"""`refgrove` command line: serve, demo, create-key, reset-password, reindex, regroup."""

from __future__ import annotations

import argparse
import secrets
import sys


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="refgrove", description="Refgrove server and tools. Every paper near its kin.")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("serve", help="run the server")
    s.add_argument("--host")
    s.add_argument("--port", type=int)

    d = sub.add_parser("demo", help="run a throwaway server with made-up papers")
    d.add_argument("--host", default="127.0.0.1")
    d.add_argument("--port", type=int, default=8961)

    k = sub.add_parser("create-key", help="create an API key for an account and print it once")
    k.add_argument("--email", required=True)
    k.add_argument("--name", default="CLI")
    k.add_argument("--scope", choices=("full", "read", "add"), default="full")

    rp = sub.add_parser("reset-password", help="set a new random password for an account and print it")
    rp.add_argument("--email", required=True)

    sub.add_parser("reindex", help="rebuild the search index from the database (stop the server first)")

    sub.add_parser("regroup", help="find the topics, their names and the map again from scratch (names you typed stay)")

    a = p.parse_args(argv)

    from .config import Settings

    if a.cmd == "serve":
        import logging

        import uvicorn

        from .app import create_app

        logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")
        logging.getLogger("httpx").setLevel(logging.WARNING)
        st = Settings.from_env()
        uvicorn.run(create_app(st), host=a.host or st.bind, port=a.port or st.port, proxy_headers=False,
                    timeout_keep_alive=60, timeout_graceful_shutdown=5, access_log=False)  # links can carry a token
        return 0

    if a.cmd == "demo":
        from .demo import run_demo

        return run_demo(a.host, a.port)

    st = Settings.from_env()
    if a.cmd == "reindex":
        from .core import Core

        Core(st).search.rebuild_all_fts()
        print("Search index rebuilt.")
        return 0

    if a.cmd == "regroup":
        import dataclasses

        from .core import Core

        core = Core(dataclasses.replace(st, run_background=False))
        core.pipeline.run_regroup(force_names=True, fresh=True)
        n = core.db.val("SELECT COUNT(*) FROM topics"), core.db.val("SELECT COUNT(*) FROM fields")
        print(f"{n[0]} topics in {n[1]} fields.")
        return 0

    from .auth import Auth
    from .db import DB, RefError

    st.data.mkdir(parents=True, exist_ok=True)
    auth = Auth(DB(st.data / "refgrove.sqlite"), st.registration, st.session_days)
    user = auth.find_user(a.email)
    if not user:
        print(f"No account with the email {a.email}.", file=sys.stderr)
        return 2
    try:
        if a.cmd == "create-key":
            raw, _ = auth.issue(user["id"], "key", a.name, a.scope)
            print(raw)
        elif a.cmd == "reset-password":
            new = secrets.token_urlsafe(14)
            auth.set_password(user["id"], new)
            print(f"New password for {user['email']}: {new}\nOther sessions were signed out. Change it after signing in.")
    except RefError as e:
        print(e.detail, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
