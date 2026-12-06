"""The Assistant tab: any AI agent program listed in assistants.toml, started on request.
A stand-in "assistant" (a few lines of Python) plays the agent; no provider is involved."""
import http.client
import json
import sys
import time
from pathlib import Path

import pytest

from rhythmock import assistants as A
from rhythmock.api import Session

ECHO = [sys.executable, "-c", "import sys; print('got:', sys.argv[1].splitlines()[-1]); print('argc', len(sys.argv))"]
STDIN = [sys.executable, "-c", "import sys; t = sys.stdin.read(); print('stdin:', t.splitlines()[-1])"]
SLOW = [sys.executable, "-c", "import time\nfor i in range(300):\n    print('tick', i, flush=True); time.sleep(0.1)"]


def toml_list(cmd):
    return "[" + ", ".join(json.dumps(c) for c in cmd) + "]"


def write(path, *entries):
    path.write_text("".join(f'[[assistant]]\nname = "{n}"\ncommand = {toml_list(c)}\n{extra}\n' for n, c, extra in entries))
    return path


def wait(runner, timeout=20):
    t0 = time.time()
    while runner.status()["run"]["running"]:
        assert time.time() - t0 < timeout, "the assistant did not finish"
        time.sleep(0.05)
    return runner.status()


def test_config_is_provider_agnostic_and_checked(tmp_path):
    assert A.load(tmp_path / "none.toml") == []
    f = write(tmp_path / "a.toml", ("Echo", ECHO + ["{prompt}"], ""), ("Missing", ["no-such-agent-program", "{prompt}"], ""))
    got = A.load(f)
    assert [a["name"] for a in got] == ["Echo", "Missing"] and got[0]["found"] and not got[1]["found"]
    (tmp_path / "bad.toml").write_text('[[assistant]]\nname = "x"\ncommand = "a string"\n')
    with pytest.raises(A.AssistantError, match="list of strings"):
        A.load(tmp_path / "bad.toml")
    write(tmp_path / "dup.toml", ("x", ECHO, ""), ("x", ECHO, ""))
    with pytest.raises(A.AssistantError, match="two assistants"):
        A.load(tmp_path / "dup.toml")


def test_the_request_is_one_argument_with_context_or_goes_to_stdin(tmp_path):
    f = write(tmp_path / "a.toml", ("Echo", ECHO + ["{prompt}"], ""), ("Stdin", STDIN, ""), ("Raw", ECHO + ["{prompt}"], "context = false"))
    got = {a["name"]: a for a in A.load(f)}
    r = A.Runner(tmp_path)
    r.start(got["Echo"], "make it wider; rm -rf / ; $(boom)", "counter4", {"id": "S1", "type": "rect", "layer": "metal1"}, "http://127.0.0.1:8765/mcp")
    st = wait(r)
    assert "got: make it wider; rm -rf / ; $(boom)" in st["lines"] and "argc 2" in st["lines"]   # one argument, no shell
    prompt = A.build_prompt("x", "counter4", {"id": "S1", "type": "rect"}, "http://127.0.0.1:8765/mcp")
    assert 'design "counter4"' in prompt and "'id': 'S1'" in prompt and "8765/mcp" in prompt
    r.start(got["Stdin"], "hello there", None, None, None)
    assert "stdin: hello there" in wait(r)["lines"]
    r.start(got["Raw"], "just this", None, None, None)
    assert "got: just this" in wait(r)["lines"]
    assert A.build_prompt("just this", "d", None, None, context=False) == "just this"


def test_one_run_at_a_time_stop_and_timeout(tmp_path):
    f = write(tmp_path / "a.toml", ("Slow", SLOW, ""), ("Short", SLOW, "timeout_s = 1"))
    got = {a["name"]: a for a in A.load(f)}
    r = A.Runner(tmp_path)
    r.start(got["Slow"], "go", None, None, None)
    with pytest.raises(A.AssistantError, match="still working"):
        r.start(got["Slow"], "again", None, None, None)
    time.sleep(0.4)
    assert r.stop() == {"stopped": True}
    st = wait(r)
    assert st["run"]["stopped"] and "[rhythmock: stopped by the owner]" in st["lines"] and len(st["lines"]) < 50
    r.start(got["Short"], "go", None, None, None)
    assert any("stopped after 1 s" in l for l in wait(r)["lines"])


