"""Rhythmock's parasitic capacitance against two programs it did not write, on GF180MCU
layouts: the hand-wired inverter of test_gf180mcu.py with one thing added per case.

* kpex's 2.5D engine (https://github.com/iic-jku/kpex, GPL-3.0, run as a separate
  program). It takes its numbers from open_pdks' Magic extraction file and follows Magic's
  model, as rhythmock does, so agreement checks how the layout's shapes are handled (what
  is over what, what shields what, floating metal), not the numbers themselves.
* FasterCap (https://github.com/iic-jku/FasterCap, LGPL-2.1), a 3D field solver, driven by
  kpex: it computes the capacitance from the shapes and the kit's layer heights and
  insulators, with no rules or tables. This checks the model and its numbers. A field
  solver also sees what belongs to the transistors (the gate beside the drain), which
  their models already have, so only what a change to the wiring adds is compared: the
  transistors are the same before and after.

Not part of the normal install. Run with

    pixi run -e extract test-extract             (kpex is installed into its own environment)
    pixi run -e extract build-fastercap          (once, for the FasterCap tests: builds it)

Elsewhere these tests are skipped. kpex runs its connection extraction with the KLayout
application (the one the rule decks use).

What differs on purpose: kpex makes the n-well a conductor of its own (this inverter has no
well contact); rhythmock counts the well as ground, so here wells and substrate are ground.
"""
import csv
import os
import re
import shutil
import subprocess
from collections import defaultdict
from pathlib import Path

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


# What a change to the wiring adds, against FasterCap: name: (before, after, what, tolerance).
# `what` is a net (all its capacitance) or a pair of nets (between them).
STEPS = {
    "a 100 um wire: the input's capacitance": ("the inverter alone", "a 100 um input wire", "a", 0.08),
    "a neighbour 0.3 um away: between them": ("a 100 um input wire", "output beside the input, 0.3 um", ("a", "y"), 0.08),
    "a neighbour 1.0 um away: between them": ("a 100 um input wire", "output beside the input, 1.0 um", ("a", "y"), 0.15),
    "a floating strip between: between them": ("output beside the input, 1.0 um", "a floating strip between them",
                                               ("a", "y"), 0.15),
}
# Known gap of the rule-based model (Magic's, so kpex's 2.5D too): wires on neighbouring
# layers that run alongside each other without overlapping couple about three times more
# than it says (0.48 fF against FasterCap's 1.45 fF here, the same at 1 % and 5 % solver
# tolerance). Strict: if a better model closes the gap, this test says so.
ALONGSIDE_ON_TWO_LAYERS = ("a 100 um input wire", "output in Metal2 along and across the input", ("a", "y"), 0.15)
FASTERCAP_TOLERANCE = "0.05"    # the solver refines its mesh until the result moves less than this


@pytest.fixture(scope="module")
def kit():
    return Pdk(KIT)


@pytest.fixture(scope="module")
def drawn(kit, tmp_path_factory):
    """case -> (rhythmock's capacitances, its GDS file, a folder for other programs' output);
    each case is drawn once."""
    made = {}

    def get(case):
        if case not in made:
            folder = tmp_path_factory.mktemp("case")
            change, added = CASES[case]
            S = Session(kit, folder / "ws")
            inverter(S, **change)
            if added:
                S.layout_add_shapes("inv", added)
            gds = folder / "inv.gds"
            S.export_gds("inv", str(gds))
            made[case] = (_rhythmock(S), gds, folder)
        return made[case]
    return get


@pytest.fixture(scope="module")
def klayout():
    app = klayout_app()
    if not app["works"]:
        pytest.skip(app["reason"])
    return app["path"]


@pytest.mark.parametrize("case", CASES)
def test_capacitance_agrees_with_kpex(drawn, klayout, case):
    ours, gds, folder = drawn(case)
    theirs = _kpex(gds, folder / "kpex", klayout, ["--2.5D", "--mode", "CC"])
    for net in ("a", "y", "VDD", "VSS"):
        assert _total(ours, net) == pytest.approx(_total(theirs, net), rel=NET_TOLERANCE), f"net {net}"
    for pair in sorted(set(ours) | set(theirs)):
        if GROUND not in pair:
            a, b = ours.get(pair, 0.0), theirs.get(pair, 0.0)
            assert a == pytest.approx(b, rel=PAIR_TOLERANCE, abs=PAIR_SMALL_FF), f"between {' and '.join(pair)}"


