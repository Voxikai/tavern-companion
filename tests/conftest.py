import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
FIXTURES = os.path.join(HERE, "fixtures")


import pytest


@pytest.fixture(autouse=True)
def appdata(tmp_path, monkeypatch):
    """Every test gets its own %APPDATA%, so config.json / state.json never touch the real one."""
    monkeypatch.setenv("APPDATA", str(tmp_path / "appdata"))
    return tmp_path / "appdata"
