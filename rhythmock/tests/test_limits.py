"""A run cut off by the provider's usage limit is told from one that went wrong (limits.py),
and a test battery waits for the limit to reset, then runs it again; a queue runs test
batteries one after another, the most important first (testbattery.py)."""
import json
import os
import shutil
import sys
import time
from datetime import datetime

import pytest

from rhythmock import limits
from rhythmock import testbattery as B

NOW = datetime(2026, 12, 5, 20, 0).timestamp()        # 8 pm, local time


@pytest.mark.parametrize("words,reset", [
    ("Claude AI usage limit reached|1796529600", 1796529600),
    ("5-hour limit reached ∙ resets 11:40pm", datetime(2026, 12, 5, 23, 40).timestamp()),
    ("You've hit your limit · resets 3pm", datetime(2026, 12, 6, 15, 0).timestamp()),       # tomorrow
    ("Weekly limit reached ∙ resets Dec 11, 5pm", datetime(2026, 12, 11, 17, 0).timestamp()),
    ("You've hit your usage limit. Try again in 2 hours 13 minutes.", NOW + 2 * 3600 + 13 * 60),
    ("Rate limit reached; try again at 9:05 PM", datetime(2026, 12, 5, 21, 5).timestamp()),
    ("Error: 429 RESOURCE_EXHAUSTED: quota exceeded", None),
    # Codex today (an ordinal day and a year)
    ("You've hit your usage limit. Upgrade to Pro, or try again at Apr 30th, 2027 11:21 AM.",
     datetime(2027, 4, 30, 11, 21).timestamp()),
    ("You've hit your usage limit. Try again in 1 day 3 hours.", NOW + 27 * 3600),
    # Gemini CLI and Antigravity
    ("RESOURCE_EXHAUSTED (code 429): You have exhausted your capacity on this model. "
     "Your quota will reset after 144h24m50s.", NOW + 144 * 3600 + 24 * 60 + 50),
    ("Model quota exhausted, resetting in 85h 38m", NOW + 85 * 3600 + 38 * 60),
    ("429 Too Many Requests. Please retry in 41.2s.", NOW + 41.2),
    ("Usage limit reached; try again at 21:30", datetime(2026, 12, 5, 21, 30).timestamp()),
])
def test_a_usage_limit_and_when_it_resets_are_read_from_the_last_words(words, reset):
    cut = limits.cut_off(["Working on it.", words], succeeded=False, now=NOW)
    assert cut and cut["why"] == words.strip()
    assert cut["resets_at"] == pytest.approx(reset) if reset else cut["resets_at"] is None


def test_a_zone_in_the_message_is_used():
    at = limits.reset_time("You've hit your limit · resets 11:40pm (America/New_York)", now=NOW)
    from zoneinfo import ZoneInfo
    assert datetime.fromtimestamp(at, ZoneInfo("America/New_York")).strftime("%H:%M") == "23:40"


@pytest.mark.parametrize("fmt,lines", [
    ("codex-json", ['{"type":"item.completed","item":{"type":"agent_message","text":"I will place the cells now."}}',
                    '{"type":"error","message":"You\'ve hit your usage limit. Try again in 2 hours 5 minutes."}',
                    '{"type":"turn.failed","error":{"message":"You\'ve hit your usage limit."}}']),
    ("gemini-stream-json", ['{"type":"message","role":"assistant","content":"Placing the cells.","delta":true}',
                            '{"type":"error","message":"RESOURCE_EXHAUSTED (code 429): Your quota will reset '
                            'after 2h31m14s."}']),
    ("claude-stream-json", ['{"type":"assistant","message":{"content":[{"type":"text","text":"Placing."}]}}',
                            "Claude AI usage limit reached|1796529600"]),
])
def test_a_limit_reported_after_the_agent_s_last_message_is_seen(fmt, lines):
    """Programs that write JSON report the limit after the agent's last message, as an error
    or on stderr: the last words include it, so the run is set aside and run again (found
    2026-12-06: only Claude Code's limit message was read)."""
    from rhythmock.agentlog import AgentStream
    from rhythmock.autorun import _last_words
    stream = AgentStream(fmt)
    for l in lines:
        stream.feed(l)
    last = _last_words({"stream": stream}, lines)
    cut = limits.cut_off(last, succeeded=False, now=NOW)
    assert cut, last
    assert last[0].startswith(("I will", "Placing")), last          # the agent's own words come first


