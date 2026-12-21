"""Turning a parsed TavernDB into upload records, each with a stable key and a content hash."""
from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass

from .luasv import as_list

ACCT_RE = re.compile(r"^[BW][0-9a-f]{16}$")

RATING_FIELDS = ("rid", "bid", "from", "to", "v", "svc", "t", "why", "s", "rs")
BOOKING_FIELDS = ("bid", "oid", "svc", "where", "price", "provider", "pchar", "consumer", "cchar", "mode", "state", "at", "rs")
DISPUTE_FIELDS = ("kind", "bid", "from", "to", "svc", "t", "why", "char", "rs")
OFFER_FIELDS = ("oid", "svc", "where", "price", "note", "on", "rs")


@dataclass(frozen=True)
class Record:
    kind: str     # "ratings" | "bookings" | "disputes" | "offers" | "names" | "catalogs" | "guilds"
    key: str      # stable identity, e.g. "r:<rid>:<from>"
    body: object  # what gets uploaded
    hash: str     # content hash: a changed record (booking state) is sent again

    @staticmethod
    def make(kind: str, key: str, body: object) -> "Record":
        h = hashlib.sha256(json.dumps(body, sort_keys=True, separators=(",", ":")).encode()).hexdigest()[:24]
        return Record(kind, key, body, h)


def _clean(d: dict, fields: tuple) -> dict | None:
    out = {}
    for k in fields:
        v = d.get(k)
        if v is None:
            continue
        if isinstance(v, float):
            if not math.isfinite(v):
                return None
            if v.is_integer():
                v = int(v)
        if not isinstance(v, (str, int, float, bool)):
            continue
        out[k] = v
    return out


def owner_account(db: dict, characters: list[str]) -> str | None:
    """The Tavern account key of whoever plays this WoW account: charAcct[<own character>] or localKey."""
    char_acct = db.get("charAcct") if isinstance(db.get("charAcct"), dict) else {}
    # WoW Forever names character folders with a hyphen for the space ("Voximus-Pray" = "Voximus Pray").
    norm = lambda n: str(n).replace("-", " ").strip().lower()
    by_norm = {norm(k): v for k, v in char_acct.items() if isinstance(k, str)}
    keys = [char_acct.get(c) or by_norm.get(norm(c)) for c in characters]
    keys = [k for k in keys if isinstance(k, str) and ACCT_RE.match(k)]
    if keys:
        b = [k for k in keys if k.startswith("B")]
        pool = b or keys
        return max(set(pool), key=pool.count)
    lk = db.get("localKey")
    if isinstance(lk, str) and ACCT_RE.match(lk):
        return lk
    # No character folder matched a name the addon saved (folder names can differ from in-game names):
    # use the key most of this WoW account's saved characters share. Every login saves its own key,
    # so the player's own key is the most common one.
    vals = [v for v in char_acct.values() if isinstance(v, str) and ACCT_RE.match(v)]
    if not vals:
        return None
    pool = [v for v in vals if v.startswith("B")] or vals
    return max(sorted(set(pool)), key=pool.count)


def extract(globals_: dict, characters: list[str] | None = None,
            char_dbs: dict[str, dict] | None = None) -> tuple[str | None, list[Record]]:
    """(owner account key, records) from a parsed Tavern.lua, plus the characters' own Tavern.lua
    (char_dbs: in-game character name -> parsed TavernCharDB) for recipe catalogs."""
    db = globals_.get("TavernDB")
    if not isinstance(db, dict):
        return None, []
    owner = owner_account(db, characters or [])
    out: list[Record] = []

    for r in as_list(db.get("ratings")):
        if not isinstance(r, dict):
            continue
        b = _clean(r, RATING_FIELDS)
        if b and b.get("rid") and b.get("from"):
            out.append(Record.make("ratings", f"r:{b['rid']}:{b['from']}", b))

    for bk in as_list(db.get("bookings")):
        if not isinstance(bk, dict):
            continue
        b = _clean(bk, BOOKING_FIELDS)
        if b and b.get("bid") and b.get("provider") and b.get("consumer"):
            out.append(Record.make("bookings", f"b:{b['bid']}:{b['provider']}:{b['consumer']}", b))

    for d in as_list(db.get("disputes")):
        if not isinstance(d, dict):
            continue
        b = _clean(d, DISPUTE_FIELDS)
        if b and b.get("kind") and b.get("from"):
            out.append(Record.make("disputes", f"d:{b['kind']}:{b.get('bid')}:{b['from']}:{b.get('t')}", b))

    # Offers go as one unit: the full current list, so the backend can retire removed ones.
    # Tavern 0.2 keeps offers per Battle.net account under offersBy[<key>].list; 0.1 kept one flat list.
    raw = []
    by = db.get("offersBy")
    if owner and isinstance(by, dict) and isinstance(by.get(owner), dict):
        raw = as_list(by[owner].get("list"))
    if not raw:
        raw = as_list(db.get("offers"))
    offers = [_clean(o, OFFER_FIELDS) for o in raw if isinstance(o, dict)]
    offers = [o for o in offers if o and o.get("oid")]
    if owner:
        out.append(Record.make("offers", f"o:{owner}", offers))

    if owner:
        out.extend(catalog_records(owner, raw, char_dbs or {}))
        g = guild_records(db, owner)
        if g is not None:
            out.append(g)

    char_acct = db.get("charAcct")
    if isinstance(char_acct, dict):
        for name, acct in char_acct.items():
            if isinstance(name, str) and isinstance(acct, str) and ACCT_RE.match(acct):
                out.append(Record.make("names", f"n:{name}", [name, acct]))
    return owner, out