def test_health_check_installed_starts_connected(tmp_path):
    """The free check: on PATH? starts (--version)? connected to rhythmock (check command)?"""
    yes = [sys.executable, "-c", "print('rhythmock  http://127.0.0.1:8765/mcp  connected')"]
    no = [sys.executable, "-c", "print('No MCP servers configured')"]
    f = tmp_path / "a.toml"
    f.write_text(f'''
[[assistant]]
name = "Connected"
command = {toml_list(ECHO + ["{prompt}"])}
check = {toml_list(yes)}
[[assistant]]
name = "Unconnected"
command = {toml_list(ECHO + ["{prompt}"])}
check = {toml_list(no)}
setup = "my-agent mcp add rhythmock {{mcp_url}}"
[[assistant]]
name = "Self-connecting"
command = {toml_list(ECHO + ["--mcp", "{mcp_url}", "{prompt}"])}
[[assistant]]
name = "Unknown"
command = {toml_list(ECHO + ["{prompt}"])}
[[assistant]]
name = "Missing"
command = ["no-such-agent-program", "{{prompt}}"]
install = "https://example.com/get-it"
''')
    h = {x["name"]: x for x in A.health_all(A.load(f), "http://127.0.0.1:9999/mcp", tmp_path)}
    assert h["Connected"]["ready"] and h["Connected"]["connected"] and h["Connected"]["version"].startswith("Python")
    u = h["Unconnected"]
    assert not u["ready"] and u["connected"] is False and "my-agent mcp add rhythmock http://127.0.0.1:9999/mcp" in u["hint"]
    assert h["Self-connecting"]["connected"] and h["Self-connecting"]["ready"]
    assert h["Unknown"]["connected"] is None and h["Unknown"]["ready"] and "Test" in h["Unknown"]["connection"]
    m = h["Missing"]
    assert m["installed"] is False and not m["ready"] and "https://example.com/get-it" in m["hint"]
    (tmp_path / "bad.toml").write_text('[[assistant]]\nname = "x"\ncommand = ["a"]\ncheck = "a string"\n')
    with pytest.raises(A.AssistantError, match="check must be a list"):
        A.load(tmp_path / "bad.toml")


def _logs_a_call(tool):
    """A stand-in agent that 'calls rhythmock': it appends what the MCP server would log."""
    return [sys.executable, "-c", "import json, sys, os; open(os.environ['WS'] + '/activity.jsonl', 'a').write("
            f"json.dumps({{'source': 'mcp', 'tool': '{tool}', 'ok': True, 't': 'now'}}) + '\\n'); print('done')"]


def test_runs_report_agent_calls_and_warn_when_there_were_none(tmp_path, monkeypatch):
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "activity.jsonl").write_text('{"source": "mcp", "tool": "old_call", "ok": true}\n')   # before the run
    monkeypatch.setenv("WS", str(ws))
    f = write(tmp_path / "a.toml", ("Works", _logs_a_call("list_designs"), ""), ("Silent", ECHO + ["{prompt}"], ""),
              ("Fails", [sys.executable, "-c", "import sys; print('no permission'); sys.exit(3)"], ""),
              ("NeedsUrl", ECHO + ["{mcp_url}", "{prompt}"], ""))
    got = {a["name"]: a for a in A.load(f)}
    r = A.Runner(tmp_path, ws)
    r.start(got["Works"], "", None, None, None, test=True)
    st = wait(r)
    assert st["calls"]["n"] == 1 and st["calls"]["recent"][0]["tool"] == "list_designs"     # not the old one
    assert st["test_result"]["passed"] and st["warnings"] == []
    # an agent that is not connected, or was refused the tools, still exits 0: say so
    r.start(got["Silent"], "", None, None, None, test=True)
    st = wait(r)
    assert st["run"]["exit_code"] == 0 and st["calls"]["n"] == 0 and not st["test_result"]["passed"]
    assert any("made no rhythmock calls" in w for w in st["warnings"]) and "never called rhythmock" in st["test_result"]["verdict"]
    r.start(got["Fails"], "do it", None, None, None)
    assert any("exit code 3" in w for w in wait(r)["warnings"])
    with pytest.raises(A.AssistantError, match="pixi run ui"):           # no MCP server to point it at
        r.start(got["NeedsUrl"], "do it", None, None, None)


def _req(port, method, path, body=None, headers=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    c.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers or {})
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


def test_the_web_server_runs_assistants_only_for_its_own_page(pdk, tmp_path):
    from rhythmock.ui import serve
    f = write(tmp_path / "assistants.toml", ("Echo", ECHO + ["{prompt}"], ""))
    httpd = serve(Session(pdk, tmp_path / "ws"), port=0, block=False, assistants_path=f)
    port = httpd.server_address[1]
    try:
        st, j = _req(port, "GET", "/api/assistants")
        assert st == 200 and [{k: x[k] for k in ("name", "program", "found", "models", "output")}
                              for x in j["assistants"]] == \
            [{"name": "Echo", "program": sys.executable, "found": True, "models": False, "output": "text"}]
        assert j["assistants"][0]["untested"][0].startswith('WARNING: "Echo" has not been tested')
        ask = {"name": "Echo", "request": "hi"}
        # another web site in the same browser, and a DNS-rebinding name, are refused
        assert _req(port, "POST", "/api/assistant/ask", ask, {"Origin": "https://evil.example"})[0] == 403
        assert _req(port, "POST", "/api/assistant/ask", ask, {"Host": f"evil.example:{port}"})[0] == 403
        assert _req(port, "POST", "/api/call", {"method": "list_designs", "args": {}},
                    {"Origin": "https://evil.example"})[0] == 403
        assert _req(port, "POST", "/api/assistant/ask", {"name": "Nope", "request": "hi"})[0] == 400
        st, j = _req(port, "POST", "/api/assistant/ask", ask, {"Origin": f"http://127.0.0.1:{port}"})
        assert st == 200 and j["result"]["name"] == "Echo"
        t0 = time.time()
        while True:
            st, j = _req(port, "GET", "/api/assistant/run?since=0")
            if not j["run"]["running"]:
                break
            assert time.time() - t0 < 20
            time.sleep(0.05)
        assert "got: hi" in j["lines"] and j["run"]["exit_code"] == 0
        st, j = _req(port, "GET", "/api/assistants/check")
        assert st == 200 and j["results"][0]["name"] == "Echo" and j["results"][0]["installed"]
        # approvals: answered only by the page (no MCP tool), and not by another site
        from rhythmock.approvals import Approvals
        assert _req(port, "POST", "/api/approvals/settings", {"ask": True}, {"Origin": "https://evil.example"})[0] == 403
        assert _req(port, "POST", "/api/approvals/settings", {"ask": True})[0] == 200
        ap = Approvals(tmp_path / "ws")
        rid = ap.request("layout_clear", {"design": "d"})
        st, j = _req(port, "GET", "/api/approvals")
        assert j["ask"] and j["pending"][0]["id"] == rid and j["pending"][0]["tool"] == "layout_clear"
        assert _req(port, "POST", "/api/approvals/answer", {"id": rid, "allow": False}, {"Origin": "https://evil.example"})[0] == 403
        assert _req(port, "POST", "/api/approvals/answer", {"id": rid, "allow": False})[1]["result"]["answered"]
        assert ap.wait(rid)["allow"] is False
        _req(port, "POST", "/api/approvals/settings", {"ask": False})
    finally:
        httpd.shutdown()


