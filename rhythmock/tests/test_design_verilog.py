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
    versions = v.pop("versions")
    assert v == {"design": "d", "kept": True, "source": INV, "top": "inv", "parameters": {},
                 "schematic_built_from_it": True, "version": 1}
    assert [(x["n"], x["by"], x["top"]) for x in versions] == [(1, "owner", "inv")]
    assert Session(pdk, tmp_path).verilog_get("d") == {**v, "versions": versions}     # from the files alone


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


def test_every_applied_version_is_kept_and_can_be_had_back(pdk, tmp_path):
    """The owner's request: an edited Verilog can always go back to how it was when the
    design was made."""
    S = Session(pdk, tmp_path)
    S.synthesize("d", "inv", verilog_source=INV)
    S.synthesize("d", "inv", verilog_source=INV)                         # the same again: not a new version
    S.synthesize("d", "inv", verilog_source=BUF)
    v = S.verilog_get("d")
    assert [x["n"] for x in v["versions"]] == [1, 2] and v["version"] == 2 and v["source"] == BUF
    first = S.verilog_get("d", version=1)
    assert first["source"] == INV and first["top"] == "inv" and first["schematic_built_from_it"] is False
    assert "synthesize" in first["next"]
    S.synthesize("d", first["top"], verilog_source=first["source"])     # going back is a new version, equal to 1
    v = S.verilog_get("d")
    assert [x["n"] for x in v["versions"]] == [1, 2, 3] and v["source"] == INV and v["schematic_built_from_it"]
    assert v["version"] == 3
    assert Session(pdk, tmp_path).verilog_get("d", version=2)["source"] == BUF        # from the files alone
    with pytest.raises(ApiError, match="has no Verilog version 9; it has 1 to 3"):
        S.verilog_get("d", version=9)


def test_versions_keep_their_parameters_and_who_gave_them(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("d", "w", verilog_source=WIDE, parameters={"N": 3})
    Session(pdk, tmp_path, role="agent").synthesize("d", "w", verilog_source=WIDE, parameters={"N": 4})
    v = S.verilog_get("d")
    assert [(x["n"], x["by"], x["parameters"]) for x in v["versions"]] == [(1, "owner", {"N": 3}), (2, "agent", {"N": 4})]
    assert S.verilog_get("d", version=1)["parameters"] == {"N": 3}


def test_verilog_kept_before_versions_existed_becomes_the_original(pdk, tmp_path):
    """Designs whose Verilog was kept before v0.37.0 (or copied in by hand, as the owner's
    counter4 was): that text is version 1, and stays when the design is rebuilt."""
    S = Session(pdk, tmp_path)
    S.synthesize("d", "inv", verilog_source=INV)
    import shutil
    shutil.rmtree(tmp_path / "d" / "verilog_versions")
    v = S.verilog_get("d")
    assert [(x["n"], x["note"]) for x in v["versions"]] == [(1, "kept before versions were recorded")]
    assert not (tmp_path / "d" / "verilog_versions").exists()             # reading writes nothing
    S.synthesize("d", "inv", verilog_source=BUF)
    v = S.verilog_get("d")
    assert [x["n"] for x in v["versions"]] == [1, 2]
    assert S.verilog_get("d", version=1)["source"] == INV and v["source"] == BUF


def test_a_design_without_verilog_has_no_versions(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.schematic_new("hand")
    assert S.verilog_get("hand")["versions"] == []
    with pytest.raises(ApiError, match="has no Verilog version 1; it has none"):
        S.verilog_get("hand", version=1)
