"""Watch Tavern.lua, upload new or changed records in batches, keep link status."""
from __future__ import annotations

import json
import logging
import os
import re
import time
from dataclasses import dataclass, field

from . import __version__
from .api import Api, ApiError
from . import tindex
from .config import Config, State, index_cache_dir
from .luasv import ParseError, load
from .records import Record, char_name, extract
from .wow import SVFile, char_files, find_files, find_wow, guess_ruleset

log = logging.getLogger("tavern")

MAX_BATCH = 500           # records per upload request (backend allows 5000)
MAX_CATALOGS = 20         # catalogs per upload request (backend limit)
RULESET_RE = re.compile(r"^[A-Za-z0-9 ._-]{1,32}$")


@dataclass
class FileData:
    file: SVFile
    owner: str | None
    ruleset: str
    records: list[Record]
    mtime: float


@dataclass
class Batch:
    payload: dict
    records: list[Record]
    path: str


@dataclass
class SyncResult:
    ok: bool = True
    uploaded: int = 0
    batches: int = 0
    skipped: str = ""
    error: str = ""
    rejected: int = 0
    details: list = field(default_factory=list)


def build_batches(fd: FileData, pending: list[Record], max_records: int = MAX_BATCH) -> list[Batch]:
    """Split one file's pending records into upload payloads of at most max_records records."""
    out: list[Batch] = []
    cur: list[Record] = []
    size = 0
    cats = 0

    def flush():
        nonlocal cur, size, cats
        if not cur:
            return
        p: dict = {"client": f"tavern-companion/{__version__}", "ruleset": fd.ruleset}
        if fd.owner:
            p["acct"] = fd.owner
        for r in cur:
            if r.kind == "offers":
                p["offers"] = r.body
                p["offers_full"] = True
            elif r.kind == "names":
                p.setdefault("names", {})[r.body[0]] = r.body[1]
            elif r.kind == "catalogs":
                # This character's full list: the backend retires its catalogs that are not in it.
                p.setdefault("catalogs", []).extend(r.body["list"])
                p.setdefault("catalog_chars", []).append(r.body["char"])
            elif r.kind == "guilds":
                p["guilds"] = r.body
            else:
                p.setdefault(r.kind, []).append(r.body)
        out.append(Batch(p, cur, fd.file.path))
        cur, size, cats = [], 0, 0

    for r in pending:
        if r.kind == "offers":
            n = len(r.body)
        elif r.kind in ("catalogs", "guilds"):
            n = max(1, len(r.body["list"]) if r.kind == "catalogs" else len(r.body))
        else:
            n = 1
        c = len(r.body["list"]) if r.kind == "catalogs" else 0
        if cur and (size + n > max_records or (c and cats + c > MAX_CATALOGS)):
            flush()
        cur.append(r)
        size += n
        cats += c
    flush()
    return out