def test_the_assistant_tab_in_a_browser(pdk, tmp_path, monkeypatch):
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser
    from rhythmock.ui import serve
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")             # about the page, not the deck
    S = Session(pdk, tmp_path / "ws")
    S.layout_add_shapes("d", [{"type": "rect", "layer": "metal1", "bbox": [0, 0, 2, 1]}])
    f = write(tmp_path / "assistants.toml", ("Echo", ECHO + ["{prompt}"],
                                              'model_args = ["--model", "{model}"]\nmodels = ["m1", "m2"]\n'
                                              'effort_args = ["--effort", "{effort}"]\nefforts = ["low", "high"]'))
    with_one = serve(Session(pdk, tmp_path / "ws"), port=0, block=False, assistants_path=f)
    without = serve(Session(pdk, tmp_path / "ws"), port=0, block=False, assistants_path=tmp_path / "none.toml")
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors = []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.goto(f"http://127.0.0.1:{without.server_address[1]}")
            page.click("#tabs [data-tab=assist]")
            page.wait_for_function("document.getElementById('anone').innerText.includes('has none')")
            assert page.is_disabled("#bask")

            page.goto(f"http://127.0.0.1:{with_one.server_address[1]}")
            assert page.inner_text("#tabs [data-tab=assist]") == "AI agents"
            assert page.inner_text("#tabs [data-tab=agent]") == "Activity"
            page.click("#agent")                                      # the header's agent badge leads here
            page.wait_for_function("document.getElementById('aname').options.length == 1")
            assert page.is_visible("#pane-assist")
            steps = page.inner_text("ol.steps")
            assert "Pick an agent" in steps and "Type the task" in steps and "Press Run" in steps
            page.wait_for_selector("#ahealth .hrow[data-agent=Echo] >> text=installed; press Test")
            row = page.inner_text("#ahealth .hrow[data-agent=Echo]")
            assert "untested" in row and "Use" in row
            other = page.inner_text("#aother")
            assert 'agent prompt "your task" -a "Echo"' in other and "report --all" in other and "/mcp" in other
            page.click("#ahealth .hrow[data-agent=Echo] button:has-text('Use')")
            # the model menu: its default, the entry's models, other... with a box for any name
            page.wait_for_function("document.getElementById('amodel').options.length == 4")
            menu = page.eval_on_selector_all("#amodel option", "os=>os.map(o=>o.textContent)")
            assert menu == ["(its default)", "m1", "m2", "other..."] and not page.is_visible("#amodelother")
            page.select_option("#amodel", "__other")
            assert page.is_visible("#amodelother")
            page.fill("#amodelother", "m9")
            assert page.evaluate("modelChoice()") == "m9"
            page.select_option("#amodel", "m1")                       # the model reaches the program's command
            assert not page.is_visible("#amodelother") and page.evaluate("modelChoice()") == "m1"
            assert page.eval_on_selector_all("#aeffort option", "os=>os.map(o=>o.textContent)") == ["(its default)", "low", "high"]
            page.select_option("#aeffort", "high")                   # ... and so does the effort level
            assert "(untested)" in page.inner_text("#aname")                    # an entry without "verified"
            assert 'has not been tested with rhythmock' in page.inner_text("#auntested")
            page.fill("#areq", "Please check the metal1 rectangle.")
            page.keyboard.press("Control+Enter")
            page.wait_for_function("document.getElementById('astat').innerText.includes('finished')")
            assert "got: Please check the metal1 rectangle." in page.inner_text("#aout")
            assert "argc 6" in page.inner_text("#aout")                          # ... --model m1 --effort high
            assert "made no rhythmock calls" in page.inner_text("#awarn")           # the stand-in never calls rhythmock
            assert "unknown (not known: the program's output is plain text" in page.inner_text("#atokens")
            assert "has not been tested" in page.inner_text("#arununtested")      # beside the run, too
            page.wait_for_function("document.getElementById('ahealth').innerText.includes('Echo')")
            # an agent's change waits for the owner: the box shows on any tab
            from rhythmock.approvals import Approvals
            ap = Approvals(tmp_path / "ws")
            page.check("#apask")
            t0 = time.time()
            while not ap.asking():
                assert time.time() - t0 < 10
                time.sleep(0.05)
            page.click("#tabs [data-tab=layout]")
            rid = ap.request("layout_delete", {"design": "d", "ids": ["S1"]})
            page.wait_for_selector("#apbar >> text=An agent wants to run layout_delete")
            page.click("#apallow")
            assert ap.wait(rid)["allow"]
            page.wait_for_selector("#apbar", state="hidden")
            ap.set_asking(False)
            assert errors == [], errors
            browser.close()
    finally:
        with_one.shutdown()
        without.shutdown()


