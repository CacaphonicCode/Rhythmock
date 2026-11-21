"""The Assistant tab: any AI agent program listed in assistants.toml, started on request.
A stand-in "assistant" (a few lines of Python) plays the agent; no provider is involved."""
import http.client
import json
import sys
import time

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
        assert st == 200 and j["assistants"] == [{"name": "Echo", "program": sys.executable, "found": True}]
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
    finally:
        httpd.shutdown()


def test_the_assistant_tab_in_a_browser(pdk, tmp_path, monkeypatch):
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser
    from rhythmock.ui import serve
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")             # about the page, not the deck
    S = Session(pdk, tmp_path / "ws")
    S.layout_add_shapes("d", [{"type": "rect", "layer": "metal1", "bbox": [0, 0, 2, 1]}])
    f = write(tmp_path / "assistants.toml", ("Echo", ECHO + ["{prompt}"], ""))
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
            page.wait_for_function("document.getElementById('anone').innerText.includes('assistants.example.toml')")
            assert page.is_disabled("#bask")

            page.goto(f"http://127.0.0.1:{with_one.server_address[1]}")
            page.click("#tabs [data-tab=assist]")
            page.wait_for_function("document.getElementById('aname').options.length == 1")
            page.fill("#areq", "Please check the metal1 rectangle.")
            page.keyboard.press("Control+Enter")
            page.wait_for_function("document.getElementById('astat').innerText.includes('finished')")
            assert "got: Please check the metal1 rectangle." in page.inner_text("#aout")
            assert errors == [], errors
            browser.close()
    finally:
        with_one.shutdown()
        without.shutdown()
