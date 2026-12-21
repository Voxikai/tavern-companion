"""Tavern 0.5: catalog and guild uploads, and the TavernData index addon the companion writes."""
import gzip
import json
import os
import shutil
import subprocess
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from conftest import FIXTURES
from tavern_companion import tindex
from tavern_companion.api import Api
from tavern_companion.config import Config, State
from tavern_companion.records import catalog_records, extract, guild_records, tavern_scope
from tavern_companion.sync import FileData, Syncer, build_batches
from tavern_companion.wow import SVFile

ME, OTHER = "Bae47332c55f3c4da", "Beeefb18275f74884"
LUA51 = shutil.which("lua5.1")


def offers():
    return [
        {"oid": "o1", "svc": "summon", "where": "Everlook", "price": 30000, "on": True, "owner": "Voidtaxi Jack", "rs": "NA-A-PvE"},
        {"oid": "o2", "svc": "craft", "where": "Tailoring: all recipes", "price": 20000, "on": True, "cat": True,
         "prof": "Tailoring", "owner": "Voximus Pray", "t": 1797200000, "rs": "NA-A-PvE"},
        {"oid": "o3", "svc": "craft", "where": "Enchanting: all recipes", "price": 5000, "on": False, "cat": True,
         "prof": "Enchanting", "owner": "Voximus Pray", "rs": "NA-A-PvE"},
    ]


def cdb(listing_at=1797291571):
    return {"listingAt": listing_at, "recipes": {
        "Tailoring": {"t": 1797292000, "list": {1: {"id": 18560, "name": "Mooncloth"}, 2: {"id": 18401}, 3: {"id": 18560}}},
        "Enchanting": {"t": 1797292100, "list": {1: {"id": 13868}}},
        "Cooking": {"t": 1797292200, "list": {1: {"id": 2541}}},          # not listed: never sent
    }}


# ------------------------------------------------------------ records

def test_catalog_records_only_listed_professions():
    recs = catalog_records(ME, offers(), {"Voximus Pray": cdb(), "Voidtaxi Jack": {"recipes": {}}})
    by = {r.key: r.body for r in recs}
    assert set(by) == {f"c:{ME}:voximus pray", f"c:{ME}:voidtaxi jack"}
    assert by[f"c:{ME}:voidtaxi jack"] == {"char": "Voidtaxi Jack", "list": []}
    lst = by[f"c:{ME}:voximus pray"]["list"]
    assert [c["prof"] for c in lst] == ["Enchanting", "Tailoring"]
    tail = lst[1]
    assert tail == {"char": "Voximus Pray", "prof": "Tailoring", "ids": [18401, 18560], "price": 20000,
                    "t": 1797292000, "on": True, "rs": "NA-A-PvE"}
    assert lst[0]["on"] is False and lst[0]["t"] == 1797292100


def test_guild_records_own_listing_and_removals():
    db = {"charAcct": {"Voximus Pray": ME, "Rexe Owsley": OTHER}, "guilds": {"scopes": {"US.N.A": {"listings": {
        "VoidTaxi": {"guild": "VoidTaxi", "ver": 1797290000, "poster": "Voximus Pray", "pitch": "Summons\nand more",
                     "focus": 1 + 64},
        "Other Guild": {"guild": "Other Guild", "ver": 1797290000, "poster": "Rexe Owsley", "pitch": "x"},
        "Gone Guild": {"guild": "Gone Guild", "ver": 1797290500, "removed": True},
    }}, "EU.P.H": {"listings": {}}}}}
    r = guild_records(db, ME)
    assert r.kind == "guilds"
    assert r.body == [
        {"n": "VoidTaxi", "s": "Summons and more", "tags": "Raiding,Social", "c": "Voximus Pray", "t": 1797290000, "rs": "NA-A-PvE"},
        {"n": "Gone Guild", "removed": True, "t": 1797290500, "rs": "NA-A-PvE"},
    ]
    assert guild_records({"charAcct": {}}, ME) is None
    assert tavern_scope("US.X.H") == "NA-H-RPPvP" and tavern_scope("bad") is None


def test_extract_and_batches_split_catalogs():
    g = {"TavernDB": {"charAcct": {"Voximus Pray": ME}, "offersBy": {ME: {"list": offers()}}}}
    owner, recs = extract(g, ["Voximus-Pray"], {"Voximus Pray": cdb()})
    assert owner == ME
    cats = [r for r in recs if r.kind == "catalogs"]
    assert len(cats) == 1 and len(cats[0].body["list"]) == 2
    # 25 characters with one catalog each: split so no upload carries more than 20 catalogs.
    many = catalog_records(ME, [dict(offers()[1], owner=f"Char{chr(97 + i)} Name") for i in range(25)],
                           {f"Char{chr(97 + i)} Name": cdb() for i in range(25)})
    f = SVFile(account="X", path="x", realms={})
    bs = build_batches(FileData(f, ME, "NA-A-PvE", many, 0), many)
    assert [len(b.payload["catalogs"]) for b in bs] == [20, 5]
    assert [len(b.payload["catalog_chars"]) for b in bs] == [20, 5]


