"""Each supported rule type is exercised with one deliberate violation."""
from rhythmock.drc import run_drc
from rhythmock.layout import Layout


def rect(layer, *bbox):
    return {"type": "rect", "layer": layer, "bbox": list(bbox)}


def rules(layout):
    """Summary of the tech-file rules only (decks: test_crosscheck_deck.py). The tests here look at
    one rule kind at a time and often draw a cut with only one of its two metals, so the general
    'cut must be covered' check (tests/test_agent_feedback.py) is left out of this summary."""
    return {k: v for k, v in run_drc(layout, decks=False)["summary"].items() if not k.startswith("cutNotCovered")}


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
    from rhythmock.pdk import Pdk
    shutil.copytree(pdk.dir / "technology", tmp_path / "technology")   # the tech file only: no cells
    shutil.copy(pdk.dir / "pdk.toml", tmp_path / "pdk.toml")
    tf = (tmp_path / "technology" / "FreePDK45.tf").read_text().replace('( minWidth                   "metal2"\t0.070 )',
                                                         '( minWidth                   "metal2"\t0.200 )')
    (tmp_path / "technology" / "FreePDK45.tf").write_text(tf)
    toml = (tmp_path / "pdk.toml").read_text()
    for key in ("liberty", "lef", "gds", "cdl", "display"):
        toml = "\n".join(l for l in toml.splitlines() if not l.startswith(key))
    (tmp_path / "pdk.toml").write_text(toml)
    other = Pdk(tmp_path)
    shape = rect("metal2", 0, 0, 0.1, 1)
    a, b = Layout(pdk), Layout(other)
    a.add(shape), b.add(shape)
    assert run_drc(a)["clean"] and rules(b) == {"minWidth(metal2)": 1}


# ---------------------------------------------------------------- constraint kinds added for commercial kits
import contextlib


@contextlib.contextmanager
def groups(pdk, names):
    old = pdk.drc_groups
    pdk.drc_groups = names
    try:
        yield
    finally:
        pdk.drc_groups = old


def test_min_extension_distance(minipdk):
    with groups(minipdk, ["g_ext"]):
        l = Layout(minipdk)
        l.add(rect("M2", 0, 0, 1, 1))
        l.add(rect("V1", 0.03, 0.4, 0.13, 0.5))           # exactly 0.03: fine
        assert rules(l) == {}
        l.add(rect("V1", 0.5, 0.01, 0.6, 0.11))           # 0.01 from the bottom edge
        l.add(rect("V1", 0.95, 0.7, 1.05, 0.8))           # cut sticks out of the metal
        assert rules(l) == {"minExtensionDistance(M2,V1)": 2}


def test_min_extension_direction_and_coincident(minipdk):
    with groups(minipdk, ["g_ext"]):
        l = Layout(minipdk)
        l.add(rect("OD", 0, 0, 1, 0.5))
        l.add(rect("PO", 0.4, -0.1, 0.5, 0.6))            # vertical end-caps 0.1: fine
        assert rules(l) == {}
        l.add(rect("PO", 0.7, -0.05, 0.8, 0.6))           # bottom end-cap only 0.05
        l.add(rect("PO", -0.02, 0.2, 1.02, 0.3))          # horizontal gate: 'vertical ignores its 0.02 side caps
        v = run_drc(l)["violations"]
        assert [x["rule"] for x in v] == ["minExtensionDistance(PO,OD)"] and v[0]["ref"] == "PO.EX.1"
        l = Layout(minipdk)
        l.add(rect("M1", 0, 0, 1, 0.3))
        l.add(rect("CO", 0.0, 0.1, 0.1, 0.2))             # edge coincident with the metal edge: allowed
        l.add(rect("CO", 0.5, 0.1, 0.6, 0.2))
        assert rules(l) == {}
        l.add(rect("CO", 0.89, 0.1, 0.99, 0.2))           # 0.01 from the edge: neither coincident nor >= 0.02
        assert rules(l) == {"minExtensionDistance(M1,CO)": 1}


def test_min_opp_extension(minipdk):
    with groups(minipdk, ["g_ext"]):
        l = Layout(minipdk)
        l.add(rect("M1", 0, 0, 2, 0.1))                   # horizontal wire as wide as the cut
        l.add(rect("V1", 0.05, 0, 0.15, 0.1))             # 0 above/below, 0.05 at the line end: fine
        l.add(rect("M1", 3, 0, 3.1, 2))                   # vertical wire, the other orientation
        l.add(rect("V1", 3, 0.05, 3.1, 0.15))
        assert rules(l) == {}
        l.add(rect("V1", 1.96, 0, 2.06, 0.1))             # pokes out of the line end
        l.add(rect("M1", 5, 0, 5.14, 0.14))               # 0.02 all round: no side pair reaches 0.05
        l.add(rect("V1", 5.02, 0.02, 5.12, 0.12))
        assert rules(l) == {"minOppExtension(M1,V1)": 2}


