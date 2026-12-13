"""End-to-end: Verilog -> schematic -> placed and routed layout -> DRC / LVS / GDS."""
from pathlib import Path

import klayout.db as kdb

from rhythmock.api import ApiError, Session

ROOT = Path(__file__).resolve().parents[1]


def test_synthesis_result(counter_sch, pdk):
    s = counter_sch.summary()
    assert s["cell_counts"]["DFF_X1"] == 4
    assert set(s["ports"]) == {"clk", "rst", "en", "q[0]", "q[1]", "q[2]", "q[3]", "tc"}
    assert all(i["conns"]["VDD"] == "VDD" and i["conns"]["VSS"] == "VSS" for i in counter_sch.instances.values())
    sp = counter_sch.to_spice(transistor_level=True)
    assert sp.count("PMOS_VTL") == sp.count("NMOS_VTL") == counter_sch.transistor_count() // 2
    assert "module counter4" in counter_sch.to_verilog() and counter_sch.to_svg().startswith("<svg")


def test_automatic_flow(pdk, counter_sch, tmp_path):
    S = Session(pdk, tmp_path)
    S._sch["c"] = counter_sch
    S.auto_place("c")
    S.add_power_straps("c")
    r = S.auto_route("c")
    assert r["failed"] == []
    assert S.run_drc("c")["clean"]
    assert S.run_lvs("c")["match"]
    st = S.design_status("c")
    assert st["done"] and st["unplaced_instances"] == []
    gds = S.export_gds("c")["path"]
    lay = kdb.Layout()
    lay.read(gds)
    assert lay.top_cell().name == "c" and lay.cells() > 5
    assert Path(S.render("c", show_drc=True)).stat().st_size > 1000
    # reload from disk in a fresh session
    S2 = Session(pdk, tmp_path)
    assert S2.design_status("c")["done"]


def test_flow_with_obstacles(pdk, counter_sch, tmp_path):
    preset = [{"kind": "keepout", "layers": "all", "x": [2.0, 3.5], "y": [2.0, 5.0]},
              {"kind": "keepout", "layers": ["metal3"], "bbox": [0, 6, 8, 7]}]
    S = Session(pdk, tmp_path, preset_constraints=preset, freeze_constraints=True)
    S._sch["c"] = counter_sch
    S.auto_place("c")
    S.add_power_straps("c")
    assert S.auto_route("c")["failed"] == []
    d = S.run_drc("c")
    assert d["clean"] and d["n_constraint_violations"] == 0
    assert S.run_lvs("c")["match"]
    try:
        S.constraint_remove("c", "C1")
        assert False, "frozen constraints must not be removable"
    except ApiError:
        pass
    # violating the obstacle on purpose is reported
    S.layout_add_shapes("c", [{"type": "rect", "layer": "metal3", "bbox": [1, 6.2, 2, 6.3]}])
    assert S.run_drc("c")["n_constraint_violations"] == 1