@pytest.fixture(scope="module")
def field_solved(drawn, klayout):
    """case -> FasterCap's capacitances (each case solved once: 10 to 30 seconds)."""
    program = _fastercap_program()
    if program is None:
        pytest.skip("FasterCap is not built here: pixi run -e extract build-fastercap")
    solved = {}

    def get(case):
        if case not in solved:
            _ours, gds, folder = drawn(case)
            solved[case] = _kpex(gds, folder / "fastercap", klayout,
                                 ["--fastercap", "--tolerance", FASTERCAP_TOLERANCE], program)
        return solved[case]
    return get


@pytest.mark.parametrize("step", STEPS)
def test_what_a_change_adds_agrees_with_the_field_solver(drawn, field_solved, step):
    _added_agrees(drawn, field_solved, *STEPS[step])


@pytest.mark.xfail(strict=True, reason="the rule-based model undercounts coupling between wires that run "
                                       "alongside each other on neighbouring layers (docs/LIMITATIONS.md)")
def test_wires_alongside_on_two_layers_agree_with_the_field_solver(drawn, field_solved):
    _added_agrees(drawn, field_solved, *ALONGSIDE_ON_TWO_LAYERS)


def _added_agrees(drawn, field_solved, before, after, what, tolerance):
    ours = _of(drawn(after)[0], what) - _of(drawn(before)[0], what)
    solver = _of(field_solved(after), what) - _of(field_solved(before), what)
    assert ours == pytest.approx(solver, rel=tolerance)


def _of(caps: dict, what) -> float:
    return _total(caps, what) if isinstance(what, str) else caps.get(tuple(sorted(what)), 0.0)


def _total(caps: dict, net: str) -> float:
    return sum(c for pair, c in caps.items() if net in pair)


def _rhythmock(S) -> dict[tuple[str, str], float]:
    """{(net, net) sorted: fF}, the substrate as `GROUND`."""
    p = spice.Bench(S.pdk, S.sch("inv"), S.lay("inv"), "layout", ["ground_c", "coupling_c"]).parasitics
    caps = {tuple(sorted((net, GROUND))): c for net, c in p["ground_ff"].items()}
    caps.update({tuple(sorted(pair.split(" | "))): c for pair, c in p["coupling_ff"].items()})
    return caps


def _kpex(gds, out, klayout: str, engine: list[str], fastercap: str | None = None) -> dict[tuple[str, str], float]:
    """An engine of kpex on the layout, in rhythmock's terms: {(net, net) sorted: fF}; wells
    and substrate are ground, a floating conductor's node is removed (capacitors in series)."""
    # the KLayout application here (0.30.13) is older than kpex asks for (0.30.14, which
    # matters for resistance, not extracted here): a warning, not a stop
    cmd = ["kpex", "extract", "--pdk", "gf180mcuD", *engine, "--gds", str(gds),
           "--out-dir", str(out), "--threads", "4", "--tool-version-checks", "warn"]
    env = {**os.environ, "KPEX_KLAYOUT_EXE": klayout, "QT_QPA_PLATFORM": "offscreen"}
    if fastercap:
        env["KPEX_FASTERCAP_EXE"] = fastercap
    run = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=1800)
    assert run.returncode == 0, run.stdout[-3000:] + run.stderr[-1000:]
    caps: dict[tuple[str, str], float] = defaultdict(float)
    for a, b, ff in (_solver_matrix(out) if fastercap else _netlist_capacitors(out)):
        a, b = _kpex_net(a), _kpex_net(b)
        if a != b:
            caps[tuple(sorted((a, b)))] += ff
    for floating in sorted({n for pair in caps for n in pair if n.startswith("$")}):
        _in_series(caps, floating)
    return dict(caps)


def _netlist_capacitors(out):
    """(net, net, fF) of the 2.5D engine's netlist."""
    for line in next(out.glob("*/*_k25d_pex_netlist.spice")).read_text().splitlines():
        t = line.split()
        if t and t[0].startswith("C"):
            yield t[1], t[2], float(t[3].rstrip("f"))


def _solver_matrix(out):
    """(net, net, fF) of FasterCap's result: a matrix in farad, one row and column per
    conductor ("g<number>_<net>"), the capacitance between two of them with a minus sign."""
    rows = list(csv.reader(next(out.glob("*/*_FasterCap_Result_Matrix_Avg.csv")).open(), delimiter=";"))
    nets = [name.split("_", 1)[1] for name in rows[0]]
    for i, row in enumerate(rows[1:]):
        for j in range(i + 1, len(nets)):
            yield nets[i], nets[j], -float(row[j]) * 1e15


def _fastercap_program() -> str | None:
    """Where tools/fastercap/build.py put it (or KPEX_FASTERCAP_EXE)."""
    noted = Path(__file__).resolve().parents[2] / ".pixi" / "fastercap.path"
    place = os.environ.get("KPEX_FASTERCAP_EXE") or (noted.read_text().strip() if noted.exists() else "")
    return place if place and Path(place).exists() else None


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