def test_a_run_that_succeeded_or_says_nothing_of_a_limit_is_not_cut_off():
    assert limits.cut_off(["hit your limit"], succeeded=True) is None
    assert limits.cut_off(["DRC is clean; the cell is within the area limit we set"], succeeded=False) is None
    assert limits.wait_until(None, now=NOW) == NOW + limits.UNKNOWN_WAIT_S
    assert limits.wait_until({"resets_at": NOW + 100}, now=NOW) == NOW + 100 + limits.MARGIN_S


# A stand-in agent that is cut off by a "usage limit" the first time, and works the second.
LIMITED = r'''
import os, re, sys, time
from pathlib import Path
from rhythmock import client
mark = Path(os.environ["LIMIT_MARK"])
asked = [f for f in os.environ.get("PAUSE_FILES", "").split(os.pathsep) if f]
for f in asked:
    Path(f).write_text("{}")                        # the owner pauses the test battery while this run works
if asked:
    time.sleep(120)                                 # ... and it is stopped meanwhile
if not mark.exists():
    mark.write_text("once")
    client.call_tool(os.environ["RHYTHMOCK_MCP_URL"], "pdk_info", {})
    print("Claude AI usage limit reached|" + os.environ["LIMIT_RESET"], flush=True)
    sys.exit(1)
url, prompt = os.environ["RHYTHMOCK_MCP_URL"], os.environ["RHYTHMOCK_PROMPT"]
design = next(p for p in re.findall(r"Provided file: (\S+)", prompt) if p.endswith("design.v"))
top = re.search(r"top module (\w+)", prompt).group(1)
for tool, args in (("synthesize", {"top": top, "verilog_path": design}), ("auto_place", {}),
                   ("add_power_straps", {}), ("auto_route", {})):
    client.call_tool(url, tool, {"design": top, **args})
'''

needs_sims = pytest.mark.skipif(not (shutil.which("iverilog") and shutil.which("ngspice")),
                                reason="needs Icarus Verilog and ngspice (both come with pixi)")


@pytest.fixture()
def limited(tmp_path, monkeypatch):
    agent = tmp_path / "limited.py"
    agent.write_text(LIMITED)
    conf = tmp_path / "assistants.toml"
    conf.write_text(f'[[assistant]]\nname = "Limited"\ncommand = {json.dumps([sys.executable, str(agent)])}\n'
                    'verified = "the stand-in"\n')
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")
    monkeypatch.setenv("LIMIT_MARK", str(tmp_path / "limit-seen"))
    monkeypatch.setenv("LIMIT_RESET", str(int(time.time()) + 2))       # resets in two seconds
    monkeypatch.setattr(limits, "MARGIN_S", 0)
    return conf


def _battery(folder, conf, **kw):
    combos = B.combinations(B.cases(["inv"]), [None], [None], [True])
    return combos, B.run_battery(folder, combos, assistant="Limited", assistants_path=str(conf), minutes=5,
                                 max_tokens=None, max_calls=None, spice_vectors=4, out=lambda *_: None, **kw)


@needs_sims
def test_a_cut_off_run_is_not_graded_and_runs_again_after_the_reset(tmp_path, limited):
    combos, done = _battery(tmp_path / "b", limited)
    key = combos[0]["key"]
    res = json.loads((tmp_path / "b" / "runs" / key / "result.json").read_text())
    assert done["runs"] == 1 and res["outcome"] == "correct"            # graded once: the second attempt
    [aside] = (tmp_path / "b" / "stopped").iterdir()                    # the cut-off attempt, kept, not graded
    assert aside.name.endswith("-cut-off") and not (aside / "result.json").exists()
    assert "usage limit" in json.loads((aside / "cut_off.json").read_text())["why"]
    assert not (tmp_path / "b" / "waiting.json").exists()


@needs_sims
def test_without_waiting_it_stops_and_carries_on_later(tmp_path, limited):
    combos, done = _battery(tmp_path / "b", limited, wait_for_limits=False)
    key = combos[0]["key"]
    assert done["runs"] == 0 and not (tmp_path / "b" / "runs" / key / "result.json").exists()
    combos, done = _battery(tmp_path / "b", limited)                    # carrying on: run again, graded
    assert done["runs"] == 1


