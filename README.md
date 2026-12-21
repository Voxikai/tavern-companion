# The Tavern Companion

A small Windows tray app for **[The Tavern](https://www.curseforge.com/wow/addons/voidtaxi)**, the World of Warcraft:
Forever addon for summons, portals, crafting, groups and guilds. It never touches the game: it reads The Tavern's
saved data on your PC and talks to The Tavern service.

**[Download the latest release](https://github.com/Voxikai/tavern-companion/releases/latest)** ·
[Code signing policy](CODE_SIGNING_POLICY.md) · [Privacy policy](PRIVACY.md) · [Discord](https://discord.gg/RH8f8y8MFb)

## What it does
- **Sync:** after you link it, uploads your Tavern records (ratings, bookings, offers, crafting catalogs, guild
  listings) so your reputation and listings reach everyone, even when you're offline. At most every 15 seconds after
  WoW saves (logout or `/reload`), and at least once a day.
- **Index:** downloads The Tavern's index for your ruleset (offline crafters, guilds, reputation) as the TavernData addon.
- **Armory:** press Armory on a player in The Tavern, press Ctrl+C, and their WoW Forever gear and average item level
  show in the companion window.
- **Crews:** multibox summon crews need it to be added to the crew list.

Every part can be switched off in Settings.

## Install
1. Download `TavernCompanion.exe` from the [latest release](https://github.com/Voxikai/tavern-companion/releases/latest)
   and run it. A Tavern icon appears in the tray and its window opens.
2. If it can't find WoW Forever, open Settings and pick your `_forever_` folder.
3. Copy the `/link ABC234` line from the window and send it in The Tavern Discord. The window then shows "Linked".
4. Optional: Settings, "Start with Windows".

## Uninstall
Quit it from the tray icon (turn off "Start with Windows" first if you set it), delete the exe, then delete
`%APPDATA%\TheTavern\` and `Interface\AddOns\TavernData\` in your WoW folder.

## Build from source
Python 3.11+ (python.org, with tkinter), then in a Command Prompt:
```
build.bat
```
It makes `.venv`, installs `requirements-dev.txt`, runs the tests and builds `dist\TavernCompanion.exe` with
PyInstaller. Releases are built the same way by [GitHub Actions](.github/workflows/release.yml).

To run from source: `py -3 -m pip install -r requirements.txt`, then `py -3 -m tavern_companion`.

## License
[MIT](LICENSE). Code signing: free code signing provided by [SignPath.io](https://about.signpath.io), certificate by
[SignPath Foundation](https://signpath.org).
