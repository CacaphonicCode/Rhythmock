"""Schematic import, shared workspace between processes, web UI endpoints."""
import json
import threading
import urllib.request
from pathlib import Path

import pytest

from virtmock.api import ApiError, Session
from virtmock.netlist_import import spice_length_um

ROOT = Path(__file__).resolve().parents[1]

CDL = """* hand-written hierarchical netlist
.SUBCKT myinv in out VDD VSS
MN0 out in VSS VSS NMOS_VTL W=0.415U L=0.05U
MP0 out in VDD VDD PMOS_VTL W=630n L=5e-08
.ENDS
.SUBCKT top a b y VDD VSS
XU1 a b n1 VDD VSS NAND2_X1
X0 n1 y VDD VSS myinv
.ENDS
"""


def test_units():
    assert spice_length_um("0.415U") == 0.415 and spice_length_um("630n") == 0.63
    assert spice_length_um("5e-08") == 0.05 and spice_length_um("1.5") == 1500000.0


def test_import_spice_with_hierarchy_and_devices(pdk, tmp_path):
    f = tmp_path / "top.cdl"
    f.write_text(CDL)
    S = Session(pdk, tmp_path / "ws")
    r = S.schematic_import("t", str(f))
    assert r["cell_counts"] == {"NAND2_X1": 1} and r["n_primitive_devices"] == 2 and r["transistors"] == 6
    s = S.sch("t")
    assert s.instances["U1"]["conns"] == {"A1": "a", "A2": "b", "ZN": "n1", "VDD": "VDD", "VSS": "VSS"}
    assert s.devices["X0/MP0"] == {"model": "PMOS_VTL", "d": "y", "g": "n1", "s": "VDD", "b": "VDD", "w": 0.63, "l": 0.05}
    assert set(s.ports) == {"a", "b", "y"}
    with pytest.raises(ApiError, match="not found"):
        S.schematic_import("t", str(f), top="nosuch")


def test_import_roundtrip_and_flow(pdk, counter_sch, tmp_path):
    S = Session(pdk, tmp_path)
    S._adopt_schematic("a", counter_sch, True)
    sp = S.schematic_export("a", "spice")["path"]
    vg = S.schematic_export("a", "verilog")["path"]
    js = S.schematic_export("a", "json")["path"]
    want = S.sch("a").summary()["cell_counts"]
    assert S.schematic_import("b", sp)["cell_counts"] == want
    assert S.schematic_import("c", vg, top="a")["cell_counts"] == want         # gate-level Verilog, not re-synthesized
    assert S.schematic_import("d", js)["cell_counts"] == want
    # behavioural Verilog is refused by the importer
    with pytest.raises(ApiError, match="synthesize"):
        S.schematic_import("e", str(ROOT / "examples" / "counter4.v"), top="counter4")
    S.auto_place("b")
    S.add_power_straps("b")
    assert S.auto_route("b")["failed"] == []
    assert S.design_status("b")["done"] and S.run_lvs("b", level="transistor")["match"]


def test_two_sessions_share_a_workspace(pdk, tmp_path):
    A, B = Session(pdk, tmp_path), Session(pdk, tmp_path)
    A.layout_add_shapes("x", [{"type": "rect", "layer": "metal1", "bbox": [0, 0, 1, 0.1]}])
    assert B.layout_query("x")["n_matching"] == 1
    B.layout_add_shapes("x", [{"type": "rect", "layer": "metal2", "bbox": [0, 0, 0.1, 1]}])
    B.constraint_add("x", "keepout", [5, 5, 6, 6])
    assert A.layout_query("x")["n_matching"] == 2 and len(A.constraint_list("x")["constraints"]) == 1
    A.layout_add_shapes("x", [{"type": "rect", "layer": "metal3", "bbox": [0, 2, 1, 2.1]}])
    assert B.layout_query("x")["object_counts"] == {"rect": 3}


