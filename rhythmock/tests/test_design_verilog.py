"""The Verilog kept with a design: what `verilog_get` says about it (as agents get it, and
as the page gets it with the state). The Design tab's editable box: test_ui_browser.py."""
import json
import urllib.request

import pytest

from rhythmock.api import ApiError, Session
from rhythmock.ui import serve

INV = "module inv(input a, output y);\n  assign y = ~a;\nendmodule\n"
BUF = "module inv(input a, output y);\n  assign y = a;\nendmodule\n"
WIDE = ("module w #(parameter N = 2) (input [N-1:0] a, output y);\n  assign y = &a;\nendmodule\n")


def test_a_synthesized_design_keeps_its_verilog(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("d", "inv", verilog_source=INV)
    v = S.verilog_get("d")
    assert v == {"design": "d", "kept": True, "source": INV, "top": "inv", "parameters": {},
                 "schematic_built_from_it": True}
    assert Session(pdk, tmp_path).verilog_get("d") == v                 # from the files alone


def test_parameters_are_reported(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("d", "w", verilog_source=WIDE, parameters={"N": 3})
    v = S.verilog_get("d")
    assert v["top"] == "w" and v["parameters"] == {"N": 3} and v["schematic_built_from_it"] is True


def test_changing_the_verilog_is_a_new_synthesis_and_an_undo_is_noticed(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("d", "inv", verilog_source=INV)
    cells = S.sch("d").summary()["cell_counts"]
    S.synthesize("d", "inv", verilog_source=BUF)
    assert S.verilog_get("d")["source"] == BUF and S.verilog_get("d")["schematic_built_from_it"] is True
    assert S.sch("d").summary()["cell_counts"] != cells
    S.undo("d")                                                         # the schematic goes back; the text is kept
    v = S.verilog_get("d")
    assert S.sch("d").summary()["cell_counts"] == cells
    assert v["source"] == BUF and v["schematic_built_from_it"] is False and "undo" in v["note"]
    S.redo("d")
    assert S.verilog_get("d")["schematic_built_from_it"] is True


def test_a_design_without_verilog_says_so(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.schematic_new("hand")
    v = S.verilog_get("hand")
    assert v["kept"] is False and v["source"] is None and v["schematic_built_from_it"] is None
    assert "no Verilog is kept" in v["note"]
    with pytest.raises(ApiError, match="no design 'nothere'"):
        S.verilog_get("nothere")


def test_an_older_design_has_no_record_of_what_it_was_built_from(pdk, tmp_path):
    """Designs synthesized before v0.36.0: the schematic names no text. Nothing is claimed,
    and the top module is read from the synthesis script."""
    S = Session(pdk, tmp_path)
    S.synthesize("d", "inv", verilog_source=INV)
    f = tmp_path / "d" / "schematic.json"
    data = json.loads(f.read_text())
    del data["source"]["verilog_sha256"]
    f.write_text(json.dumps(data))
    (tmp_path / "d" / "checks.json").unlink()
    v = Session(pdk, tmp_path).verilog_get("d")
    assert v["kept"] and v["source"] == INV and v["top"] == "inv" and v["schematic_built_from_it"] is None
    assert "note" not in v


def test_an_imported_schematic_is_not_built_from_the_kept_verilog(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("d", "inv", verilog_source=INV)
    netlist = S.schematic_export("d", "spice", str(tmp_path / "d.cdl"))["path"]
    S.schematic_import("d", netlist)
    v = S.verilog_get("d")
    assert v["kept"] and v["schematic_built_from_it"] is False


def test_the_page_gets_it_with_the_state(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("d", "inv", verilog_source=INV)
    httpd = serve(Session(pdk, tmp_path), port=0, block=False)
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{httpd.server_address[1]}/api/state?design=d") as r:
            state = json.loads(r.read())
        assert state["verilog"] == S.verilog_get("d")
    finally:
        httpd.shutdown()
