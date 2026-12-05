"""The layout against a Verilog file (verify_against_verilog): the proof with Yosys, LVS
and the SPICE second opinion, as agents, the page and the command line get it."""
import json
import subprocess
import sys

import pytest

from rhythmock import equivalence
from rhythmock.api import ApiError, Session

INV = "module inv(input a, output y);\n  assign y = ~a;\nendmodule\n"
COUNTER = """module c2(input clk, input rst, input en, output reg [1:0] q);
  always @(posedge clk)
    if (rst) q <= 2'd0;
    else if (en) q <= q + 2'd1;
endmodule
"""


def _laid_out(S, name, top, text):
    S.synthesize(name, top, verilog_source=text)
    S.auto_place(name)
    S.add_power_straps(name)              # as `rhythmock flow` does
    S.auto_route(name)
    assert S.lvs_summary(name)["match"]


def test_a_correct_design_is_proven_and_confirmed_in_spice(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    _laid_out(S, "inv", "inv", INV)
    r = S.verify_against_verilog("inv")
    assert r["matches"] is True and r["verdict"] == "matches the Verilog: proven"
    assert r["proof"]["verdict"] == "proven" and r["proof"]["how"] == "for every input combination"
    assert r["lvs"]["match"] and r["spice"]["run"] and r["spice"]["matches"]
    assert r["spice"]["how"] == "every input combination" and r["spice"]["steps"] == 2
    assert r["reference"] == {"from": "the design's Verilog", "version": 1, "top": "inv"}
    assert "Layout vs Verilog" in S.design_summary("inv")["text"]


def test_a_design_named_otherwise_than_its_module_is_proven_too(pdk, tmp_path):
    """The design "myinv" made from the module inv: its netlist's module is myinv. The proof
    once looked for inv in it ("Module `inv' not found"), so a test battery graded such a
    design "not decided" (found by agent verify's graded run, 2026-12-05)."""
    S = Session(pdk, tmp_path)
    _laid_out(S, "myinv", "inv", INV)
    (tmp_path / "inv.v").write_text(INV)
    r = S.verify_against_verilog("myinv", verilog_path=str(tmp_path / "inv.v"), top="inv")
    assert r["proof"]["verdict"] == "proven" and r["matches"] is True, r["text"]


def test_a_wrong_verilog_is_caught_by_the_proof_and_by_spice(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    _laid_out(S, "inv", "inv", INV)
    (tmp_path / "buf.v").write_text(INV.replace("~a", "a"))
    r = S.verify_against_verilog("inv", verilog_path=str(tmp_path / "buf.v"))
    assert r["matches"] is False and r["verdict"] == "does not match the Verilog"
    assert r["proof"]["verdict"] == "different" and any(" a " in l for l in r["proof"]["counterexample"])
    assert r["spice"]["run"] and not r["spice"]["matches"]


def test_with_memory_the_reset_is_found_and_the_proof_covers_every_sequence(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("c2", "c2", verilog_source=COUNTER)
    r = S.verify_against_verilog("c2", spice_vectors=0)
    assert r["settings"]["assumed"] == ["clock clk", "reset rst (active when 1)"]
    assert r["proof"]["verdict"] == "proven" and "every input sequence" in r["proof"]["how"]
    # no layout yet: nothing to say about the layout, whatever the proof
    assert r["matches"] is None and r["verdict"] == "not decided" and r["lvs"]["note"] == "no layout yet"
    wrong = S.verify_against_verilog("c2", verilog_path=str(_write(tmp_path / "w.v", COUNTER.replace("2'd1;", "2'd3;"))),
                                     spice_vectors=0)
    assert wrong["proof"]["verdict"] == "different" and wrong["matches"] is False
    rows = [l.split() for l in wrong["proof"]["counterexample"] if l.strip()[:1].isdigit()]
    assert ["1", "rst", "1", "1", "1"] in rows                  # cycle 1 is the reset


def test_without_a_reset_a_design_with_memory_is_not_proven(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    plain = COUNTER.replace("input rst, ", "").replace("if (rst) q <= 2'd0;\n    else ", "")
    S.synthesize("c2", "c2", verilog_source=plain)
    r = S.verify_against_verilog("c2", spice_vectors=0)
    assert r["proof"]["verdict"] == "not proven" and "give its reset input" in r["proof"]["how"]


def test_ports_that_differ_are_reported_and_named_settings_checked(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("inv", "inv", verilog_source=INV)
    other = _write(tmp_path / "o.v", "module inv(input a, output z);\n  assign z = ~a;\nendmodule\n")
    r = S.verify_against_verilog("inv", verilog_path=str(other), spice_vectors=0)
    assert not r["ports"]["match"] and r["matches"] is False
    assert any(p.startswith("z: output in the Verilog, missing") for p in r["ports"]["problems"])
    with pytest.raises(ApiError, match="reset 'go' is not an input of inv"):
        S.verify_against_verilog("inv", reset="go")
    with pytest.raises(ApiError, match="no design 'nothere'"):
        S.verify_against_verilog("nothere")


def test_expected_values_come_from_the_verilog(tmp_path):
    vectors = [{"rst": 1, "en": 0}, {"rst": 0, "en": 1}, {"rst": 0, "en": 1}, {"rst": 0, "en": 0}]
    got = equivalence.expected_outputs(COUNTER, "c2", vectors, ["q[0]", "q[1]"], "clk", tmp_path)
    assert [(v["q[1]"], v["q[0]"]) for v in got] == [(0, 0), (0, 1), (1, 0), (1, 0)]


def test_the_command_line_runs_it_with_the_same_settings(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.synthesize("inv", "inv", verilog_source=INV)
    run = subprocess.run([sys.executable, "-m", "rhythmock", "--workspace", str(tmp_path), "tool",
                          "verify_against_verilog", "design=inv", "spice_vectors=0", "max_cycles=5"],
                         capture_output=True, text=True, timeout=300)
    assert run.returncode == 0, run.stderr[-2000:]
    out = json.loads(run.stdout[run.stdout.index("{"):])
    assert out["proof"]["verdict"] == "proven" and out["settings"]["max_cycles"] == 5


def _write(path, text):
    path.write_text(text)
    return path
