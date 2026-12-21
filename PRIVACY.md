# Privacy policy: The Tavern Companion

The Tavern Companion is a small Windows tray app for The Tavern, a World of Warcraft: Forever addon.
It never touches the game: it only reads the addon's saved data on your PC and talks to The Tavern service.

## What it reads on your PC
- `WTF\Account\*\SavedVariables\Tavern.lua` (and each character's own `Tavern.lua`) in your WoW Forever folder,
  with a data-only parser. Nothing else in your WoW folder is read.
- Your clipboard, only to spot a WoW Forever armory link you copied (Settings: "Armory"). Nothing else on the
  clipboard is kept or sent.

## What it sends, and where
Only to The Tavern service at `tavern-api.vox-hots.workers.dev` (Cloudflare), run by Glass Skies Studios:
- **After you link it** (`/link CODE` in The Tavern Discord): your Tavern records from the saved data, meaning
  ratings, bookings, disputes, your own offers, crafting catalogs and guild listings you published, and the
  character-to-account names the addon learned. These are the same records other Tavern players already see in game.
  Turn this off any time: Settings, "Upload my Tavern records". No records are sent while it is off or before you link.
- **First run:** it asks the service for a link code, sending The Tavern's account ID for your Battle.net account
  (a hash of your BattleTag, never the BattleTag itself; the addon already uses it with other players), so the code can be tied to it.
- **Armory lookups:** the character name from an armory link you copy, to fetch that character's public gear from
  Blizzard's WoW Forever armory through the service. Turn off in Settings ("Armory").
- **Index download:** it downloads The Tavern's public index (crafters, guilds, reputation) for your ruleset and writes
  it as the TavernData addon. Turn off in Settings ("Download The Tavern index").

It sends no files, no passwords, no Battle.net credentials and nothing about your PC beyond what a normal web
request carries (your IP address reaches Cloudflare as with any website).

## What it keeps on your PC
`%APPDATA%\TheTavern\`: `config.json` (settings and the install's API key), `state.json` (what was sent) and
`companion.log`. Delete that folder to reset it.

## Uninstall
Quit it from the tray icon, turn off "Start with Windows" in Settings (or just delete the exe), and delete
`%APPDATA%\TheTavern\` and `Interface\AddOns\TavernData\`.

## Contact
The Tavern Discord: https://discord.gg/RH8f8y8MFb
