import json
import os
import shutil

import pytest

from conftest import FIXTURES
from tavern_companion.api import ApiError
from tavern_companion.config import Config, State, app_dir
from tavern_companion.luasv import load
from tavern_companion.records import extract
from tavern_companion.sync import MAX_BATCH, FileData, Syncer, build_batches
from tavern_companion.wow import SVFile, find_files, guess_ruleset, ruleset_from_realm

VOX_KEY = "Bae47326d55f3c1c3"
JOE_KEY = "Baf4ee52c12e76c56"


class FakeApi:
    def __init__(self, fail_on=None, linked=True):
        self.key = ""
        self.calls = []
        self.fail_on = fail_on or set()
        self.linked = linked
        self.starts = 0

    def link_start(self, acct):
        self.starts += 1
        self.started_with = acct
        return {"install_id": "inst-1", "api_key": "tav_" + "k" * 43, "code": "ABC234", "expires": 9999999999, "linked": False}

    def link_status(self):
        return {"linked": self.linked, "acct": VOX_KEY, "pending_code": None if self.linked else "ABC234"}

    def upload(self, payload):
        n = len(self.calls)
        self.calls.append(json.loads(json.dumps(payload)))
        if n in self.fail_on:
            raise ApiError(503, "try later")
        if not self.linked:
            raise ApiError(403, "link this install first: run /link CODE in the Tavern Discord")
        return {"ok": True, "rejected_count": 0, "ratings": {"new": len(payload.get("ratings", []))}}


@pytest.fixture
def wow(tmp_path):
    root = tmp_path / "_forever_"
    shutil.copytree(os.path.join(FIXTURES, "WTF"), root / "WTF")
    return root


def syncer(wow, api, clock=lambda: 1_000_000.0):
    cfg = Config(api_base="http://test", wow_path=str(wow))
    return Syncer(cfg, State(), api, clock=clock), cfg


def test_find_files_and_ruleset(wow):
    files = find_files(str(wow))
    assert [f.account for f in files] == ["JOEACCOUNT", "VOXACCOUNT"]
    assert files[1].characters == ["Lockvox"]
    assert guess_ruleset(files[1]) == "Normal"
    assert ruleset_from_realm("Forever Hardcore") == "Hardcore"
    assert ruleset_from_realm("Some RP-PvP") == "RP-PvP"
    assert guess_ruleset(SVFile("x", "p", {"A PvP": ["a"], "B": ["b"]})) is None


def test_extract_from_real_addon_data(wow):
    f = find_files(str(wow))[1]
    owner, recs = extract(load(f.path), f.characters)
    assert owner == VOX_KEY  # charAcct of the account's own character, not localKey
    kinds = {}
    for r in recs:
        kinds[r.kind] = kinds.get(r.kind, 0) + 1
    assert kinds == {"ratings": 6, "bookings": 3, "offers": 1, "names": 2}
    bk = next(r for r in recs if r.kind == "bookings")
    assert "sent" not in bk.body  # GetTime() session clock, meaningless off the PC
    offers = next(r for r in recs if r.kind == "offers").body
    assert {o["svc"] for o in offers} == {"summon", "portal"}


def test_first_sync_gets_key_and_uploads_everything_once(wow):
    api = FakeApi()
    s, cfg = syncer(wow, api)
    r = s.sync()
    assert r.ok, r.error
    assert cfg.api_key.startswith("tav_")
    assert api.started_with in (VOX_KEY, JOE_KEY)  # a Battle.net key found in this WoW folder
    with open(os.path.join(app_dir(), "config.json")) as f:
        assert json.load(f)["api_key"] == cfg.api_key  # stored in %APPDATA%\TheTavern\config.json
    # Ratings are the same 6 in both files (both sides keep every rating they hear): sent once.
    total = sum(len(c.get("ratings", [])) for c in api.calls)
    assert total == 6
    assert {c["acct"] for c in api.calls} == {VOX_KEY, JOE_KEY}
    assert all(c["ruleset"] == "Normal" for c in api.calls)
    vox = next(c for c in api.calls if c["acct"] == VOX_KEY)
    assert vox["offers_full"] is True and len(vox["offers"]) == 2
    # Nothing changed: no new upload, not even when forced.
    n = len(api.calls)
    assert s.sync().skipped == "nothing changed"
    s.sync(force=True)
    assert len(api.calls) == n