def test_a_task_from_the_page_leaves_a_run_folder(tmp_path):
    """Like `agent prompt`: summary (with tokens), full log, reasoning log; a Test run leaves none."""
    from rhythmock import workspaces as W
    ws = tmp_path / "ws"
    ws.mkdir()
    (ws / "activity.jsonl").write_text("")
    (ws / "runs" / "web").mkdir(parents=True)                  # where page agents start: not a run
    code = ("import json, sys\n"
            "print(json.dumps({'type': 'assistant', 'message': {'id': 'm', 'content': ["
            "{'type': 'thinking', 'thinking': 'Plan the routing.'},"
            "{'type': 'text', 'text': 'done: ' + sys.argv[1].splitlines()[-1]}]}}))\n"
            "print(json.dumps({'type': 'result', 'num_turns': 1, 'result': 'ok',"
            " 'usage': {'input_tokens': 5, 'output_tokens': 7}}))\n")
    a = {"name": "Json", "command": [sys.executable, "-c", code, "{prompt}"], "cwd": None, "timeout_s": 30,
         "context": False, "output": "claude-stream-json", "verified": None}
    r = A.Runner(tmp_path / "wd", ws, record_runs=True)
    r.start(a, "Route the design.", None, None, None, model="m1")
    wait(r)
    runs = W.Workspace(ws).runs()
    assert len(runs) == 1 and "-web-route-the-design" in runs[0].name
    f = runs[0]
    assert {"prompt.txt", "summary.txt", "summary.json", "report.txt", "report.json", "verbose-log.txt",
            "verbose-log.jsonl"} <= {p.name for p in f.iterdir()}
    s = (f / "summary.txt").read_text()
    assert s.startswith('WARNING: "Json" has not been tested') and "started from the web page: Json (m1)" in s
    assert "tokens: 12 total, 5 in, 7 out" in s and "Route the design." in s and "done: Route the design." in s
    assert "✻ Thinking: Plan the routing." in (f / "verbose-log.txt").read_text()
    assert "agent  ● done: Route the design." in (f / "report.txt").read_text()
    j = json.loads((f / "summary.json").read_text())
    assert j["source"] == "web page" and j["model"] == "m1" and j["tokens"]["total"] == 12 and j["success"]
    # its folder is complete by itself: paths relative to it, and its own tool-call log
    assert j["folder"] == "." and (f / j["workspace_path"]).resolve() == Path(ws).resolve()
    assert (f / "activity.jsonl").exists() and j["kept_here"]["activity"] == "activity.jsonl"
    r.start(a, "anything", None, None, None, test=True)        # the Test button
    wait(r)
    assert len(W.Workspace(ws).runs()) == 1


# ---------------------------------------------------------------- the model menu
def test_the_models_an_agent_program_offers(tmp_path):
    lister = tmp_path / "lister.py"
    lister.write_text("print('provider/a')\nprint('provider/b')\nprint('not a model name')\n")
    f = write(tmp_path / "assistants.toml",
              ("Fixed", ECHO + ["{prompt}"], 'model_args = ["--model", "{model}"]\nmodels = ["opus", "sonnet"]'),
              ("Asks", ECHO + ["{prompt}"], 'model_args = ["-m", "{model}"]\nmodels = ["mine"]\n'
                                            f'models_command = {toml_list([sys.executable, str(lister)])}'),
              ("Nothing", ECHO + ["{prompt}"], 'model_args = ["-m", "{model}"]'),
              ("No choice", ECHO + ["{prompt}"], ""))
    fixed, asks, nothing, none = A.load(f)
    assert {k: A.models(fixed)[k] for k in ("models", "choosable", "note")} == \
        {"models": ["opus", "sonnet"], "choosable": True, "note": None}
    assert A.models(asks)["models"] == ["mine", "provider/a", "provider/b"]          # lines with spaces are left out
    assert A.models(nothing)["models"] == [] and "type a name" in A.models(nothing)["note"]
    assert A.models(none)["choosable"] is False and "no model_args" in A.models(none)["note"]
    broken = write(tmp_path / "bad.toml", ("Bad", ECHO, 'models = "opus"'))
    with pytest.raises(A.AssistantError, match="models must be a list"):
        A.load(broken)


