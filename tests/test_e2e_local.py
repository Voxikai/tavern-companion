"""End to end against a local backend (wrangler dev). Skipped unless these are set:

    TAVERN_E2E_BASE=http://127.0.0.1:8799  TAVERN_E2E_BOT=<the BOT_SECRET given to wrangler dev>
"""
import json
import os
import shutil
import time
import urllib.request

import pytest

from conftest import FIXTURES
from tavern_companion.api import Api
from tavern_companion.config import Config, State
from tavern_companion.sync import Syncer

BASE = os.environ.get("TAVERN_E2E_BASE")
BOT = os.environ.get("TAVERN_E2E_BOT")
pytestmark = pytest.mark.skipif(not (BASE and BOT), reason="no local backend configured")


def post(path, body, token):
    req = urllib.request.Request(BASE + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"content-type": "application/json", "authorization": "Bearer " + token})
    with urllib.request.urlopen(req) as r:
        return json.loads(r.read())


def get(path):
    with urllib.request.urlopen(BASE + path) as r:
        return json.loads(r.read())


def test_link_then_upload_real_fixture(tmp_path):
    wow = tmp_path / "_forever_"
    shutil.copytree(os.path.join(FIXTURES, "WTF"), wow / "WTF")
    cfg = Config(api_base=BASE, wow_path=str(wow))
    s = Syncer(cfg, State(), Api(BASE))

    r = s.sync()
    assert not r.ok and "/link" in r.error          # key issued, not linked yet
    code = s.status["pending_code"]
    assert code

    claim = post("/v1/link/claim", {"code": code, "discord_id": "123456789012345678"}, BOT)
    assert claim["acct"].startswith("B")
    assert s.refresh_status()["linked"] is True

    r = s.sync()
    assert r.ok, r.error
    assert r.uploaded > 0 and r.rejected == 0

    vox = get("/v1/lookup?name=Lockvox")["matches"][0]
    # Rider (1-3 done -> x0.5): 4 stars, 5 stars, bad = 200 + 250 - 500
    assert vox["pts"] == -50 and vox["done"] == 3
    joe = get("/v1/lookup?name=Riderjoe")["matches"][0]
    assert joe["pts"] == 750  # three 5-star ratings x 0.5
    assert any(x["reason"] == 'kept us waiting, "then" left' for x in vox["recent"])

    # A second companion uploading the same file adds nothing.
    again = Syncer(Config(api_base=BASE, wow_path=str(wow), api_key=cfg.api_key), State(), Api(BASE, cfg.api_key)).sync()
    assert again.ok
    assert get("/v1/lookup?name=Lockvox")["matches"][0]["pts"] == -50


def test_catalog_upload_then_index_writes_tavern_data(tmp_path):
    """0.5: a listed catalog goes up, the index comes down and becomes the TavernData addon."""
    import lupa.lua51 as L

    me = "B" + os.urandom(8).hex()
    wow = tmp_path / "_forever_"
    acc = wow / "WTF" / "Account" / "E2EACCOUNT"
    (acc / "SavedVariables").mkdir(parents=True)
    (acc / "SavedVariables" / "Tavern.lua").write_text(
        'TavernDB = { ["charAcct"] = { ["Crafty Pants"] = "%s" }, ["offersBy"] = { ["%s"] = { ["list"] = { '
        '{ ["oid"] = "oe2e", ["svc"] = "craft", ["where"] = "Tailoring: all recipes", ["price"] = 7000, ["on"] = true, '
        '["cat"] = true, ["prof"] = "Tailoring", ["owner"] = "Crafty Pants", ["rs"] = "NA-H-Etest" } } } } }\n' % (me, me),
        encoding="utf-8")
    cd = acc / "91" / "Crafty-Pants" / "SavedVariables"
    cd.mkdir(parents=True)
    (cd / "Tavern.lua").write_text(
        'TavernCharDB = { ["listingAt"] = %d, ["recipes"] = { ["Tailoring"] = { ["t"] = %d, ["list"] = { '
        '{ ["id"] = 18560 }, { ["id"] = 18401 } } } } }\n' % (int(time.time()) - 60, int(time.time()) - 60), encoding="utf-8")
    tav = wow / "Interface" / "AddOns" / "Tavern"
    tav.mkdir(parents=True)
    (tav / "Tavern.toc").write_text("## Interface: 16001\nCore.lua\n", encoding="utf-8")

    cfg = Config(api_base=BASE, wow_path=str(wow))
    s = Syncer(cfg, State(), Api(BASE))
    assert not s.sync().ok
    post("/v1/link/claim", {"code": s.status["pending_code"], "discord_id": str(10**17 + int.from_bytes(os.urandom(6), "big"))}, BOT)
    r = s.sync(force=True)
    assert r.ok, r.error
    assert s.scopes() == ["NA-H-Etest"]
    res = s.update_index(force=True)
    assert res["errors"] == [] and res["written"]
    rt = L.LuaRuntime()
    rt.execute((wow / "Interface" / "AddOns" / "TavernData" / "TavernData.lua").read_text(encoding="utf-8"))
    assert rt.eval("TavernDataDB.scope") == "NA-H-Etest"
    c = rt.eval("TavernDataDB.crafters[1]")
    assert (c.c, c.p, c.pr, c.ids) == ("Crafty Pants", "Tailoring", 7000, "e75,ebk")
    assert rt.eval(f'TavernDataDB.names["{me}"]') == "Crafty Pants"
