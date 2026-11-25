"""Parametric cells: placed by parameter, shapes that cannot be edited, and simulation with
the model that was made for the chosen size. The kit (tests/data/pcellkit) is invented:
its sizes, rules and model values are made up."""
import json
import re
import shutil
import subprocess
from pathlib import Path

import klayout.db as kdb
import pytest

from rhythmock import pcells
from rhythmock.api import ApiError, Session
from rhythmock.devicelimits import scan_models
from rhythmock.pdk import Pdk

KIT = Path(__file__).parent / "data" / "pcellkit"


@pytest.fixture(scope="module")
def kit():
    return Pdk(KIT)


@pytest.fixture()
def S(kit, tmp_path):
    return Session(kit, tmp_path / "ws")


@pytest.fixture()
def changed(tmp_path):
    """A copy of the kit with other settings or cell code: changed(old, new, file="pdk.toml")."""
    def make(*edits, file="pdk.toml", add=""):
        k = tmp_path / "kit"
        if not k.exists():
            shutil.copytree(KIT, k)
        f = k / file
        t = f.read_text()
        for a, b in edits:
            assert a in t
            t = t.replace(a, b)
        f.write_text(t + add)
        return Pdk(k)
    return make


def inverter(S, d="inv", nparams=None, pparams=None):
    """An inverter of two parametric cells, wired by hand: DRC clean, LVS match."""
    S.schematic_new(d)
    for port, di in (("a", "input"), ("y", "output")):
        S.schematic_edit(d, "add_port", port=port, direction=di)
    S.schematic_edit(d, "add_pcell", "MN", "nfet", {"d": "y", "g": "a", "s": "VSS", "b": "VSS"},
                     params=nparams or {"w": 0.4, "l": 0.15})
    S.schematic_edit(d, "add_pcell", "MP", "pfet", {"d": "y", "g": "a", "s": "VDD", "b": "VDD"},
                     params=pparams or {"w": 0.8, "l": 0.15})
    S.layout_place(d, "MN", 0, 0)
    S.layout_place(d, "MP", 0, 2.5, "MX")
    S.layout_add_shapes(d, [
        {"type": "path", "layer": "MA", "points": [[0.375, 0.65], [0.375, 1.45]], "width": 0.14},
        {"type": "path", "layer": "MA", "points": [[0.7, 0.2], [0.7, 2.1]], "width": 0.1},
        {"type": "label", "layer": "MA", "x": 0.375, "y": 1.0, "text": "a"},
        {"type": "label", "layer": "MA", "x": 0.7, "y": 1.0, "text": "y"},
        {"type": "label", "layer": "MA", "x": 0.15, "y": 0.2, "text": "VSS"},
        {"type": "label", "layer": "MA", "x": 0.15, "y": 2.1, "text": "VDD"}])
    return d


# ------------------------------------------------------------------ the cells
def test_the_kits_cells_and_their_parameters(S):
    all_ = S.pdk_pcells()
    assert set(all_["cells"]) == {"nfet", "pfet"} and "area" not in all_["cells"]["nfet"]["params"]
    d = S.pdk_pcells("pfet")
    by = {p["name"]: p for p in d["params"]}
    assert by["type"]["choices"][1] == {"value": "HV", "text": "thick oxide"} and by["area"]["readonly"]
    assert by["nf"]["allowed"] == {"min": 1, "max": 8} and by["w"]["unit"] == "um"
    assert len(d["measured_sizes"]["plv"]["bins"]) == 4
    with pytest.raises(ApiError, match="no parametric cell 'x'.*nfet"):
        S.pdk_pcells("x")