def test_web_ui(pdk, tmp_path):
    from virtmock.ui import serve
    agent = Session(pdk, tmp_path, freeze_constraints=True)
    agent.schematic_new("d")
    agent.schematic_edit("d", "add_instance", instance="u1", master="INV_X1", connections={"A": "a", "ZN": "y"})
    agent.layout_place("d", "u1", 0, 0)
    httpd = serve(Session(pdk, tmp_path), port=0, block=False)
    base = f"http://127.0.0.1:{httpd.server_address[1]}"

    def get(path, raw=False):
        with urllib.request.urlopen(base + path) as r:
            data = r.read()
            return (data, r.headers) if raw else json.loads(data)

    def post(method, **args):
        req = urllib.request.Request(base + "/api/call", json.dumps({"method": method, "args": args}).encode())
        try:
            with urllib.request.urlopen(req) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as e:
            return json.loads(e.read())

    try:
        assert b"<title>virtmock</title>" in get("/", raw=True)[0]
        assert get("/api/designs")["designs"] == ["d"]
        st = get("/api/state?design=d")
        assert st["counts"] == {"inst": 1} and st["frozen"] and not st["done"]
        png, headers = get("/img?design=d&w=400&drc=1", raw=True)
        view = json.loads(headers["X-View"])
        assert png[:4] == b"\x89PNG" and view["width"] == 400 and view["view"][0] < 0 < view["view"][2]
        assert get("/schematic.svg?design=d", raw=True)[0].startswith(b"<svg")
        rev = get("/api/rev?design=d")["rev"]
        # a person adds an obstacle from the UI although constraints are frozen for agents
        assert post("constraint_add", design="d", kind="keepout", bbox=[1, 0, 2, 1], layers=["metal2"])["result"]["id"] == "C1"
        assert get("/api/rev?design=d")["rev"] != rev
        with pytest.raises(ApiError):
            agent.constraint_remove("d", "C1")
        # the agent sees it and its edit shows up in the UI state
        res = agent.layout_add_shapes("d", [{"type": "rect", "layer": "metal2", "bbox": [0.5, 0.2, 1.5, 0.3]}])
        assert res["added"][0]["constraint_warnings"][0]["constraint"] == "C1"
        st = get("/api/state?design=d")
        assert st["counts"] == {"inst": 1, "rect": 1} and st["drc"]["n_constraint_violations"] == 1
        assert "error" in post("no_such_tool") and "error" in post("layout_delete", design="d", ids=["nope"])
        # every MCP tool is offered by the UI, and can be called from it
        from virtmock.tools import build_tools
        ui_tools = {t["name"]: t for t in get("/api/tools")["tools"]}
        assert set(ui_tools) == {f.__name__ for f in build_tools(agent)}
        assert all(t["doc"] for t in ui_tools.values())
        assert "n_library_cells" in post("pdk_info")["result"]
        assert post("render", design="d", width=300)["result"]["image_png_base64"].startswith("iVBOR")
    finally:
        httpd.shutdown()


def test_stream_roundtrip_and_skill(pdk, counter_sch, tmp_path):
    import klayout.db as kdb
    S = Session(pdk, tmp_path)
    S._adopt_schematic("a", counter_sch, True)
    S.auto_place("a"), S.add_power_straps("a"), S.auto_route("a")
    assert S.design_status("a")["done"]
    for fmt in ("gds", "oasis"):
        f = S.export_layout("a", fmt)["path"]
        S._adopt_schematic(fmt, counter_sch, True)
        r = S.layout_import(fmt, f)
        assert r["imported"]["inst"] == len(S.lay("a").instances()) and r["skipped_unmapped_layers"] == {}
        assert "instance_name_matching" not in r                  # names travelled as properties
        assert S.design_status(fmt)["done"] and S.run_lvs(fmt, level="transistor")["match"]
    # a stream file from another tool: no instance names, and the block sits inside a wrapper cell
    lay = kdb.Layout()
    lay.read(S.export_layout("a", "gds")["path"])
    for inst in lay.cell("a").each_inst():
        inst.delete_property(1)
    wrapper = lay.create_cell("chip_top")
    wrapper.insert(kdb.CellInstArray(lay.cell("a").cell_index(), kdb.Trans(2, False, 20000, 30000)))
    foreign = tmp_path / "foreign.gds"
    lay.write(str(foreign))
    S._adopt_schematic("f", counter_sch, True)
    r = S.layout_import("f", str(foreign))
    assert r["top"] == "chip_top" and r["instance_name_matching"]["matched"] == 16
    st = S.design_status("f")
    assert st["done"], S.run_lvs("f")["errors"][:3]
    # SKILL export: one statement per object, balanced parentheses
    il = Path(S.export_layout("a", "skill", cell_lib="NangateOpenCellLibrary")["path"]).read_text()
    assert il.count("dbCreateInst(") == len(S.lay("a").instances())
    assert il.count("(") == il.count(")") and "procedure( virtmockBuild_a(" in il
    assert 'dbCreateLabel(cv list("metal2" "drawing")' in il
