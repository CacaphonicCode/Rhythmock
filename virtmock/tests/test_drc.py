"""Each supported rule type is exercised with one deliberate violation."""
from virtmock.drc import run_drc
from virtmock.layout import Layout


def rect(layer, *bbox):
    return {"type": "rect", "layer": layer, "bbox": list(bbox)}


def rules(layout):
    return run_drc(layout)["summary"]


def test_clean_shapes(minipdk):
    l = Layout(minipdk)
    l.add(rect("M1", 0, 0, 1, 0.2))
    l.add(rect("M1", 0, 0.3, 1, 0.5))
    r = run_drc(l)
    assert r["clean"] and r["summary"] == {}
    assert r["unsupported_rules"] == ["minNumCut(V1)"]      # reported, never silently skipped


def test_width_spacing_area(minipdk):
    l = Layout(minipdk)
    l.add(rect("M1", 0, 0, 1, 0.09))                 # width 0.09 < 0.1
    l.add(rect("M1", 0, 0.15, 1, 0.35))              # 0.06 from the first
    l.add(rect("M1", 5, 5, 5.2, 5.2))                # area 0.04 < 0.05
    s = rules(l)
    assert s["minWidth(M1)"] == 1 and s["minSpacing(M1)"] >= 1 and s["minArea(M1)"] == 1


def test_notch_uses_min_spacing(minipdk):
    l = Layout(minipdk)
    l.add({"type": "polygon", "layer": "M2",
           "points": [[0, 0], [1, 0], [1, 1], [0.55, 1], [0.55, 0.5], [0.45, 0.5], [0.45, 1], [0, 1]]})
    assert "minSpacing(M2)" not in rules(l)           # 0.1 notch is legal
    l2 = Layout(minipdk)
    l2.add({"type": "polygon", "layer": "M2",
            "points": [[0, 0], [1, 0], [1, 1], [0.54, 1], [0.54, 0.5], [0.45, 0.5], [0.45, 1], [0, 1]]})
    assert rules(l2)["minSpacing(M2)"] == 1


def test_max_width_and_hole(minipdk):
    l = Layout(minipdk)
    l.add(rect("M2", 0, 0, 3, 3))
    assert rules(l) == {"maxWidth(M2)": 1}
    l = Layout(minipdk)                               # ring with a 0.3 x 0.3 hole (0.09 < 0.2)
    for b in ((0, 0, 1, 0.35), (0, 0.65, 1, 1), (0, 0, 0.35, 1), (0.65, 0, 1, 1)):
        l.add(rect("M2", *b))
    assert rules(l) == {"minEnclosedArea(M2)": 1}


def test_two_layer_rules(minipdk):
    l = Layout(minipdk)
    l.add(rect("OD", 0, 0, 1, 0.5))
    l.add(rect("PO", 1.03, 0, 1.13, 0.5))             # 0.03 from OD (< 0.05)
    l.add(rect("PO", 0.4, -0.05, 0.5, 0.6))           # gate, end-caps 0.05 / 0.1 (need 0.1)
    s = rules(l)
    assert s["minSpacing(OD,PO)"] == 1 and s["minExtension(PO,OD)"] == 1


def test_enclosure(minipdk):
    l = Layout(minipdk)
    l.add(rect("M1", 0, 0, 1, 1))
    l.add(rect("V1", 0.01, 0.4, 0.11, 0.5))           # 0.01 from the M1 edge (< 0.02)
    l.add(rect("V1", 0.95, 0.4, 1.05, 0.5))           # sticks out of M1
    l.add(rect("V1", 0.5, 0.4, 0.6, 0.5))             # fine
    l.add(rect("V1", 3, 3, 3.1, 3.1))                 # not on M1 at all: no enclosure rule applies
    assert rules(l)["minEnclosure(M1,V1)"] == 2


def test_width_dependent_spacing_table(minipdk):
    l = Layout(minipdk)
    l.add(rect("M1", 0, 0, 2, 0.6))                   # wide (>= 0.5): needs 0.3
    l.add(rect("M1", 0, 0.8, 2, 0.95))                # 0.2 away: ok for narrow, not for wide
    s = rules(l)
    assert s.get("minSpacing(M1)", 0) >= 1
    v = [x for x in run_drc(l)["violations"] if x["rule"] == "minSpacing(M1)"][0]
    assert v["required"] == "table" and abs(v["measured"] - 0.2) < 1e-6


def test_offgrid(minipdk):
    l = Layout(minipdk)
    l.add(rect("M1", 0, 0, 1.005, 0.3))               # grid is 0.01
    assert rules(l) == {"OFFGRID": 1}


def test_other_group_not_checked_unless_selected(minipdk):
    l = Layout(minipdk)
    l.add(rect("M1", 0, 0, 1, 0.3))
    assert run_drc(l)["clean"]
    minipdk.drc_groups = ["foundry", "other"]
    try:
        assert rules(l)["minWidth(M1)"] >= 1
    finally:
        minipdk.drc_groups = ["foundry"]


def test_via_object_and_freepdk_rules(pdk):
    l = Layout(pdk)
    l.add({"type": "via", "viadef": "M2_M1", "x": 1, "y": 1})
    # the tech file's own M2_M1 definition makes a 0.065 wide metal2 pad: narrower than minWidth(metal2)
    assert rules(l) == {"minWidth(metal2)": 1}
    l.modify("V1", enc2=[0.0025, 0.035])
    assert run_drc(l)["clean"]


def test_library_cell_violations_are_separated(pdk):
    l = Layout(pdk)
    l.add({"type": "inst", "name": "u1", "master": "NAND2_X1", "x": 0, "y": 0})
    r = run_drc(l)
    assert r["clean"] and r["library_internal"]["count"] > 0
    l.add({"type": "rect", "layer": "metal1", "bbox": [0.0, 0.5, 0.03, 0.9]})   # too narrow, too close
    r = run_drc(l)
    assert not r["clean"] and "minWidth(metal1)" in r["summary"]


def test_rule_swap_changes_result(pdk, tmp_path):
    """Swapping the tech file (here: an edited copy) changes what DRC enforces."""
    import shutil
    from virtmock.pdk import Pdk
    src = pdk.dir
    for f in src.iterdir():
        if f.is_file() and f.suffix in (".tf", ".map", ".toml"):
            shutil.copy(f, tmp_path / f.name)
    tf = (tmp_path / "FreePDK45.tf").read_text().replace('( minWidth                   "metal2"\t0.070 )',
                                                         '( minWidth                   "metal2"\t0.200 )')
    (tmp_path / "FreePDK45.tf").write_text(tf)
    toml = (tmp_path / "pdk.toml").read_text()
    for key in ("liberty", "lef", "gds", "cdl", "display"):
        toml = "\n".join(l for l in toml.splitlines() if not l.startswith(key))
    (tmp_path / "pdk.toml").write_text(toml)
    other = Pdk(tmp_path)
    shape = rect("metal2", 0, 0, 0.1, 1)
    a, b = Layout(pdk), Layout(other)
    a.add(shape), b.add(shape)
    assert run_drc(a)["clean"] and rules(b) == {"minWidth(metal2)": 1}
