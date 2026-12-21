from tavern_companion import tindex


def test_leaderboard_carried_and_cleaned():
    raw = {"v": 1, "generated": 5, "lb": {"a": {"p": [["Babc", "Vox", 45], ["bad"], ["", "x" * 99, 7]], "r": "nope"}, "w": None}}
    d = tindex.clean_doc(raw, "NA-A-PvE")
    assert d["lb"]["a"]["p"] == [["Babc", "Vox", 45], ["", "x" * 40, 7]]
    assert d["lb"]["a"]["r"] == [] and d["lb"]["w"] == {"p": [], "r": []}
    lua = tindex.render_lua(d)
    assert 'D.lb = {w={p={},r={}},m={p={},r={}},a={p={{a="Babc",c="Vox",n=45},' in lua


def test_old_index_without_lb():
    d = tindex.clean_doc({"v": 1, "generated": 5}, "NA-A-PvE")
    assert "D.lb = " in tindex.render_lua(d)
