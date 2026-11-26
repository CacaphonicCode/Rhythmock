"""Rhythmock's parasitic capacitance against an extractor it did not write: kpex's 2.5D
engine (https://github.com/iic-jku/kpex, GPL-3.0, run as a separate program) on GF180MCU
layouts: the hand-wired inverter of test_gf180mcu.py with one thing added per case.

Not part of the normal install. Run with

    pixi run -e extract test-extract

which installs kpex into its own environment; elsewhere these tests are skipped. kpex runs
its connection extraction with the KLayout application (the one the rule decks use).

What agreement means here: both take their numbers from open_pdks' Magic extraction file
and both follow Magic's model, so this checks how the layout's shapes are handled (what is
over what, what shields what, floating metal), not the numbers themselves.
What differs on purpose: kpex makes the n-well a conductor of its own (this inverter has no
well contact); rhythmock counts the well as ground, so here wells and substrate are ground.
"""
import os
import re
import shutil
import subprocess
from collections import defaultdict

import pytest

from rhythmock import spice
from rhythmock.api import Session
from rhythmock.deck import klayout_app
from rhythmock.pdk import Pdk

from test_gf180mcu import KIT, R, inverter

pytestmark = pytest.mark.skipif(shutil.which("kpex") is None,
                                reason="kpex is not installed here: pixi run -e extract test-extract")

NET_TOLERANCE = 0.04            # a net's whole capacitance
PAIR_TOLERANCE = 0.04           # between two nets, or
PAIR_SMALL_FF = 0.015           # this much, for the small ones
GROUND = "ground"
LONG_INPUT = {"input": R("Metal1", -100.0, 2.23, 0.35, 2.57)}

# name: (wires of the inverter replaced, shapes added)
CASES = {
    "the inverter alone": ({}, []),
    "a 100 um input wire": (LONG_INPUT, []),
    "a 300 um output wire": ({}, [R("Metal1", 1.17, 2.0, 301.17, 2.34)]),
    "output beside the input, 0.3 um": (LONG_INPUT, [R("Metal1", -50.0, 2.87, 1.17, 3.21)]),
    "output beside the input, 1.0 um": (LONG_INPUT, [R("Metal1", -50.0, 3.57, 1.17, 3.91)]),
    "a floating strip between them": (LONG_INPUT, [R("Metal1", -50.0, 3.57, 1.17, 3.91),
                                                   R("Metal1", -60.0, 2.9, -10.0, 3.2)]),
    "output in Metal2 along and across the input": (LONG_INPUT, [
        R("Via1", 0.855, 3.37, 1.115, 3.63), R("Metal2", -40.0, 3.36, 1.125, 3.64),
        R("Metal2", -40.0, 1.0, -39.0, 3.64)]),
}


@pytest.fixture(scope="module")
def kit():
    return Pdk(KIT)


@pytest.mark.parametrize("case", CASES)
def test_capacitance_agrees_with_kpex(kit, tmp_path, case):
    app = klayout_app()
    if not app["works"]:
        pytest.skip(app["reason"])
    change, added = CASES[case]
    S = Session(kit, tmp_path / "ws")
    inverter(S, **change)
    if added:
        S.layout_add_shapes("inv", added)
    ours = _rhythmock(S)
    gds = tmp_path / "inv.gds"
    S.export_gds("inv", str(gds))
    theirs = _kpex(gds, tmp_path / "kpex", app["path"])

    for net in ("a", "y", "VDD", "VSS"):
        assert _total(ours, net) == pytest.approx(_total(theirs, net), rel=NET_TOLERANCE), f"net {net}"
    for pair in sorted(set(ours) | set(theirs)):
        if GROUND not in pair:
            a, b = ours.get(pair, 0.0), theirs.get(pair, 0.0)
            assert a == pytest.approx(b, rel=PAIR_TOLERANCE, abs=PAIR_SMALL_FF), f"between {' and '.join(pair)}"


def _total(caps: dict, net: str) -> float:
    return sum(c for pair, c in caps.items() if net in pair)


def _rhythmock(S) -> dict[tuple[str, str], float]:
    """{(net, net) sorted: fF}, the substrate as `GROUND`."""
    p = spice.Bench(S.pdk, S.sch("inv"), S.lay("inv"), "layout", ["ground_c", "coupling_c"]).parasitics
    caps = {tuple(sorted((net, GROUND))): c for net, c in p["ground_ff"].items()}
    caps.update({tuple(sorted(pair.split(" | "))): c for pair, c in p["coupling_ff"].items()})
    return caps


def _kpex(gds, out, klayout: str) -> dict[tuple[str, str], float]:
    """kpex's capacitors for the layout, in rhythmock's terms: wells and substrate are ground,
    a floating conductor's node is removed (capacitors in series)."""
    # the KLayout application here (0.30.13) is older than kpex asks for (0.30.14, which
    # matters for resistance, not extracted here): a warning, not a stop
    cmd = ["kpex", "extract", "--pdk", "gf180mcuD", "--2.5D", "--mode", "CC", "--gds", str(gds),
           "--out-dir", str(out), "--threads", "2", "--tool-version-checks", "warn"]
    run = subprocess.run(cmd, env={**os.environ, "KPEX_KLAYOUT_EXE": klayout, "QT_QPA_PLATFORM": "offscreen"},
                         capture_output=True, text=True, timeout=600)
    assert run.returncode == 0, run.stdout[-3000:] + run.stderr[-1000:]
    netlist = next(out.glob("*/*_k25d_pex_netlist.spice")).read_text()
    caps: dict[tuple[str, str], float] = defaultdict(float)
    for line in netlist.splitlines():
        t = line.split()
        if t and t[0].startswith("C"):
            a, b = (_kpex_net(n) for n in t[1:3])
            if a != b:
                caps[tuple(sorted((a, b)))] += float(t[3].rstrip("f"))
    for floating in sorted({n for pair in caps for n in pair if n.startswith("$")}):
        _in_series(caps, floating)
    return dict(caps)


def _kpex_net(name: str) -> str:
    name = name.lstrip("\\")
    return GROUND if name in ("SUB", "VSUBS") or re.fullmatch(r"\$I\d+", name) else name     # $I<n>: a well


def _in_series(caps: dict, node: str):
    """Remove a node that only capacitors hold: its neighbours i, j get C_i * C_j / the sum."""
    mine = {pair: c for pair, c in caps.items() if node in pair}
    for pair in mine:
        del caps[pair]
    beside = [(a if b == node else b, c) for (a, b), c in mine.items()]
    total = sum(c for _n, c in beside)
    for i, (a, ca) in enumerate(beside):
        for b, cb in beside[i + 1:]:
            caps[tuple(sorted((a, b)))] += ca * cb / total
