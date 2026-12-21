"""The Tavern index: download /v1/index/<scope>.json and write it as the TavernData addon.

Only Interface/AddOns/TavernData/ is ever written (TavernData.toc and TavernData.lua), atomically.
The Lua is a plain table literal split into small functions, so no single function exceeds Lua 5.1's
constant limits however big the index gets. Strings are escaped; nothing from the server is executed.
"""
from __future__ import annotations

import json
import os
import re
import tempfile

from .wow import addon_dir

ADDON = "TavernData"
CHUNK = 1500            # entries per generated function
SCOPE_RE = re.compile(r"^[A-Za-z0-9 ._-]{1,32}$")
_IFACE = re.compile(r"^##\s*Interface:\s*(.+?)\s*$", re.M)


def lua_str(s) -> str:
    out = ['"']
    for ch in str(s):
        o = ord(ch)
        if ch == "\\":
            out.append("\\\\")
        elif ch == '"':
            out.append('\\"')
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif o < 32 or o == 127:
            out.append("\\%03d" % o)
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def lua_num(v) -> str:
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return "0"
    if isinstance(v, float):
        if v != v or v in (float("inf"), float("-inf")):
            return "0"
        if v.is_integer():
            v = int(v)
    return str(v)


def _int(v) -> int:
    if isinstance(v, bool):
        return 0
    if isinstance(v, int):
        return v
    if isinstance(v, float) and v.is_integer():
        return int(v)
    return 0


def _s(v, n: int) -> str:
    return str(v if isinstance(v, (str, int)) else "")[:n]


def clean_doc(d: dict, scope: str) -> dict:
    """Keep only the contract's fields, with the contract's types."""
    def crafter(c):
        return {"a": _s(c.get("a"), 17), "c": _s(c.get("c"), 40), "p": _s(c.get("p"), 24), "pr": _int(c.get("pr")),
                "t": _int(c.get("t")), "ids": re.sub(r"[^0-9a-z,]", "", _s(c.get("ids"), 8000))}

    def guild(g):
        return {"n": _s(g.get("n"), 24), "f": _s(g.get("f"), 1), "s": _s(g.get("s"), 200), "tags": _s(g.get("tags"), 120),
                "c": _s(g.get("c"), 40), "t": _int(g.get("t"))}

    rep = {}
    for k, v in (d.get("rep") or {}).items():
        if isinstance(k, str) and isinstance(v, dict):
            rep[k[:17]] = {"pts": _int(v.get("pts")), "done": _int(v.get("done"))}
    names = {k[:17]: _s(v, 40) for k, v in (d.get("names") or {}).items() if isinstance(k, str) and isinstance(v, str)}
    # (0.6) leaderboard: {w|m|a: {p|r: [[acct, name, n], ...]}}
    lb = {}
    src = d.get("lb") if isinstance(d.get("lb"), dict) else {}
    for win in ("w", "m", "a"):
        part = src.get(win) if isinstance(src.get(win), dict) else {}
        lb[win] = {}
        for role in ("p", "r"):
            rows = part.get(role) if isinstance(part.get(role), list) else []
            lb[win][role] = [[_s(r[0], 17), _s(r[1], 40), _int(r[2])] for r in rows[:50]
                             if isinstance(r, list) and len(r) == 3]
    return {
        "v": _int(d.get("v")) or 1, "generated": _int(d.get("generated")), "scope": scope,
        "crafters": [crafter(c) for c in d.get("crafters") or [] if isinstance(c, dict)],
        "guilds": [guild(g) for g in d.get("guilds") or [] if isinstance(g, dict)],
        "rep": rep, "names": names, "lb": lb,
    }


def _crafter_lua(c: dict) -> str:
    return "{a=%s,c=%s,p=%s,pr=%s,t=%s,ids=%s}" % (lua_str(c["a"]), lua_str(c["c"]), lua_str(c["p"]), lua_num(c["pr"]),
                                                  lua_num(c["t"]), lua_str(c["ids"]))


def _guild_lua(g: dict) -> str:
    return "{n=%s,f=%s,s=%s,tags=%s,c=%s,t=%s}" % (lua_str(g["n"]), lua_str(g["f"]), lua_str(g["s"]), lua_str(g["tags"]),
                                                   lua_str(g["c"]), lua_num(g["t"]))


