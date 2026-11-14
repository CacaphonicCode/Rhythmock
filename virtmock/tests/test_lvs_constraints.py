import pytest

from virtmock.drc import run_drc
from virtmock.layout import Layout, LayoutError
from virtmock.lvs import run_lvs
from virtmock.schematic import Schematic


def two_inverters(pdk):
    s = Schematic(pdk, "t")
    s.add_port("a", "input")
    s.add_port("y", "output")
    s.add_instance("u1", "INV_X1", {"A": "a", "ZN": "n1"})
    s.add_instance("u2", "INV_X1", {"A": "n1", "ZN": "y"})
    l = Layout(pdk, "t")
    l.add({"type": "inst", "name": "u1", "master": "INV_X1", "x": 0, "y": 0})
    l.add({"type": "inst", "name": "u2", "master": "INV_X1", "x": 0.38, "y": 0})
    return s, l


def label_all(l):
    for n, x, y in (("a", 0.1, 0.6), ("y", 0.66, 0.6), ("VDD", 0.1, 1.4), ("VSS", 0.1, 0.0)):
        l.add({"type": "label", "layer": "metal1", "x": x, "y": y, "text": n})


def test_open_then_match_then_short(pdk):
    s, l = two_inverters(pdk)
    r = run_lvs(l, s)
    assert not r["match"] and r["summary"]["open"] == 1 and r["summary"]["missing_port_label"] == 4
    l.add({"type": "rect", "layer": "metal1", "bbox": [0.3, 0.56, 0.46, 0.63]})   # u1.ZN -> u2.A
    label_all(l)
    r = run_lvs(l, s)
    assert r["match"] and r["nets_ok"] == r["nets_total"] == 5
    assert run_drc(l)["clean"]
    l.add({"type": "rect", "layer": "metal1", "bbox": [0.1, 0.56, 0.3, 0.63]})    # a shorted to n1
    r = run_lvs(l, s)
    assert [e["nets"] for e in r["errors"] if e["type"] == "short"] == [["a", "n1"]]


def test_connection_through_vias(pdk):
    s, l = two_inverters(pdk)
    label_all(l)
    pad = {"enc1": [0, 0], "enc2": [0.0025, 0.035]}
    l.add({"type": "via", "viadef": "M2_M1", "x": 0.285, "y": 0.855, **pad})       # on u1.ZN
    l.add({"type": "via", "viadef": "M2_M1", "x": 0.475, "y": 0.6125, **pad})      # on u2.A
    assert not run_lvs(l, s)["match"]
    l.add({"type": "path", "layer": "metal2", "width": 0.07, "points": [[0.285, 0.855], [0.285, 1.045]]})
    l.add({"type": "path", "layer": "metal2", "width": 0.07, "points": [[0.475, 0.6125], [0.475, 1.045]]})
    l.add({"type": "via", "viadef": "M3_M2", "x": 0.285, "y": 1.045})
    l.add({"type": "via", "viadef": "M3_M2", "x": 0.475, "y": 1.045})
    l.add({"type": "path", "layer": "metal3", "width": 0.07, "points": [[0.285, 1.045], [0.475, 1.045]]})
    r = run_lvs(l, s)
    assert r["match"], r["errors"]


def test_instance_checks(pdk):
    s, l = two_inverters(pdk)
    l.delete([l.instance("u2")["id"]])
    l.add({"type": "inst", "name": "u2", "master": "BUF_X1", "x": 0.38, "y": 0})
    l.add({"type": "inst", "name": "stray", "master": "INV_X1", "x": 2, "y": 0})
    l.add({"type": "inst", "name": "fill", "master": "FILLCELL_X1", "x": 3, "y": 0})
    r = run_lvs(l, s)
    assert r["summary"]["master_mismatch"] == 1 and r["summary"]["extra_instances"] == 1
    assert r["physical_only_instances"] == 1