@needs_sims
def test_the_queue_runs_its_test_batteries_in_order(tmp_path, monkeypatch, limited):
    monkeypatch.setattr(B, "results_root", lambda: tmp_path)
    (tmp_path / "limit-seen").write_text("no limit in this test")
    for name, case in (("second", "inv"), ("first", "nand2")):
        combos = B.combinations(B.cases([case]), [None], [None], [True])
        B.prepare(tmp_path / name, combos, assistant="Limited", assistants_path=str(limited), minutes=5,
                  max_tokens=None, max_calls=None, spice_vectors=4, pdk=None, parallel=1)
        B.queue_add(tmp_path / name)
    assert B.queue_names() == ["second", "first"]
    assert B.queue_move("first", "up") == ["first", "second"]          # the more important one first
    assert [b["state"] for b in B.queue_view()["batteries"]] == ["queued", "queued"]
    order = []
    assert B.run_queue(out=lambda line: order.append(line)) == 0
    started = [l for l in order if "===== " in l]
    assert "test battery first" in started[0] and "test battery second" in started[1]
    assert B.finished(tmp_path / "first") and B.finished(tmp_path / "second")
    assert "every queued test battery is finished" in order[-1]
    assert B.queue_move("second", "remove") == ["first"] and (tmp_path / "second").is_dir()


# A stand-in agent that keeps its conversations, as the real programs do: per folder it was
# started in, under the id it reports; given --resume <id>, it carries on from what it did.
PAUSABLE = r'''
import json, os, re, sys, time, uuid
from pathlib import Path
from rhythmock import client
def emit(d):
    print(json.dumps(d), flush=True)
url, args = os.environ["RHYTHMOCK_MCP_URL"], sys.argv[1:]
memory = Path.cwd() / ".conversations"
if "--resume" in args:
    sid = args[args.index("--resume") + 1]
    emit({"type": "system", "subtype": "init", "session_id": sid, "model": "stand-in"})
    with open(os.environ["RESUMED_LOG"], "a") as f:
        f.write(f"{sid} {Path.cwd()} {(memory / sid).exists()}\n")
    top = (memory / sid).read_text()                # fails, as a real program would, from another folder
    for tool in ("auto_place", "add_power_straps", "auto_route"):
        client.call_tool(url, tool, {"design": top})
    emit({"type": "assistant", "message": {"content": [{"type": "text", "text": f"Carried on: {top} is done."}]}})
    emit({"type": "result", "is_error": False, "result": "done", "num_turns": 2, "total_cost_usd": 0.02,
          "usage": {"input_tokens": 200, "output_tokens": 20}})
    sys.exit(0)
sid = str(uuid.uuid4())
emit({"type": "system", "subtype": "init", "session_id": sid, "model": "stand-in"})
prompt = os.environ["RHYTHMOCK_PROMPT"]
design = next(p for p in re.findall(r"Provided file: (\S+)", prompt) if p.endswith("design.v"))
top = re.search(r"top module (\w+)", prompt).group(1)
client.call_tool(url, "synthesize", {"design": top, "top": top, "verilog_path": design})
memory.mkdir(exist_ok=True)
(memory / sid).write_text(top)
asked = [f for f in os.environ.get("PAUSE_FILES", "").split(os.pathsep) if f]
for f in asked:
    Path(f).write_text("{}")                        # the owner pauses the test battery now
if asked:
    time.sleep(120)                                 # ... and this run is stopped part-way
for tool in ("auto_place", "add_power_straps", "auto_route"):
    client.call_tool(url, tool, {"design": top})
emit({"type": "result", "is_error": False, "result": "done", "num_turns": 1, "total_cost_usd": 0.01,
      "usage": {"input_tokens": 100, "output_tokens": 10}})
'''


@pytest.fixture()
def pausable(tmp_path, monkeypatch):
    agent = tmp_path / "pausable.py"
    agent.write_text(PAUSABLE)
    conf = tmp_path / "assistants.toml"
    conf.write_text(f'[[assistant]]\nname = "Pausable"\ncommand = {json.dumps([sys.executable, str(agent)])}\n'
                    'output = "claude-stream-json"\nresume_args = ["--resume", "{session}"]\n'
                    'verified = "the stand-in"\n')
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")
    monkeypatch.setenv("RESUMED_LOG", str(tmp_path / "resumed.log"))
    return conf


