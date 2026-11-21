"""SPICE simulation of schematic and extracted layout (needs ngspice on PATH)."""
import shutil

import pytest

from rhythmock.api import ApiError, Session

pytestmark = pytest.mark.skipif(shutil.which("ngspice") is None, reason="ngspice not installed")


@pytest.fixture()
def mux(pdk, tmp_path):
    """One MUX2 cell, placed, with a label on every pin: no routing needed."""
    S = Session(pdk, tmp_path)
    S.schematic_new("m")
    S.schematic_edit("m", "add_instance", instance="u1", master="MUX2_X1",
                     connections={"A": "a", "B": "b", "S": "s", "Z": "y"})
    for p, d in (("a", "input"), ("b", "input"), ("s", "input"), ("y", "output")):
        S.schematic_edit("m", "add_port", port=p, direction=d)
    S.layout_place("m", "u1", 0, 0)
    pins = S.layout_instance_pins("m", "u1")["pins"]
    labels = []
    for pin, port in (("A", "a"), ("B", "b"), ("S", "s"), ("Z", "y"), ("VDD", "VDD"), ("VSS", "VSS")):
        x, y = pins[pin]["shapes"][0]["anchor"]
        labels.append({"type": "label", "layer": "metal1", "x": x, "y": y, "text": port})
    ids = [r["id"] for r in S.layout_add_shapes("m", labels)["added"]]
    return S, dict(zip(["a", "b", "s", "y", "VDD", "VSS"], ids))


def test_truth_table_schematic_and_layout_agree(mux):
    S, _ = mux
    r = S.simulate_logic("m")
    assert r["n_steps"] == 8 and r["layout_matches_schematic"] and r["mismatches"] == []
    for row in r["table"]:
        want = row["in"]["b"] if row["in"]["s"] else row["in"]["a"]
        assert row["schematic"]["y"] == row["layout"]["y"] == want
    exp = [{"y": 1}] * 8
    r = S.simulate_logic("m", source="schematic", expected=exp)
    assert not r["matches_expected"] and len(r["expected_mismatches"]) == 4


def test_layout_error_shows_up_in_simulation(mux):
    S, ids = mux
    # swap the a and b labels: the layout now implements y = s ? a : b
    la, lb = S.lay("m").objects[ids["a"]], S.lay("m").objects[ids["b"]]
    S.layout_modify("m", ids["a"], {"text": "b"})
    S.layout_modify("m", ids["b"], {"text": "a"})
    assert la["id"] != lb["id"]
    r = S.simulate_logic("m")
    assert not r["layout_matches_schematic"]
    assert {m["step"] for m in r["mismatches"]} == {k for k, row in enumerate(r["table"])
                                                   if row["in"]["a"] != row["in"]["b"]}


def test_transient_measures_and_netlist(mux):
    S, _ = mux
    r = S.simulate("m", {"a": 0, "b": 1, "s": {"clock": {"period_ns": 2}}}, 4, source="layout",
                   measures={"delay": "trig v(s) val=0.55 rise=1 targ v(y) val=0.55 rise=1"})
    y = r["signals"]["y"]
    assert y["n_edges"] == 4 and y["max_v"] > 1.0 and y["min_v"] < 0.1
    assert 1e-12 < r["measures"]["delay"] < 2e-10
    assert r["avg_supply_power_w"] > 0 and len(r["waveforms"]["time_ns"]) == len(r["waveforms"]["y"]) <= 100
    n = S.spice_netlist("m", "layout", parasitics=False)
    assert n["n_devices"] == 12 and n["unlabelled_ports"] == []
    assert S.spice_netlist("m", "layout")["n_devices"] > 12          # plus one wiring capacitor per net
    assert S.spice_netlist("m", "schematic")["n_devices"] == 12
    r = S.simulate("m", {"a": {"bits": "0101", "period_ns": 1}, "b": 0, "s": {"volts": 0.0}}, 4)
    assert r["signals"]["y"]["n_edges"] == 3


def test_sequential_design_from_layout(pdk, counter_sch, tmp_path):
    S = Session(pdk, tmp_path)
    S._adopt_schematic("c", counter_sch, True)
    S.auto_place("c"), S.add_power_straps("c"), S.auto_route("c")
    vec = [{"rst": 1, "en": 0}] + [{"rst": 0, "en": 1}] * 5 + [{"en": 0}]
    r = S.simulate_logic("c", vectors=vec, clock="clk")
    assert r["layout_matches_schematic"]
    count = [sum(row["layout"][f"q[{i}]"] << i for i in range(4)) for row in r["table"]]
    assert count == [0, 1, 2, 3, 4, 5, 5]
    # cut one routed net: the extracted layout no longer behaves like the schematic
    vias = [o["id"] for o in S.lay("c").objects.values() if o["type"] == "via" and o.get("net") == "en"]
    S.layout_delete("c", vias)
    assert not S.simulate_logic("c", vectors=vec, clock="clk")["layout_matches_schematic"]


def test_errors_are_explained(mux):
    S, _ = mux
    with pytest.raises(ApiError, match="not a port"):
        S.simulate("m", {"nosuch": 1}, 1)
    with pytest.raises(ApiError, match="stimulus"):
        S.simulate("m", {"a": "fast"}, 1)
    cfg = S.pdk.cfg["spice"]
    old = cfg["simulator"]
    cfg["simulator"] = "no-such-simulator"
    try:
        with pytest.raises(ApiError, match="pixi run.*apt install ngspice"):
            S.simulate("m", {"a": 0, "b": 0, "s": 0}, 1)
    finally:
        cfg["simulator"] = old


def test_wire_capacitance_from_layout(mux):
    """A long metal2 wire on the output: the layout netlist carries its capacitance
    (area and edge terms from the technology LEF) and the gate gets slower."""
    S, _ = mux
    x, y = S.layout_instance_pins("m", "u1")["pins"]["Z"]["shapes"][0]["anchor"]
    measures = {"d": "trig v(s) val=0.55 rise=1 targ v(y) val=0.55 rise=1"}
    stim = {"a": 0, "b": 1, "s": {"clock": {"period_ns": 2}}}
    before = S.simulate("m", stim, 4, source="layout", measures=measures)
    length = 60.0
    S.layout_add_shapes("m", [
        {"type": "via", "viadef": "via1_4", "x": x, "y": y},
        {"type": "path", "layer": "metal2", "width": 0.07, "points": [[x, y], [x, y + 3.0], [x + length, y + 3.0]]}])
    assert S.run_lvs("m")["match"]
    after = S.simulate("m", stim, 4, source="layout", measures=measures)
    without = S.simulate("m", stim, 4, source="layout", measures=measures, parasitics=False)
    c_area, c_edge = S.pdk.wire_caps()["metal2"]
    assert (round(c_area, 4), round(c_edge, 4)) == (0.0409, 0.0252)             # fF/um2, fF/um from the LEF
    added = after["wire_capacitance_ff"]["port_nets"]["y"] - before["wire_capacitance_ff"]["port_nets"]["y"]
    wire = (length + 3.0) * 0.07 * c_area + 2 * (length + 3.0) * c_edge          # the path, by hand
    assert abs(added - wire) / wire < 0.03, (added, wire)
    assert after["measures"]["d"] > 1.15 * before["measures"]["d"]             # about 3.4 fF more on the output
    assert abs(without["measures"]["d"] - before["measures"]["d"]) / before["measures"]["d"] < 0.25
    assert without["wire_capacitance_ff"] == {}
    # the schematic knows nothing of wires
    assert S.simulate("m", stim, 4, source="schematic", measures=measures)["wire_capacitance_ff"] == {}
