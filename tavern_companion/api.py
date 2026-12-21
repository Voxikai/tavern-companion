"""Small HTTP client for the Tavern backend (standard library only)."""
from __future__ import annotations

import gzip
import json
import ssl
import urllib.parse
import urllib.error
import urllib.request

from . import __version__

USER_AGENT = f"TavernCompanion/{__version__}"


class ApiError(Exception):
    def __init__(self, status: int, message: str, retry_after: int | None = None):
        super().__init__(f"{status}: {message}")
        self.status = status
        self.message = message
        self.retry_after = retry_after


class Api:
    def __init__(self, base: str, key: str = "", timeout: float = 30.0):
        self.base = base.rstrip("/")
        self.key = key
        self.timeout = timeout
        self.ctx = ssl.create_default_context()

    def _call(self, method: str, path: str, body: object | None = None, auth: bool = True) -> dict:
        data = None if body is None else json.dumps(body, separators=(",", ":")).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, method=method)
        req.add_header("user-agent", USER_AGENT)
        if data is not None:
            req.add_header("content-type", "application/json")
        if auth and self.key:
            req.add_header("authorization", "Bearer " + self.key)
        try:
            ctx = self.ctx if self.base.startswith("https:") else None
            with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as r:
                return json.loads(r.read().decode("utf-8") or "{}")
        except urllib.error.HTTPError as e:
            try:
                payload = json.loads(e.read().decode("utf-8") or "{}")
            except ValueError:
                payload = {}
            ra = payload.get("retry_after") or e.headers.get("retry-after")
            raise ApiError(e.code, payload.get("error") or e.reason, int(ra) if ra else None) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ApiError(0, f"cannot reach {self.base}: {getattr(e, 'reason', e)}") from None

    def link_start(self, acct: str | None) -> dict:
        return self._call("POST", "/v1/link/start", {"acct": acct} if acct else {}, auth=bool(self.key))

    def link_status(self) -> dict:
        return self._call("GET", "/v1/link/status")

    def armory(self, region: str, slug: str) -> dict:
        """(0.2) One WoW Forever character's gear from Blizzard's armory (GET /v1/armory/{region}/{slug})."""
        return self._call("GET", "/v1/armory/" + urllib.parse.quote(region, safe="") + "/" + urllib.parse.quote(slug, safe=""), auth=False)

    def upload(self, payload: dict) -> dict:
        return self._call("POST", "/v1/upload", payload)

    MAX_INDEX = 16_000_000

    def get_index(self, scope: str, etag: str | None = None) -> tuple[int, str | None, bytes | None]:
        """(status, etag, JSON bytes) for GET /v1/index/<scope>.json. 304 -> (304, etag, None); 404 -> (404, None, None)."""
        req = urllib.request.Request(self.base + "/v1/index/" + urllib.parse.quote(scope, safe="") + ".json", method="GET")
        req.add_header("user-agent", USER_AGENT)
        req.add_header("accept-encoding", "gzip")
        if etag:
            req.add_header("if-none-match", etag)
        try:
            ctx = self.ctx if self.base.startswith("https:") else None
            with urllib.request.urlopen(req, timeout=self.timeout, context=ctx) as r:
                raw = r.read(self.MAX_INDEX + 1)
                if len(raw) > self.MAX_INDEX:
                    raise ApiError(413, "index too large")
                if (r.headers.get("content-encoding") or "").lower() == "gzip":
                    raw = gzip.decompress(raw)
                    if len(raw) > self.MAX_INDEX:
                        raise ApiError(413, "index too large")
                return r.status, r.headers.get("etag"), raw
        except urllib.error.HTTPError as e:
            if e.code == 304:
                return 304, etag, None
            if e.code == 404:
                return 404, None, None
            ra = e.headers.get("retry-after")
            raise ApiError(e.code, e.reason or "error", int(ra) if ra and str(ra).isdigit() else None) from None
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise ApiError(0, f"cannot reach {self.base}: {getattr(e, 'reason', e)}") from None
