import math
import os

import pytest

from conftest import FIXTURES
from tavern_companion.luasv import ParseError, as_list, load, loads

VOX = os.path.join(FIXTURES, "WTF", "Account", "VOXACCOUNT", "SavedVariables", "Tavern.lua")
JOE = os.path.join(FIXTURES, "WTF", "Account", "JOEACCOUNT", "SavedVariables", "Tavern.lua")


def test_real_addon_output():
    g = load(JOE)
    db = g["TavernDB"]
    assert db["ver"] == "0.1.1"
    assert len(db["ratings"]) == 6
    assert len(db["bookings"]) == 3
    bad = [r for r in db["ratings"].values() if r["v"] == "b"][0]
    assert bad["why"] == 'kept us waiting, "then" left'
    assert "s" not in bad
    disputes = as_list(db["disputes"])
    assert [d["kind"] for d in disputes] == ["bad rating", "dispute"]
    assert db["charAcct"]["Riderjoe"].startswith("B")
    assert db["offers"] == {}
    vox = load(VOX)["TavernDB"]
    assert {o["svc"] for o in as_list(vox["offers"])} == {"summon", "portal"}


def test_edge_cases():
    g = load(os.path.join(FIXTURES, "edge_cases.lua"))
    r = g["TavernDB"]["ratings"]["abc1230001"]
    assert r["why"] == 'said "brb" \\ left\nfor good'
    w = g["TavernDB"]["weird"]
    assert w[1] == 1 and w[2] == 2.5 and w[3] == -3 and w[4] == 1000.0 and w[5] == 31 and w[6] == -0.25
    assert w[7] is True and w[8] is False
    assert 9 not in w  # nil array item: Lua keeps the index, the value is absent
    assert w[11] == "single 'quoted'"
    assert w[12] == "long\nstring"
    assert w[13] == "with ]] inside"
    assert w["nested"][1][1][1] == "deep"
    assert w["✓"] == "utf8 key"
    assert w[10] == "float key replaces 10"
    assert w["emptyname"] == {}
    assert g["TavernCharDB"] is None
    assert g["OtherAddonDB"]["n"] == -math.inf


@pytest.mark.parametrize(
    "src",
    [
        'TavernDB = os.execute("calc")',
        "TavernDB = { x = loadstring('return 1')() }",
        "TavernDB = { [1] = 1 + 1 }",
        "TavernDB = { x = y }",
        "TavernDB = function() end",
        'TavernDB = { "unterminated }',
        "TavernDB = {",
        "TavernDB = { a = 1 b = 2 }",
        "print('hi')",
        "TavernDB = " + "{" * 100 + "}" * 100,
        'TavernDB = "\\q"',
    ],
)
def test_never_executes_and_rejects_code(src):
    with pytest.raises(ParseError):
        loads(src)


def test_as_list():
    assert as_list({1: "a", 2: "b"}) == ["a", "b"]
    assert as_list({"x": 1}) == [1]
    assert as_list(None) == []
    assert as_list({}) == []


def test_bom_and_bad_bytes(tmp_path):
    p = tmp_path / "t.lua"
    p.write_bytes(b'\xef\xbb\xbfTavernDB = { ["n"] = "caf\xc3\xa9 \xff" }\n')
    assert load(str(p))["TavernDB"]["n"].startswith("café")