@pytest.fixture
def wow(tmp_path):
    root = tmp_path / "_forever_"
    shutil.copytree(os.path.join(FIXTURES, "WTF"), root / "WTF")
    return root


def write_char_sv(wow, acct, realm, folder, text):
    d = wow / "WTF" / "Account" / acct / realm / folder / "SavedVariables"
    d.mkdir(parents=True, exist_ok=True)
    (d / "Tavern.lua").write_text(text, encoding="utf-8")


class IdxApi:
    """FakeApi for uploads plus get_index."""
    def __init__(self, docs=None):
        self.key = "tav_x"
        self.calls, self.index_calls = [], []
        self.docs = docs or {}

    def upload(self, payload):
        self.calls.append(json.loads(json.dumps(payload)))
        return {"ok": True, "rejected_count": 0}

    def link_status(self):
        return {"linked": True}

    def get_index(self, scope, etag=None):
        self.index_calls.append((scope, etag))
        d = self.docs.get(scope)
        if d is None:
            return 404, None, None
        tag = '"' + str(d["generated"]) + '"'
        if etag == tag:
            return 304, etag, None
        return 200, tag, json.dumps(d).encode()


def test_sync_reads_hyphen_character_files_and_uploads_catalogs(tmp_path):
    wow = tmp_path / "_forever_"
    acc = wow / "WTF" / "Account" / "PARTYBOY563"
    (acc / "SavedVariables").mkdir(parents=True)
    (acc / "SavedVariables" / "Tavern.lua").write_text(
        'TavernDB = { ["charAcct"] = { ["Voximus Pray"] = "%s" }, ["offersBy"] = { ["%s"] = { ["list"] = { '
        '{ ["oid"] = "o2", ["svc"] = "craft", ["where"] = "Tailoring: all recipes", ["price"] = 20000, ["on"] = true, '
        '["cat"] = true, ["prof"] = "Tailoring", ["owner"] = "Voximus Pray", ["rs"] = "NA-A-PvE" } } } } }\n' % (ME, ME),
        encoding="utf-8")
    write_char_sv(wow, "PARTYBOY563", "91", "Voximus-Pray",
                  'TavernCharDB = { ["listingAt"] = 1797291571, ["recipes"] = { ["Tailoring"] = { ["t"] = 1797292000, '
                  '["list"] = { { ["id"] = 18560, ["name"] = "Mooncloth" }, { ["id"] = 18401 } } } } }\n')
    write_char_sv(wow, "PARTYBOY563", "91", "Voidtaxi-Jack", "TavernCharDB = {}\n")
    api = IdxApi()
    s = Syncer(Config(api_base="http://test", wow_path=str(wow), api_key="tav_" + "k" * 43), State(), api, clock=lambda: 1_000_000.0)
    r = s.sync(force=True)
    assert r.ok, r.error
    p = api.calls[0]
    assert p["acct"] == ME and p["ruleset"] == "NA-A-PvE"
    assert p["catalogs"] == [{"char": "Voximus Pray", "prof": "Tailoring", "ids": [18401, 18560], "price": 20000,
                              "t": 1797292000, "on": True, "rs": "NA-A-PvE"}]
    assert sorted(p["catalog_chars"]) == ["Voidtaxi Jack", "Voximus Pray"]
    # Unchanged: nothing sent again. The character file changing alone triggers a sync.
    assert not s.due()
    cf = acc / "91" / "Voximus-Pray" / "SavedVariables" / "Tavern.lua"
    os.utime(cf, (2_000_000_000, 2_000_000_000))
    assert s.changed()


# ------------------------------------------------------------ Lua rendering

def doc(scope="NA-A-PvE", n=3, gen=1797300000):
    return {
        "v": 1, "generated": gen, "scope": scope,
        "crafters": [{"a": ME, "c": f"Crafter {i}", "p": "Tailoring", "pr": 5000 + i, "t": gen - i,
                      "ids": ",".join(format(18560 + i + j, "x") for j in range(3))} for i in range(n)],
        "guilds": [{"n": "VoidTaxi", "f": "A", "s": 'He said "hi"\\ and\nleft\x01', "tags": "Raiding", "c": "Voximus Pray", "t": gen}],
        "rep": {ME: {"pts": 650, "done": 4}, OTHER: {"pts": -500, "done": 1}},
        "names": {ME: "Voximus Pray", OTHER: "Rexe Owsley"},
    }