# ------------------------------------------------------------ 0.5 index: catalogs and guild listings

PROF_RE = re.compile(r"^[A-Za-z][A-Za-z ']{1,23}$")
MAX_IDS = 600


def char_name(folder: str) -> str:
    """Character folder -> in-game name: Forever writes "Voximus-Pray" for "Voximus Pray"."""
    return str(folder).replace("-", " ").strip()


def _norm(n) -> str:
    return str(n or "").replace("-", " ").strip().lower()


def _int(v) -> int | None:
    if isinstance(v, bool):
        return None
    if isinstance(v, float) and math.isfinite(v) and v.is_integer():
        v = int(v)
    return v if isinstance(v, int) else None


def catalog_records(owner: str, offers: list, char_dbs: dict[str, dict]) -> list[Record]:
    """One record per character with a saved TavernCharDB: the catalogs that character lists ("List all my
    recipes"), each with its recipe ids and the catalog offer's price. A character with none sends an empty
    list, so the backend retires catalogs it stopped listing. Recipes of professions not listed are never sent."""
    cat_offers: dict[tuple[str, str], dict] = {}
    for o in offers:
        if not isinstance(o, dict) or not o.get("cat") or not isinstance(o.get("prof"), str):
            continue
        who = _norm(o.get("owner") or o.get("char"))
        cat_offers[(who, o["prof"])] = o
    out: list[Record] = []
    for name in sorted(char_dbs):
        cdb = char_dbs[name]
        if not isinstance(cdb, dict):
            continue
        recipes = cdb.get("recipes") if isinstance(cdb.get("recipes"), dict) else {}
        listing_at = _int(cdb.get("listingAt")) or 0
        lst = []
        for prof in sorted(k for k in recipes if isinstance(k, str)):
            o = cat_offers.get((_norm(name), prof))
            if not o or not PROF_RE.match(prof):
                continue
            entry = recipes[prof] if isinstance(recipes[prof], dict) else {}
            ids = sorted({i for i in (_int(r.get("id")) for r in as_list(entry.get("list")) if isinstance(r, dict))
                          if i is not None and 0 < i < 2**31})
            price = _int(o.get("price"))
            if not ids or price is None:
                continue
            t = max(_int(entry.get("t")) or 0, listing_at, _int(o.get("t")) or 0)
            c = {"char": name, "prof": prof, "ids": ids[:MAX_IDS], "price": price, "t": t, "on": o.get("on") is not False}
            if isinstance(o.get("rs"), str):
                c["rs"] = o["rs"]
            lst.append(c)
        out.append(Record.make("catalogs", f"c:{owner}:{_norm(name)}", {"char": name, "list": lst}))
    return out


# GuildLink keeps listings per "US.N.A" scope; The Tavern scopes are "NA-A-PvE".
_REGION = {"US": "NA", "KR": "KR", "EU": "EU", "TW": "TW", "CN": "CN"}
_RULE = {"N": "PvE", "P": "PvP", "R": "RP", "X": "RPPvP", "H": "HC"}
GUILD_FOCUS = ("Raiding", "Dungeons", "Leveling", "PvP", "Professions", "Roleplay", "Social")
GUILD_RE = re.compile(r"^[^\W\d_][\w' ]{1,23}$", re.UNICODE)


def tavern_scope(guild_scope: str) -> str | None:
    m = re.match(r"^([A-Z]{2})\.([NPRXH])\.([AH])$", str(guild_scope))
    if not m or m.group(1) not in _REGION:
        return None
    return f"{_REGION[m.group(1)]}-{m.group(3)}-{_RULE[m.group(2)]}"


def _focus_tags(mask) -> str:
    m = _int(mask) or 0
    return ",".join(name for i, name in enumerate(GUILD_FOCUS) if (m >> i) & 1)


def guild_records(db: dict, owner: str) -> Record | None:
    """The guild listings this account published (poster is one of its characters), including removals.
    None when the saved data has no guild listings at all."""
    gdb = db.get("guilds")
    scopes = gdb.get("scopes") if isinstance(gdb, dict) else None
    if not isinstance(scopes, dict):
        return None
    char_acct = db.get("charAcct") if isinstance(db.get("charAcct"), dict) else {}
    mine = {_norm(k) for k, v in char_acct.items() if v == owner}
    lst, removals = [], []
    for skey in sorted(k for k in scopes if isinstance(k, str)):
        rs = tavern_scope(skey)
        sc = scopes[skey]
        listings = sc.get("listings") if isinstance(sc, dict) else None
        if not rs or not isinstance(listings, dict):
            continue
        for gname in sorted(k for k in listings if isinstance(k, str)):
            rec = listings[gname]
            if not isinstance(rec, dict) or not GUILD_RE.match(gname):
                continue
            t = _int(rec.get("ver")) or _int(rec.get("lastOff"))
            if not t:
                continue
            if rec.get("removed"):
                # An unlisted guild keeps no poster. The backend only deletes a listing its own account
                # uploaded, so sending every removal we know of is safe.
                removals.append({"n": gname, "removed": True, "t": t, "rs": rs})
                continue
            if _norm(rec.get("poster")) not in mine:
                continue
            pitch = str(rec.get("pitch") or "").replace("\r", " ").replace("\n", " ")[:200]
            lst.append({"n": gname, "s": pitch, "tags": _focus_tags(rec.get("focus")),
                        "c": char_name(rec.get("poster")), "t": t, "rs": rs})
    return Record.make("guilds", f"g:{owner}", (lst + removals)[:10])
