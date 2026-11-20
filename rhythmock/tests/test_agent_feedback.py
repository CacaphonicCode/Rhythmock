"""Things the first real agent run (Sonnet on task 1, 2026-11-15) stumbled over.

Each test pins the fix for one finding (F1..F7 in HANDOFF.md, section
"Agent runs"). They are about what an agent is *told*, not about new checks.
"""
import json

import pytest

from rhythmock import tasks
from rhythmock.deck import klayout_app
from rhythmock.api import ApiError, Session
from rhythmock.jsonfmt import compact
from rhythmock.tools import build_tools, check_arguments, usage


@pytest.fixture()
def S(tmp_path):
    s = Session("pdks/freepdk45", tmp_path / "ws")
    tasks.setup(s, "t1_connect_two_cells", "d")
    return s


def test_f1_argument_names_are_checked_with_a_usable_message(S):
    tools = {f.__name__: f for f in build_tools(S)}
    msg = check_arguments(tools["schematic_get"], {"part": "all"})
    assert "missing required argument 'design'" in msg and "schematic_get(design: str, part: str = 'summary')" in msg
    assert "list_designs" in msg                                  # says where design names come from
    msg = check_arguments(tools["run_drc"], {"design": "d", "layers": "metal1"})
    assert "unknown argument 'layers'" in msg and "bbox" in msg   # a misspelt option is not ignored
    assert check_arguments(tools["run_drc"], {"design": "d", "limit": 5}) is None
    assert usage(tools["pdk_info"]) == "pdk_info()"


def test_f1_unknown_design_is_an_error_not_an_empty_clean_layout(S):
    with pytest.raises(ApiError, match="unknown design 'dd'.*Existing designs: \\['d'\\]"):
        S.run_drc("dd")
    with pytest.raises(ApiError, match="unknown design"):
        S.design_status("typo")
    S.layout_add_shapes("fresh", [{"type": "rect", "layer": "metal1", "bbox": [0, 0, 1, 1]}])   # drawing creates
    assert S.run_drc("fresh")["clean"]


def test_f2_compact_json_and_short_rule_list(S):
    obj = {"bbox": [0.0, 0.0, 1.0, 1.0], "rows": [{"id": "minWidth(metal1)", "value": 0.065}] * 40}
    text = compact(obj)
    assert json.loads(text) == obj
    assert '"bbox": [0.0, 0.0, 1.0, 1.0]' in text                 # a box stays on one line
    assert text.count("\n") < 50                                  # one line per rule, not one per value
    r = S.pdk_rules()
    assert set(r["rules"][0]) <= {"id", "value", "purposes", "params"} and "semantics" not in r
    assert len(compact(r)) < 8000                                 # was 24 kB and got cut off in the agent's view
    m2 = S.pdk_rules("metal2")
    assert {"id": "minWidth(metal2)", "value": 0.07} in m2["rules"] and m2["n"] < 10
    assert "semantics" in S.pdk_rules(detail=True) and "group" in S.pdk_rules(detail=True)["rules"][0]
    with pytest.raises(ApiError, match="unknown layer 'metl2'"):
        S.pdk_rules("metl2")


def test_f3_f4_via_listing_puts_usable_vias_first_and_flags_narrow_pads(S):
    v = S.pdk_via_defs()
    assert list(v)[:3] == ["note", "via_defs", "fixed_via_defs"]
    assert all("shapes" in f for f in v["fixed_via_defs"]) and len(v["fixed_via_defs"]) == 27
    assert "M2_M1_via" in v["not_placeable"]["names"] and "why" in v["not_placeable"]
    m21 = next(d for d in v["via_defs"] if d["name"] == "M2_M1")
    assert m21["pads"] == {"metal1": [0.065, 0.135], "metal2": [0.065, 0.135]}
    assert "below minWidth(metal2) = 0.07" in m21["hint"] and "enc2=[0.0025, 0.035]" in m21["hint"]
    assert "metal1 pad" not in m21["hint"]                        # 0.065 is the metal1 minimum: fine
    assert "hint" not in next(f for f in v["fixed_via_defs"] if f["name"] == "via1_4")   # 0.07 wide pads


