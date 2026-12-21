"""(0.2) The armory pop-up: copy a WoW Forever armory link (The Tavern's Armory button + Ctrl+C)
and the companion shows that character's gear over the game, fetched through the Tavern backend.

The clipboard is read on the tkinter thread every ARMORY_POLL ms; the lookup runs on a worker
thread; the gear shows in the companion window's Armory section, brought to the front
(WoW must be windowed or borderless).
"""
from __future__ import annotations

import re
import time
import urllib.parse

# https://worldofwarcraft.blizzard.com/en-us/forever/us/armory/character/domnul-barov
LINK_RE = re.compile(
    r"https?://worldofwarcraft\.blizzard\.com/[a-z]{2}-[a-z]{2}/forever/(us|eu)/armory/character/([^/?#\s]+)",
    re.IGNORECASE,
)
ARMORY_POLL = 500       # ms between clipboard reads

QUALITY = {  # WoW item quality colours
    "POOR": "#9d9d9d", "COMMON": "#ffffff", "UNCOMMON": "#1eff00", "RARE": "#0070dd",
    "EPIC": "#a335ee", "LEGENDARY": "#ff8000", "ARTIFACT": "#e6cc80", "HEIRLOOM": "#00ccff",
}
TIER = {"leveling": "#b5a690", "fresh 60": "#ffd100", "decent": "#1eff00", "geared": "#a335ee", "unknown": "#b5a690"}
TIER_TEXT = {
    "leveling": "Still leveling",
    "fresh 60": "Fresh 60: mostly quest and green gear",
    "decent": "Decent: dungeon blues",
    "geared": "Geared: raid or pre-raid best",
    "unknown": "Couldn't work out their item level",
}


def parse_link(text: str) -> tuple[str, str] | None:
    """(region, slug) for a Forever armory link, else None."""
    if not text or len(text) > 400:
        return None
    m = LINK_RE.search(text.strip())
    if not m:
        return None
    slug = urllib.parse.unquote(m.group(2)).lower()
    return m.group(1).lower(), slug


class ClipboardWatch:
    """Calls on_link(region, slug) when a new armory link lands on the clipboard."""

    def __init__(self, root, on_link, enabled=lambda: True):
        self.root = root
        self.on_link = on_link
        self.enabled = enabled
        self.last = None
        self.primed = False

    def start(self) -> None:
        self.root.after(ARMORY_POLL, self.tick)

    def read(self) -> str:
        try:
            return self.root.clipboard_get()
        except Exception:  # empty clipboard, or not text
            return ""

    def tick(self) -> None:
        try:
            text = self.read()
            if not self.primed:
                # whatever was on the clipboard when we started is not a new copy
                self.primed, self.last = True, text
            elif text != self.last:
                self.last = text
                hit = parse_link(text)
                if hit and self.enabled():
                    self.on_link(*hit)
        finally:
            self.root.after(ARMORY_POLL, self.tick)


BG = "#1a140e"


class Panel:
    """The Armory section of the companion window: draws into `frame` (cleared on each draw)."""

    def __init__(self, frame):
        self.frame = frame

    def clear(self):
        for c in self.frame.winfo_children():
            c.destroy()

    def _label(self, parent, text, fg="#f3ece2", size=10, bold=False, anchor="w"):
        import tkinter as tk

        return tk.Label(parent, text=text, fg=fg, bg=BG, font=("Segoe UI", size, "bold" if bold else "normal"),
                        anchor=anchor, justify="left")

    @staticmethod
    def _name(slug):
        return " ".join(p.capitalize() for p in slug.split("-"))

    def _head(self, title):
        self.clear()
        self._label(self.frame, "ARMORY", "#f2c45a", 9, True).pack(fill="x")
        self._label(self.frame, title, size=14, bold=True).pack(fill="x", pady=(2, 0))

    def idle(self):
        self.clear()
        self._label(self.frame, "ARMORY", "#f2c45a", 9, True).pack(fill="x")
        self._label(self.frame, "In game: Group Finder → Armory on a player, then Ctrl+C.\nTheir gear shows here.",
                    "#b5a690", 9).pack(fill="x", pady=(4, 0))

    def loading(self, region: str, slug: str) -> None:
        self._head(self._name(slug))
        self._label(self.frame, "Looking them up on Blizzard's armory...", "#b5a690", 9).pack(fill="x", pady=(6, 0))

    def error(self, slug: str, message: str) -> None:
        self._head(self._name(slug))
        self._label(self.frame, message, "#ff8a7a", 9).pack(fill="x", pady=(6, 0))

    def show(self, a: dict) -> None:
        import tkinter as tk

        self._head(a.get("name") or "?")
        f = self.frame
        sub = f"Level {a.get('level') or '?'} {a.get('race') or ''} {a.get('class') or ''}".replace("  ", " ").strip()
        if a.get("guild"):
            sub += f"  ·  <{a['guild']}>"
        self._label(f, sub, "#d9d0c0", 9).pack(fill="x")

        tier = a.get("tier") or "unknown"
        row = tk.Frame(f, bg=BG)
        row.pack(fill="x", pady=(8, 4))
        il = a.get("avgIlvl")
        self._label(row, f"{il:g}" if isinstance(il, (int, float)) else "–", TIER.get(tier, "#fff"), 22, True).pack(side="left")
        col = tk.Frame(row, bg=BG)
        col.pack(side="left", padx=(10, 0))
        self._label(col, "average item level", "#b5a690", 8).pack(fill="x")
        self._label(col, TIER_TEXT.get(tier, tier), TIER.get(tier, "#fff"), 10, True).pack(fill="x")
        extra = []
        if a.get("epics"):
            extra.append(f"{a['epics']} epic{'s' if a['epics'] != 1 else ''}")
        if a.get("missingLevels"):
            extra.append(f"{a['missingLevels']} item level{'s' if a['missingLevels'] != 1 else ''} unknown")
        if extra:
            self._label(f, "  ·  ".join(extra), "#b5a690", 8).pack(fill="x")

        grid = tk.Frame(f, bg=BG)
        grid.pack(fill="x", pady=(6, 0))
        grid.columnconfigure(1, weight=1)
        for r, it in enumerate(a.get("items") or []):
            if it.get("slot") in ("SHIRT", "TABARD"):
                continue
            self._label(grid, it.get("slotName") or "", "#7d705f", 8).grid(row=r, column=0, sticky="w", padx=(0, 8))
            self._label(grid, it.get("name") or "", QUALITY.get(it.get("quality") or "", "#fff"), 9).grid(row=r, column=1, sticky="w")
            self._label(grid, str(it["ilvl"]) if it.get("ilvl") else "", "#d9d0c0", 8, anchor="e").grid(row=r, column=2, sticky="e", padx=(8, 0))

        when = ""
        if a.get("lastLogin"):
            when = " · as of their last logout, " + time.strftime("%b %d %H:%M", time.localtime(a["lastLogin"]))
        self._label(f, "Blizzard's WoW Forever armory" + when, "#7d705f", 8).pack(fill="x", pady=(8, 0))
