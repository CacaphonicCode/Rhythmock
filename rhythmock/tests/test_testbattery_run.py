"""The test battery runner (pixi run test-battery): every combination is an agent run in its own
workspace, graded by rhythmock against the case's design.v; RESULTS.md and each run's
SUMMARY.md say how it went. A stand-in agent (a Python script, no AI) does the work."""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from rhythmock import testbattery as B

pytestmark = pytest.mark.skipif(not (shutil.which("iverilog") and shutil.which("ngspice")),
                                reason="needs Icarus Verilog and ngspice (both come with pixi)")

# Reads the request like an agent: the provided design.v and its top module; then the
# automatic flow. Without the helpers those calls fail and it gives up.
STAND_IN = r'''
import os, re, sys
from rhythmock import client
url, prompt = os.environ["RHYTHMOCK_MCP_URL"], os.environ["RHYTHMOCK_PROMPT"]
design = next(p for p in re.findall(r"Provided file: (\S+)", prompt) if p.endswith("design.v"))
top = re.search(r"top module (\w+)", prompt).group(1)
def call(tool, **args):
    r = client.call_tool(url, tool, args)
    print(tool, "ok" if not r.get("error") else "error: " + str(r.get("error"))[:80], flush=True)
    return r
call("synthesize", design=top, top=top, verilog_path=design)
for tool in ("auto_place", "add_power_straps", "auto_route"):
    if call(tool, design=top).get("error"):
        print("the automatic tools are not there; stopping"); sys.exit(1)
call("design_status", design=top)
'''


@pytest.fixture()
def stand_in(tmp_path, monkeypatch):
    agent = tmp_path / "stand_in.py"
    agent.write_text(STAND_IN)
    conf = tmp_path / "assistants.toml"
    conf.write_text(f'[[assistant]]\nname = "Stand-in"\ncommand = {json.dumps([sys.executable, str(agent)])}\n'
                    'model_args = ["--model", "{model}"]\neffort_args = ["--effort", "{effort}"]\n'
                    'verified = "the stand-in"\n')
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")
    return conf


def test_a_battery_runs_grades_and_writes_its_results(tmp_path, stand_in):
    combos = B.combinations(B.cases(["inv", "dff_rst"]), [None], [None], [True, False])
    assert [c["key"] for c in combos] == [
        "1-trivial__inv__default__default__helpers", "1-trivial__inv__default__default__no-helpers",
        "2-simple__dff_rst__default__default__helpers", "2-simple__dff_rst__default__default__no-helpers"]
    folder = tmp_path / "battery"
    printed = []
    done = B.run_battery(folder, combos, assistant="stand", assistants_path=str(stand_in), minutes=5,
                         max_tokens=None, max_calls=None, spice_vectors=4, out=printed.append)
    assert done["runs"] == 4
    res = {r["key"]: r for r in json.loads((folder / "results.json").read_text())}
    ok = res["1-trivial__inv__default__default__helpers"]
    assert ok["outcome"] == "correct" and ok["drc_clean"] and ok["lvs_match"] and ok["cells"] == 1
    assert ok["helper_calls"] == 3 and ok["status_checks"] == 1 and ok["tool_calls"] >= 5
    assert ok["area_um2"] > 0 and ok["nwell_area_um2"] > 0 and "proven" in ok["check"]["verdict"]
    assert res["2-simple__dff_rst__default__default__helpers"]["outcome"] == "correct"
    no = res["1-trivial__inv__default__default__no-helpers"]
    assert no["outcome"] == "unfinished" and no["helper_calls"] == 0 and no["why"] == "no layout"
    # each run: its summary next to the full log and the request it got
    run = folder / "runs" / "1-trivial__inv__default__default__helpers"
    page = (run / "SUMMARY.md").read_text()
    assert "inv (default, effort default, helpers on): CORRECT" in page and "report.txt" in page
    assert "does what design.v says" in (run / "prompt.txt").read_text()
    assert "not available in this run" in (folder / "runs" / "1-trivial__inv__default__default__no-helpers" /
                                           "prompt.txt").read_text()
    # the results page: one row per run, totals per setup, and what the columns mean
    results = (folder / "RESULTS.md").read_text()
    assert results.count("](runs/") == 4 and "| default | default | on | 2 | 2 | 0 | 0 |" in results
    assert "| default | default | off | 2 | 0 | 0 | 2 |" in results and "## What the columns mean" in results
    assert "helpers**: *on*" in results


def test_a_stopped_battery_resumes_where_it_stopped(tmp_path, stand_in):
    combos = B.combinations(B.cases(["inv"]), [None], [None], [True])
    folder = tmp_path / "battery"
    B.run_battery(folder, combos, assistant="stand", assistants_path=str(stand_in), minutes=5, max_tokens=None,
                  max_calls=None, spice_vectors=0, out=lambda *_: None)
    printed = []
    B.run_battery(folder, combos, assistant="stand", assistants_path=str(stand_in), minutes=5, max_tokens=None,
                  max_calls=None, spice_vectors=0, out=printed.append)
    assert printed == ["[1/1] 1-trivial__inv__default__default__helpers: done before, kept"]


def test_the_command_lists_its_runs_without_starting_them(tmp_path):
    script = Path(__file__).resolve().parents[1] / "tools" / "run_test_battery.py"
    run = subprocess.run([sys.executable, str(script), "--cases", "1", "--models", "sonnet,opus", "--effort", "low",
                          "--helpers", "both", "--dry-run"], capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert "24 run(s)" in run.stdout and "1-trivial__xor2__opus__low__no-helpers" in run.stdout
    bad = subprocess.run([sys.executable, str(script), "--cases", "nothing", "--dry-run"], capture_output=True,
                         text=True, timeout=60)
    assert bad.returncode != 0 and "no case matches 'nothing'" in bad.stderr