def lua51_eval(code: str, expr: str) -> str:
    # lupa is a dev-only Lua runtime; skip the Lua round-trip check where it isn't installed
    L = pytest.importorskip("lupa.lua51")
    rt = L.LuaRuntime()
    rt.execute(code)
    return rt.eval(expr)


def test_render_lua_round_trips_in_lua51():
    code = tindex.render_lua(tindex.clean_doc(doc(), "NA-A-PvE"), [tindex.clean_doc(doc("NA-H-PvE", 1), "NA-H-PvE")])
    assert lua51_eval(code, "TavernDataDB.scope") == "NA-A-PvE"
    assert lua51_eval(code, "#TavernDataDB.crafters") == 3
    assert lua51_eval(code, "TavernDataDB.crafters[2].c") == "Crafter 1"
    assert lua51_eval(code, "TavernDataDB.crafters[2].pr") == 5001
    assert lua51_eval(code, "TavernDataDB.guilds[1].s") == 'He said "hi"\\ and\nleft\x01'
    assert lua51_eval(code, f'TavernDataDB.rep["{ME}"].pts') == 650
    assert lua51_eval(code, f'TavernDataDB.names["{OTHER}"]') == "Rexe Owsley"
    assert lua51_eval(code, 'TavernDataDB.others["NA-H-PvE"].scope') == "NA-H-PvE"
    assert lua51_eval(code, '#TavernDataDB.others["NA-H-PvE"].crafters') == 1
    assert lua51_eval(code, "D") is None                        # no stray globals besides TavernDataDB
    assert lua51_eval(code, "L") is None and lua51_eval(code, "M") is None
    # Deterministic
    assert code == tindex.render_lua(tindex.clean_doc(doc(), "NA-A-PvE"), [tindex.clean_doc(doc("NA-H-PvE", 1), "NA-H-PvE")])