def test_f4_adding_a_via_reports_pads_and_a_hint(S):
    r = S.layout_add_shapes("d", [{"type": "via", "viadef": "M2_M1", "x": 0.465, "y": 0.3}])
    assert r["added"][0]["pads"]["metal2"] == [0.4325, 0.2325, 0.4975, 0.3675]
    assert len(r["hints"]) == 1 and "minWidth(metal2) = 0.07" in r["hints"][0]
    S.layout_undo("d")
    r = S.layout_add_shapes("d", [{"type": "via", "viadef": "M2_M1", "x": 0.465, "y": 0.3, "enc2": [0.0025, 0.035]}])
    assert "hints" not in r                                       # the enclosure from the hint silences it


# the rule deck is run by the KLayout application, as in test_crosscheck_deck.py
@pytest.mark.skipif(not klayout_app()["works"], reason=str(klayout_app()["reason"]))
def test_f4_the_suggested_enclosure_is_clean_for_tech_file_and_deck(S):
    r = S.layout_add_shapes("d", [{"type": "via", "viadef": "M2_M1", "x": 0.465, "y": 0.3}])
    assert len(r["hints"]) == 1
    d = S.run_drc("d")
    assert d["summary"].get("minWidth(metal2)") and d["n_by_source"] == {"techfile": d["n_violations"] - d["decks"][0]["n_violations"],
                                                                        "deck": d["decks"][0]["n_violations"]}
    assert "two independent checks" in d["note"]                  # F5: the double count is explained
    S.layout_undo("d")
    r = S.layout_add_shapes("d", [{"type": "via", "viadef": "M2_M1", "x": 0.465, "y": 0.3, "enc2": [0.0025, 0.035]}])
    assert "hints" not in r                                       # the enclosure from the hint ...
    d = S.run_drc("d")
    assert d["clean"] and "note" not in d, d["summary"]           # ... is clean for tech file and deck


def test_f6_non_rectangular_pins_come_with_rectangles(S):
    pins = S.layout_instance_pins("d", "u1")["pins"]
    zn = pins["ZN"]["shapes"][0]
    assert zn["bbox"] == [0.25, 0.15, 0.5, 1.25]                  # looks solid, is an L shape
    assert zn["rects"] == [[0.43, 0.15, 0.5, 0.355], [0.25, 0.355, 0.5, 0.425], [0.25, 0.425, 0.32, 1.25]]
    area = sum((x2 - x1) * (y2 - y1) for x1, y1, x2, y2 in zn["rects"])
    assert area < 0.5 * (0.25 * 1.1)                              # the pin covers well under half of its bbox
    assert "rects" not in pins["A1"]["shapes"][0]                 # a plain rectangle needs none


def test_f7_usage_notes_say_where_labels_go():
    from rhythmock.server import INSTRUCTIONS
    assert "on the layer of that shape" in INSTRUCTIONS and "takes `design`" in INSTRUCTIONS


# ---------------------------------------------------------------- second run (full-custom inverter)

def test_g0_the_inverter_that_passed_wrongly_now_fails_on_its_contacts(tmp_path):
    """The agent's layout (kept in examples/agent_runs/) has two contacts half outside
    metal1. LVS and simulation are fine with that; DRC must not be."""
    import shutil
    s = Session("pdks/freepdk45", tmp_path / "ws")
    tasks.setup(s, "t5_freeform_inverter", "inv")
    shutil.copy("examples/agent_runs/t5_sonnet_layout.json", tmp_path / "ws" / "inv" / "layout.json")
    d = s.run_drc("inv")
    assert not d["clean"] and d["summary"] == {"minEnclosure(metal1,contact)": 2}      # reported once per contact
    assert s.run_lvs("inv", "transistor")["match"] and not s.design_status("inv")["done"]
    # widen the two metal1 shapes over their contacts: clean again (the task stays solvable)
    for o in s.layout_query("inv", layer="metal1", type="rect")["objects"]:
        if o["bbox"] == [0.01, 1.07, 0.075, 1.5]:
            s.layout_modify("inv", o["id"], {"bbox": [0.01, 1.0075, 0.075, 1.5]})
        if o["bbox"] == [0.1, 0.6, 0.2, 0.7]:
            s.layout_modify("inv", o["id"], {"bbox": [0.1, 0.5825, 0.24, 0.7175]})
    d = s.run_drc("inv")
    assert d["clean"], (d["summary"], d["violations"][:3])
    assert s.design_status("inv")["done"]