def test_changed_record_is_sent_again(wow):
    api = FakeApi()
    s, _ = syncer(wow, api)
    s.sync()
    n = len(api.calls)
    f = wow / "WTF" / "Account" / "JOEACCOUNT" / "SavedVariables" / "Tavern.lua"
    text = f.read_text(encoding="utf-8").replace('["state"] = "done"', '["state"] = "cancelled"', 1)
    f.write_text(text, encoding="utf-8")
    os.utime(f, (2_000_000_000, 2_000_000_000))
    assert s.due()
    r = s.sync()
    assert r.ok
    new = api.calls[n:]
    assert len(new) == 1
    assert len(new[0]["bookings"]) == 1 and new[0]["bookings"][0]["state"] == "cancelled"
    assert "ratings" not in new[0]


def test_due_every_24h(wow):
    t = [1_000_000.0]
    api = FakeApi()
    s, _ = syncer(wow, api, clock=lambda: t[0])
    s.sync()
    assert not s.due()
    t[0] += 23 * 3600
    assert not s.due()
    t[0] += 3600
    assert s.due()


def test_batches_split_at_max():
    recs = []
    from tavern_companion.records import Record

    for i in range(1234):
        recs.append(Record.make("ratings", f"r:{i}:B0", {"rid": str(i)}))
    offers = Record.make("offers", "o:all", [{"oid": "o1"}, {"oid": "o2"}])
    names = Record.make("names", "n:Vox", ["Vox", "B0123456789abcdef"])
    fd = FileData(SVFile("A", "p"), "B0123456789abcdef", "Normal", [], 0)
    batches = build_batches(fd, recs + [offers, names])
    assert [sum(len(b.payload.get(k, [])) for k in ("ratings", "offers", "names")) for b in batches] == [500, 500, 237]
    assert all(len(b.payload.get("ratings", [])) <= MAX_BATCH for b in batches)
    assert batches[-1].payload["offers_full"] is True
    assert batches[-1].payload["names"] == {"Vox": "B0123456789abcdef"}
    assert all(b.payload["acct"] == "B0123456789abcdef" for b in batches)


def test_failed_batch_is_retried_next_time(wow):
    api = FakeApi(fail_on={0})
    s, _ = syncer(wow, api)
    r = s.sync()
    assert not r.ok and "503" in r.error
    assert s.state.last_sync == 0  # not counted as a sync
    assert s.due()
    r = s.sync()
    assert r.ok
    total = sum(len(c.get("ratings", [])) for c in api.calls[1:])
    assert total == 6


def test_not_linked_keeps_records_pending(wow):
    api = FakeApi(linked=False)
    s, _ = syncer(wow, api)
    r = s.sync()
    assert not r.ok and "/link" in r.error
    assert s.state.sent == {}
    assert s.refresh_status()["pending_code"] == "ABC234"


def test_missing_wow_folder(tmp_path):
    s, _ = syncer(tmp_path / "nope", FakeApi())
    r = s.sync(force=True)
    assert not r.ok and "Tavern.lua" in r.error


def test_unparseable_file_is_skipped(wow):
    f = wow / "WTF" / "Account" / "JOEACCOUNT" / "SavedVariables" / "Tavern.lua"
    f.write_text("TavernDB = { half written", encoding="utf-8")
    api = FakeApi()
    s, _ = syncer(wow, api)
    r = s.sync()
    assert r.ok
    assert {c["acct"] for c in api.calls} == {VOX_KEY}


def test_config_roundtrip_keeps_unknown_keys(appdata):
    os.makedirs(app_dir(), exist_ok=True)
    with open(Config.path(), "w") as f:
        json.dump({"api_key": "tav_x", "future_option": 3}, f)
    c = Config.load()
    assert c.api_key == "tav_x"
    c.save()
    with open(Config.path()) as f:
        raw = json.load(f)
    assert raw["future_option"] == 3 and raw["api_key"] == "tav_x"
    assert Config.path().startswith(str(appdata))


def test_uploads_off_sends_nothing(wow):
    """(0.2.2) Settings: uploads off means no record leaves the PC."""
    api = FakeApi()
    s, cfg = syncer(wow, api)
    cfg.uploads = False
    r = s.sync(force=True)
    assert r.skipped == "uploads are off (Settings)"
    assert api.calls == []
    cfg.uploads = True
    assert s.sync(force=True).ok and api.calls
