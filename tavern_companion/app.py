"""Tray app: tkinter on the main thread (windows), pystray icon detached, a worker thread that syncs."""
from __future__ import annotations

import logging
import os
import queue
import threading
import time
import webbrowser

from . import __version__, autostart
from .api import Api
from .config import Config, State, app_dir
from .sync import Syncer
from .armory import ClipboardWatch, Panel

PRIVACY_URL = "https://github.com/Voxikai/tavern-companion/blob/main/PRIVACY.md"
PRIVACY_NOTE = ("Reads The Tavern addon's saved data and, once you /link it, uploads your Tavern records to The Tavern "
                "service. It never touches the game. Turn uploads off in Settings. Privacy policy (click).")

log = logging.getLogger("tavern")

STATUS_EVERY = 300  # seconds between link-status refreshes while linking
STATUS_EVERY_LINKED = 3600  # once linked, the status rarely changes: hourly keeps the backend light


def make_icon(ok: bool = True):
    from PIL import Image, ImageDraw

    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=(216, 166, 87, 255) if ok else (140, 140, 140, 255))
    # A simple "T" so it reads at 16 px.
    d.rectangle((16, 16, 48, 24), fill=(40, 26, 12, 255))
    d.rectangle((28, 16, 36, 50), fill=(40, 26, 12, 255))
    return img