def test_a_kit_without_parametric_cells(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    assert S.pdk_pcells() == {"cells": {}, "note": "this kit has no parametric cells"}
    with pytest.raises(ApiError, match="unknown library cell"):
        S.layout_place("x", "M1", 0, 0, master="nfet", params=None)


@pytest.mark.parametrize("cell, params, why", [
    ("nfet", {"l": 0.1}, "would draw 0.15 instead"),                # silently corrected by the cell
    ("nfet", {"w": 0.1}, "would draw 0.2 instead"),
    ("nfet", {"nf": 0}, "would draw 1 instead"),
    ("nfet", {"q": 1}, "no parameter 'q'.*type, w, l, nf"),
    ("nfet", {"area": 1.0}, "computed by the cell"),
    ("nfet", {"type": "XX"}, "one of LV, HV"),
    ("nfet", {"nf": 1.5}, "whole number"), ("nfet", {"w": True}, "must be a number"),
    ("nfet", {"w": "1"}, "must be a number"), ("nfet", {"w": float("nan")}, "must be a number"),
    ("nfet", {"gate_strap": 2}, "true or false"), ("nfet", {"gate_strap": "yes"}, "true or false"),
    ("nfet", {"gate_strap": 1.0}, "true or false"),
    ("pfet", {"nf": 9}, "from 1 to 8"),                             # the kit's allowed list
    ("nfet", {"w": 7.0}, "model file"), ("nfet", {"l": 2.0}, "model file"),       # never measured
    ("nfet", {"w": 0.403}, "grid"),
    ("nfet", {"nf": 60}, "too many fingers"),                       # the cell's own program fails
])
def test_parameters_that_cannot_be_are_refused(S, cell, params, why):
    with pytest.raises(ApiError, match=why):
        S.layout_place("t", "M1", 0, 0, master=cell, params=params)
    S.schematic_new("s")
    with pytest.raises(ApiError, match=why):
        S.schematic_edit("s", "add_pcell", "M1", cell, {"d": "a", "g": "b", "s": "c", "b": "VSS"}, params=params)
    assert not S.sch("s").devices


def test_an_allowed_list_of_values(changed, tmp_path):
    S = Session(changed(("nf = { min = 1, max = 8 }", "l = [0.15, 0.3]")), tmp_path / "ws")
    with pytest.raises(ApiError, match="one of 0.15, 0.3 in this kit"):
        S.layout_place("t", "M1", 0, 0, master="pfet", params={"l": 0.2})
    S.layout_place("t", "M1", 0, 0, master="pfet", params={"l": 0.3})


def test_a_cell_that_draws_something_else_than_it_says_is_refused(changed, tmp_path):
    """The shapes are measured: what the program reports is not taken on trust."""
    f = "parametric_cells/invented_cells/__init__.py"
    S = Session(changed(("w, l, nf = self.w, self.l, int(self.nf)", "w, l, nf = self.w, self.l + 0.05, int(self.nf)"),
                        file=f), tmp_path / "ws")
    with pytest.raises(ApiError, match="should be 1 x nlv W=0.4 L=0.15.*hold nlv W=0.4 L=0.2"):
        S.layout_place("t", "M1", 0, 0, master="nfet", params={"l": 0.15})


def test_the_kits_program_cannot_take_rhythmock_down(changed, tmp_path):
    f = "parametric_cells/invented_cells/__init__.py"
    k = changed(('raise RuntimeError("invented cell: too many fingers to draw")', "import os; os._exit(3)"), file=f)
    S = Session(k, tmp_path / "ws")
    with pytest.raises(ApiError, match="program stopped"):
        S.layout_place("t", "M1", 0, 0, master="nfet", params={"nf": 60})
    S.layout_place("t", "M1", 0, 0, master="nfet")                  # and it works again


def test_a_kits_program_that_hangs_or_does_not_load(changed, tmp_path):
    f = "parametric_cells/invented_cells/__init__.py"
    changed(('raise RuntimeError("invented cell: too many fingers to draw")', "import time; time.sleep(60)"), file=f)
    S = Session(changed(("[pcells.cells.nfet]", "[pcells]\ntimeout_s = 3\n[pcells.cells.nfet]")), tmp_path / "ws")
    with pytest.raises(ApiError, match="did not answer within 3 s"):
        S.layout_place("t", "M1", 0, 0, master="nfet", params={"nf": 60})
    S = Session(changed(file=f, add="\nimport no_such_package_xyz\n"), tmp_path / "ws")
    with pytest.raises(ApiError, match="do not load.*no_such_package_xyz"):
        S.pdk_pcells()


# ------------------------------------------------------------------ the layout
def test_place_change_parameters_and_nothing_else(S, kit):
    r = S.layout_place("t", "M1", 1, 2, master="nfet", params={"w": 0.6, "nf": 3})
    o = S.lay("t").objects[r["id"]]
    assert o["pcell"]["params"] == {"type": "LV", "w": 0.6, "l": 0.15, "nf": 3, "gate_strap": False}
    assert r["bbox"][0] == pytest.approx(0.9) and r["bbox"][1] == pytest.approx(1.88)
    b = S.layout_modify("t", r["id"], {"params": {"nf": 2}})["bbox"]
    o = S.lay("t").objects[r["id"]]
    assert b[2] < r["bbox"][2] and o["pcell"]["params"]["nf"] == 2 and o["pcell"]["params"]["w"] == 0.6
    for ch, why in (({"bbox": [0, 0, 1, 1]}, "cannot be changed"), ({"layer": "MA"}, "cannot be changed"),
                    ({"points": []}, "cannot be changed"), ({"pcell": {}}, "cannot be changed"),
                    ({"master": "pfet"}, "parametric cell nfet"), ({"params": {"l": 0.1}}, "would draw")):
        with pytest.raises(ApiError, match=why):
            S.layout_modify("t", r["id"], ch)
    assert S.lay("t").objects[r["id"]] == o
    # no rectangle of it is an object that could be moved or deleted
    assert list(S.lay("t").objects) == [r["id"]]
    S.layout_move("t", [r["id"]], 1, 0)
    assert S.lay("t").objects[r["id"]]["pcell"] == o["pcell"]


def test_drawing_over_a_parametric_cell_is_refused(S):
    S.layout_place("t", "M1", 0, 0, master="nfet", params={"w": 0.6})
    for s in ({"layer": "AA", "bbox": [0, 0.5, 0.75, 0.8]}, {"layer": "GT", "bbox": [0.3, 0, 0.5, 0.7]},
              {"layer": "HV", "bbox": [-0.2, -0.2, 1, 1]},          # would turn it into another type
              {"layer": "NW", "bbox": [-0.2, -0.2, 1, 1]}):
        with pytest.raises(ApiError, match="M1"):
            S.layout_add_shapes("t", [{"type": "rect", **s}])
    S.layout_add_shapes("t", [{"type": "rect", "layer": "MB", "bbox": [0, 0, 1, 1]}])           # wiring is fine


def test_a_variant_cannot_be_placed_as_if_it_were_a_fixed_cell(S):
    r = S.layout_place("t", "M1", 0, 0, master="nfet")
    name = S.lay("t").objects[r["id"]]["master"]
    with pytest.raises(ApiError, match="place 'nfet' with params"):
        S.layout_place("t", "M2", 5, 0, master=name)
    with pytest.raises(ApiError, match="place 'nfet' with params"):
        S.layout_add_shapes("t", [{"type": "inst", "name": "M2", "master": name, "x": 5, "y": 0}])
    with pytest.raises(ApiError, match="not a parametric cell"):
        S.layout_place("t", "M2", 5, 0, master="nothing", params={})


def test_reopened_from_disk_and_undone(S, kit, tmp_path):
    r = S.layout_place("t", "M1", 0, 0, master="nfet", params={"nf": 2})
    S.layout_modify("t", r["id"], {"params": {"nf": 4}})
    S2 = Session(Pdk(KIT), tmp_path / "ws")                          # a new process: the shapes are made again
    assert S2.lay("t").bbox() == S.lay("t").bbox() and "points" not in (tmp_path / "ws/t/layout.json").read_text()
    S2.undo("t")
    assert S2.lay("t").objects[r["id"]]["pcell"]["params"]["nf"] == 2


def test_tampering_with_the_files_does_not_get_past(S, tmp_path):
    inverter(S)
    f = tmp_path / "ws/inv/layout.json"
    j = json.loads(f.read_text())
    o = next(o for o in j["objects"] if o.get("name") == "MN")
    o["pcell"]["params"]["l"] = 0.1
    f.write_text(json.dumps(j))
    with pytest.raises(ApiError, match="cannot be opened.*would draw"):
        Session(Pdk(KIT), tmp_path / "ws").lay("inv")
    o["pcell"]["params"]["l"] = 0.2                                  # possible, but not the schematic's
    f.write_text(json.dumps(j))
    st = Session(Pdk(KIT), tmp_path / "ws").design_status("inv")
    assert not st["done"] and any(e["type"] == "parametric_cell_differs" for e in st["lvs"]["first_errors"])
    g = tmp_path / "ws/inv/schematic.json"
    k = json.loads(g.read_text())
    k["devices"]["MN"]["w"] = 3.0                                    # a size its parameters do not make
    g.write_text(json.dumps(k))
    r = Session(Pdk(KIT), tmp_path / "ws").run_lvs("inv", "transistor")
    assert any(e["type"] == "schematic_device_impossible" for e in r["errors"])


def test_terminals(S):
    S.layout_place("t", "M1", 0, 0, master="nfet", params={"nf": 3, "w": 0.6})
    p = S.layout_instance_pins("t", "M1")["pins"]
    assert {k: len(v["shapes"]) for k, v in p.items()} == {"G": 3, "S": 2, "D": 2}
    assert p["S"]["shapes"][0]["layer"] == "MA" and p["S"]["shapes"][0]["bbox"] == [0.08, 0.0, 0.22, 0.6]
    S.layout_place("t", "M2", 0, 5, master="nfet", params={"nf": 3, "gate_strap": True})
    assert len(S.layout_instance_pins("t", "M2")["pins"]["G"]["shapes"]) == 1        # joined inside the cell


def test_only_the_owner_can_flatten(S, kit, tmp_path):
    inverter(S)
    i = S.lay("inv").instance("MN")["id"]
    agent = Session(kit, tmp_path / "ws", role="agent")
    with pytest.raises(ApiError, match="only the owner"):
        agent.layout_flatten("inv", [i])
    area = S.lay("inv").regions()["AA"].area()
    r = S.layout_flatten("inv", [i])
    assert r["now_drawn_devices"] == ["MN"] and "MN" not in {o.get("name") for o in S.lay("inv").objects.values()}
    assert S.lay("inv").regions()["AA"].area() == area
    assert S.design_status("inv")["done"]                           # the same shapes, now drawn
    aa = next(o for o in S.lay("inv").objects.values() if o.get("layer") == "AA")
    S.layout_modify("inv", aa["id"], {"bbox": [aa["bbox"][0], aa["bbox"][1], aa["bbox"][2], 0.6]})
    assert not S.design_status("inv")["done"]                       # and no longer the schematic's size
    S.undo("inv")
    S.undo("inv")
    assert S.lay("inv").instance("MN")["pcell"] and S.sch("inv").pcells()["MN"]


def test_a_kit_whose_transistors_come_only_as_cells(changed, tmp_path):
    S = Session(changed(("[pcells.cells.nfet]", "[pcells]\nonly = true\n[pcells.cells.nfet]")), tmp_path / "ws")
    inverter(S)
    assert S.design_status("inv")["done"] and S.pdk_pcells()["transistors_only_as_cells"]
    S.layout_add_shapes("inv", [{"type": "rect", "layer": "AA", "bbox": [5, 0, 6, 0.4]}])
    with pytest.raises(ApiError, match="placed as parametric cells"):
        S.layout_add_shapes("inv", [{"type": "rect", "layer": "GT", "bbox": [5.4, -0.2, 5.6, 0.6]}])
    i = S.lay("inv").instance("MN")["id"]
    S.layout_flatten("inv", [i])                                    # the owner may, but it does not count
    st = S.design_status("inv")
    assert not st["done"] and any(e.get("kind") == "hand_drawn" for e in S.run_lvs("inv", "transistor")["errors"])


# ------------------------------------------------------------------ LVS
def test_an_inverter_of_parametric_cells_is_done(S):
    S.schematic_new("inv")
    inverter(S)
    st = S.design_status("inv")
    assert st["done"] and st["lvs"]["level"] == "transistor" and st["unplaced_instances"] == []
    assert st["schematic"]["parametric_cells"]["MP"] == {"cell": "pfet", "model": "plv", "w": 0.8, "l": 0.15, "nf": 1}


def test_lvs_compares_the_parameters_and_the_shapes(S):
    inverter(S)
    i = S.lay("inv").instance("MN")["id"]
    S.layout_modify("inv", i, {"params": {"w": 0.45}})
    r = S.run_lvs("inv", "transistor")
    e = next(e for e in r["errors"] if e["type"] == "parametric_cell_differs")
    assert not r["match"] and e["layout_schematic"] == {"w": [0.45, 0.4]}
    assert any(e["type"] in ("net_mismatch", "device_mismatch") for e in r["errors"])     # the shapes, independently
    S.schematic_edit("inv", "set_params", "MN", params={"w": 0.45})
    assert S.run_lvs("inv", "transistor")["match"]
    S.layout_delete("inv", [i])
    r = S.run_lvs("inv", "transistor")
    assert any(e["type"] == "parametric_cell_missing" for e in r["errors"])
    assert S.design_status("inv")["unplaced_instances"] == ["MN"]
    S.layout_place("inv", "MN", 0, 0)
    assert S.design_status("inv")["done"]
    S.layout_place("inv", "EXTRA", 10, 0, master="nfet")
    assert any(e["type"] == "parametric_cell_not_in_schematic" for e in S.run_lvs("inv", "transistor")["errors"])


def test_the_wrong_transistor_type_is_seen(S):
    """Thin and thick oxide devices of one size differ only in a marker layer and the model."""
    inverter(S, nparams={"w": 0.4, "l": 0.5, "type": "LV"})
    c = S.run_lvs("inv", "cell")            # cell level cannot compare transistors, and says so
    assert not c["match"] and [e["type"] for e in c["errors"]] == ["devices_not_compared"]
    r = S.run_lvs("inv", "transistor")
    assert r["layout_devices"] == {"nlv": 1, "plv": 1}
    S.layout_modify("inv", S.lay("inv").instance("MN")["id"], {"params": {"type": "HV"}})
    r = S.run_lvs("inv", "transistor")
    assert r["layout_devices"] == {"nhv": 1, "plv": 1} and not r["match"]


def test_parameters_come_from_the_schematic(S):
    inverter(S)
    with pytest.raises(ApiError, match="set_params"):
        S.layout_place("inv", "MN", 0, 0, params={"w": 1.0})
    S.schematic_edit("inv", "set_params", "MN", params={"w": 0.5})
    S.layout_place("inv", "MN", 0, 0)
    assert S.lay("inv").instance("MN")["pcell"]["params"]["w"] == 0.5
    with pytest.raises(ApiError, match="no parametric cell 'X'"):
        S.schematic_edit("inv", "set_params", "X", params={"w": 0.5})


def test_a_kit_whose_program_changed_since_is_noticed(S, changed, tmp_path):
    S0 = Session(changed(), tmp_path / "ws2")
    inverter(S0)
    k = changed(("x - 0.07, 0, x + 0.07, w)", "x - 0.075, 0, x + 0.075, w)"),
                file="parametric_cells/invented_cells/__init__.py")
    S1 = Session(k, tmp_path / "ws2")
    r = S1.run_lvs("inv", "transistor")
    assert not r["match"] and any(e["type"] == "parametric_cell_changed_in_kit" for e in r["errors"])
    S1.layout_move("inv", [S1.lay("inv").instance("MN")["id"]], 0, 0)            # moving does not accept it
    assert any(e["type"] == "parametric_cell_changed_in_kit" and e["instance"] == "MN"
               for e in Session(k, tmp_path / "ws2").run_lvs("inv", "transistor")["errors"])
    for n in ("MN", "MP"):
        S1.layout_modify("inv", S1.lay("inv").instance(n)["id"], {"params": {}})
    assert not [e for e in S1.run_lvs("inv", "transistor")["errors"] if e["type"] == "parametric_cell_changed_in_kit"]


# ------------------------------------------------------------------ import and export
@pytest.mark.parametrize("ext", [".gds", ".oas"])
def test_export_and_import_keep_the_cells_and_parameters(S, kit, tmp_path, ext):
    inverter(S)
    p = S.export_layout("inv", "gds" if ext == ".gds" else "oasis", str(tmp_path / f"x{ext}"))["path"]
    for pdk_ in (kit, Pdk(KIT)):                                     # the same process, and a fresh one
        S2 = Session(pdk_, tmp_path / ("a" if pdk_ is kit else "b"))
        r = S2.layout_import("again", p)
        assert r["parametric_cells_not_kept"] == []
        assert S2.lay("again").instance("MN")["pcell"]["params"] == S.lay("inv").instance("MN")["pcell"]["params"]


def test_a_changed_cell_in_a_file_is_not_the_kits(S, tmp_path):
    inverter(S)
    p = S.export_gds("inv", str(tmp_path / "x.gds"))["path"]
    L = kdb.Layout()
    L.read(p)
    name = S.lay("inv").instance("MN")["master"]
    L.cell(name).shapes(L.layer(2, 0)).insert(kdb.Box(0, 0, 750, 700))
    L.write(p)
    r = S.layout_import("other", p)
    assert [a["cell"] for a in r["parametric_cells_not_kept"]] == [name]
    assert S.lay("other").instance("MN") is None and S.lay("other").instance("MP")["pcell"]


def test_files_written_by_klayout_keep_their_parametric_cells(S, kit, tmp_path):
    """KLayout records its parametric cells in the files it writes."""
    made = subprocess.run([shutil.which("python") or "python", "-c", f"""
import sys; sys.path.insert(0, {str(KIT / 'parametric_cells')!r})
import pya, invented_cells
lib = invented_cells.Invented()
l = pya.Layout(); l.dbu = 0.001
t = l.create_cell('TOP')
c = l.create_cell('nfet', 'invented', {{'type': 'LV', 'w': 0.6, 'l': 0.15, 'nf': 2, 'gate_strap': False}})
t.insert(pya.CellInstArray(c.cell_index(), pya.Trans(1000, 0)))
l.write({str(tmp_path / 'k.gds')!r})
"""], capture_output=True, text=True)
    assert made.returncode == 0, made.stderr
    r = S.layout_import("k", str(tmp_path / "k.gds"))
    o = S.lay("k").instances()
    assert r["parametric_cells_not_kept"] == [] and len(o) == 1 and o[0]["pcell"]["params"]["w"] == 0.6


def test_a_foreign_cell_that_looks_like_the_kits_is_named(changed, tmp_path):
    """GDS from another tool says nothing about parameters: it is drawn shapes, and that is said."""
    S = Session(changed(("[pcells.cells.nfet]", '[pcells]\nimport_names = ["nfet_*"]\n[pcells.cells.nfet]')),
                tmp_path / "ws")
    L = kdb.Layout()
    L.dbu = 0.001
    t, c = L.create_cell("TOP"), L.create_cell("nfet_CDNS_123")
    c.shapes(L.layer(2, 0)).insert(kdb.Box(0, 0, 750, 400))
    t.insert(kdb.CellInstArray(c.cell_index(), kdb.Trans()))
    L.write(str(tmp_path / "f.gds"))
    r = S.layout_import("f", str(tmp_path / "f.gds"))
    assert r["parametric_cells_not_kept"][0]["cell"] == "nfet_CDNS_123"


def test_skill_export_places_the_kits_cell(S, tmp_path):
    inverter(S)
    t = Path(S.export_layout("inv", "skill", str(tmp_path / "x.il"))["path"]).read_text()
    assert 'dbCreateParamInst(cv master "MN"' in t and 'list("w" "float" 0.4)' in t and 'list("nf" "int" 1)' in t


# ------------------------------------------------------------------ simulation
def test_several_fingers_are_several_transistors(S):
    inverter(S, nparams={"w": 0.4, "nf": 3, "gate_strap": True})
    sub = Path(S.spice_netlist("inv", "schematic")["path"]).read_text()
    assert len(re.findall(r"^m\S+ .* nlv ", sub, re.M | re.I)) == 3
    S.schematic_edit("inv", "set_params", "MN", params={"type": "HV", "l": 0.5})
    sub = Path(S.spice_netlist("inv", "schematic")["path"]).read_text()
    assert len(re.findall(r"^x\S+ .* nhv w=0.4", sub, re.M | re.I)) == 3             # a model wrapped in a subcircuit


def drain_current(S, params, vg=1.0):
    """Id of one device at Vds = 1.8 V as rhythmock simulates it (supply current of the test bench)."""
    d = "one"
    S.schematic_new(d)
    S.schematic_edit(d, "add_port", port="g", direction="input")
    S.schematic_edit(d, "add_pcell", "M1", "nfet", {"d": "VDD", "g": "g", "s": "VSS", "b": "VSS"}, params=params)
    r = S.simulate(d, {"g": {"volts": vg}}, 1.0)
    assert r["outside_model_range"] == []
    return r["avg_supply_power_w"] / r["vdd"]


def by_hand(card: str, w, l, vg=1.0):
    """The same device in ngspice alone, with one model card and nothing to choose from."""
    text = re.sub(r"\b[lw](min|max)=\S+", "", card)
    text = re.sub(r"^\.model \S+", ".model only", text)
    deck = (f"* one device\n{text}\nM1 d g 0 0 only W={w}u L={l}u\nVd d 0 1.8\nVg g 0 {vg}\n.temp 27\n"
            ".control\nop\nprint i(vd)\n.endc\n.end\n")
    out = subprocess.run(["ngspice", "-b"], input=deck, capture_output=True, text=True).stdout
    return -float(re.search(r"i\(vd\)\s*=\s*(\S+)", out).group(1))


@pytest.mark.parametrize("w, l, card", [(0.4, 0.15, "nlv.0"), (2.0, 0.15, "nlv.1"), (0.4, 0.5, "nlv.2"),
                                        (2.0, 0.5, "nlv.3")])
def test_the_simulation_uses_the_model_made_for_that_size(S, w, l, card):
    """Each size range of the invented kit has its own threshold voltage. The current must be the one
    of that range's card alone, and not that of any other card."""
    text = (KIT / "device_models" / "invented.inc").read_text()
    cards = {m.group(1): m.group(0) for m in re.finditer(r"^\.model (nlv\.\d) .*\n(?:\+.*\n)+", text, re.M)}
    got = drain_current(S, {"w": w, "l": l})
    assert got == pytest.approx(by_hand(cards[card], w, l), rel=2e-3)
    for other in set(cards) - {card}:
        assert got != pytest.approx(by_hand(cards[other], w, l), rel=0.05)


def test_fingers_and_types_in_simulation(S):
    one = drain_current(S, {"w": 0.4, "l": 0.5})
    assert drain_current(S, {"w": 0.4, "l": 0.5, "nf": 3}) == pytest.approx(3 * one, rel=1e-3)
    assert drain_current(S, {"w": 0.4, "l": 0.5, "type": "HV"}) < 0.7 * one          # thick oxide: higher threshold


def test_schematic_and_layout_simulate_alike(S):
    inverter(S)
    r = S.simulate_logic("inv", vectors=[{"a": 0}, {"a": 1}, {"a": 0}], expected=[{"y": 1}, {"y": 0}, {"y": 1}])
    assert r["layout_matches_schematic"] and r["matches_expected"] and "outside_model_range" not in r


def test_wrapped_models_are_read_with_their_ranges(kit):
    m = scan_models(kit)
    assert m["NHV"]["kind"] == "subckt" and m["NHV"]["nodes"] == 4 and {"w", "l", "as"} <= m["NHV"]["params"]
    assert m["NHV"]["bins"] == [{"lmin": 0.5, "lmax": 2.0, "wmin": 0.2, "wmax": 5.0}]


def test_netlists_with_wrapped_transistors_can_be_imported(S, tmp_path):
    f = tmp_path / "x.sp"
    f.write_text(".subckt x a y VDD VSS\nX1 y a VSS VSS nhv w=1u l=0.5u\nM2 y a VDD VDD plv W=0.8u L=0.15u\n.ends\n")
    S.schematic_import("x", str(f))
    assert S.sch("x").devices["X1"]["model"] == "nhv"


# ------------------------------------------------------------------ every way in
def test_command_line_and_mcp_have_it(kit, tmp_path):
    import asyncio
    import sys

    from rhythmock.server import build_server
    run = lambda *a: subprocess.run([sys.executable, "-m", "rhythmock", "--pdk", str(KIT), "--workspace",
                                     str(tmp_path / "ws"), "tool", *a], capture_output=True, text=True)
    r = run("layout_place", "design=t", "instance=M1", "x=0", "y=0", "master=nfet", 'params={"nf": 2}')
    assert r.returncode == 0, r.stderr
    r = run("layout_place", "design=t", "instance=M2", "x=5", "y=0", "master=nfet", 'params={"l": 0.1}')
    assert r.returncode != 0 and "would draw 0.15" in r.stderr + r.stdout
    m = build_server(Session(kit, tmp_path / "ws", role="agent"))
    i = Session(kit, tmp_path / "ws").lay("t").instance("M1")["id"]

    async def call(n, a):
        try:
            return str(await m.call_tool(n, a))
        except Exception as e:
            return f"ERR {e}"
    assert "nfet" in asyncio.run(call("pdk_pcells", {}))
    assert "only the owner" in asyncio.run(call("layout_flatten", {"design": "t", "ids": [i]}))
    assert "would draw" in asyncio.run(call("layout_modify", {"design": "t", "id": i, "changes": {"params": {"l": 0.1}}}))
    assert "cannot be changed" in asyncio.run(call("layout_modify", {"design": "t", "id": i, "changes": {"bbox": [0, 0, 1, 1]}}))


def test_the_web_ui_places_and_edits_them_by_parameter(S, kit, tmp_path, monkeypatch):
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser

    from rhythmock.ui import serve
    S.schematic_new("t")
    httpd = serve(S, port=0, block=False)
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("dialog", lambda d: d.accept())
            page.goto(f"http://127.0.0.1:{httpd.server_address[1]}")
            page.wait_for_function("document.querySelectorAll('#pcform [data-p]').length == 5")
            page.evaluate("tab('layout')")
            page.select_option("#pccell", "nfet")
            # refused: the message says what the kit would draw
            page.fill("#pcform [data-p=l]", "0.1")
            page.fill("#pcname", "M1")
            page.click("#bpcplace")
            page.wait_for_function("document.getElementById('msg').innerText.includes('would draw 0.15')")
            assert not S.lay("t").objects
            # added to the schematic and placed
            page.fill("#pcform [data-p=l]", "0.15")
            for k, v in (("d", "y"), ("g", "a"), ("s", "VSS"), ("b", "VSS")):
                page.fill(f"#pc{k}", v)
            page.click("#bpcadd")
            page.wait_for_selector("#pcsel [data-p=nf]")
            assert S.sch("t").devices["M1"]["pcell"]["cell"] == "nfet" and S.lay("t").instance("M1")
            # the selected cell shows its parameters and no shape fields
            assert page.locator("#objpanel [data-f=x1]").count() == 0
            assert page.locator("#objpanel [data-f=layer]").count() == 0
            page.fill("#pcsel [data-p=nf]", "3")
            page.select_option("#pcsel [data-p=type]", label="thin oxide")
            page.click("#bapply")
            page.wait_for_function("selObj && selObj.pcell && selObj.pcell.params.nf == 3")
            assert S.sch("t").devices["M1"]["nf"] == 3 and S.lay("t").instance("M1")["pcell"]["params"]["nf"] == 3
            page.wait_for_function("document.querySelector('#img').naturalWidth > 0")
            page.screenshot(path=str(tmp_path / "ui.png"))
            page.click("#bflat")
            page.wait_for_function("document.getElementById('msg').innerText.includes('drawn shapes now')")
            assert not S.lay("t").instances()
            assert not errors
            browser.close()
    finally:
        httpd.shutdown()


def test_doctor_makes_every_parametric_cell(changed):
    from rhythmock.doctor import check
    f = [x for x in check(KIT)["findings"] if x["area"] == "pcells"]
    assert [x["level"] for x in f] == ["OK"] and "2 of 2" in f[0]["what"]
    k = changed(("[pcells.cells.pfet]\ndevice = \"mos\"", "[pcells.cells.pfet]"))
    assert any("does not say what device" in x["what"] for x in check(k.dir)["findings"])


def test_width_of_all_fingers(changed, tmp_path):
    """Where a kit's w means all fingers together, one finger is w / nf."""
    f = "parametric_cells/invented_cells/__init__.py"
    changed(("w, l, nf = self.w, self.l, int(self.nf)", "w, l, nf = self.w / int(self.nf), self.l, int(self.nf)"), file=f)
    k = changed(('nf = "nf"\n[pcells.cells.pfet]', 'nf = "nf"\nw_is = "total"\n[pcells.cells.pfet]'))
    S = Session(k, tmp_path / "ws")
    S.schematic_new("t")
    S.schematic_edit("t", "add_pcell", "M1", "nfet", {"d": "y", "g": "a", "s": "VSS", "b": "VSS"}, params={"w": 1.2, "nf": 3})
    d = S.sch("t").devices["M1"]
    assert (d["w"], d["nf"]) == (0.4, 3)


def test_a_yes_no_parameter_may_be_0_or_1(S):
    """Kits declare default=0 for yes/no parameters (KLayout takes it as false): 0 and 1 are read so."""
    S.layout_place("t", "M1", 0, 0, master="nfet", params={"gate_strap": 1, "nf": 2})
    assert S.lay("t").instance("M1")["pcell"]["params"]["gate_strap"] is True