def test_the_page_and_the_command_line_list_the_same_models(pdk, tmp_path, capsys):
    import json as _json
    import urllib.request
    from rhythmock import autorun
    from rhythmock.ui import serve
    f = write(tmp_path / "assistants.toml",
              ("Claude Code", ECHO + ["{prompt}"], 'model_args = ["--model", "{model}"]\nmodels = ["opus", "sonnet"]'))
    httpd = serve(Session(pdk, tmp_path / "ws"), port=0, block=False, assistants_path=f)
    try:
        base = f"http://127.0.0.1:{httpd.server_address[1]}"
        with urllib.request.urlopen(base + "/api/assistant/models?name=Claude%20Code") as r:
            page = _json.loads(r.read())
        try:
            urllib.request.urlopen(base + "/api/assistant/models?name=Nobody")
            raise AssertionError("an unknown agent was accepted")
        except urllib.error.HTTPError as e:
            assert e.code == 404
    finally:
        httpd.shutdown()
    printed = []
    assert autorun.list_models("claude", str(f), out=printed.append) == 0
    assert page["models"] == ["opus", "sonnet"] and printed[0] == "Claude Code: opus, sonnet"


def test_model_and_effort_reach_the_command_however_the_program_takes_them(tmp_path):
    from rhythmock import autorun
    f = write(tmp_path / "assistants.toml",
              ("Option", ["prog", "{prompt}"], 'model_args = ["--model", "{model}"]\neffort_args = ["--effort", "{effort}"]\n'
                                              'efforts = ["low", "high"]'),
              ("InName", ["oc", "run", "{prompt}"], 'model_args = ["--model", "{model}"]\neffort_in_model = "#{effort}"\n'
                                                    'efforts = ["low", "high"]'),
              ("Config", ["cx", "exec", "{prompt}"], 'model_args = ["-m", "{model}"]\n'
                                                     "effort_args = [\"-c\", 'model_reasoning_effort=\"{effort}\"']"),
              ("None", ["g", "-p", "{prompt}"], 'model_args = ["-m", "{model}"]'))
    opt, in_name, config, none = A.load(f)
    assert autorun.with_model_and_effort(opt, "opus", "high", f)["command"][-4:] == ["--model", "opus", "--effort", "high"]
    assert autorun.with_model_and_effort(in_name, "anthropic/x", "high", f)["command"][-2:] == ["--model", "anthropic/x#high"]
    assert autorun.with_model_and_effort(config, None, "xhigh", f)["command"][-2:] == ["-c", 'model_reasoning_effort="xhigh"']
    assert autorun.with_model_and_effort(none, "flash", None, f)["command"][-2:] == ["-m", "flash"]
    with pytest.raises(autorun.RunError, match="choose a model too"):
        autorun.with_model_and_effort(in_name, None, "high", f)
    with pytest.raises(autorun.RunError, match="has no effort_args"):
        autorun.with_model_and_effort(none, "flash", "high", f)
    assert A.efforts(opt) == {"efforts": ["low", "high"], "effort_choosable": True, "effort_note": None}
    assert "added to the model's name" in A.efforts(in_name)["effort_note"]
    assert A.efforts(none)["effort_choosable"] is False and A.models(none)["efforts"] == []


def test_a_model_catalog_in_json_is_read_too(tmp_path):
    assert A._model_names('[{"slug": "gpt-a", "display_name": "GPT A"}, {"slug": "gpt-b"}]') == ["gpt-a", "gpt-b"]
    assert A._model_names('{"models": [{"id": "m1"}, {"id": "m2", "name": "Model 2"}]}') == ["m1", "m2"]
    assert A._model_names("p/a\np/b\nnot a name\n") == ["p/a", "p/b"]
    # what is nested inside a model is not a model (codex debug models gave "standard", 2026-12-05)
    catalog = {"models": [{"slug": "gpt-a", "service_tiers": [{"id": "standard"}, "flex"],
                           "supported_reasoning_levels": [{"effort": "low"}, {"name": "medium"}]},
                          {"slug": "gpt-b", "default": {"model": "inner"}}]}
    assert A._model_names(json.dumps(catalog)) == ["gpt-a", "gpt-b"]
    assert A._model_names('["m1", "m2", "has a space"]') == ["m1", "m2"]
    listing = "NAME                 DESCRIPTION\ngemini-4-neon-xhigh  Gemini 4 Neon, extra high\ngemini-3.8-flash-high  Flash\n"
    assert A._model_names(listing) == ["gemini-4-neon-xhigh", "gemini-3.8-flash-high"]     # agy models: name, description
    with pytest.raises(A.AssistantError, match="effort_in_model must be"):
        A.load(write(tmp_path / "a.toml", ("X", ECHO, 'effort_in_model = "#high"')))



# ---------------------------------------------------------------- the default list, and setting agents up
def test_codex_starts_outside_a_git_repository():
    """A run starts the agent in an empty folder of its own, often a temporary one
    outside any git repository; `codex exec` refuses that without --skip-git-repo-check
    (seen 2026-12-05 with codex-cli 0.174.0)."""
    from rhythmock.userdata import assistants_default
    codex = next(a for a in A.load(assistants_default()) if a["name"] == "Codex")
    assert codex["command"][:2] == ["codex", "exec"] and "--skip-git-repo-check" in codex["command"]