class App:
    def __init__(self):
        import tkinter as tk

        self.tk = tk
        self.cfg = Config.load()
        self.state = State.load()
        self.syncer = Syncer(self.cfg, self.state, Api(self.cfg.api_base, self.cfg.api_key))
        self.q: queue.Queue = queue.Queue()
        self.stop = threading.Event()
        self.kick = threading.Event()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.title("The Tavern")
        self.icon = None
        self.win = None
        self.panel = None   # the Armory section of the companion window
        self.lookup_seq = 0

    # ------------------------------------------------------------ worker
    def worker(self) -> None:
        last_status = 0.0
        while not self.stop.is_set():
            try:
                force = self.kick.is_set()
                self.kick.clear()
                every = STATUS_EVERY_LINKED if (self.syncer.status or {}).get("linked") else STATUS_EVERY
                if time.time() - last_status > every or force:
                    self.syncer.refresh_status()
                    last_status = time.time()
                if force or self.syncer.due():
                    self.syncer.sync(force=force)
                self.syncer.update_index(force=force)
                self.q.put("refresh")
            except Exception:  # keep the tray alive whatever happens
                log.exception("worker")
            self.kick.wait(max(5, int(self.cfg.poll_seconds)))

    # ------------------------------------------------------------ text
    def status_text(self) -> str:
        s = self.syncer.status or {}
        lines = []
        if s.get("linked"):
            rep = s.get("rep") or {}
            who = rep.get("name") or s.get("acct") or "your account"
            lines.append(f"Linked: {who}")
            if rep:
                lines.append(f"{rep.get('standing')} ({rep.get('pts')} points, {rep.get('done')} done)")
        else:
            code = s.get("pending_code")
            lines.append("Not linked yet.")
            lines.append(f"In the Tavern Discord type:  /link {code}" if code else "Press 'New link code' to get a code.")
        wow = self.syncer.wow_path()
        lines.append(f"WoW folder: {wow or 'not found (open Settings)'}")
        if self.state.last_sync:
            lines.append("Last sync: " + time.strftime("%Y-%m-%d %H:%M", time.localtime(self.state.last_sync)))
        r = self.state.last_result or {}
        if r.get("uploaded"):
            lines.append(f"Last upload: {r['uploaded']} records")
        ix = self.state.index_info or {}
        if self.cfg.download_index and ix.get("at"):
            lines.append(f"Index: {ix.get('crafters', 0)} crafters, {ix.get('guilds', 0)} guilds, updated "
                         + time.strftime("%H:%M", time.localtime(ix["at"])))
        if self.state.last_error:
            lines.append("Problem: " + self.state.last_error)
        if self.cfg.download_index and self.state.index_error:
            lines.append("Index: " + self.state.index_error)
        if s.get("error"):
            lines.append("Server: " + s["error"])
        return "\n".join(lines)

    # ------------------------------------------------------------ windows
    def show(self) -> None:
        tk = self.tk
        if self.win and self.win.winfo_exists():
            self.win.deiconify()
            self.win.lift()
            self.fill()
            return
        w = tk.Toplevel(self.root)
        w.title(f"The Tavern companion {__version__}")
        w.resizable(False, False)
        w.protocol("WM_DELETE_WINDOW", self.hide)
        self.win = w
        self.lbl = tk.Label(w, justify="left", anchor="w", font=("Segoe UI", 10), padx=14, pady=10)
        self.lbl.pack(fill="x")
        priv = tk.Label(w, text=PRIVACY_NOTE, justify="left", anchor="w", font=("Segoe UI", 8), fg="#6b6155",
                        padx=14, wraplength=520, cursor="hand2")
        priv.pack(fill="x")
        priv.bind("<Button-1>", lambda *_: webbrowser.open(PRIVACY_URL))
        self.code = tk.Entry(w, font=("Consolas", 22), justify="center", width=14, relief="flat")
        self.code.pack(padx=14, pady=(0, 8))
        row = tk.Frame(w, padx=10, pady=10)
        row.pack(fill="x")
        tk.Button(row, text="Sync now", command=self.sync_now).pack(side="left", padx=4)
        tk.Button(row, text="New link code", command=self.new_code).pack(side="left", padx=4)
        tk.Button(row, text="Settings", command=self.settings).pack(side="left", padx=4)
        tk.Button(row, text="Open log folder", command=lambda: self.open_path(app_dir())).pack(side="left", padx=4)
        box = tk.Frame(w, bg="#1a140e", padx=14, pady=10)
        box.pack(fill="both", expand=True)
        self.panel = Panel(box)
        self.panel.idle()
        self.fill()

    def hide(self) -> None:
        if self.win and self.win.winfo_exists():
            self.win.attributes("-topmost", False)
            self.win.withdraw()

    def front(self) -> None:
        """Open the companion window over the game (WoW windowed or borderless)."""
        self.show()
        self.win.deiconify()
        self.win.attributes("-topmost", True)   # stays over WoW until closed
        self.win.lift()

    def fill(self) -> None:
        if not (self.win and self.win.winfo_exists()):
            return
        self.lbl.config(text=self.status_text())
        s = self.syncer.status or {}
        code = "" if s.get("linked") else (s.get("pending_code") or "")
        self.code.config(state="normal")
        self.code.delete(0, "end")
        self.code.insert(0, f"/link {code}" if code else "")
        self.code.config(state="readonly")
        if s.get("linked"):
            self.code.pack_forget()

    def settings(self) -> None:
        tk = self.tk
        from tkinter import filedialog

        w = tk.Toplevel(self.root)
        w.title("The Tavern settings")
        w.resizable(False, False)
        pad = {"padx": 10, "pady": 4, "sticky": "w"}
        tk.Label(w, text="WoW Forever folder (the _forever_ folder):").grid(row=0, column=0, columnspan=2, **pad)
        wow = tk.StringVar(value=self.cfg.wow_path or (self.syncer.wow_path() or ""))
        tk.Entry(w, textvariable=wow, width=60).grid(row=1, column=0, **pad)
        tk.Button(w, text="Browse", command=lambda: wow.set(filedialog.askdirectory() or wow.get())).grid(row=1, column=1, **pad)
        tk.Label(w, text="Ruleset (blank = guess from realm names):").grid(row=2, column=0, columnspan=2, **pad)
        rs = tk.StringVar(value=self.cfg.ruleset)
        tk.Entry(w, textvariable=rs, width=24).grid(row=3, column=0, **pad)
        auto = tk.BooleanVar(value=autostart.is_enabled())
        cb = tk.Checkbutton(w, text="Start with Windows", variable=auto)
        cb.grid(row=4, column=0, **pad)
        if not autostart.supported():
            cb.config(state="disabled")
        dl = tk.BooleanVar(value=self.cfg.download_index)
        tk.Checkbutton(w, text="Download The Tavern index (offline crafters, guilds, reputation)", variable=dl).grid(row=5, column=0, columnspan=2, **pad)
        arm = tk.BooleanVar(value=self.cfg.armory_popup)
        tk.Checkbutton(w, text="Armory: copy a player's armory link (The Tavern's Armory button) to see their gear here",
                       variable=arm).grid(row=6, column=0, columnspan=2, **pad)
        up = tk.BooleanVar(value=self.cfg.uploads)
        tk.Checkbutton(w, text="Upload my Tavern records (ratings, bookings, offers) to The Tavern service",
                       variable=up).grid(row=7, column=0, columnspan=2, **pad)
        msg = tk.Label(w, text="", fg="#a03020")
        msg.grid(row=8, column=0, columnspan=2, **pad)

        def save():
            from .wow import looks_like_forever

            path = wow.get().strip()
            if path and not looks_like_forever(path):
                msg.config(text="That folder has no WTF\\Account inside. Pick the _forever_ folder.")
                return
            self.cfg.wow_path = path
            self.cfg.ruleset = rs.get().strip()
            self.cfg.autostart = bool(auto.get())
            self.cfg.download_index = bool(dl.get())
            self.cfg.armory_popup = bool(arm.get())
            self.cfg.uploads = bool(up.get())
            self.cfg.save()
            try:
                autostart.set_enabled(self.cfg.autostart)
            except OSError as e:
                msg.config(text=f"Could not change start with Windows: {e}")
                return
            w.destroy()
            self.sync_now()

        tk.Button(w, text="Save", command=save).grid(row=9, column=0, **pad)

    # ------------------------------------------------------------ armory pop-up (0.2)
    def on_armory_link(self, region: str, slug: str) -> None:
        """A Forever armory link was copied: show 'looking up', fetch on a thread, then the gear."""
        self.lookup_seq += 1
        seq = self.lookup_seq
        self.front()
        self.panel.loading(region, slug)

        def run():
            try:
                data = self.syncer.api.armory(region, slug)
                self.q.put(("armory", seq, slug, data, None))
            except Exception as e:  # ApiError or anything else: say it in the pop-up
                msg = getattr(e, "message", None) or str(e)
                self.q.put(("armory", seq, slug, None, msg))

        threading.Thread(target=run, daemon=True).start()

    # ------------------------------------------------------------ actions
    def sync_now(self) -> None:
        self.kick.set()

    def new_code(self) -> None:
        def run():
            try:
                self.syncer.new_code()
            except Exception as e:
                self.syncer.status["error"] = str(e)
            self.q.put("refresh")

        threading.Thread(target=run, daemon=True).start()

    @staticmethod
    def open_path(p: str) -> None:
        if hasattr(os, "startfile"):
            os.startfile(p)  # type: ignore[attr-defined]
        else:
            webbrowser.open("file://" + p)

    def quit(self) -> None:
        self.stop.set()
        self.kick.set()
        if self.icon:
            self.icon.stop()
        self.root.after(0, self.root.destroy)

    # ------------------------------------------------------------ loop
    def pump(self) -> None:
        try:
            while True:
                msg = self.q.get_nowait()
                if isinstance(msg, tuple) and msg[0] == "armory":
                    _, seq, slug, data, err = msg
                    if seq == self.lookup_seq and self.panel:   # a newer copy replaced this lookup
                        if data:
                            self.panel.show(data)
                        else:
                            self.panel.error(slug, err or "Lookup failed.")
                    continue
                if msg == "show":
                    self.show()
                elif msg == "settings":
                    self.settings()
                elif msg == "quit":
                    self.quit()
                    return
                elif msg == "refresh":
                    self.fill()
                    if self.icon:
                        self.icon.icon = make_icon(not self.state.last_error)
                        self.icon.title = "The Tavern: " + self.status_text().splitlines()[0]
        except queue.Empty:
            pass
        self.root.after(300, self.pump)

    def run(self, show_window: bool) -> None:
        import pystray

        menu = pystray.Menu(
            pystray.MenuItem("Status and link code", lambda: self.q.put("show"), default=True),
            pystray.MenuItem("Sync now", lambda: self.sync_now()),
            pystray.MenuItem("Settings", lambda: self.q.put("settings")),
            pystray.MenuItem("Quit", lambda: self.q.put("quit")),
        )
        self.icon = pystray.Icon("TheTavern", make_icon(), "The Tavern", menu)
        self.icon.run_detached()
        threading.Thread(target=self.worker, daemon=True).start()
        if show_window or not self.cfg.api_key:
            self.q.put("show")
        self.root.after(300, self.pump)
        ClipboardWatch(self.root, self.on_armory_link, lambda: self.cfg.armory_popup).start()
        self.root.mainloop()