def test_via_spacing_num_cuts(minipdk):
    def cuts(n, pitch):
        l = Layout(minipdk)
        for i in range(n):
            l.add(rect("V1", i * pitch, 0, i * pitch + 0.1, 0.1))
        return l
    with groups(minipdk, ["g_via"]):
        r = run_drc(cuts(2, 0.25))                        # a pair 0.15 apart: only minSpacing applies
        assert r["clean"] and r["unsupported_rules"] == ["viaSpacing(CO) [parameters: cutClass]"]
        l = Layout(minipdk)                               # 2 x 2 array, 0.15 apart: each cut has 3 neighbours
        for x in (0, 0.25):
            for y in (0, 0.25):
                l.add(rect("V1", x, y, x + 0.1, y + 0.1))
        s = rules(l)
        assert s == {"viaSpacing(V1)": 4}                 # the four orthogonal pairs (diagonals are 0.212 apart)
        l = Layout(minipdk)                               # same array at 0.2 spacing: fine
        for x in (0, 0.3):
            for y in (0, 0.3):
                l.add(rect("V1", x, y, x + 0.1, y + 0.1))
        assert run_drc(l)["clean"]


def test_layer_purpose_rules(minipdk):
    hv = lambda *b: {"type": "rect", "layer": "M1", "purpose": "hv", "bbox": list(b)}
    with groups(minipdk, ["g_lpp"]):
        l = Layout(minipdk)
        l.add(rect("M1", 0, 0, 1, 0.2))                   # drawing: the hv width rule (0.4) does not apply to it
        l.add(hv(0, 0.5, 1, 0.9))                         # 0.3 from the drawing shape
        assert run_drc(l)["clean"]
        l.add(hv(2, 0, 3, 0.3))                           # hv shape narrower than 0.4
        l.add(hv(0, -0.55, 1, -0.15))                     # 0.15 below the drawing shape (< 0.2)
        assert rules(l) == {"minWidth(M1:hv)": 1, "minSameNetSpacing(M1:drawing,M1:hv)": 1}
        l = Layout(minipdk)                               # U shape on hv with a 0.2 notch (< 0.3)
        l.add(hv(0, 0, 1.0, 0.4)), l.add(hv(0, 0, 0.4, 1.2)), l.add(hv(0.6, 0, 1.0, 1.2))
        assert rules(l) == {"minSameNetSpacing(M1:hv)": 1}


def test_stub_influence_spacing(minipdk):
    with groups(minipdk, ["g_stub"]):
        l = Layout(minipdk)
        l.add(rect("M2", 0, 0, 1, 1))                     # wide shape
        l.add(rect("M2", 1, 0.45, 3, 0.55))               # stub leaving it to the right
        l.add(rect("M2", 2.0, 0.75, 2.5, 0.85))           # 0.2 above the stub, far from the wide shape: fine
        assert run_drc(l)["clean"]
        l.add(rect("M2", 1.1, 0.75, 1.3, 0.85))           # 0.2 above the stub within 0.4 of the wide shape
        r = run_drc(l)
        assert r["summary"] == {"minStubInfluenceSpacing(M2)": 1}
        assert abs(r["violations"][0]["measured"] - 0.2) < 1e-6


def test_group_precedence_and_operators(minipdk):
    l = Layout(minipdk)
    l.add(rect("M1", 0, 0, 2, 0.3))
    with groups(minipdk, ["g_prec"]):
        r = run_drc(l)
        assert r["clean"] and len(r["shadowed_rules"]) == 1 and "minWidth(M1) = 0.5" in r["shadowed_rules"][0]
    with groups(minipdk, ["g_and"]):
        assert rules(l) == {"minWidth(M1)": 1}            # both members apply: 0.3 < 0.5
    with groups(minipdk, ["g_or"]):
        assert run_drc(l)["unsupported_rules"] == ["minWidth(M1) [or-group]"]


def test_antenna(minipdk):
    def build(m1_len, m2_len=0.0, diode=False):
        l = Layout(minipdk)
        l.add(rect("OD", 0, 0, 0.5, 0.2))
        l.add(rect("PO", 0.2, -0.1, 0.3, 0.5))            # gate 0.1 x 0.2 = 0.02 um2
        l.add(rect("CO", 0.2, 0.38, 0.3, 0.48))
        l.add(rect("M1", 0.15, 0.35, 0.35, 0.35 + m1_len))
        if m2_len:
            l.add(rect("V1", 0.2, 0.4, 0.3, 0.5))
            l.add(rect("M2", 0.15, 0.35, 0.35, 0.35 + m2_len))
        if diode:
            l.add(rect("OD", 1, 1, 2, 2))                 # 1 um2 of diffusion on the same net
            l.add(rect("CO", 1.4, 1.4, 1.5, 1.5))
            l.add(rect("M1", 0.15, 1.35, 1.6, 1.55))
        return l
    with groups(minipdk, ["g_ant"]):
        assert run_drc(build(4.0))["clean"]               # ratio 0.8 / 0.02 = 40
        r = run_drc(build(6.0))                           # ratio 60 > 50
        assert r["summary"] == {"antennaModel(default)": 1} and r["violations"][0]["measured"] == 60.0
        assert run_drc(build(6.0, diode=True))["clean"]   # with 1 um2 of diffusion the limit is 200
        r = run_drc(build(4.0, m2_len=4.5))               # poly 3 + metal1 40 + metal2 45 = 88 > 80 cumulative
        assert r["summary"] == {"antennaModel(default)": 1} and r["violations"][0]["measured"] == 88.0