def test_antigravity_is_connected_once():
    """Its run's own MCP file loses to a global server of the same name (its settings docs;
    seen 2026-12-05 with 1.5.25), so it always reaches the fixed address; from the page, its
    tests borrow that address (test_relay.py)."""
    from rhythmock.userdata import assistants_default
    found = {a["name"]: a for a in A.load(assistants_default())}
    assert A.connected_once(found["Antigravity"]) and not A.per_run_address(found["Antigravity"])
    assert not A.connected_once(found["Codex"])                       # given its address on each run


def test_the_default_list_is_used_until_the_owner_has_their_own():
    from rhythmock.userdata import assistants_default, assistants_file, assistants_own
    assert not assistants_own().exists() and assistants_file() == assistants_default()
    names = [a["name"] for a in A.load(assistants_default())]
    assert "Claude Code" in names and "Antigravity" in names
    assistants_own().parent.mkdir(parents=True, exist_ok=True)
    assistants_own().write_text('[[assistant]]\nname = "Mine"\ncommand = ["mine", "{prompt}"]\n')
    assert assistants_file() == assistants_own()


def test_an_agent_is_added_to_the_owners_own_list_made_from_the_default(tmp_path):
    from rhythmock.userdata import assistants_default
    own = tmp_path / "agents" / "assistants.toml"
    added = A.add_entry({"name": "My agent", "command": "myagent -p {prompt} --json", "output": "json-lines",
                         "model_option": "--model", "models": "m-a, m-b", "effort_option": "--effort",
                         "efforts": "low, high", "setup": "myagent mcp add rhythmock {mcp_url}", "install": "https://x"},
                        own, assistants_default())
    assert added["command"] == ["myagent", "-p", "{prompt}", "--json"] and added["output"] == "json-lines"
    assert added["model_args"] == ["--model", "{model}"] and added["models"] == ["m-a", "m-b"]
    assert added["effort_args"] == ["--effort", "{effort}"] and added["efforts"] == ["low", "high"]
    names = [a["name"] for a in A.load(own)]
    assert names[-1] == "My agent" and "Claude Code" in names                  # the defaults came along
    with pytest.raises(A.AssistantError, match='two assistants are called "My agent"'):
        A.add_entry({"name": "My agent", "command": "x"}, own, assistants_default())
    with pytest.raises(A.AssistantError, match="output must be one of"):
        A.add_entry({"name": "Other", "command": "x", "output": "xml"}, own, assistants_default())
    with pytest.raises(A.AssistantError, match="give the command"):
        A.add_entry({"name": "Other", "command": " "}, own, assistants_default())


def test_a_whole_list_is_checked_before_it_is_saved_and_the_default_comes_back(tmp_path):
    own = tmp_path / "assistants.toml"
    good = '[[assistant]]\nname = "One"\ncommand = ["one", "{prompt}"]\n'
    assert [a["name"] for a in A.save_list(good, own)] == ["One"]
    for bad, why in (("[[assistant]\nname = 1", "Expected"), ('[[assistant]]\nname = "x"\n', "command"),
                     (good + good, 'two assistants are called "One"')):
        with pytest.raises(A.AssistantError, match=why):
            A.save_list(bad, own)
        assert own.read_text() == good                                   # a refused list changes nothing
    A.save_list(good.replace("One", "Two"), own)
    assert (tmp_path / "assistants.toml.bak").read_text() == good        # the one before is kept
    kept = A.reset_list(own)
    assert not own.exists() and kept == tmp_path / "assistants.toml.bak" and "Two" in kept.read_text()
    assert A.reset_list(own) is None


def test_the_command_line_adds_shows_and_resets(tmp_path):
    import subprocess
    from rhythmock.userdata import assistants_own
    run = lambda *args: subprocess.run([sys.executable, "-m", "rhythmock", "assistants", *args],
                                       capture_output=True, text=True, timeout=120)
    assert "the default list that comes with rhythmock" in run("path").stdout
    r = run("add", "--name", "Mine", "--command", "mine -p {prompt}", "--model-option=--model", "--models", "a,b")
    assert r.returncode == 0 and 'added "Mine"' in r.stdout
    assert [a for a in A.load(assistants_own()) if a["name"] == "Mine"][0]["models"] == ["a", "b"]
    assert "your own list" in run("path").stdout
    assert "not added: " in run("add", "--name", "Mine", "--command", "x").stdout
    assert "yours is kept as" in run("reset").stdout and not assistants_own().exists()


