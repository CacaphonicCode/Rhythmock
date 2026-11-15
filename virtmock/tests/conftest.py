from pathlib import Path

import pytest

from virtmock.pdk import Pdk

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def pdk():
    return Pdk(ROOT / "pdks" / "freepdk45")


@pytest.fixture(scope="session")
def minipdk():
    return Pdk(ROOT / "tests" / "data" / "minipdk")


@pytest.fixture(scope="session")
def counter_sch(pdk):
    from virtmock.synth import synthesize
    return synthesize(pdk, ROOT / "examples" / "counter4.v", "counter4")
