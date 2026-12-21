"""Finding WoW Forever and The Tavern's SavedVariables files."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

DEFAULT_PATHS = [
    r"C:\Program Files (x86)\World of Warcraft\_forever_",
    r"C:\Program Files\World of Warcraft\_forever_",
    r"D:\World of Warcraft\_forever_",
    r"D:\Program Files (x86)\World of Warcraft\_forever_",
]


@dataclass
class SVFile:
    account: str               # WTF/Account/<ACCOUNT> folder name (the WoW account, not the Battle.net one)
    path: str                  # .../SavedVariables/Tavern.lua
    realms: dict = field(default_factory=dict)  # realm folder -> [character folder names]

    @property
    def characters(self) -> list[str]:
        out: list[str] = []
        for chars in self.realms.values():
            out.extend(chars)
        return out


def char_files(f: SVFile) -> list[tuple[str, str]]:
    """(character folder, path) for each character's own WTF/Account/<acct>/<realm>/<Char-Name>/SavedVariables/Tavern.lua
    that exists (TavernCharDB: recipes, going-live time). Missing ones are skipped."""
    acc_dir = os.path.dirname(os.path.dirname(f.path))
    out = []
    for realm in sorted(f.realms):
        for ch in sorted(f.realms[realm]):
            p = os.path.join(acc_dir, realm, ch, "SavedVariables", "Tavern.lua")
            if os.path.isfile(p):
                out.append((ch, p))
    return out


def addon_dir(wow_path: str, name: str) -> str:
    return os.path.join(wow_path, "Interface", "AddOns", name)


def looks_like_forever(path: str) -> bool:
    return bool(path) and os.path.isdir(os.path.join(path, "WTF", "Account"))


def find_wow(configured: str | None = None) -> str | None:
    """The configured folder if it has WTF/Account, else the first default that does."""
    if configured:
        return configured if looks_like_forever(configured) else None
    for p in DEFAULT_PATHS:
        if looks_like_forever(p):
            return p
    return None


def _subdirs(path: str) -> list[str]:
    try:
        return sorted(d for d in os.listdir(path) if os.path.isdir(os.path.join(path, d)))
    except OSError:
        return []


def find_files(wow_path: str) -> list[SVFile]:
    """Every WTF/Account/*/SavedVariables/Tavern.lua, with the realm/character folders of that account."""
    base = os.path.join(wow_path, "WTF", "Account")
    out = []
    for acc in _subdirs(base):
        sv = os.path.join(base, acc, "SavedVariables", "Tavern.lua")
        if not os.path.isfile(sv):
            continue
        realms = {}
        for realm in _subdirs(os.path.join(base, acc)):
            if realm == "SavedVariables":
                continue
            chars = [c for c in _subdirs(os.path.join(base, acc, realm)) if c != "SavedVariables"]
            if chars:
                realms[realm] = chars
        out.append(SVFile(account=acc, path=sv, realms=realms))
    return out


def ruleset_from_realm(realm: str) -> str:
    """Same fallback GuildLink uses in game when the client has no game-rule API: read it from the realm name."""
    if "Hardcore" in realm:
        return "Hardcore"
    pvp, rp = "PvP" in realm, "RP" in realm
    if rp and pvp:
        return "RP-PvP"
    if rp:
        return "RP"
    if pvp:
        return "PvP"
    return "Normal"


def guess_ruleset(f: SVFile) -> str | None:
    """One ruleset when every realm folder on this WoW account maps to the same one, else None."""
    found = {ruleset_from_realm(r) for r in f.realms}
    return found.pop() if len(found) == 1 else None