@needs_sims
def test_a_pause_keeps_the_runs_in_progress_and_carrying_on_continues_their_conversations(
        tmp_path, monkeypatch, pausable):
    """Asked for 2026-12-06: a graceful stop pauses the runs in progress (they are not
    finished, nor thrown away); when the test battery carries on, each continues in its
    agent's own conversation, started from the same folder, and is graded on all of it."""
    monkeypatch.setattr(B, "results_root", lambda: tmp_path)
    folder = tmp_path / "b"
    combos = B.combinations(B.cases(["inv", "nand2"]), [None], [None], [True])
    run = lambda **kw: B.run_battery(folder, combos, assistant="Pausable", assistants_path=str(pausable), minutes=5,
                                     max_tokens=None, max_calls=None, spice_vectors=4, **kw)
    monkeypatch.setenv("PAUSE_FILES", str(B.pause_file(folder)))
    said = []
    done = run(out=said.append)
    first, second = (folder / "runs" / c["key"] for c in combos)
    paused = json.loads((first / "paused.json").read_text())
    assert done["paused"] and done["runs"] == 0 and any("pause asked" in l for l in said)
    assert not (first / "result.json").exists() and not second.exists()             # paused; the next never started
    assert paused["session"] and paused["agent_workdir"] and len(paused["parts"]) == 1
    assert [r["state"] for r in B.progress("b")["runs"]] == ["paused", "waiting"]
    assert [b["state"] for b in B.overview() if b["name"] == "b"] == ["paused"]
    monkeypatch.delenv("PAUSE_FILES")
    said = []
    done = run(out=said.append)
    assert not done["paused"] and done["runs"] == 2 and not (first / "paused.json").exists()
    assert any("continuing after its pause" in l for l in said)
    sid, cwd, knew = (tmp_path / "resumed.log").read_text().split()
    assert sid == paused["session"] and cwd == paused["agent_workdir"] and knew == "True"   # its own conversation
    res = json.loads((first / "result.json").read_text())
    assert res["outcome"] == "correct" and res["pauses"] == 1 and res["tool_calls"] >= 4    # both parts counted
    assert len(res["agent_runs"]) == 2 and res["minutes"] >= paused["parts"][0]["minutes"]


@needs_sims
def test_a_paused_run_of_a_program_that_cannot_continue_starts_over(tmp_path, monkeypatch, limited):
    """The stand-in cannot continue a conversation (no resume_args), so its paused run starts over, and the
    log says why; the queue pauses with it, and started again, carries on."""
    monkeypatch.setattr(B, "results_root", lambda: tmp_path)
    (tmp_path / "limit-seen").write_text("no limit in this test")
    for name, case in (("first", "inv"), ("second", "nand2")):
        combos = B.combinations(B.cases([case]), [None], [None], [True])
        B.prepare(tmp_path / name, combos, assistant="Limited", assistants_path=str(limited), minutes=5,
                  max_tokens=None, max_calls=None, spice_vectors=4, pdk=None, parallel=1)
        B.queue_add(tmp_path / name)
    (tmp_path / "queue-process").mkdir()                                # made when the queue starts
    monkeypatch.setenv("PAUSE_FILES", os.pathsep.join(str(B.pause_file(tmp_path / n)) for n in
                                                      ("queue-process", "first")))   # as queue_pause() writes them
    said = []
    assert B.run_queue(out=said.append) == 0
    assert "The queue paused" in said[-1] and not (tmp_path / "second" / "runs").exists(), said
    assert B.queue_names() == ["first", "second"] and [b["state"] for b in B.queue_view()["batteries"]] == \
        ["paused", "queued"]
    monkeypatch.delenv("PAUSE_FILES")
    said = []
    assert B.run_queue(out=said.append) == 0
    assert any("cannot continue a conversation (no resume_args" in l and "starts over" in l for l in said), said
    assert B.finished(tmp_path / "first") and B.finished(tmp_path / "second")
    assert list((tmp_path / "first" / "stopped").iterdir())             # the paused attempt is kept


