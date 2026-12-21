"""Settings and sync state in %APPDATA%\\TheTavern (config.json holds the API key; state.json what was sent)."""
from __future__ import annotations

import json
import os
import sys
import tempfile
from dataclasses import asdict, dataclass, field

DEFAULT_API = "https://tavern-api.vox-hots.workers.dev"
APP_DIR_NAME = "TheTavern"


def app_dir() -> str:
    base = os.environ.get("APPDATA")
    if not base:
        base = os.path.join(os.path.expanduser("~"), ".config") if sys.platform != "win32" else os.path.expanduser("~")
    d = os.path.join(base, APP_DIR_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def _write_atomic(path: str, data: dict) -> None:
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, sort_keys=True)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@dataclass
class Config:
    api_base: str = DEFAULT_API
    api_key: str = ""
    install_id: str = ""
    wow_path: str = ""          # empty: try the default locations
    ruleset: str = ""           # empty: guess from realm folder names, per WoW account
    autostart: bool = False
    poll_seconds: int = 15      # how often to look for a changed Tavern.lua
    max_interval_hours: int = 24
    download_index: bool = True  # write the TavernData addon (offline crafters, guilds, rep) from the backend index
    index_minutes: int = 30      # at most this often
    armory_popup: bool = True    # (0.2) copy a Forever armory link: show that character's gear over the game
    uploads: bool = True         # (0.2.2) send your Tavern records to The Tavern service (needs /link too); off = nothing is sent
    extra: dict = field(default_factory=dict)

    @staticmethod
    def path() -> str:
        return os.path.join(app_dir(), "config.json")

    @classmethod
    def load(cls) -> "Config":
        try:
            with open(cls.path(), encoding="utf-8") as f:
                raw = json.load(f)
        except (OSError, ValueError):
            return cls()
        known = {k: raw[k] for k in cls.__dataclass_fields__ if k in raw and k != "extra"}
        extra = {k: v for k, v in raw.items() if k not in cls.__dataclass_fields__}
        c = cls(**known)
        c.extra = extra
        return c

    def save(self) -> None:
        data = asdict(self)
        extra = data.pop("extra", {}) or {}
        data.update(extra)
        _write_atomic(self.path(), data)


@dataclass
class State:
    sent: dict = field(default_factory=dict)      # record key -> content hash last accepted by the backend
    mtimes: dict = field(default_factory=dict)    # Tavern.lua path -> mtime at last successful sync
    last_sync: float = 0.0                        # unix time of the last successful sync
    last_error: str = ""
    last_result: dict = field(default_factory=dict)
    index_at: float = 0.0                         # last index check
    index_etags: dict = field(default_factory=dict)   # scope -> etag of the cached document
    index_info: dict = field(default_factory=dict)    # what was written: scopes, crafters, guilds, at
    index_error: str = ""

    @staticmethod
    def path() -> str:
        return os.path.join(app_dir(), "state.json")

    @classmethod
    def load(cls) -> "State":
        try:
            with open(cls.path(), encoding="utf-8") as f:
                raw = json.load(f)
            return cls(**{k: raw[k] for k in cls.__dataclass_fields__ if k in raw})
        except (OSError, ValueError, TypeError):
            return cls()

    def save(self) -> None:
        _write_atomic(self.path(), asdict(self))


def index_cache_dir() -> str:
    d = os.path.join(app_dir(), "index")
    os.makedirs(d, exist_ok=True)
    return d