def _emit_scope(lines: list[str], var: str, doc: dict) -> None:
    lines.append("%s = { v = %s, generated = %s, scope = %s, crafters = {}, guilds = {}, rep = {}, names = {} }"
                 % (var, lua_num(doc["v"]), lua_num(doc["generated"]), lua_str(doc["scope"])))
    lines.append("D = %s" % var)
    for field, items in (("crafters", [_crafter_lua(c) for c in doc["crafters"]]), ("guilds", [_guild_lua(g) for g in doc["guilds"]])):
        for i in range(0, len(items), CHUNK):
            lines.append("L(D.%s, (function() return {" % field)
            lines.append(",\n".join(items[i:i + CHUNK]))
            lines.append("} end)())")
    rep = ["[%s]={pts=%s,done=%s}" % (lua_str(k), lua_num(v["pts"]), lua_num(v["done"])) for k, v in sorted(doc["rep"].items())]
    names = ["[%s]=%s" % (lua_str(k), lua_str(v)) for k, v in sorted(doc["names"].items())]
    for field, items in (("rep", rep), ("names", names)):
        for i in range(0, len(items), CHUNK):
            lines.append("M(D.%s, (function() return {" % field)
            lines.append(",\n".join(items[i:i + CHUNK]))
            lines.append("} end)())")
    lb = doc.get("lb") or {}
    if lb:
        parts = []
        for win in ("w", "m", "a"):
            roles = []
            for role in ("p", "r"):
                rows = ",".join("{a=%s,c=%s,n=%s}" % (lua_str(r[0]), lua_str(r[1]), lua_num(r[2])) for r in (lb.get(win) or {}).get(role) or [])
                roles.append("%s={%s}" % (role, rows))
            parts.append("%s={%s}" % (win, ",".join(roles)))
        lines.append("D.lb = {%s}" % ",".join(parts))


def render_lua(primary: dict, others: list[dict] | None = None) -> str:
    """TavernDataDB for the primary scope; other scopes of this player (another faction, say) under
    TavernDataDB.others[scope] with the same fields."""
    lines = [
        "-- The Tavern index for %s, written by The Tavern companion. Do not edit: it is replaced every 30 minutes." % primary["scope"],
        "local D",
        "local function L(t, x) for i = 1, #x do t[#t + 1] = x[i] end end",
        "local function M(t, x) for k, v in pairs(x) do t[k] = v end end",
    ]
    _emit_scope(lines, "TavernDataDB", primary)
    others = sorted(others or [], key=lambda d: d["scope"])
    if others:
        lines.append("TavernDataDB.others = {}")
        for o in others:
            lines.append("do")
            _emit_scope(lines, "TavernDataDB.others[%s]" % lua_str(o["scope"]), o)
            lines.append("end")
    lines.append("D = nil")
    return "\n".join(lines) + "\n"


def interface_of(wow_path: str) -> str | None:
    """The ## Interface value of the installed The Tavern addon (None when it is not installed)."""
    try:
        with open(os.path.join(addon_dir(wow_path, "Tavern"), "Tavern.toc"), encoding="utf-8", errors="replace") as f:
            m = _IFACE.search(f.read())
    except OSError:
        return None
    if not m or not re.match(r"^[0-9][0-9, ]*$", m.group(1)):
        return None
    return m.group(1)


def render_toc(interface: str, generated: int) -> str:
    return (
        f"## Interface: {interface}\n"
        "## Title: The Tavern Data\n"
        "## Notes: Offline index for The Tavern (crafters, guilds, reputation). Written by The Tavern companion.\n"
        "## LoadOnDemand: 0\n"
        f"## Version: {int(generated)}\n"
        "TavernData.lua\n"
    )


def _atomic(path: str, text: str) -> None:
    d = os.path.dirname(path)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", suffix=".part", dir=d)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def write_addon(wow_path: str, docs: list[dict], primary_scope: str) -> str | None:
    """Write TavernData.toc and TavernData.lua. Returns the addon folder, or None when The Tavern is not installed."""
    iface = interface_of(wow_path)
    if not iface or not docs:
        return None
    primary = next((d for d in docs if d["scope"] == primary_scope), docs[0])
    others = [d for d in docs if d is not primary]
    folder = addon_dir(wow_path, ADDON)
    os.makedirs(folder, exist_ok=True)
    _atomic(os.path.join(folder, "TavernData.lua"), render_lua(primary, others))
    _atomic(os.path.join(folder, "TavernData.toc"), render_toc(iface, max(d["generated"] for d in docs)))
    return folder


def parse_doc(raw: bytes, scope: str) -> dict:
    d = json.loads(raw.decode("utf-8"))
    if not isinstance(d, dict) or d.get("scope") != scope:
        raise ValueError("index document is for another scope")
    return clean_doc(d, scope)