def test_manual_agent_style_layout(pdk, tmp_path):
    """What an agent does through the MCP tools, without the auto helpers."""
    S = Session(pdk, tmp_path, allow_auto=False)
    S.schematic_new("m")
    S.schematic_edit("m", "add_instance", instance="u1", master="NAND2_X1", connections={"A1": "a", "A2": "b", "ZN": "n"})
    S.schematic_edit("m", "add_instance", instance="u2", master="INV_X1", connections={"A": "n", "ZN": "y"})
    for p, d in (("a", "input"), ("b", "input"), ("y", "output")):
        S.schematic_edit("m", "add_port", port=p, direction=d)
    S.layout_place("m", "u1", 0, 0)
    S.layout_place("m", "u2", 0.57, 0)
    try:
        S.auto_route("m")
        assert False
    except ApiError:
        pass
    zn = S.layout_instance_pins("m", "u1")["pins"]["ZN"]
    a = S.layout_instance_pins("m", "u2")["pins"]["A"]
    assert zn["net"] == a["net"] == "n"
    net = S.layout_net("m", "n")
    assert net["status"] == "incomplete" and len(net["terminals"]) == 2
    # u1.ZN has a vertical stem at x 0.25..0.32; u2.A sits at x 0.63..0.735, y 0.525..0.7.
    # Another pin lies between them on metal1, so hop over it on metal2.
    assert zn["shapes"][0]["bbox"] == [0.25, 0.15, 0.5, 1.25] and a["shapes"][0]["bbox"] == [0.63, 0.525, 0.735, 0.7]
    pad = {"enc1": [0, 0], "enc2": [0.0025, 0.035], "net": "n"}
    res = S.layout_add_shapes("m", [
        {"type": "via", "viadef": "M2_M1", "x": 0.285, "y": 0.855, **pad},
        {"type": "via", "viadef": "M2_M1", "x": 0.6825, "y": 0.6125, **pad},
        {"type": "path", "layer": "metal2", "width": 0.07, "net": "n",
         "points": [[0.285, 0.855], [0.285, 1.0], [0.6825, 1.0], [0.6825, 0.6125]]}])
    assert len(res["added"]) == 3
    assert S.layout_net("m", "n")["status"] == "connected"
    labels = []
    for inst, pin, port in (("u1", "A1", "a"), ("u1", "A2", "b"), ("u2", "ZN", "y"), ("u1", "VDD", "VDD"), ("u1", "VSS", "VSS")):
        x, y = S.layout_instance_pins("m", inst)["pins"][pin]["shapes"][0]["anchor"]
        labels.append({"type": "label", "layer": "metal1", "x": x, "y": y, "text": port})
    S.layout_add_shapes("m", labels)
    st = S.design_status("m")
    assert st["lvs"]["match"], S.run_lvs("m")["errors"]
    assert st["drc"]["clean"], S.run_drc("m")["violations"]
    assert st["done"]
    assert S.layout_query("m", type="label")["n_matching"] == 5


def test_flow_inside_a_keepin_shape(pdk, counter_sch, tmp_path):
    """The helpers keep to a keep-in area: a stepped shape away from the origin, with a
    keep-out inside it. auto_place fills the whole shape (the narrow lower step too), with
    filler-only columns where add_power_straps puts its straps; auto_route treats the outside
    as blocked."""
    preset = [{"kind": "keepin", "layers": "all", "bbox": [20, 30, 50, 50]},
              {"kind": "keepin", "layers": "all", "bbox": [26, 24, 44, 30]},
              {"kind": "keepout", "layers": "all", "bbox": [33, 44, 37, 50]}]
    S = Session(pdk, tmp_path, preset_constraints=preset, freeze_constraints=True)
    S._sch["c"] = counter_sch
    p = S.auto_place("c")
    assert p["inside_keepin"]
    x0, y0, x1, y1 = p["core_bbox"]
    assert 20 < x0 and x1 < 50 and 24 < y0 and y1 < 50
    low = [o for o in S.lay("c").instances() if o["y"] < 30 and not o["name"].startswith("FILL")]
    assert low, "the lower step of the shape holds cells too"
    assert S.add_power_straps("c")["inside_keepin"]
    assert S.auto_route("c")["failed"] == []
    d = S.run_drc("c")
    assert d["clean"] and d["n_constraint_violations"] == 0, (d["violations"][:3], d["constraint_violations"][:3])
    assert S.run_lvs("c")["match"]
    assert S.design_status("c")["done"]
    bx0, by0, bx1, by1 = S.lay("c").bbox()
    assert 20 <= bx0 and bx1 <= 50 and 24 <= by0 and by1 <= 50


def test_a_keepin_area_too_small_says_so(pdk, counter_sch, tmp_path):
    S = Session(pdk, tmp_path, preset_constraints=[{"kind": "keepin", "layers": "all", "bbox": [0, 0, 6, 6]}])
    S._sch["c"] = counter_sch
    try:
        S.auto_place("c")
        assert False, "the counter does not fit in 6 x 6 um with room for the straps"
    except ApiError as e:
        assert "keep-in area" in str(e)
