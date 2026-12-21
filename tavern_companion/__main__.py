"""Entry point.

  TavernCompanion.exe            tray icon, opens the status window
  TavernCompanion.exe --tray     tray icon only (used by Start with Windows)
  TavernCompanion.exe --once     sync once, print the result, exit (no tray)
  TavernCompanion.exe --status   print link status and pending code, exit
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import sys
from logging.handlers import RotatingFileHandler

from . import __version__
from .config import Config, State, app_dir


def setup_logging(console: bool) -> None:
    root = logging.getLogger("tavern")
    root.setLevel(logging.INFO)
    fh = RotatingFileHandler(os.path.join(app_dir(), "companion.log"), maxBytes=512_000, backupCount=2, encoding="utf-8")
    fh.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root.addHandler(fh)
    if console and sys.stderr is not None:  # a windowed .exe has no stderr
        root.addHandler(logging.StreamHandler(sys.stderr))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="TavernCompanion", description="The Tavern companion " + __version__)
    ap.add_argument("--tray", action="store_true", help="start in the tray without opening the window")
    ap.add_argument("--once", action="store_true", help="sync once and exit")
    ap.add_argument("--status", action="store_true", help="print link status and exit")
    ap.add_argument("--api", help="backend URL (saved to config.json)")
    ap.add_argument("--wow", help="WoW Forever folder (saved to config.json)")
    args = ap.parse_args(argv)

    cfg = Config.load()
    if args.api:
        cfg.api_base = args.api.rstrip("/")
    if args.wow:
        cfg.wow_path = args.wow
    if args.api or args.wow:
        cfg.save()

    if args.once or args.status:
        setup_logging(console=True)
        from .api import Api
        from .sync import Syncer

        s = Syncer(cfg, State.load(), Api(cfg.api_base, cfg.api_key))
        if args.status:
            print(json.dumps(s.refresh_status(), indent=2))
            return 0
        r = s.sync(force=True)
        print(json.dumps({"ok": r.ok, "uploaded": r.uploaded, "batches": r.batches, "rejected": r.rejected, "error": r.error}, indent=2))
        st = s.refresh_status()
        if not st.get("linked") and st.get("pending_code"):
            print(f"Not linked yet. In the Tavern Discord type: /link {st['pending_code']}")
        return 0 if r.ok else 1

    setup_logging(console=False)
    from .app import App

    App().run(show_window=not args.tray)
    return 0


if __name__ == "__main__":
    sys.exit(main())
