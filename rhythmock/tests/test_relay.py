"""The page lends its agent address to a test of a program connected once (Antigravity):
while a run of the test has its relay file there, every MCP request at the page's address
is passed on to that run's own server (agent_pause.py, server._relaying_app)."""
import json
import os
import socket
import subprocess
import sys
import threading
import time

import pytest

pytest.importorskip("mcp")
from rhythmock import agent_pause, client  # noqa: E402
from rhythmock.api import Session  # noqa: E402
from rhythmock.server import _http_server, build_server  # noqa: E402


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _wait(port, proc=None):
    for _ in range(150):
        try:
            socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
            return
        except OSError:
            assert proc is None or proc.poll() is None, "server exited"
            time.sleep(0.2)
    pytest.fail(f"nothing listens on {port}")


def _workspace(url) -> str:
    r = client.call_tool(url, "list_designs")
    assert not r["error"], r["text"]
    return json.loads(r["text"])["workspace"]


def test_the_page_passes_calls_on_to_the_run_it_lends_its_address_to(pdk, tmp_path, monkeypatch):
    monkeypatch.setenv("RHYTHMOCK_USER_DATA", str(tmp_path / "ud"))
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")
    monkeypatch.setattr(agent_pause, "_tokens", set())
    monkeypatch.setattr(agent_pause, "_written", [])
    page_ws, run_ws = tmp_path / "page", tmp_path / "run"
    page_ws.mkdir(), run_ws.mkdir()
    run_port, page_port = _free_port(), _free_port()
    run = subprocess.Popen([sys.executable, "-m", "rhythmock.server", "--workspace", str(run_ws), "--ui-port", "0",
                            "--transport", "streamable-http", "--port", str(run_port)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env={**os.environ})
    monkeypatch.setattr(agent_pause, "serving_port", page_port)
    page = _http_server(build_server(Session(pdk, page_ws), "127.0.0.1", page_port), "127.0.0.1", page_port)
    import anyio
    t = threading.Thread(target=lambda: anyio.run(page.serve), daemon=True)
    t.start()
    url = f"http://127.0.0.1:{page_port}/mcp"
    try:
        _wait(run_port, run), _wait(page_port)
        assert _workspace(url) == str(page_ws)                     # nothing lent: the page answers
        token_env = agent_pause.relay_env()                         # the page starts a test ...
        monkeypatch.setenv(agent_pause.RELAY_ENV, token_env[agent_pause.RELAY_ENV])
        assert agent_pause.relay_offered(page_port)                 # ... whose run borrows the address
        agent_pause.start_relay(page_port, run_port, "a test run")
        assert agent_pause.relaying() == "a test run"
        assert _workspace(url) == str(run_ws)                       # the run's server answers at the page's address
        agent_pause.end_relay()
        assert _workspace(url) == str(page_ws) and not agent_pause.relay_file(page_port).exists()
        # a relay file with a token this page never gave out (left behind, another page) relays nothing
        agent_pause.relay_file(page_port).write_text(json.dumps({"token": "x", "to": run_port, "pid": os.getpid()}))
        assert agent_pause.relay_target() is None and _workspace(url) == str(page_ws)
    finally:
        page.should_exit = True
        t.join(timeout=10)
        run.terminate()
        run.wait(timeout=10)


def test_a_connected_once_program_runs_only_where_the_page_lends_its_address(tmp_path, monkeypatch):
    """Outside the page's own jobs a busy fixed address still refuses it (its runs would work
    on the page's open workspace); in a job the page started, it runs through the relay."""
    from rhythmock import assistants as A
    from rhythmock import autorun, testbattery
    conf = tmp_path / "a.toml"
    conf.write_text('[[assistant]]\nname = "Once"\ncommand = ["' + sys.executable.replace("\\", "/") + '"]\n'
                    'setup = "connect it once: once mcp add rhythmock {mcp_url}"\n')
    [once] = A.load(conf)
    assert A.connected_once(once)
    busy = socket.socket()
    busy.bind(("127.0.0.1", 0))
    busy.listen()
    monkeypatch.setattr(A, "FIXED_PORT", busy.getsockname()[1])
    monkeypatch.setattr(autorun, "_listening", lambda port: port in (busy.getsockname()[1], 8765))
    monkeypatch.delenv(agent_pause.RELAY_ENV, raising=False)
    monkeypatch.setattr(agent_pause, "serving_port", None)
    combos = [{"assistant": "Once", "key": "k"}]
    try:
        assert "Start its test battery from the page" in testbattery.check_programs(combos, str(conf))[0]
        with pytest.raises(autorun.RunError, match="lends its address"):
            autorun.verify("Once", assistants_path=str(conf))
        monkeypatch.setenv(agent_pause.RELAY_ENV, f"{busy.getsockname()[1]}:tok")
        monkeypatch.setattr(testbattery, "run_one", lambda *a, **k: (_ for _ in ()).throw(autorun.RunError("reached the run")))
        with pytest.raises(autorun.RunError, match="reached the run"):
            autorun.verify("Once", assistants_path=str(conf))
        monkeypatch.setenv(agent_pause.RELAY_ENV, "8765:tok")
        assert testbattery.check_programs(combos, str(conf)) == []
    finally:
        busy.close()
