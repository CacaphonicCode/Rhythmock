"""A real kit with parametric cells: GF180MCU (USER-DATA/ProcessDesignKit/gf180mcu), with its own
cell program, models and DRC deck, all unmodified. An inverter made of the kit's own transistors
must pass the kit's deck, LVS and simulation; and what is wrong must be seen.

The kit's deck verdicts are recorded (tests/data/deck_recordings, RHYTHMOCK_DECK_MODE=record
writes them), so these tests do not need the KLayout application."""
import shutil
from pathlib import Path

import pytest

from rhythmock.api import ApiError, Session
from rhythmock.pdk import Pdk

KIT = Path(__file__).resolve().parents[2] / "USER-DATA" / "ProcessDesignKit" / "gf180mcu"


@pytest.fixture(scope="module")
def kit():
    return Pdk(KIT)


@pytest.fixture()
def S(kit, tmp_path):
    return Session(kit, tmp_path / "ws")


def R(layer, *b):
    return {"type": "rect", "layer": layer, "bbox": list(b)}


WIRES = {
    "gates": R("Poly2", 0.44, 1.22, 0.72, 3.78),          # one gate to the other: this kit's gates are bare poly
    "pad": R("Poly2", 0.0, 2.21, 0.72, 2.59),
    "contact": R("Contact", 0.07, 2.29, 0.29, 2.51),
    "input": R("Metal1", -1.0, 2.23, 0.35, 2.57),          # 0.06 around the contact (CO.6a/b)
    "output": R("Metal1", 0.8, 1.0, 1.17, 4.0),
    "vss": R("Metal1", -1.0, -0.6, 1.6, -0.3), "vss_s": R("Metal1", -0.01, -0.6, 0.37, 0.0),
    "vdd": R("Metal1", -1.0, 6.3, 1.6, 6.6), "vdd_s": R("Metal1", -0.01, 6.0, 0.37, 6.6),
}
LABELS = [{"type": "label", "layer": "Metal1", "x": x, "y": y, "text": t}
          for x, y, t in ((-0.8, 2.4, "a"), (0.98, 2.4, "y"), (-0.8, -0.45, "VSS"), (-0.8, 6.45, "VDD"))]


def inverter(S, d="inv", volt="3.3V", **change):
    """The kit's nmos (w 1) and pmos (w 2), l 0.28, wired by hand; `change` replaces wires."""
    S.schematic_new(d)
    for port, di in (("a", "input"), ("y", "output")):
        S.schematic_edit(d, "add_port", port=port, direction=di)
    S.schematic_edit(d, "add_pcell", "MN", "nmos", {"d": "y", "g": "a", "s": "VSS", "b": "VSS"},
                     params={"w": 1.0, "l": 0.28, "volt": volt} if volt != "3.3V" else {"w": 1.0, "l": 0.28})
    S.schematic_edit(d, "add_pcell", "MP", "pmos", {"d": "y", "g": "a", "s": "VDD", "b": "VDD"},
                     params={"w": 2.0, "l": 0.28})
    S.layout_place(d, "MN", 0, 0)
    S.layout_place(d, "MP", 0, 4)
    wires = {**WIRES, **change}
    S.layout_add_shapes(d, [w for w in wires.values() if w] + LABELS)
    return d


def test_the_kits_own_cells_run(S):
    cells = S.pdk_pcells()["cells"]
    assert {"nmos", "pmos", "nmos_6p0_nat", "metal_resistor", "mimcap"} <= set(cells)
    by = {p["name"]: p for p in S.pdk_pcells("nmos")["params"]}
    assert [c["value"] for c in by["volt"]["choices"]] == ["3.3V", "5V", "6V"]
    assert by["deepnwell"]["allowed"] == [False]        # the kit declares it with default 0: read as false


def test_terminals_of_the_kits_transistor(S):
    S.layout_place("t", "M1", 0, 0, master="nmos", params={"w": 1.0, "l": 0.28})
    p = S.layout_instance_pins("t", "M1")["pins"]
    assert p["G"]["shapes"][0]["layer"] == "Poly2"       # a bare gate: the designer connects it in poly
    assert [s["layer"] for s in p["S"]["shapes"]] == ["Metal1"] == [s["layer"] for s in p["D"]["shapes"]]


def test_an_inverter_of_the_kits_cells_passes_the_kits_deck_lvs_and_is_done(S):
    inverter(S)
    d = S.run_drc("inv")
    assert d["clean"] and d["decks"][0]["name"] == "GF180MCU" and d["decks"][0]["available"]
    t = S.run_lvs("inv", "transistor")
    assert t["match"] and t["errors"] == []              # no noise about transistor types the design does not use
    assert t["layout_devices"] == {"nmos_3p3": 1, "pmos_3p3": 1}
    c = S.run_lvs("inv", "cell")
    assert not c["match"] and [e["type"] for e in c["errors"]] == ["devices_not_compared"]
    assert S.design_status("inv")["done"]


def test_the_kits_deck_sees_what_rhythmocks_rules_cannot(S):
    """End-of-line rules are not in the technology file; only the kit's deck knows them."""
    inverter(S, input=R("Metal1", -1.0, 2.285, 0.295, 2.515))
    d = S.run_drc("inv")
    assert not d["clean"] and d["n_by_source"] == {"techfile": 0, "deck": 4}
    assert {v["rule"] for v in d["violations"]} == {"GF180MCU:CO.6a", "GF180MCU:CO.6b"}


def test_a_gate_left_unconnected_is_seen(S):
    inverter(S, gates=None, pad=R("Poly2", 0.0, 2.21, 0.72, 2.59))
    assert not S.run_lvs("inv", "transistor")["match"]
    assert not S.design_status("inv")["done"]


