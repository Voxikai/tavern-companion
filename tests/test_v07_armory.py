"""(0.2) Armory pop-up: link parsing, the clipboard watch, the API call, and drawing the pop-up."""
import os
import sys

import pytest

from tavern_companion import armory
from tavern_companion.api import Api


def test_parse_link():
    assert armory.parse_link("https://worldofwarcraft.blizzard.com/en-us/forever/us/armory/character/domnul-barov") == ("us", "domnul-barov")
    assert armory.parse_link("  https://worldofwarcraft.blizzard.com/en-gb/forever/eu/armory/character/J%C3%A9r%C3%B4me-Dupont \n") == ("eu", "jérôme-dupont")
    assert armory.parse_link("https://worldofwarcraft.blizzard.com/en-us/character/us/area-52/bob") is None   # retail link
    assert armory.parse_link("hello") is None
    assert armory.parse_link("") is None
    assert armory.parse_link("x" * 500) is None


class FakeRoot:
    def __init__(self):
        self.clip = ""
        self.pending = []

    def clipboard_get(self):
        if self.clip is None:
            raise RuntimeError("empty")
        return self.clip

    def after(self, ms, fn):
        self.pending.append(fn)


def step(root):
    fn = root.pending.pop(0)
    fn()


def test_clipboard_watch_fires_once_per_new_link():
    root = FakeRoot()
    root.clip = "https://worldofwarcraft.blizzard.com/en-us/forever/us/armory/character/old-link"
    got = []
    w = armory.ClipboardWatch(root, lambda r, s: got.append((r, s)))
    w.start()
    step(root)                 # primes: what was already copied doesn't fire
    assert got == []
    root.clip = "https://worldofwarcraft.blizzard.com/en-us/forever/us/armory/character/domnul-barov"
    step(root)
    assert got == [("us", "domnul-barov")]
    step(root)                 # same clipboard: nothing new
    assert got == [("us", "domnul-barov")]
    root.clip = None           # clipboard holds an image or nothing: no crash
    step(root)
    root.clip = "some text"
    step(root)
    assert got == [("us", "domnul-barov")]


def test_clipboard_watch_off():
    root = FakeRoot()
    got = []
    w = armory.ClipboardWatch(root, lambda r, s: got.append(s), enabled=lambda: False)
    w.start()
    step(root)
    root.clip = "https://worldofwarcraft.blizzard.com/en-us/forever/us/armory/character/domnul-barov"
    step(root)
    assert got == []


def test_api_path(monkeypatch):
    api = Api("https://api.example")
    seen = {}

    def fake(method, path, body=None, auth=True):
        seen.update(method=method, path=path, auth=auth)
        return {"name": "Domnul Barov"}

    monkeypatch.setattr(api, "_call", fake)
    assert api.armory("us", "jérôme-dupont")["name"] == "Domnul Barov"
    assert seen == {"method": "GET", "path": "/v1/armory/us/j%C3%A9r%C3%B4me-dupont", "auth": False}


SAMPLE = {
    "name": "Domnul Barov", "level": 60, "race": "Human", "class": "Warrior", "guild": "Void", "lastLogin": 1797800000,
    "avgIlvl": 61.5, "epics": 2, "missingLevels": 1, "tier": "decent",
    "items": [
        {"slot": "HEAD", "slotName": "Head", "name": "Helm of Testing", "quality": "EPIC", "ilvl": 66},
        {"slot": "SHIRT", "slotName": "Shirt", "name": "Shirt", "quality": "COMMON", "ilvl": 1},
        {"slot": "MAIN_HAND", "slotName": "Main Hand", "name": "Big Staff", "quality": "RARE", "ilvl": None},
    ],
}


def tk_root():
    tk = pytest.importorskip("tkinter")
    try:
        r = tk.Tk()
    except Exception:
        pytest.skip("no display")
    r.withdraw()
    return r


def texts_of(w):
    out = []
    for c in w.winfo_children():
        try:
            out.append(c.cget("text"))
        except Exception:
            pass
        out += texts_of(c)
    return out


def test_panel_draws():
    import tkinter as tk

    root = tk_root()
    box = tk.Frame(root)
    p = armory.Panel(box)
    p.idle()
    assert any("Ctrl+C" in t for t in texts_of(box))
    p.loading("us", "domnul-barov")
    assert "Domnul Barov" in texts_of(box)
    p.show(SAMPLE)
    root.update()
    t = texts_of(box)
    assert "Domnul Barov" in t and "61.5" in t
    assert armory.TIER_TEXT["decent"] in t
    assert "Helm of Testing" in t and "Shirt" not in t
    assert not any("Looking them up" in x for x in t)   # redrawn, not stacked
    p.error("nobody-here", "no such character")
    assert "no such character" in texts_of(box)
    root.destroy()


def test_link_opens_companion_window(monkeypatch):
    tk_root().destroy()
    from tavern_companion import app as appmod

    a = appmod.App()
    monkeypatch.setattr(a.syncer.api, "armory", lambda r, s: dict(SAMPLE))
    topmost = []
    real_front = a.front

    def spy_front():
        real_front()
        topmost.append(a.win.wm_attributes("-topmost") if sys.platform == "win32" else True)
    monkeypatch.setattr(a, "front", spy_front)
    a.on_armory_link("us", "domnul-barov")
    assert a.win is not None and a.win.state() != "withdrawn"
    assert topmost and topmost[0]   # Windows: over the game (X11 without a window manager can't report it)
    import time
    for _ in range(50):
        a.root.update()
        try:
            msg = a.q.get_nowait()
        except Exception:
            time.sleep(0.02)
            continue
        a.q.put(msg)
        break
    # run one pump step without rescheduling forever
    monkeypatch.setattr(a.root, "after", lambda *x, **k: None)
    a.pump()
    assert "Helm of Testing" in texts_of(a.win)
    a.hide()
    assert a.win.state() == "withdrawn"
    if sys.platform == "win32":
        assert not bool(a.win.wm_attributes("-topmost"))
    a.root.destroy()
