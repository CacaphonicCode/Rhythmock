import os
from pathlib import Path

import pytest

from rhythmock.pdk import Pdk

ROOT = Path(__file__).resolve().parents[1]

# Rule-deck verdicts recorded with the KLayout application, so that the deck tests
# run without it (see rhythmock/deck.py, "recorded results").
os.environ.setdefault("RHYTHMOCK_DECK_RECORDINGS", str(ROOT / "tests" / "data" / "deck_recordings"))


@pytest.fixture(autouse=True)
def _run_from_the_package_folder(monkeypatch):
    # Tests name files relative to rhythmock/ ("../USER-DATA/ProcessDesignKit/freepdk45", "examples/..."), as
    # `pixi run test` runs them. This makes `pixi run pytest` work from any folder too.
    monkeypatch.chdir(ROOT)


@pytest.fixture(autouse=True)
def _own_user_data(monkeypatch, tmp_path_factory):
    # A test's workspaces and AI-program list go to a temporary USER-DATA, never the
    # owner's; the kits are the real USER-DATA/ProcessDesignKit (the free kit). A
    # RHYTHMOCK_WORKSPACE or RHYTHMOCK_PDK set in the owner's shell does not leak in.
    ud = tmp_path_factory.mktemp("user-data")
    monkeypatch.setenv("RHYTHMOCK_USER_DATA", str(ud))
    monkeypatch.setenv("RHYTHMOCK_WORKSPACES", str(ud / "workspaces"))
    monkeypatch.setenv("RHYTHMOCK_KITS", str(ROOT.parent / "USER-DATA" / "ProcessDesignKit"))
    monkeypatch.delenv("RHYTHMOCK_WORKSPACE", raising=False)
    monkeypatch.delenv("RHYTHMOCK_PDK", raising=False)


@pytest.fixture(scope="session")
def pdk():
    return Pdk(ROOT.parent / "USER-DATA" / "ProcessDesignKit" / "freepdk45")


@pytest.fixture(scope="session")
def minipdk():
    return Pdk(ROOT / "tests" / "data" / "minipdk")


@pytest.fixture(scope="session")
def _counter_sch_synthesized(pdk):
    from rhythmock.synth import synthesize
    return synthesize(pdk, ROOT / "examples" / "counter4.v", "counter4")


@pytest.fixture()
def counter_sch(pdk, _counter_sch_synthesized):
    """A fresh copy per test: synthesis runs once, but a test that changes its
    schematic (Session._adopt_schematic renames it) cannot affect the next."""
    from rhythmock.schematic import Schematic
    return Schematic.from_json(pdk, _counter_sch_synthesized.to_json())