@pytest.mark.skipif(not LUA51, reason="lua5.1 not installed")
def test_big_index_fits_lua51_limits(tmp_path):
    # 30k crafters with unique strings and 40k rep/name entries: far over 2^18 constants for one function.
    d = doc(n=30000)
    for i in range(40000):
        k = "B%016x" % i
        d["rep"][k] = {"pts": i, "done": i % 50}
        d["names"][k] = "Name%05d Sur" % i
    p = tmp_path / "TavernData.lua"
    p.write_text(tindex.render_lua(tindex.clean_doc(d, "NA-A-PvE")), encoding="utf-8")
    out = subprocess.run([LUA51, "-e", f"dofile([[{p}]]) local n=0 for _ in pairs(TavernDataDB.rep) do n=n+1 end "
                          "print(#TavernDataDB.crafters, n)"], capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr
    assert out.stdout.split() == ["30000", "40002"]


def test_clean_doc_drops_unknown_fields_and_bad_types():
    d = doc()
    d["evil"] = "os.execute"
    d["crafters"][0]["ids"] = "12,ab;os.exit()"
    d["crafters"][0]["pr"] = "lots"
    c = tindex.clean_doc(d, "NA-A-PvE")
    assert "evil" not in c
    assert c["crafters"][0]["ids"] == "12,abosexit"
    assert c["crafters"][0]["pr"] == 0


# ------------------------------------------------------------ writing the addon

def install_tavern(wow, iface="16001"):
    d = wow / "Interface" / "AddOns" / "Tavern"
    d.mkdir(parents=True, exist_ok=True)
    (d / "Tavern.toc").write_text(f"## Interface: {iface}\n## Title: The Tavern\nCore.lua\n", encoding="utf-8")


def tree(root):
    out = set()
    for dp, _, fs in os.walk(root):
        for f in fs:
            out.add(os.path.relpath(os.path.join(dp, f), root))
    return out


def syncer_with(wow, docs, clock):
    cfg = Config(api_base="http://test", wow_path=str(wow))
    api = IdxApi(docs)
    s = Syncer(cfg, State(), api, clock=clock)
    # Scopes come from the saved data; give the fixture a record in two scopes.
    s.scopes = lambda: ["NA-A-PvE", "NA-H-PvE"]
    return s, cfg, api


def test_update_index_writes_only_tavern_data(wow):
    install_tavern(wow)
    before = tree(wow)
    now = [1_000_000.0]
    s, cfg, api = syncer_with(wow, {"NA-A-PvE": doc(), "NA-H-PvE": doc("NA-H-PvE", 1)}, lambda: now[0])
    res = s.update_index()
    assert res["errors"] == []
    added = tree(wow) - before
    assert added == {os.path.join("Interface", "AddOns", "TavernData", "TavernData.lua"),
                     os.path.join("Interface", "AddOns", "TavernData", "TavernData.toc")}
    toc = (wow / "Interface" / "AddOns" / "TavernData" / "TavernData.toc").read_text()
    assert "## Interface: 16001" in toc and "## Title: The Tavern Data" in toc and "## LoadOnDemand: 0" in toc
    assert toc.strip().endswith("TavernData.lua")
    lua = (wow / "Interface" / "AddOns" / "TavernData" / "TavernData.lua").read_text()
    assert lua51_eval(lua, "TavernDataDB.scope") == "NA-A-PvE"
    assert lua51_eval(lua, 'TavernDataDB.others["NA-H-PvE"].scope') == "NA-H-PvE"
    assert s.state.index_info["crafters"] == 4 and s.state.index_info["guilds"] == 2

    # Not due again for 30 minutes.
    assert s.update_index()["skipped"] == "not due"
    now[0] += 31 * 60
    mtime = os.path.getmtime(wow / "Interface" / "AddOns" / "TavernData" / "TavernData.lua")
    res = s.update_index()
    assert [e for _, e in api.index_calls[-2:]] == ['"1797300000"', '"1797300000"']   # conditional requests
    assert res["written"] is None                                                      # all 304: nothing rewritten
    assert os.path.getmtime(wow / "Interface" / "AddOns" / "TavernData" / "TavernData.lua") == mtime

    # One scope changes: rewritten, the other comes from the local cache.
    api.docs["NA-H-PvE"] = doc("NA-H-PvE", 2, gen=1797301000)
    now[0] += 31 * 60
    res = s.update_index()
    assert res["written"]
    lua = (wow / "Interface" / "AddOns" / "TavernData" / "TavernData.lua").read_text()
    assert lua51_eval(lua, "#TavernDataDB.crafters") == 3
    assert lua51_eval(lua, '#TavernDataDB.others["NA-H-PvE"].crafters') == 2


def test_update_index_off_or_tavern_missing(wow):
    s, cfg, api = syncer_with(wow, {"NA-A-PvE": doc()}, lambda: 1.0)
    cfg.download_index = False
    assert s.update_index(force=True) == {"skipped": "turned off"}
    cfg.download_index = True
    res = s.update_index(force=True)                 # The Tavern not installed: nothing written
    assert res["written"] is None and "not installed" in res["errors"][0]
    assert not (wow / "Interface" / "AddOns" / "TavernData").exists()


def test_scopes_from_saved_data():
    s = Syncer(Config(api_base="http://test", wow_path="/nonexistent"), State(), IdxApi(), clock=lambda: 1.0)
    f = SVFile(account="X", path="x", realms={})
    _, recs = extract({"TavernDB": {"charAcct": {"Voximus Pray": ME}, "offersBy": {ME: {"list": offers()}}}},
                      ["Voximus-Pray"], {"Voximus Pray": cdb()})
    s.last_data = [FileData(f, ME, "NA-A-PvE", recs, 0), FileData(f, ME, "Normal", [], 0)]
    assert s.scopes() == ["NA-A-PvE"]


# ------------------------------------------------------------ HTTP: gzip, 304, 404

class _H(BaseHTTPRequestHandler):
    body = json.dumps(doc()).encode()

    def do_GET(self):
        if "Nope" in self.path:
            self.send_response(404); self.end_headers(); return
        if self.headers.get("if-none-match") == '"e1"':
            self.send_response(304); self.send_header("etag", '"e1"'); self.end_headers(); return
        data = gzip.compress(self.body) if "gzip" in (self.headers.get("accept-encoding") or "") else self.body
        self.send_response(200)
        self.send_header("etag", '"e1"')
        self.send_header("content-type", "application/json")
        if data is not self.body:
            self.send_header("content-encoding", "gzip")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *a):
        pass


def test_api_get_index_gzip_304_404():
    srv = HTTPServer(("127.0.0.1", 0), _H)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    try:
        api = Api(f"http://127.0.0.1:{srv.server_address[1]}")
        st, tag, raw = api.get_index("NA-A-PvE")
        assert st == 200 and tag == '"e1"' and json.loads(raw)["scope"] == "NA-A-PvE"
        assert api.get_index("NA-A-PvE", '"e1"') == (304, '"e1"', None)
        assert api.get_index("Nope") == (404, None, None)
    finally:
        srv.shutdown()