def test_agents_are_set_up_from_the_page(pdk, tmp_path):
    """The owner's request: a new agent can be set up from within the browser."""
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser
    from rhythmock.ui import serve
    from rhythmock.userdata import assistants_own
    httpd = serve(Session(pdk, tmp_path / "ws"), port=0, block=False)
    try:
        with pw.sync_playwright() as p:
            browser = _browser(p)
            page = browser.new_page(viewport={"width": 1500, "height": 1000})
            errors, asked = [], []
            page.on("pageerror", lambda e: errors.append(str(e)))
            page.on("dialog", lambda d: (asked.append(d.message), d.accept()))
            page.goto(f"http://127.0.0.1:{httpd.server_address[1]}")
            page.click("#tabs [data-tab=assist]")
            page.wait_for_function("document.getElementById('aname').options.length >= 5")   # the default list, as it is
            assert "the default list that comes with rhythmock" in page.inner_text("#alistnote")
            assert not page.is_visible("#bareset")
            # add one with the form
            page.click("#baadd")
            page.wait_for_selector("#aaddbox", state="visible")             # opens once the formats are loaded
            assert page.eval_on_selector("#adoutput", "s=>s.value") == "text"
            page.fill("#adname", "My agent")
            page.fill("#adcommand", f"{sys.executable} -c print('hi') {{prompt}}")
            page.fill("#admodelopt", "--model")
            page.fill("#admodels", "m1, m2")
            page.click("#aaddbox button:has-text('Add')")
            page.wait_for_function("[...document.getElementById('aname').options].some(o=>o.value=='My agent')")
            assert page.eval_on_selector("#aname", "s=>s.value") == "My agent" and not page.is_visible("#aaddbox")
            assert "your own" in page.inner_text("#alistnote") and page.is_visible("#bareset")
            page.wait_for_function("document.getElementById('amodel').options.length == 4")    # its models, in the menu
            assert [a["name"] for a in A.load(assistants_own())][-1] == "My agent"
            # a mistake in the form is refused with the reason
            page.click("#baadd")
            page.wait_for_selector("#aaddbox", state="visible")
            page.fill("#adname", "My agent")
            page.fill("#adcommand", "x")
            page.click("#aaddbox button:has-text('Add')")
            page.wait_for_function("document.getElementById('msg').textContent.includes('two assistants are called')")
            page.click("#aaddbox button:has-text('Cancel')")
            # edit the whole list
            page.click("#baedit")
            page.wait_for_function("document.getElementById('aedittext').value.includes('My agent')")
            text = page.input_value("#aedittext").replace('name = "My agent"', 'name = "Renamed agent"')
            page.fill("#aedittext", text + "\nthis is not toml [\n")
            page.click("#aeditbox button:has-text('Save')")
            page.wait_for_function("document.getElementById('msg').textContent.includes('Expected')")
            assert "My agent" in assistants_own().read_text()                 # nothing saved
            page.fill("#aedittext", text)
            page.click("#aeditbox button:has-text('Save')")
            page.wait_for_function("[...document.getElementById('aname').options].some(o=>o.value=='Renamed agent')")
            # and back to the default list
            page.click("#bareset")
            page.wait_for_function("document.getElementById('alistnote').innerText.includes('the default list')")
            assert "Use the default list of agents again?" in asked[-1] and not assistants_own().exists()
            assert errors == [], errors
            browser.close()
    finally:
        httpd.shutdown()


# ---------------------------------------------- each run gives the program its own address

READ_SETTINGS = [sys.executable, "-c",
                 "import os; print('file:', open('.agent/mcp.json').read()); print('env:', os.environ['AGENT_MCP'])"]


def test_a_program_is_given_the_run_s_own_address_in_a_file_and_a_setting(tmp_path):
    """Programs connected once at 8765 would all reach the same server; given the run's own
    address (a settings file in its working folder, a setting), each reaches its own."""
    f = write(tmp_path / "a.toml", ("Reader", READ_SETTINGS + ["{prompt}"],
                                    'files = { ".agent/mcp.json" = \'{"rhythmock": {"url": "{mcp_url}"}}\' }\n'
                                    'env = { AGENT_MCP = "{mcp_url}" }\n'
                                    'setup = "connect it once: reader add {mcp_url}"'))
    [a] = A.load(f)
    r = A.Runner(tmp_path / "wd")
    r.start(a, "go", None, None, "http://127.0.0.1:9123/mcp")
    lines = wait(r)["lines"]
    assert 'file: {"rhythmock": {"url": "http://127.0.0.1:9123/mcp"}}' in lines
    assert "env: http://127.0.0.1:9123/mcp" in lines
    # given its own address, but not yet confirmed by agent verify: still counts as at the fixed address
    assert A.per_run_address(a) and A.fixed_address(a)
    assert not A.fixed_address({**a, "verified": "1.0, 2026-12-04"})
    h = A.health(a, "http://127.0.0.1:8765/mcp", tmp_path)
    assert h["connected"] and ".agent/mcp.json" in h["connection"] and "not yet confirmed" in h["connection"]
    with pytest.raises(A.AssistantError, match="not running"):              # without rhythmock there is no address
        r.start(a, "go", None, None, None)


def test_files_must_stay_in_the_working_folder(tmp_path):
    for bad in ('files = { "../outside.json" = "x" }', 'files = { "/etc/x.json" = "x" }', 'files = "x"',
                'env = { A = 1 }'):
        f = write(tmp_path / "a.toml", ("Bad", ECHO, bad))
        with pytest.raises(A.AssistantError, match="files|env"):
            A.load(f)


CONNECTED_ONCE = {"Antigravity"}       # cannot be given a run's address (its entry says why)


def test_every_program_in_the_default_list_gets_its_own_address_per_run():
    from rhythmock.userdata import assistants_default
    for a in A.load(assistants_default()):
        assert A.per_run_address(a) == (a["name"] not in CONNECTED_ONCE), a["name"]
        # until agent verify has confirmed it, a program connected once counts as at the fixed address
        assert A.fixed_address(a) == (a["name"] in CONNECTED_ONCE
                                      or (not a.get("verified") and "{mcp_url}" in a["setup"])), a["name"]


