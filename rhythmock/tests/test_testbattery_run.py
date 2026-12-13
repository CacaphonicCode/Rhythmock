"""The test battery runner (pixi run test-battery): every combination is an agent run in its own
workspace, graded by rhythmock against the case's design.v; RESULTS.md and each run's
SUMMARY.md say how it went. A stand-in agent (a Python script, no AI) does the work."""
import json
import os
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


def test_a_battery_runs_grades_and_writes_its_results(tmp_path, stand_in, monkeypatch):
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
    # simple charts next to it, linked at its top, and where everything is at its end
    charts = sorted(p.name for p in (folder / "charts").iterdir())
    assert {"outcomes.png", "cases.png", "minutes.png"} <= set(charts)
    assert all((folder / "charts" / c).read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" for c in charts)
    assert "![outcomes](charts/outcomes.png)" in results and "## Where everything is" in results
    assert str(folder / "runs") in B.where_text(folder) and "outcomes.png" in B.where_text(folder)
    # pictures of each finished design, on its page and in the results table
    assert ok["renders"] == {"layout": "layout.png", "schematic": "schematic.svg"}
    assert (run / "layout.png").read_bytes()[:8] == b"\x89PNG\r\n\x1a\n" and "<svg" in (run / "schematic.svg").read_text()
    assert "![layout](layout.png)" in page and "![schematic](schematic.svg)" in page
    assert f'<img src="runs/{ok["key"]}/layout.png" width="120">' in results
    assert not (folder / "runs" / no["key"] / "layout.png").exists()        # no layout: no picture
    # what each case asks for: its design.v and the schematic made of it, once per battery,
    # on the results page and on each run's page
    import shutil
    cases = json.loads((folder / "cases" / "cases.json").read_text())
    assert cases["inv"]["cells"] == 1 and cases["dff_rst"]["schematic"] == "cases/dff_rst/schematic.svg"
    assert "<svg" in (folder / "cases" / "inv" / "schematic.svg").read_text()
    assert (folder / "cases" / "inv" / "design.v").read_text() == B.cases(["inv"])[0]["design"].read_text()
    assert "## What each case asks for" in results and '<img src="cases/inv/schematic.svg" width="480">' in results
    assert "## What it was asked to build" in page and "![what it was asked to build](../../cases/inv/schematic.svg)" in page
    # the price: the stand-in reports no tokens, so none, and the page says why
    assert ok["price_usd"] is None and "does not report" in ok["price_how"] and "price $" in results
    # a battery graded before pictures were made gets them afterwards (pixi run test-battery --render)
    (run / "layout.png").unlink(), (run / "schematic.svg").unlink()
    r = json.loads((run / "result.json").read_text())
    r.pop("renders"), r.pop("target"), r.pop("price_usd")
    (run / "result.json").write_text(json.dumps(r))
    shutil.rmtree(folder / "cases")                                     # a battery from before the cases' schematics
    assert B.render_battery(folder, out=lambda *_: None) == 1
    assert (run / "layout.png").exists() and "![layout](layout.png)" in (run / "SUMMARY.md").read_text()
    assert (folder / "cases" / "dff_rst" / "schematic.svg").exists()
    assert "## What it was asked to build" in (run / "SUMMARY.md").read_text()
    assert json.loads((run / "result.json").read_text())["outcome"] == "correct"     # the grade is untouched
    # a finished run's workspace, copied into the workspaces to open in the page; the battery's stays as graded
    from rhythmock import workspaces as W
    monkeypatch.setattr(B, "results_root", lambda: tmp_path)
    name = B.open_run("battery", ok["key"])
    assert name == "tb-battery-1-trivial-inv-default-default-helpers" and B.open_run("battery", ok["key"]) == name
    assert "inv" in W.Workspace(W.root() / name).designs() and (run / "workspace").is_dir()
    assert B.picture("battery", ok["key"])[:4] == b"\x89PNG"
    with pytest.raises(B.CaseError):
        B.open_run("battery", "../../etc")
    assert [r for r in B.progress("battery")["runs"] if r["key"] == ok["key"]][0]["picture"]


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


# ------------------------------------------------- several agent programs in one test battery

def test_an_agent_program_and_what_to_try_with_it_is_written_plainly():
    assert B.parse_use("Claude Code: sonnet, opus @ low, high") == {
        "assistant": "Claude Code", "models": ["sonnet", "opus"], "efforts": ["low", "high"]}
    assert B.parse_use("Codex @ high") == {"assistant": "Codex", "models": [None], "efforts": ["high"]}
    assert B.parse_use("Antigravity") == {"assistant": "Antigravity", "models": [None], "efforts": [None]}
    assert B.parse_use("OpenCode: openai/gpt-5#high, default") == {
        "assistant": "OpenCode", "models": ["openai/gpt-5#high", None], "efforts": [None]}
    with pytest.raises(B.CaseError, match="no agent program named"):
        B.parse_use(": sonnet")


def test_several_programs_each_with_their_own_models_make_one_plan():
    uses = [B.parse_use("Claude Code: sonnet, opus @ low"), B.parse_use("OpenCode: openai/gpt-5#high")]
    combos = B.plan(B.cases(["inv"]), uses, [True])
    assert [c["key"] for c in combos] == ["1-trivial__inv__Claude-Code__sonnet__low__helpers",
                                          "1-trivial__inv__Claude-Code__opus__low__helpers",
                                          "1-trivial__inv__OpenCode__openai-gpt-5-high__default__helpers"]
    assert [c["assistant"] for c in combos] == ["Claude Code", "Claude Code", "OpenCode"]


def test_programs_that_cannot_run_are_named_before_anything_starts(tmp_path, stand_in):
    conf = tmp_path / "list.toml"
    conf.write_text(stand_in.read_text() + '\n[[assistant]]\nname = "Missing"\ncommand = ["no-such-program-here"]\n')
    combos = B.plan(B.cases(["inv"]), [B.parse_use("Stand-in"), B.parse_use("Missing"), B.parse_use("Nobody")], [True])
    problems = B.check_programs(combos, str(conf))
    assert len(problems) == 2 and '"Missing" is not installed' in problems[0] and '"Nobody" matches no' in problems[1]


def test_a_test_battery_over_two_programs_runs_grades_and_resumes(tmp_path, stand_in):
    conf = tmp_path / "list.toml"
    conf.write_text(stand_in.read_text() + stand_in.read_text().replace('"Stand-in"', '"Other stand-in"'))
    combos = B.plan(B.cases(["inv"]), [B.parse_use("Stand-in"), B.parse_use("Other stand-in")], [True])
    folder = tmp_path / "tb"
    B.run_battery(folder, combos, assistant=None, assistants_path=str(conf), minutes=5, max_tokens=None,
                  max_calls=None, spice_vectors=0, out=lambda *_: None)
    res = {r["key"]: r for r in json.loads((folder / "results.json").read_text())}
    assert {r["assistant"] for r in res.values()} == {"Stand-in", "Other stand-in"}
    assert all(r["outcome"] == "correct" for r in res.values())
    results = (folder / "RESULTS.md").read_text()
    assert "| Stand-in | default | default | on | 1 | 1 | 0 | 0 |" in results
    assert "| Other stand-in | default | default | on | 1 | 1 | 0 | 0 |" in results
    assert "inv (Stand-in, default" in (folder / "runs" / "1-trivial__inv__Stand-in__default__default__helpers"
                                       / "SUMMARY.md").read_text()
    again, settings = B.saved_plan(folder)                   # what --resume reads: the same runs, the same programs
    assert [(c["key"], c["assistant"]) for c in again] == [(c["key"], c["assistant"]) for c in combos]
    assert settings["assistants"] == str(conf)


def test_a_test_battery_from_before_v0_44_still_resumes(tmp_path):
    (tmp_path / "battery.json").write_text(json.dumps({"settings": {"assistant": "Claude Code"}, "runs": [
        "1-trivial__inv__sonnet__low__no-helpers"]}))
    [c], settings = B.saved_plan(tmp_path)
    assert (c["case"]["name"], c["model"], c["effort"], c["helpers"], c["assistant"]) == ("inv", "sonnet", "low", False, None)
    assert settings["assistant"] == "Claude Code"


def test_the_command_takes_several_programs(tmp_path):
    script = Path(__file__).resolve().parents[1] / "tools" / "run_test_battery.py"
    run = subprocess.run([sys.executable, str(script), "--cases", "inv", "--helpers", "on", "--dry-run",
                          "--use", "Claude Code: sonnet, opus @ low", "--use", "Codex @ high"],
                         capture_output=True, text=True, timeout=60)
    assert run.returncode == 0, run.stderr
    assert "3 run(s)" in run.stdout and "1-trivial__inv__Codex__default__high__helpers" in run.stdout
    both = subprocess.run([sys.executable, str(script), "--use", "Codex", "-a", "Codex", "--dry-run"],
                          capture_output=True, text=True, timeout=60)
    assert both.returncode != 0 and "not both" in both.stderr


# ------------------------------------------------- started from the web page (in the background)

def _processes_mentioning(text) -> list[str]:
    """Processes of this user whose command line names `text` (Linux)."""
    found = []
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            cmd = (proc / "cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace")
        except OSError:
            continue
        if str(text) in cmd:
            found.append(f"{proc.name}: {cmd[:160]}")
    return found


def _wait_until(test, seconds=180):
    import time
    end = time.time() + seconds
    while time.time() < end:
        if test():
            return True
        time.sleep(0.5)
    return False


def test_a_test_battery_started_in_the_background_reports_its_progress(tmp_path, stand_in):
    form = {"cases": ["inv"], "use": [{"assistant": "Stand-in", "models": "", "efforts": ""}], "helpers": "on",
            "minutes": 5, "name": "from page"}
    assert [c["key"] for c in B.form_plan(form)] == ["1-trivial__inv__Stand-in__default__default__helpers"]
    started = B.start(form, str(stand_in))
    folder = Path(started["folder"])
    assert folder.parent == B.results_root() and folder.name.endswith("-from-page") and started["runs"] == 1
    assert started["follow"] == f'tail -f "{folder / "test-battery.log"}"'
    assert _wait_until(lambda: not B.running(folder)), "the test battery did not finish"
    [b] = B.overview()
    assert (b["name"], b["state"], b["done"], b["runs"]) == (folder.name, "finished", 1, 1)
    p = B.progress(folder.name)
    assert p["runs"][0]["outcome"] == "correct" and "inv (Stand-in" in p["runs"][0]["gist"]
    assert "| Stand-in |" in p["results"] and "1 run(s) graded" in p["log_tail"]
    assert {"outcomes.png", "cases.png"} <= set(p["charts"]) and "Results folder: " in p["where"]
    assert "RESULTS.md" in p["log_tail"] and "charts/" in p["log_tail"]          # printed at the end, too
    assert B.chart(folder.name, "outcomes.png")[:4] == b"\x89PNG"
    with pytest.raises(B.CaseError, match="no chart called"):
        B.chart(folder.name, "../results.json")
    with pytest.raises(B.CaseError, match="no test battery called"):
        B.progress("../elsewhere")


def test_a_program_that_cannot_run_is_not_started(tmp_path, stand_in):
    with pytest.raises(B.CaseError, match='Not started:\n"Nobody" matches no'):
        B.start({"cases": ["inv"], "use": [{"assistant": "Nobody"}]}, str(stand_in))
    with pytest.raises(B.CaseError, match="choose at least one agent program"):
        B.form_plan({"cases": ["inv"], "use": []})
    assert B.overview() == []


def test_a_test_battery_can_be_stopped_and_carried_on(tmp_path, stand_in):
    slow = tmp_path / "slow.toml"
    slow.write_text(f'[[assistant]]\nname = "Slow"\ncommand = {json.dumps([sys.executable, "-c", "import time; time.sleep(300)"])}\n'
                    'verified = "the stand-in"\n')
    started = B.start({"cases": ["inv"], "use": [{"assistant": "Slow"}], "helpers": "on", "minutes": 5}, str(slow))
    folder = Path(started["folder"])
    now = lambda: [r["state"] for r in B.progress(folder.name)["runs"]]      # empty until the script wrote its plan
    assert _wait_until(lambda: now() == ["running"], 60)
    assert B.stop(folder.name) == {"stopped": True, "how": "after the current agent stops"}
    assert _wait_until(lambda: not B.running(folder), 120), "it did not stop"
    [b] = B.overview()
    assert (b["state"], b["done"]) == ("stopped", 0)
    assert "Stopped: 0 of 1 run(s) finished" in B.progress(folder.name)["log_tail"]
    assert B.stop(folder.name) == {"stopped": False, "why": "it is not running"}
    assert _wait_until(lambda: not _processes_mentioning(folder), 20), \
        f"left running after the stop: {_processes_mentioning(folder)}"       # e.g. the run's server, holding its port
    # carry on with a program that finishes: the half-made attempt is put aside, the run starts afresh
    (folder / "battery.json").write_text((folder / "battery.json").read_text().replace('"Slow"', '"Stand-in"'))
    B.resume(folder.name, str(stand_in))
    assert _wait_until(lambda: not B.running(folder)), "carrying on did not finish"
    assert B.overview()[0]["state"] == "finished"
    assert list((folder / "stopped").iterdir()) and "stopped half-way before" in B.progress(folder.name)["log_tail"]


def test_a_test_battery_is_set_up_started_and_followed_on_the_page(pdk, tmp_path, stand_in):
    """The owner's request: the test battery from the browser, with the same choices as the script."""
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser
    from rhythmock.api import Session
    from rhythmock.ui import serve
    listed = tmp_path / "listed.toml"                    # the program names its models and effort levels
    listed.write_text(stand_in.read_text() + 'models = ["m1", "m2"]\nefforts = ["low", "high"]\n')
    restarted = []                                       # the page's restart on another workspace, as a note
    httpd = serve(Session(pdk, tmp_path / "ws"), port=0, block=False, assistants_path=listed,
                  restart=restarted.append)
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors, asked = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("dialog", lambda d: (asked.append(d.message), d.accept()))
            page.goto(f"http://127.0.0.1:{httpd.server_address[1]}")
            page.click("#tabs [data-tab=assist]")
            page.wait_for_selector("#tbuses .tbuse select option", state="attached")   # in the closed box
            page.click("#tbnew summary")
            assert page.input_value("#tbpar") == str(B.default_parallel())     # what suits this computer
            # the groups of cases, the first one ticked; one row per agent program
            assert page.inner_text("#tbcats").split() == ["1-trivial", "(6)", "2-simple", "(8)", "3-moderate", "(10)", "4-larger", "(4)", "misc", "(2)", "should-fail", "(3)"]
            assert page.eval_on_selector_all("#tbcats input:checked", "xs=>xs.map(x=>x.value)") == ["1-trivial"]
            page.click("#tbadd")
            assert page.locator("#tbuses .tbuse").count() == 2
            # models and effort levels: dropdowns with a tick per entry, from the program's own list
            row = "#tbuses .tbuse:nth-child(2)"
            page.wait_for_selector(f"{row} .tbm input[value=m2]", state="attached")
            assert page.inner_text(f"{row} .tbm summary") == "(its own)"
            page.click(f"{row} .tbm summary")
            assert page.eval_on_selector_all(f"{row} .tbm .mpbox label", "ls=>ls.map(l=>l.textContent.trim())")[:3] == \
                ["(its own)", "m1", "m2"]
            page.check(f"{row} .tbm input[value=m1]")
            page.check(f"{row} .tbm input[value=m2]")
            assert page.inner_text(f"{row} .tbm summary") == "m1, m2"
            page.click(f"{row} .tbe summary")                        # opening one menu closes the other
            assert not page.is_visible(f"{row} .tbm .mpbox") and page.is_visible(f"{row} .tbe .mpbox")
            assert page.eval_on_selector_all(f"{row} .tbe .mpbox label", "ls=>ls.map(l=>l.textContent.trim())")[:3] == \
                ["(its own)", "low", "high"]
            page.check(f"{row} .tbe input[value=low]")
            page.click("#tbroot")                                    # a click elsewhere closes it
            assert not page.is_visible(f"{row} .tbe .mpbox") and page.inner_text(f"{row} .tbe summary") == "low"
            assert page.locator("#tbuses input.tbm, #tbuses input.tbe").count() == 0     # no text fields for them
            page.select_option("#tbhelpers", "on")
            page.click("#tblist")
            page.wait_for_function("document.getElementById('tbplan').textContent.includes('run(s)')")
            assert "18 run(s)" in page.inner_text("#tbplan")       # 6 cases x (1 + 2 models x 1 level), helpers on
            assert "1-trivial__inv__Stand-in__m2__low__helpers" in page.inner_text("#tbplan")
            # just one case, one program: start it, after the question about the allowance
            page.click("#tbuses .tbuse:nth-child(2) .tbx")
            page.uncheck("#tbcats input[value='1-trivial']")
            page.fill("#tbnames", "inv")
            page.fill("#tbmin", "5")
            page.click("#tbstart")
            # done, and its results page written (the run is graded a moment before the page is)
            page.wait_for_function("document.getElementById('tbshow').textContent.includes('not running, 1 of 1 run(s) done')",
                                   timeout=180_000)
            assert any("Start 1 agent run(s)" in m and "AI allowance" in m for m in asked)
            shown = page.inner_text("#tbshow")
            assert "correct" in shown and "tail -f" in shown and "RESULTS.md" in shown
            page.wait_for_function("[...document.querySelectorAll('.tbcharts img')].length >= 3 && "
                                   "[...document.querySelectorAll('.tbcharts img')].every(i => i.complete && i.naturalWidth > 0)")
            assert "Results folder: " in page.inner_text("#tbwhere")
            # the list of test batteries refreshes on its own timer: wait for it to catch up
            page.wait_for_function("document.getElementById('tball').innerText.includes('finished')", timeout=30_000)
            assert not errors
            # the run's layout, small, and a button that opens a copy of its workspace in the page
            page.wait_for_function("[...document.querySelectorAll('#tbshow img.tbpic')].some(i => i.complete && i.naturalWidth > 0)")
            page.click("#tbshow [data-tbopen]")
            assert _wait_until(lambda: restarted, 20) and restarted[0].startswith("tb-") and "inv" in restarted[0]
            from rhythmock import workspaces as W
            assert "inv" in W.Workspace(W.root() / restarted[0]).designs()
            browser.close()
    finally:
        httpd.shutdown()


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
def test_a_run_s_server_does_not_outlive_the_run_that_started_it(tmp_path):
    """Found 2026-12-04: a run stopped at an awkward moment left its server holding port
    8765, so the owner's `pixi run ui` could not start. The server now ends with its run."""
    import socket
    import time
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    ws = tmp_path / "ws"
    starter = ("import subprocess, sys, time; subprocess.Popen([sys.executable, '-m', 'rhythmock.server', '--workspace', "
               f"{str(ws)!r}, '--transport', 'streamable-http', '--port', '{port}', '--ui-port', '0', "
               "'--fixed-workspace', '--exit-with-parent'], start_new_session=True); time.sleep(300)")
    parent = subprocess.Popen([sys.executable, "-c", starter])
    try:
        assert _wait_until(lambda: socket.socket().connect_ex(("127.0.0.1", port)) == 0, 60), "the server did not start"
        parent.kill()                                   # the run is killed outright: no chance to stop its server
        parent.wait()
        assert _wait_until(lambda: not _processes_mentioning(f"--port {port} "), 15), \
            f"the server outlived its run: {_processes_mentioning(f'--port {port} ')}"
    finally:
        parent.kill()
        for line in _processes_mentioning(f"--port {port} "):
            os.kill(int(line.split(":")[0]), 9)


@pytest.mark.skipif(sys.platform != "linux", reason="reads /proc")
def test_a_run_that_ends_while_its_server_starts_leaves_no_server(tmp_path):
    """Found 2026-12-05: three servers outlived test runs that ended while the server was
    still starting; it then took process 1 for its run and waited on it for ever. The run
    now gives its own process id, and the server sees at once that it is not its parent."""
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    ws = tmp_path / "ws"
    starter = ("import os, subprocess, sys; subprocess.Popen([sys.executable, '-m', 'rhythmock.server', '--workspace', "
               f"{str(ws)!r}, '--transport', 'streamable-http', '--port', '{port}', '--ui-port', '0', "
               "'--fixed-workspace', '--exit-with-parent', str(os.getpid())], start_new_session=True)")
    try:
        subprocess.run([sys.executable, "-c", starter], check=True)     # the run ends at once
        assert _wait_until(lambda: not _processes_mentioning(f"--port {port} "), 60), \
            f"the server outlived its run: {_processes_mentioning(f'--port {port} ')}"
    finally:
        for line in _processes_mentioning(f"--port {port} "):
            os.kill(int(line.split(":")[0]), 9)


# ------------------------------------------------- runs at the same time; CPU time per run

def test_the_cpu_model_is_named():
    c = B.computer()
    assert c["cpu"] and c["cpu"] != "unknown" and c["cores"] >= 1 and c["system"]
    assert B.computer_text(c).startswith(c["cpu"]) and "logical cores" in B.computer_text(c)


@pytest.mark.skipif(not hasattr(os, "wait4"), reason="the operating system gives no CPU account (Windows)")
def test_cpu_time_counts_what_a_run_started_too(tmp_path):
    """The run's own CPU and that of the programs it started (the agent program, rhythmock's
    server and its tools) are counted; a run that only waits uses almost none."""
    burn = "import time\nt = time.process_time()\nwhile time.process_time() - t < 1.0: pass\n"
    starter = ("import subprocess, sys\n"
               f"subprocess.run([sys.executable, '-c', {burn!r}])\n")       # the CPU is used by its child
    p = subprocess.Popen([sys.executable, "-c", starter])
    code, cpu, stopped = B._wait_and_count(p, 1e12, None)
    assert code == 0 and not stopped and cpu["total"] >= 0.9          # user + system: how it is split varies
    idle = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(1)"])
    assert B._wait_and_count(idle, 1e12, None)[1]["total"] < 0.5


def test_runs_at_the_same_time_and_their_cpu_time_in_the_results(tmp_path, stand_in):
    slowish = tmp_path / "slowish.toml"                    # the stand-in, after a pause, so that runs overlap
    slowish.write_text(stand_in.read_text().replace(
        f'command = {json.dumps([sys.executable, str(tmp_path / "stand_in.py")])}',
        f'command = {json.dumps([sys.executable, "-c", "import runpy, time; time.sleep(4); runpy.run_path(" + repr(str(tmp_path / "stand_in.py")) + ", run_name=chr(95)*2+chr(109)+chr(97)+chr(105)+chr(110)+chr(95)*2)"])}'))
    combos = B.combinations(B.cases(["inv", "nand2"]), [None], [None], [True], assistant="Stand-in")
    folder = tmp_path / "tb"
    printed = []
    t0 = __import__("time").time()
    B.run_battery(folder, combos, assistant=None, assistants_path=str(slowish), minutes=5, max_tokens=None,
                  max_calls=None, spice_vectors=0, out=printed.append, parallel=2)
    res = json.loads((folder / "results.json").read_text())
    assert [r["outcome"] for r in res] == ["correct", "correct"], printed
    starts = [l for l in printed if ": running (log:" in l]
    assert len(starts) == 2
    assert all(r["cpu_seconds"] > 0 and r["cpu"]["user"] > 0 for r in res)
    assert all(r["computer"]["cpu"] == B.computer()["cpu"] for r in res)
    # overlapping: the two runs together took less than one after the other would
    assert __import__("time").time() - t0 < sum(r["minutes"] for r in res) * 60
    results = (folder / "RESULTS.md").read_text()
    assert "2 run(s) at the same time" in results and f"Computer: {B.computer()['cpu']}" in results
    assert "| median CPU s |" in results and "| CPU s |" in results and "**CPU s**" in results
    assert (folder / "charts" / "cpu.png").exists()
    page = (folder / "runs" / combos[0]["key"] / "SUMMARY.md").read_text()
    assert "CPU time on this computer (s)" in page and "logical cores" in page


def test_programs_at_the_fixed_address_take_turns(tmp_path, stand_in):
    conf = tmp_path / "fixed.toml"                     # the stand-in, as if connected once at the fixed address
    conf.write_text(stand_in.read_text() + 'setup = "connect it once: stand-in mcp add rhythmock {mcp_url}"\n')
    combos = B.combinations(B.cases(["inv"]), [None], [None], [True], assistant="Stand-in")
    assert B._fixed_address_programs(combos, None, str(conf)) == {"Stand-in"}
    assert B._fixed_address_programs(combos, None, str(stand_in)) == set()


def test_runs_at_the_fixed_address_never_overlap(tmp_path, monkeypatch):
    """Found 2026-12-06: a collaborator's Antigravity test battery, eight runs at a time,
    had its runs reach each other's workspaces. A run gives its turn back when its agent
    ends (before grading); when it ended, it released the shared turn again, which by then
    the next run held, so a third started beside the second. The old way is kept here
    (SharedTurn) to show that this test sees the overlap."""
    import threading
    import time

    class SharedTurn(B._Turn):                         # before the fix: "is the turn taken?" by anyone
        def locked(self):
            return self.lock.locked()

        def release(self):
            self.held = False
            self.lock.release()

    def most_at_once(turn_class) -> int:
        monkeypatch.setattr(B, "_Turn", turn_class)
        monkeypatch.setattr(B, "_fixed_address_programs", lambda *a: {"P"})
        now, most, lock = [0], [0], threading.Lock()

        def agent_run(run_dir, c, *, release=None, **kw):   # as run_one: the agent, its turn back, grading
            with lock:
                now[0] += 1
                most[0] = max(most[0], now[0])
            time.sleep(0.2)
            with lock:
                now[0] -= 1
            if release is not None and release.locked():
                release.release()
            time.sleep(0.3)
            return None
        monkeypatch.setattr(B, "run_one", agent_run)
        combos = B.combinations(B.cases(["1"]), [None], [None], [True], assistant="P")
        B.run_battery(tmp_path / turn_class.__name__, combos, assistant=None, assistants_path=None, minutes=5,
                      max_tokens=None, max_calls=None, spice_vectors=0, out=lambda *_: None, parallel=4)
        return most[0]

    real = B._Turn
    assert most_at_once(SharedTurn) > 1                 # the bug: runs at the fixed address overlapped
    assert most_at_once(real) == 1


def test_programs_given_their_own_address_run_side_by_side_each_in_its_own_workspace(tmp_path, stand_in):
    """Asked 2026-12-06 (after the Antigravity overlap): Codex (ChatGPT) and Claude Code are
    given each run's own address, so their runs go side by side: each run's tool calls must
    reach its own workspace and no other."""
    conf = tmp_path / "own-address.toml"                # the stand-in, connected like Codex: its address per run
    conf.write_text(stand_in.read_text() + 'env = { RUN_ADDRESS = "{mcp_url}" }\n'
                    'setup = "only for your own sessions: stand-in mcp add rhythmock {mcp_url}"\n')
    combos = B.combinations(B.cases(["inv", "nand2", "xor2", "and_or"]), [None], [None], [True], assistant="Stand-in")
    assert B._fixed_address_programs(combos, None, str(conf)) == set()          # it does not take turns
    folder = tmp_path / "side-by-side"
    printed = []
    B.run_battery(folder, combos, assistant=None, assistants_path=str(conf), minutes=5, max_tokens=None,
                  max_calls=None, spice_vectors=0, out=printed.append, parallel=4)
    for c in combos:
        run = folder / "runs" / c["key"]
        res = json.loads((run / "result.json").read_text())
        calls = [json.loads(l) for l in (run / "workspace" / "activity.jsonl").read_text().splitlines()]
        designs = sorted(d.name for d in (run / "workspace").iterdir() if (d / "layout.json").exists())
        assert res["outcome"] == "correct", printed
        assert designs == [c["case"]["top"]], designs                           # only its own design
        assert {r.get("design") for r in calls if r.get("source") == "mcp"} == {c["case"]["top"]}
        assert sum(r.get("source") == "mcp" for r in calls) == res["tool_calls"]  # every call it made, here


def test_a_stop_with_several_runs_stops_them_all_and_grades_none(tmp_path, stand_in):
    slow = tmp_path / "slow.toml"
    slow.write_text(f'[[assistant]]\nname = "Slow"\ncommand = {json.dumps([sys.executable, "-c", "import time; time.sleep(300)"])}\n'
                    'verified = "the stand-in"\n')
    started = B.start({"cases": ["inv", "nand2", "xor2"], "use": [{"assistant": "Slow"}], "helpers": "on",
                       "minutes": 5, "parallel": 2}, str(slow))
    folder = Path(started["folder"])
    now = lambda: [r["state"] for r in B.progress(folder.name)["runs"]]
    assert _wait_until(lambda: now() == ["running", "running", "waiting"], 60), now()
    B.stop(folder.name)
    assert _wait_until(lambda: not B.running(folder), 150), "it did not stop"
    assert [b["done"] for b in B.overview()] == [0] and not list((folder / "runs").glob("*/result.json"))
    assert not (folder / "runs" / "1-trivial__xor2__Slow__default__default__helpers").exists()   # never started
    assert _wait_until(lambda: not _processes_mentioning(folder), 20), _processes_mentioning(folder)


# ------------------------------------------------- results that can be moved between computers

def test_a_test_battery_folder_can_be_moved_and_its_links_still_work(tmp_path, stand_in):
    """The owner: every result in its own folder, easy to analyse and to move between devices."""
    import re
    import shutil
    combos = B.combinations(B.cases(["inv"]), [None], [None], [True], assistant="Stand-in")
    here = tmp_path / "made-here" / "tb"
    B.run_battery(here, combos, assistant=None, assistants_path=str(stand_in), minutes=5, max_tokens=None,
                  max_calls=None, spice_vectors=0, out=lambda *_: None)
    there = tmp_path / "another-computer" / "copied"
    shutil.move(str(here), str(there))
    run = there / "runs" / combos[0]["key"]
    # the pages and results point at nothing where it was made (the agent-run records keep the
    # agent's own tool-call arguments as they were sent: a record of what happened)
    for f in (there / "RESULTS.md", there / "results.json", run / "SUMMARY.md", run / "result.json"):
        assert str(here) not in f.read_text(), f
    res = json.loads((run / "result.json").read_text())
    for key in ("log", "reasoning", "agent_run"):       # relative to the run's folder, and there
        assert not Path(res[key]).is_absolute() and (run / res[key]).exists(), key
    for page in (there / "RESULTS.md", run / "SUMMARY.md"):
        links = re.findall(r"\]\(([^)]+)\)", page.read_text())
        assert links and all((page.parent / link).exists() for link in links), (page, links)
    [summary] = run.glob("workspace/runs/*/summary.json")
    s = json.loads(summary.read_text())
    assert s["folder"] == "." and (summary.parent / s["workspace_path"]).resolve() == (run / "workspace").resolve()
    assert all((summary.parent / p).exists() for p in s["inputs"]) and s["inputs"]
    # the agent run's own folder has everything it did: its tool calls, its design as it ended, its files
    agent_run = summary.parent
    calls = [json.loads(l) for l in (agent_run / "activity.jsonl").read_text().splitlines()]
    assert {"synthesize", "auto_place", "auto_route", "design_status"} <= {c["tool"] for c in calls}
    assert s["kept_here"]["designs"] == ["designs/inv"] and (agent_run / "designs" / "inv" / "schematic.json").exists()
    assert sorted(s["inputs"]) == ["inputs/design.v", "inputs/tb.v"]


def test_a_misc_case_puts_its_regions_on_the_agents_layout(tmp_path, stand_in, monkeypatch):
    """A case with constraints.json (category misc): the run's server puts the regions on the
    agent's new layout, frozen; the request says so and adds the case's note; grading counts them."""
    src = B.cases(["inv"])[0]
    case = tmp_path / "tb" / "cases" / "misc" / "inv_boxed"
    case.mkdir(parents=True)
    for f in ("design.v", "tb.v"):
        shutil.copyfile(src["folder"] / f, case / f)
    (case / "case.toml").write_text((src["folder"] / "case.toml").read_text() + 'request_note = "Stay in the box."\n')
    regions = [{"kind": "keepin", "layers": "all", "bbox": [20, 20, 40, 40]},
               {"kind": "keepout", "layers": "all", "bbox": [20, 36, 24, 40]}]      # a corner of the box
    (case / "constraints.json").write_text(json.dumps({"constraints": regions}))
    monkeypatch.setenv("RHYTHMOCK_TEST_BATTERY_DIR", str(tmp_path / "tb"))
    chosen = B.cases(["misc"])
    assert [c["name"] for c in chosen] == ["inv_boxed"] and chosen[0]["constraints"] == case / "constraints.json"
    folder = tmp_path / "battery"
    B.run_battery(folder, B.combinations(chosen, [None], [None], [True]), assistant="stand",
                  assistants_path=str(stand_in), minutes=5, max_tokens=None, max_calls=None, spice_vectors=4,
                  out=lambda *_: None)
    [r] = json.loads((folder / "results.json").read_text())
    assert r["outcome"] == "correct" and r["region_violations"] == 0, r.get("why")
    run = folder / "runs" / r["key"]
    prompt = (run / "prompt.txt").read_text()
    assert "region constraints on the layout that you cannot remove" in prompt and "Stay in the box." in prompt
    layout = json.loads(next((run / "workspace").rglob("inv/layout.json")).read_text())
    assert [c["kind"] for c in layout["constraints"]] == ["keepin", "keepout"]
    assert layout.get("constraints_frozen") is True
