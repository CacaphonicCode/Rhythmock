import pytest

from rhythmock.drc import run_drc
from rhythmock.layout import Layout, LayoutError
from rhythmock.lvs import run_lvs
from rhythmock.schematic import Schematic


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
    r = run_drc(l)
    assert r["clean"], (r["summary"], r["violations"][:3])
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
    r = run_drc(l)
    assert r["clean"], (r["summary"], r["violations"][:3])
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


def test_checkpoint_and_json_roundtrip(pdk):
    # (undo/redo of whole designs is the history on disk: tests/test_history.py)
    l = Layout(pdk)
    l.add({"type": "rect", "layer": "metal1", "bbox": [0, 0, 1, 0.1]})
    cp = l.checkpoint()
    l.add({"type": "rect", "layer": "metal1", "bbox": [0, 1, 1, 1.1]})
    l.restore(cp)
    assert len(l.objects) == 1
    l.add_constraint("locked", [0, 0, 1, 1])
    l2 = Layout.from_json(pdk, l.to_json())
    assert l2.objects == l.objects and l2.constraints == l.constraints and run_drc(l2)["clean"]


def test_custom_via(pdk, tmp_path):
    """customViaDefs name a Virtuoso cellview; with its geometry supplied (GDS cell
    or pdk.toml table) the via can be placed, checked and extracted."""
    import shutil
    import klayout.db as kdb
    from rhythmock.lvs import Extracted
    from rhythmock.pdk import Pdk
    shutil.copytree(pdk.dir / "technology", tmp_path / "technology")   # the tech file only: no cells
    shutil.copy(pdk.dir / "pdk.toml", tmp_path / "pdk.toml")
    tf = (tmp_path / "technology" / "FreePDK45.tf").read_text()
    k = tf.index("viaDefs(") + len("viaDefs(")
    tf = tf[:k] + '''
 customViaDefs(
  ( BIG12  "techlib" "big12_cell" "layout" "metal1" "metal2" 1.0 )
  ( TAB23  "techlib" "tab23_cell" "layout" "metal2" "metal3" 1.0 )
  ( GHOST  "techlib" "ghost_cell" "layout" "metal3" "metal4" 1.0 )
 )''' + tf[k:]
    (tmp_path / "technology" / "FreePDK45.tf").write_text(tf)
    lay = kdb.Layout()
    lay.dbu = 0.0005
    c = lay.create_cell("big12_cell")                    # 2 x 1 cuts with generous metal (units of 0.5 nm)
    for (l, dt), box in (((11, 0), (-300, -140, 300, 140)), ((13, 0), (-300, -140, 300, 140)),
                         ((12, 0), (-210, -65, -80, 65)), ((12, 0), (80, -65, 210, 65))):
        c.shapes(lay.layer(l, dt)).insert(kdb.Box(*box))
    lay.write(str(tmp_path / "vias.gds"))
    toml = "\n".join(l for l in (tmp_path / "pdk.toml").read_text().splitlines()
                     if not l.startswith(("liberty", "lef", "cdl", "display", "gds")))
    toml = toml.replace("[tech]", '[files]\ngds = ["vias.gds"]\n\n[tech]', 1)
    toml = toml.split("[spice]")[0].split("[[drc.decks]]")[0]
    toml += '''
[custom_vias.TAB23]
shapes = [["metal2", [-0.07, -0.07, 0.07, 0.07]], ["via2", [-0.035, -0.035, 0.035, 0.035]],
          ["metal3", [-0.07, -0.07, 0.07, 0.07]]]
'''
    (tmp_path / "pdk.toml").write_text(toml)
    p = Pdk(tmp_path)
    assert {"BIG12", "TAB23", "GHOST", "M2_M1_via"} <= set(p.tech.custom_via_defs)
    l = Layout(p)
    l.add({"type": "via", "viadef": "BIG12", "x": 1.0, "y": 1.0, "orient": "R90"})
    l.add({"type": "via", "viadef": "TAB23", "x": 1.0, "y": 1.0})
    regs = l.regions()
    assert regs["via1"].count() == 2 and regs["metal1"].bbox() == kdb.Box(1860, 1700, 2140, 2300)   # rotated, dbu 0.5 nm
    r = run_drc(l)
    assert r["clean"], (r["summary"], r["violations"][:3])
    ex = Extracted(l)                                    # metal1 -> metal3 through both custom vias
    assert ex.probe("metal1", 2000, 2000) == ex.probe("metal3", 2000, 2000) is not None
    with pytest.raises(LayoutError, match="Stream that cell out"):
        l.add({"type": "via", "viadef": "GHOST", "x": 0, "y": 0})
    with pytest.raises(LayoutError, match="does not apply"):
        l.add({"type": "via", "viadef": "BIG12", "x": 0, "y": 0, "rows": 2})
    from rhythmock.api import Session
    defs = Session(p, tmp_path / "ws").pdk_via_defs()
    info = {v["name"]: v for v in defs["fixed_via_defs"]}          # the placeable ones, with their shapes
    assert set(info["BIG12"]["shapes"]) >= {"metal1", "metal2"} and "TAB23" in info and "GHOST" not in info
    assert "GHOST" in defs["not_placeable"]["names"]


