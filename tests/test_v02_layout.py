"""Tavern 0.2.x saved-data layout: hyphenated character folders, offers per Battle.net key, per-record scope."""
from tavern_companion.records import extract
from tavern_companion.sync import build_batches, FileData
from tavern_companion.wow import SVFile

ME, OTHER = "Bae47332c55f3c4da", "Beeefb18275f74884"


def db():
    return {"TavernDB": {
        "charAcct": {"Voximus Pray": ME, "Voximus Bank": ME, "Rexe Owsley": OTHER},
        "offersBy": {ME: {"ver": 2, "list": [
            {"oid": "o1", "svc": "summon", "where": "Everlook", "price": 30000, "on": True, "rs": "NA-A-PvE"}]}},
        "offers": {},
        "ratings": {"r1": {"rid": "r1", "bid": "b1", "from": OTHER, "to": ME, "v": "g", "s": 4, "svc": "summon",
                           "t": 1797270000, "rs": "NA-A-PvE"}},
    }}


def test_owner_from_hyphen_folders():
    owner, _ = extract(db(), ["Voximus-Pray", "Voximus-Bank"])
    assert owner == ME


def test_owner_fallback_without_folder_match():
    owner, _ = extract(db(), ["Someone-Else"])
    assert owner == ME


def test_offers_read_from_offers_by():
    _, recs = extract(db(), ["Voximus-Pray"])
    offers = [r for r in recs if r.kind == "offers"]
    assert offers and offers[0].body[0]["oid"] == "o1" and offers[0].body[0]["rs"] == "NA-A-PvE"


def test_record_scope_is_sent():
    owner, recs = extract(db(), ["Voximus-Pray"])
    f = SVFile(account="PARTYBOY563", path="x", realms={"91": ["Voximus-Pray"]})
    fd = FileData(f, owner, "NA-A-PvE", recs, 0)
    p = build_batches(fd, recs)[0].payload
    assert p["ruleset"] == "NA-A-PvE"
    assert p["ratings"][0]["rs"] == "NA-A-PvE" and p["offers"][0]["rs"] == "NA-A-PvE"