def test_g0_a_cut_with_nothing_above_or_below_is_reported(tmp_path):
    s = Session("pdks/freepdk45", tmp_path / "ws")
    s.layout_add_shapes("d", [{"type": "rect", "layer": "metal1", "bbox": [0, 0, 0.3, 0.3]},
                              {"type": "rect", "layer": "via1", "bbox": [0.1, 0.1, 0.165, 0.165]},       # no metal2
                              {"type": "rect", "layer": "metal2", "bbox": [1, 0, 1.3, 0.3]},
                              {"type": "rect", "layer": "via1", "bbox": [1.1, 0.1, 1.165, 0.165]},       # no metal1
                              {"type": "rect", "layer": "metal1", "bbox": [2, 0, 2.3, 0.3]},
                              {"type": "rect", "layer": "metal2", "bbox": [2, 0, 2.3, 0.3]},
                              {"type": "rect", "layer": "via1", "bbox": [2.1, 0.1, 2.165, 0.165]}])      # fine
    v = [m for m in s.run_drc("d")["violations"] if m["rule"].startswith("cutNotCovered")]
    assert sorted((m["rule"], m["bbox"][0]) for m in v) == [("cutNotCovered(metal1,via1)", 1.1),
                                                           ("cutNotCovered(metal2,via1)", 0.1)]


def test_g1_g3_g4_rule_deck_rules_via_filter_and_device_notes(S):
    r = S.pdk_rules("metal1")
    assert any(x["id"] == "FreePDK45:METAL1.3" and "two opposite sides" in x["text"] for x in r["deck_rules"])
    assert not any("METAL10" in x["id"] for x in r["deck_rules"])          # metal1 does not match metal10
    assert S.pdk_rules()["deck_rules"]["n"] > 50 and len(compact(S.pdk_rules())) < 8000
    assert {"id": "minEnclosure(nwell,active)", "value": 0.0, "shadowed": True} in S.pdk_rules("nwell")["rules"]
    v = S.pdk_via_defs("contact")
    assert v["via_defs"] and all("contact" in (d["cut_layer"], d["layer1"], d["layer2"]) for d in v["via_defs"])
    assert "not_placeable" not in v and len(compact(v)) < 4000
    dev = S.pdk_info()["devices"]["mos"]
    assert "poly crosses active" in dev["gate"] and "NMOS_VTL" in dev["n_channel"] and "no well taps" in dev["bulk"]


def test_g7_g8_added_shapes_say_what_they_are_and_status_has_no_null_counts(tmp_path):
    s = Session("pdks/freepdk45", tmp_path / "ws")
    tasks.setup(s, "t5_freeform_inverter", "inv")
    r = s.layout_add_shapes("inv", [{"type": "rect", "layer": "poly", "bbox": [0, 0, 0.05, 0.5]},
                                    {"type": "label", "layer": "metal1", "x": 0, "y": 0, "text": "in"}])
    assert [(a["id"], a["type"], a.get("layer"), a.get("text")) for a in r["added"]] == \
        [("S1", "rect", "poly", None), ("L2", "label", "metal1", "in")]
    lvs = s.design_status("inv")["lvs"]
    assert lvs["level"] == "transistor" and "nets_ok" not in lvs


# ---------------------------------------------------------------- third run (obstacle task, Haiku)

def test_h_obstacle_task_solution_and_what_the_answers_explain(tmp_path):
    import shutil
    s = Session("pdks/freepdk45", tmp_path / "ws")
    tasks.setup(s, "t1b_connect_two_cells_obstacle", "d")
    st = s.design_status("d")
    assert st["schematic"]["supply_nets"] == ["VDD", "VSS"]
    assert any(e.get("net") == "n" for e in st["lvs"]["first_errors"])           # H1: the open net is named
    c = s.constraint_list("d")
    assert "mode notify" in c["legend"] and c["constraints"][0]["layers"] == ["metal1", "metal2"]   # H2
    # the agent's own solution (over the keep-out on metal3) is kept as the reference
    shutil.copy("examples/agent_runs/t1b_haiku_layout.json", tmp_path / "ws" / "d" / "layout.json")
    st = s.design_status("d")
    assert st["done"] and "first_errors" not in st["lvs"], st
    # a wire straight through the keep-out is accepted (mode notify) but reported and blocks 'done'
    r = s.layout_add_shapes("d", [{"type": "rect", "layer": "metal2", "bbox": [0.5, 0.4, 0.65, 0.47]}])
    assert r["added"][0]["constraint_warnings"]
    st = s.design_status("d")
    assert not st["done"] and st["drc"]["n_constraint_violations"] >= 1