def test_the_page_queues_a_test_battery_and_shows_the_queue(pdk, tmp_path, monkeypatch, limited):
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser
    from rhythmock.api import Session
    from rhythmock.ui import serve
    monkeypatch.setattr(B, "results_root", lambda: tmp_path / "results")
    httpd = serve(Session(pdk, tmp_path / "ws"), port=0, block=False, assistants_path=limited)
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{httpd.server_address[1]}")
            page.click("#tabs [data-tab=assist]")
            page.wait_for_selector("#tbuses .tbuse select option", state="attached")
            page.click("#tbnew summary")
            page.uncheck("#tbcats input[value='1-trivial']")
            page.fill("#tbnames", "inv")
            page.fill("#tbname", "important")
            page.click("#tbqueueadd")
            page.wait_for_selector("#tbqueue .card", timeout=15_000)
            card = page.inner_text("#tbqueue")
            assert "The queue" in card and "important" in card and "0 of 1" in card and "Start the queue" in card
            assert B.queue_names()[0].endswith("-important") and "queued" in page.inner_text("#tball")
            page.click("#tbqueue [data-q=remove]")
            page.wait_for_function("!document.querySelector('#tbqueue .card')")
            assert B.queue_names() == [] and not errors, errors
            browser.close()
    finally:
        httpd.shutdown()


def test_a_run_whose_port_is_taken_meanwhile_starts_its_server_on_another(tmp_path, monkeypatch):
    """A port free when chosen, taken by another program before the run's server binds it:
    the server exits, the other answers there. The run must notice and use another port."""
    import socket
    from rhythmock import autorun
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    port = taken.getsockname()[1]
    real = autorun._free_port
    calls = []
    monkeypatch.setattr(autorun, "_free_port", lambda start: (calls.append(start), port if len(calls) == 1 else real(start))[1])
    ws = tmp_path / "ws"
    ws.mkdir()
    folder = tmp_path / "run"
    folder.mkdir()
    conf = tmp_path / "a.toml"
    conf.write_text("")
    try:
        server, log, got, ui = autorun._own_server(ws, folder, conf, None, port, 0)
        try:
            assert got != port and autorun._ours(server, got, settle_s=0.2)
        finally:
            autorun._stop(server, ws)
            log.close()
    finally:
        taken.close()


@pytest.mark.parametrize("cores,free_gb,expected", [
    (12, 41.0, 4), (20, 30.0, 6), (8, 16.0, 2), (4, 8.0, 1), (2, 4.0, 1),
    (64, 200.0, 8),            # never more than 8 by default
    (20, 4.0, 2),              # little free memory: fewer
    (12, None, 4),             # memory unknown: by the cores alone
])
def test_the_default_number_of_runs_at_once_suits_the_computer(monkeypatch, cores, free_gb, expected):
    import os
    monkeypatch.setattr(os, "cpu_count", lambda: cores)
    monkeypatch.setattr(B, "_free_memory_gb", lambda: free_gb)
    assert B.default_parallel() == expected


ANTIGRAVITY_DENIED = ('jetski: no output produced — a tool required the "read_file" permission that headless mode '
                      'cannot prompt for, so it was auto-denied. Add an allow-rule under permissions.allow in '
                      'settings.json (e.g. read_file(<target>)).')


def test_a_run_the_agent_program_stopped_itself_is_documented_as_such(tmp_path):
    """The owner, 2026-12-06: a failure for a reason internal to the program or its provider
    (a denied permission) is said so in the results. Seen in a collaborator's Antigravity runs."""
    assert limits.program_problem(["I placed the cells.", ANTIGRAVITY_DENIED]) == ANTIGRAVITY_DENIED[:400]
    assert limits.program_problem(["Error: not logged in. Please log in with `agy login`."])
    assert limits.program_problem([ANTIGRAVITY_DENIED], succeeded=True) is None            # it finished anyway
    assert limits.program_problem(["DRC is not clean at the pin vias; LVS matches."]) is None
    assert limits.program_problem(["You've hit your usage limit. Try again in 2 hours."]) is None   # a cut-off instead
    run = {"key": "1-trivial__nand2__Antigravity__default__default__helpers", "case": "nand2", "category": "1-trivial",
           "title": "nand", "chosen_agent": "Antigravity", "assistant": "Antigravity", "model": "default",
           "effort": "default", "helpers": True, "minutes": 0.7, "outcome": "unfinished", "why": "no layout",
           "program_problem": ANTIGRAVITY_DENIED}
    run = B._gist(run)
    assert "the agent program reported: jetski" in run["why"] and "the agent program reported" in run["gist"]
    assert "| stopped by the agent program itself | jetski" in B.summary_page(run)
    (tmp_path / "battery.json").write_text("{}")
    B.write_results(tmp_path, [run], {"minutes": 30, "spice_vectors": 24})
    page = (tmp_path / "RESULTS.md").read_text()
    assert "## Stopped by the agent program itself" in page and "read_file" in page