def test_short_to_cell_internal_node(pdk):
    s = Schematic(pdk, "t")
    s.add_instance("f", "DFF_X1", {"D": "d", "CK": "ck", "Q": "q", "QN": "qn"})
    l = Layout(pdk, "t")
    o = l.add({"type": "inst", "name": "f", "master": "DFF_X1", "x": 0, "y": 0})
    w = o["bbox"][2]
    l.add({"type": "rect", "layer": "metal2", "bbox": [0, 0.3, w, 1.1]})
    assert "short_to_cell_internal_node" not in run_lvs(l, s)["summary"]        # metal2 alone touches nothing
    l.add({"type": "rect", "layer": "metal1", "bbox": [0, 0.3, w, 1.1]})        # metal1 slab over the cell
    assert run_lvs(l, s)["summary"]["short_to_cell_internal_node"] >= 1


def test_keepout_notify_and_enforce(pdk):
    l = Layout(pdk)
    l.add_constraint("keepout", [1, 1, 2, 2], ["metal2"], "notify", "obstacle A")
    res = l.add({"type": "rect", "layer": "metal2", "bbox": [0, 1.5, 3, 1.6]})
    assert res["constraint_warnings"][0]["constraint"] == "C1"
    r = run_drc(l)
    assert not r["clean"] and r["n_constraint_violations"] == 1
    assert r["constraint_violations"][0]["bbox"] == [1.0, 1.5, 2.0, 1.6]
    assert "constraint_warnings" not in l.add({"type": "rect", "layer": "metal3", "bbox": [0, 1.5, 3, 1.6]})
    l.add_constraint("keepout", [5, 5, 6, 6], "all", "enforce")
    with pytest.raises(LayoutError, match="keep-out"):
        l.add({"type": "inst", "name": "u1", "master": "INV_X1", "x": 5.2, "y": 5.0})
    assert l.instance("u1") is None


def test_locked_region(pdk):
    l = Layout(pdk)
    keep = l.add({"type": "rect", "layer": "metal2", "bbox": [0, 0, 1, 0.1]})["id"]
    far = l.add({"type": "rect", "layer": "metal2", "bbox": [5, 0, 6, 0.1]})["id"]
    l.add_constraint("locked", [0, 0, 2, 2], "all")
    with pytest.raises(LayoutError, match="locked"):
        l.delete([keep])
    with pytest.raises(LayoutError, match="locked"):
        l.modify(keep, bbox=[0, 0, 1, 0.2])
    with pytest.raises(LayoutError, match="locked"):
        l.add({"type": "rect", "layer": "metal3", "bbox": [1, 1, 3, 1.1]})
    with pytest.raises(LayoutError, match="locked"):
        l.modify(far, bbox=[1.5, 0, 6, 0.1])            # moving something into the region
    l.delete([far])                                      # outside: allowed
    assert run_drc(l)["clean"]
    # a change that bypasses the editor (e.g. edited JSON) is still caught by DRC
    l.objects[keep]["bbox"] = [0, 0, 1, 0.3]
    l._touch()
    assert run_drc(l)["n_constraint_violations"] == 1


def test_frozen_constraints(pdk):
    l = Layout(pdk)
    l.add_constraint("keepout", [0, 0, 1, 1])
    l.constraints_frozen = True
    with pytest.raises(LayoutError):
        l.remove_constraint("C1")
    with pytest.raises(LayoutError):
        l.add_constraint("keepout", [2, 2, 3, 3])


def test_undo_and_json_roundtrip(pdk):
    l = Layout(pdk)
    l.add({"type": "rect", "layer": "metal1", "bbox": [0, 0, 1, 0.1]})
    l.add({"type": "rect", "layer": "metal1", "bbox": [0, 1, 1, 1.1]})
    assert l.undo() and len(l.objects) == 1
    l.add_constraint("locked", [0, 0, 1, 1])
    l2 = Layout.from_json(pdk, l.to_json())
    assert l2.objects == l.objects and l2.constraints == l.constraints and run_drc(l2)["clean"]