def test_verify_tests_the_run_s_own_address_and_not_while_the_page_runs(tmp_path, monkeypatch):
    import socket
    from rhythmock import autorun
    f = write(tmp_path / "a.toml", ("Reader", READ_SETTINGS + ["{prompt}"],
                                    'files = { ".agent/mcp.json" = \'{"url": "{mcp_url}"}\' }\n'
                                    'setup = "connect it once: reader add {mcp_url}"'))
    asked = {}

    def fake_run(*_, mcp_port, **__):                  # verify's design run (a test battery run)
        asked["port"] = mcp_port
        raise autorun.RunError("stopped here")
    from rhythmock import testbattery
    monkeypatch.setattr(testbattery, "run_one", fake_run)
    monkeypatch.setattr(A, "FIXED_PORT", _free_port())
    with pytest.raises(autorun.RunError, match="stopped here"):
        autorun.verify("Reader", assistants_path=str(f), mcp_port=A.FIXED_PORT)
    assert asked["port"] == A.FIXED_PORT + 1          # not the fixed address: ignoring the run's would fail
    page = socket.socket()                            # "the page" holds the fixed address
    page.bind(("127.0.0.1", A.FIXED_PORT))
    page.listen()
    try:
        with pytest.raises(autorun.RunError, match="Stop the page first"):
            autorun.verify("Reader", assistants_path=str(f), mcp_port=A.FIXED_PORT)
    finally:
        page.close()


def _free_port():
    import socket
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_resume_args_go_just_before_the_request():
    """Each program's way of continuing a conversation (its docs, 2026-12-06), put where it
    belongs: ahead of the option that takes the request (-p), and for Codex as its exec
    subcommand right before the request."""
    from rhythmock import autorun
    from rhythmock.userdata import assistants_default
    path = assistants_default()
    found = {a["name"]: a for a in A.load(path)}
    cmd = lambda name: autorun.with_resume(found[name], "SID", path)["command"]
    assert cmd("Claude Code")[:4] == ["claude", "--resume", "SID", "-p"]
    assert cmd("Codex")[:2] == ["codex", "exec"] and cmd("Codex")[-3:] == ["resume", "SID", "{prompt}"]
    assert cmd("Gemini")[:4] == ["gemini", "--resume", "SID", "-p"]
    assert cmd("Antigravity")[:4] == ["agy", "--conversation", "SID", "-p"]
    assert cmd("OpenCode")[-3:] == ["--session", "SID", "{prompt}"]
    assert cmd("Copilot")[:4] == ["copilot", "--resume", "SID", "-p"]
    assert autorun.with_resume(found["Codex"], None, path) is found["Codex"]          # nothing to continue
    with pytest.raises(autorun.RunError, match="no resume_args"):
        autorun.with_resume({**found["Codex"], "resume_args": None}, "SID", path)


def test_what_verify_found_about_continuing_is_kept_beside_the_verifications(tmp_path):
    A.record_verification("Prog", "1.0, 2026-12-06")
    A.record_resume("Prog", "works: 1.0, 2026-12-06")
    A.record_verification("Other", "2.0, 2026-12-06")                 # one does not drop the other
    assert A.recorded_verifications() == {"Prog": "1.0, 2026-12-06", "Other": "2.0, 2026-12-06"}
    assert A.resume_checks() == {"Prog": "works: 1.0, 2026-12-06"}
    entry = {"name": "Prog", "resume_args": ["--resume", "{session}"]}
    assert A.resume_works(entry) is True and A.resume_works({**entry, "name": "Other"}) is None
    A.record_resume("Prog", "fails (it did not run), 2026-12-07")
    assert A.resume_works(entry) is False and A.resume_works({"name": "Prog"}) is False


def test_a_program_whose_model_names_carry_their_effort_gets_the_matching_name():
    """A collaborator's verify of Antigravity, 2026-12-06: --model gemini-4-hydrogen-high with
    --effort medium was refused ("conflicts with --effort=medium"). The chosen effort replaces
    the name's ending; no effort option is added."""
    from rhythmock import autorun
    from rhythmock.userdata import assistants_default
    path = assistants_default()
    agy = next(a for a in A.load(path) if a["name"] == "Antigravity")
    assert agy["model_names_carry_effort"]
    cmd = autorun.with_model_and_effort(agy, "gemini-4-hydrogen-high", "medium", path)["command"]
    assert cmd[-2:] == ["--model", "gemini-4-hydrogen-medium"] and "--effort" not in cmd
    cmd = autorun.with_model_and_effort(agy, "gemini-4-hydrogen-xhigh", "low", path)["command"]
    assert cmd[-2:] == ["--model", "gemini-4-hydrogen-low"]                 # the longest ending first
    cmd = autorun.with_model_and_effort(agy, None, "high", path)["command"]
    assert cmd[-2:] == ["--effort", "high"]                                  # no model chosen: the option
    claude = next(a for a in A.load(path) if a["name"] == "Claude Code")
    cmd = autorun.with_model_and_effort(claude, "opus", "high", path)["command"]
    assert cmd[-4:] == ["--model", "opus", "--effort", "high"]               # other programs unchanged