class Syncer:
    def __init__(self, cfg: Config, state: State, api: Api | None = None, clock=time.time):
        self.cfg = cfg
        self.state = state
        self.api = api or Api(cfg.api_base, cfg.api_key)
        self.clock = clock
        self.status: dict = {}
        self.last_data: list[FileData] = []
        self.index_started = False  # the first check after start always runs

    # ------------------------------------------------------------ files
    def wow_path(self) -> str | None:
        return find_wow(self.cfg.wow_path or None)

    def files(self) -> list[SVFile]:
        p = self.wow_path()
        return find_files(p) if p else []

    def ruleset_for(self, f: SVFile, recs: list | None = None) -> str:
        """The file's default scope. Tavern 0.2.1+ stamps every record with its own scope (e.g. "NA-A-PvE");
        the most common one wins, then the Settings value, then a guess from the realm folders."""
        seen: list[str] = []
        for r in recs or []:
            bodies = r.body if r.kind == "offers" else [r.body]
            for b in bodies:
                v = b.get("rs") if isinstance(b, dict) else None
                if isinstance(v, str) and RULESET_RE.match(v):
                    seen.append(v)
        if seen:
            return max(sorted(set(seen)), key=seen.count)
        rs = (self.cfg.ruleset or "").strip()
        if rs and RULESET_RE.match(rs):
            return rs
        return guess_ruleset(f) or "Unknown"

    def read(self, f: SVFile) -> FileData | None:
        try:
            mtime = os.path.getmtime(f.path)
            g = load(f.path)
        except (OSError, ParseError) as e:
            log.warning("could not read %s: %s", f.path, e)
            return None
        char_dbs: dict[str, dict] = {}
        for folder, path in char_files(f):
            try:
                cg = load(path)
            except (OSError, ParseError) as e:
                log.warning("could not read %s: %s", path, e)
                continue
            if isinstance(cg.get("TavernCharDB"), dict):
                char_dbs[char_name(folder)] = cg["TavernCharDB"]
        owner, recs = extract(g, f.characters, char_dbs)
        return FileData(f, owner, self.ruleset_for(f, recs), recs, mtime)

    def changed(self) -> bool:
        for f in self.files():
            try:
                if self.state.mtimes.get(f.path) != os.path.getmtime(f.path):
                    return True
            except OSError:
                continue
            for _, p in char_files(f):
                try:
                    if self.state.mtimes.get(p) != os.path.getmtime(p):
                        return True
                except OSError:
                    continue
        return False

    def due(self) -> bool:
        """On change, and at least every max_interval_hours."""
        if self.clock() - self.state.last_sync >= self.cfg.max_interval_hours * 3600:
            return True
        return self.changed()

    def owner(self) -> str | None:
        owners = []
        for f in self.files():
            fd = self.read(f)
            if fd and fd.owner:
                owners.append(fd.owner)
        b = [o for o in owners if o.startswith("B")]
        return (b or owners or [None])[0]

    # ------------------------------------------------------------ link
    def ensure_key(self) -> None:
        """First run: get an API key and a link code."""
        if self.cfg.api_key:
            return
        res = self.api.link_start(self.owner())
        self.cfg.api_key = res["api_key"]
        self.cfg.install_id = res["install_id"]
        self.cfg.save()
        self.api.key = self.cfg.api_key
        self.status = {"linked": False, "pending_code": res["code"], "code_expires": res["expires"]}

    def new_code(self) -> dict:
        self.ensure_key()
        res = self.api.link_start(self.owner())
        self.status.update({"pending_code": res["code"], "code_expires": res["expires"], "linked": res.get("linked", False)})
        return self.status

    def refresh_status(self) -> dict:
        try:
            self.ensure_key()
            self.status = self.api.link_status()
        except ApiError as e:
            self.status = {**self.status, "error": str(e)}
        return self.status

    # ------------------------------------------------------------ upload
    def pending(self, data: list[FileData]) -> list[tuple[FileData, list[Record]]]:
        seen: set[str] = set()
        out = []
        for fd in data:
            recs = []
            for r in fd.records:
                if r.key in seen:
                    continue
                seen.add(r.key)
                if self.state.sent.get(r.key) != r.hash:
                    recs.append(r)
            out.append((fd, recs))
        return out

    def sync(self, force: bool = False) -> SyncResult:
        res = SyncResult()
        if not force and not self.due():
            res.skipped = "nothing changed"
            return res
        files = self.files()
        if not files:
            res.ok, res.error = False, "no WTF/Account/*/SavedVariables/Tavern.lua found; check the WoW folder in Settings"
            return self._done(res)
        if not self.cfg.api_key:
            try:
                self.ensure_key()
            except ApiError as e:
                res.ok, res.error = False, str(e)
                return self._done(res)
        data = [d for d in (self.read(f) for f in files) if d]
        self.last_data = data
        if not getattr(self.cfg, "uploads", True):
            res.skipped = "uploads are off (Settings)"
            return self._done(res)
        all_ok = True
        for fd, recs in self.pending(data):
            file_ok = True
            for b in build_batches(fd, recs):
                try:
                    r = self.api.upload(b.payload)
                except ApiError as e:
                    file_ok = all_ok = False
                    res.ok = False
                    res.error = "not linked yet: type /link CODE in the Tavern Discord" if e.status == 403 and "link" in e.message else str(e)
                    break
                for x in b.records:
                    self.state.sent[x.key] = x.hash
                res.uploaded += len(b.records)
                res.batches += 1
                res.rejected += int(r.get("rejected_count", 0))
                res.details.append({k: r.get(k) for k in ("ratings", "bookings", "disputes", "offers", "names")})
                self.state.save()
            if file_ok:
                self.state.mtimes[fd.file.path] = fd.mtime
                for _, p in char_files(fd.file):
                    try:
                        self.state.mtimes[p] = os.path.getmtime(p)
                    except OSError:
                        pass
            if not res.ok:
                break
        if all_ok:
            self.state.last_sync = self.clock()
        return self._done(res)

    # ------------------------------------------------------------ 0.5 index -> TavernData addon
    MAX_SCOPES = 4

    def scopes(self) -> list[str]:
        """Scopes in this player's saved data, most records first."""
        data = self.last_data or [d for d in (self.read(f) for f in self.files()) if d]
        seen: list[str] = []
        for fd in data:
            if RULESET_RE.match(fd.ruleset or "") and fd.ruleset != "Unknown":
                seen.append(fd.ruleset)
            for r in fd.records:
                bodies = r.body if r.kind == "offers" else (r.body.get("list", []) if r.kind == "catalogs" else
                                                         (r.body if r.kind == "guilds" else [r.body]))
                for b in bodies:
                    v = b.get("rs") if isinstance(b, dict) else None
                    if isinstance(v, str) and tindex.SCOPE_RE.match(v):
                        seen.append(v)
        # Only Tavern scopes ("NA-A-PvE"); a bare ruleset ("Normal") from old data has no index.
        scoped = [x for x in seen if re.match(r"^[A-Z]{2}-[AH]-[A-Za-z]+$", x)]
        return sorted(set(scoped), key=lambda x: (-scoped.count(x), x))[: self.MAX_SCOPES]

    def _cache_path(self, scope: str) -> str:
        return os.path.join(index_cache_dir(), re.sub(r"[^A-Za-z0-9._-]", "_", scope) + ".json")

    def update_index(self, force: bool = False) -> dict:
        """Download changed index documents (at most every index_minutes) and rewrite TavernData when anything changed."""
        if not self.cfg.download_index:
            return {"skipped": "turned off"}
        if not force and self.index_started and self.clock() - self.state.index_at < max(5, self.cfg.index_minutes) * 60:
            return {"skipped": "not due"}
        self.index_started = True
        wow = self.wow_path()
        if not wow:
            return {"skipped": "no WoW folder"}
        self.state.index_at = self.clock()
        scopes = self.scopes()
        docs, changed, errors = [], False, []
        for sc in scopes:
            cache = self._cache_path(sc)
            etag = self.state.index_etags.get(sc) if os.path.isfile(cache) else None
            try:
                status, new_etag, raw = self.api.get_index(sc, etag)
            except ApiError as e:
                errors.append(f"{sc}: {e}")
                status, new_etag, raw = 0, None, None
            doc = None
            if status == 200 and raw is not None:
                try:
                    doc = tindex.parse_doc(raw, sc)
                except (ValueError, UnicodeDecodeError) as e:
                    errors.append(f"{sc}: bad index ({e})")
                else:
                    with open(cache + ".tmp", "w", encoding="utf-8") as f:
                        json.dump(doc, f, separators=(",", ":"), sort_keys=True)
                    os.replace(cache + ".tmp", cache)
                    self.state.index_etags[sc] = new_etag or ""
                    changed = True
            if doc is None and status != 404 and os.path.isfile(cache):
                try:
                    with open(cache, encoding="utf-8") as f:
                        doc = tindex.clean_doc(json.load(f), sc)
                except (OSError, ValueError):
                    doc = None
            if doc is not None:
                docs.append(doc)
        target = os.path.join(tindex.addon_dir(wow, tindex.ADDON), "TavernData.lua")
        written = None
        if docs and (changed or force or not os.path.isfile(target)):
            try:
                written = tindex.write_addon(wow, docs, scopes[0])
                if written is None:
                    errors.append("The Tavern addon is not installed, so TavernData was not written")
            except OSError as e:
                errors.append(f"could not write TavernData: {e}")
        if written:
            self.state.index_info = {
                "scopes": [d["scope"] for d in docs], "crafters": sum(len(d["crafters"]) for d in docs),
                "guilds": sum(len(d["guilds"]) for d in docs), "at": int(self.clock()),
            }
        self.state.index_error = "; ".join(errors)
        self.state.save()
        if errors:
            log.warning("index: %s", self.state.index_error)
        elif written:
            log.info("index: wrote %s (%s)", written, self.state.index_info)
        return {"scopes": scopes, "written": written, "errors": errors}

    def _done(self, res: SyncResult) -> SyncResult:
        self.state.last_error = res.error
        self.state.last_result = {"uploaded": res.uploaded, "batches": res.batches, "rejected": res.rejected, "at": int(self.clock())}
        self.state.save()
        if res.error:
            log.warning("sync: %s", res.error)
        else:
            log.info("sync: %d records in %d batches", res.uploaded, res.batches)
        return res