def test_lef_vias_of_the_open_kit(pdk):
    """The 27 fixed vias of the Nangate technology LEF are placeable. The tech file's own 14
    customViaDefs point at Virtuoso cells that are not part of the open files: not placeable."""
    fixed = pdk.fixed_vias()
    assert fixed["via1_4"] == {"source": "LEF VIA", "placeable": True}
    assert sum(v["source"] == "LEF VIA" and v["placeable"] for v in fixed.values()) == 27
    custom = {n: v for n, v in fixed.items() if v["source"] == "customViaDefs"}
    assert len(custom) == 14 and not any(v["placeable"] for v in custom.values())
    l = Layout(pdk)
    l.add({"type": "via", "viadef": "via1_4", "x": 1, "y": 1})          # metal1/metal2 enclose by 35 nm on two sides
    l.add({"type": "via", "viadef": "via2_0", "x": 3, "y": 1})
    r = run_drc(l)                                                       # tech-file rules and the deck
    assert r["clean"], r["summary"]
    assert l.regions()["metal1"].bbox().height() == 280 and l.regions()["via2"].count() == 1
    with pytest.raises(LayoutError, match="NCSU_TechLib_FreePDK45/M3_M2_via/via"):
        l.add({"type": "via", "viadef": "M3_M2_via", "x": 5, "y": 1})


def test_keepin_regions_together_make_the_allowed_area(pdk):
    """keepin is the whitelist counterpart of keepout: geometry on its layers must stay inside
    the union of the keep-in regions (an L made of two rectangles here)."""
    l = Layout(pdk)
    l.add_constraint("keepin", [0, 0, 4, 1], "all")
    l.add_constraint("keepin", [0, 1, 1, 4], "all")               # touching: one L-shaped area
    inside = l.add({"type": "rect", "layer": "metal2", "bbox": [0.2, 0.2, 3.8, 0.4]})
    assert "constraint_warnings" not in inside
    across = l.add({"type": "rect", "layer": "metal2", "bbox": [0.5, 0.5, 0.7, 3.5]})   # runs up the L's stem
    assert "constraint_warnings" not in across, "crossing from one region into the other stays inside"
    out = l.add({"type": "rect", "layer": "metal3", "bbox": [2, 0.5, 2.2, 2.0]})       # leaves the L
    w = out["constraint_warnings"][0]
    assert w["kind"] == "keepin" and w["constraint"] == "C1,C2"
    r = run_drc(l)
    assert not r["clean"] and r["n_constraint_violations"] == 1
    v = r["constraint_violations"][0]
    assert v["rule"] == "KEEPIN(C1,C2)" and v["bbox"] == [2.0, 1.0, 2.2, 2.0]   # only the part outside


def test_keepin_on_some_layers_and_enforced(pdk):
    l = Layout(pdk)
    l.add_constraint("keepin", [0, 0, 2, 2], ["metal3"], "enforce")
    assert "constraint_warnings" not in l.add({"type": "rect", "layer": "metal2", "bbox": [5, 5, 6, 5.1]})
    with pytest.raises(LayoutError, match="keep-in"):
        l.add({"type": "rect", "layer": "metal3", "bbox": [1, 1, 3, 1.1]})
    assert run_drc(l)["clean"]
    with pytest.raises(LayoutError, match="keepin"):
        l.add_constraint("keep-in", [0, 0, 1, 1])