def test_a_wire_across_the_gate_diffusion_is_refused(S):
    inverter(S)
    with pytest.raises(ApiError, match="gate"):
        S.layout_add_shapes("inv", [R("Poly2", 0.1, 0.4, 0.3, 0.6)])     # a second gate on the nmos


def test_the_voltage_parameter_picks_the_transistor_type(S):
    S.layout_place("t", "M5", 0, 0, master="nmos", params={"w": 1.0, "l": 0.6, "volt": "5V"})
    S.layout_place("t", "M6", 10, 0, master="nmos", params={"w": 1.0, "l": 0.7, "volt": "6V"})
    S.schematic_new("t")
    S.schematic_edit("t", "add_pcell", "M5", "nmos", {"d": "a", "g": "b", "s": "VSS", "b": "VSS"},
                     params={"w": 1.0, "l": 0.6, "volt": "5V"})
    S.schematic_edit("t", "add_pcell", "M6", "nmos", {"d": "c", "g": "e", "s": "VSS", "b": "VSS"},
                     params={"w": 1.0, "l": 0.7, "volt": "6V"})
    r = S.run_lvs("t", "transistor")
    assert r["layout_devices"] == {"nmos_5p0": 1, "nmos_6p0": 1} == r["schematic_devices"]


def test_the_inverter_simulates_with_the_kits_models(S):
    inverter(S)
    for src in ("schematic", "layout"):
        r = S.simulate("inv", {"a": {"bits": "0101", "period_ns": 5}}, 20, source=src)
        y = r["signals"]["y"]
        assert [e["dir"] for e in y["edges"]] == ["fall", "rise", "fall"] and r["vdd"] == 3.3
        assert y["min_v"] < 0.1 and y["max_v"] > 3.2 and r["outside_model_range"] == []


def test_a_kit_in_a_folder_with_spaces_simulates(tmp_path):
    """ngspice cuts a .lib path at the first space, quoted or not (the owner's folder has spaces)."""
    k = tmp_path / "with spaces" / "gf180mcu"
    shutil.copytree(KIT, k, ignore=shutil.ignore_patterns("__pycache__"))
    S = Session(Pdk(k), tmp_path / "ws")
    inverter(S)
    r = S.simulate("inv", {"a": 1}, 2)
    assert r["signals"]["y"]["final_v"] < 0.1


# ------------------------------------------------------------------ the kit's own LVS deck
def _kit_lvs(gds, ref, tmp_path):
    import subprocess
    out = tmp_path / "extracted.cir"
    r = subprocess.run(["klayout", "-b", "-r", str(KIT / "design_rules" / "gf180mcu.lvs"),
                        "-rd", f"input={gds}", "-rd", f"report={tmp_path / 'lvs.lvsdb'}", "-rd", f"schematic={ref}",
                        "-rd", f"target_netlist={out}", "-rd", "thr=2", "-rd", "run_mode=flat", "-rd", "lvs_sub=sub",
                        "-rd", "top_lvl_pins=true", "-rd", "purge=true", "-rd", "purge_nets=true"],
                       capture_output=True, text=True, timeout=600)
    log = r.stdout + r.stderr
    assert "Netlists match" in log or "don't match" in log, log[-2000:]
    return "Netlists match" in log, out.read_text()


@pytest.mark.parametrize("change, match", [({}, True), ({"gates": None}, False)])
def test_the_kits_own_lvs_deck_agrees(S, tmp_path, change, match):
    """An independent check of rhythmock's transistor LVS: the kit's LVS deck finds the same
    transistors, sizes and junctions, and fails where rhythmock fails. No taps are drawn, so
    for the deck the bodies are the substrate and a floating well (rhythmock assumes them tied)."""
    from rhythmock.deck import klayout_app
    if not klayout_app()["works"]:
        pytest.skip(klayout_app()["reason"])
    inverter(S, **change)
    assert S.run_lvs("inv", "transistor")["match"] is match
    gds = S.export_gds("inv", str(tmp_path / "inv.gds"))["path"]
    ref = tmp_path / "ref.cir"
    ref.write_text(".SUBCKT inv a y VDD VSS\nMMN y a VSS sub nmos_3p3 W=1u L=0.28u\n"
                   "MMP y a VDD nwell pmos_3p3 W=2u L=0.28u\n.ENDS\n")
    ok, extracted = _kit_lvs(gds, ref, tmp_path)
    assert ok is match
    if match:                   # the junction sizes rhythmock gives the model are the deck's
        from rhythmock import spice
        mine = {d[3]: d[4] for d in spice.Bench(S.pdk, S.sch("inv"), S.lay("inv"), "layout", ["junction_c"]).devices}
        for line in extracted.splitlines():
            if line.startswith("M"):
                model = line.split()[5]
                kv = dict(x.split("=") for x in line.split()[6:])
                for k in ("W", "L", "AS", "AD", "PS", "PD"):
                    assert float(kv[k].rstrip("UP")) == pytest.approx(float(mine[model][k].rstrip("UP")))


def test_faults_inside_the_kits_own_cells_are_set_aside_by_both_checks(S):
    """The kit's smallest transistor has less Metal1 than its own minimum area (M1.3; drawn by the
    kit's program alone, its deck finds the same). Both checks list it under library_internal; a
    layout of nothing but placed cells was once counted by the deck and not by the tech-file rules."""
    S.layout_place("t", "M1", 0, 0, master="nmos", params={"w": 0.22, "l": 0.28})
    d = S.run_drc("t", include_library=True)
    assert d["clean"] and d["n_violations"] == 0
    assert d["library_internal"]["summary"] == {"GF180MCU:M1.3": 1, "minArea(Metal1)": 1}
