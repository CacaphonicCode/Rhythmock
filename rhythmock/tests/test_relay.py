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


# A run of a program connected once: it borrows the page's address, then starts its agent,
# which knows only the page's address (as Antigravity), and makes a few calls there.
RUN = r'''
import json, os, subprocess, sys
from rhythmock import agent_pause
page, own = int(sys.argv[1]), int(sys.argv[2])
agent_pause.start_relay(page, own, f"run at {own}")
agent = """
import json, sys, time
from rhythmock import client
for _ in range(5):
    r = client.call_tool(f"http://127.0.0.1:{sys.argv[1]}/mcp", "list_designs")
    print(json.loads(r["text"])["workspace"] if not r["error"] else "ERROR " + r["text"], flush=True)
    time.sleep(0.2)
"""
print(subprocess.run([sys.executable, "-c", agent, str(page)], capture_output=True, text=True).stdout, end="")
agent_pause.end_relay()
'''


@pytest.mark.skipif(not agent_pause.routes_by_caller(), reason="tells callers apart from /proc (Linux)")
def test_runs_borrowing_the_page_s_address_side_by_side_each_reach_their_own(pdk, tmp_path, monkeypatch):
    """Asked 2026-12-06: Antigravity runs in a test battery go side by side, not in turns.
    Each request at the page's address goes to the run whose program made it."""
    monkeypatch.setenv("RHYTHMOCK_USER_DATA", str(tmp_path / "ud"))
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")
    monkeypatch.setattr(agent_pause, "_tokens", set())
    monkeypatch.setattr(agent_pause, "_sessions", {})
    page_port = _free_port()
    monkeypatch.setattr(agent_pause, "serving_port", page_port)
    page_ws = tmp_path / "page"
    page_ws.mkdir()
    page = _http_server(build_server(Session(pdk, page_ws), "127.0.0.1", page_port), "127.0.0.1", page_port)
    import anyio
    t = threading.Thread(target=lambda: anyio.run(page.serve), daemon=True)
    t.start()
    servers, runs = [], []
    env = {**os.environ, **agent_pause.relay_env()}
    try:
        workspaces = {}
        for name in ("a", "b", "c"):
            ws, port = tmp_path / name, _free_port()
            ws.mkdir()
            servers.append(subprocess.Popen([sys.executable, "-m", "rhythmock.server", "--workspace", str(ws),
                                             "--ui-port", "0", "--transport", "streamable-http", "--port", str(port)],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env))
            workspaces[port] = str(ws)
        _wait(page_port)
        for port, proc in zip(workspaces, servers):
            _wait(port, proc)
        runs = {port: subprocess.Popen([sys.executable, "-c", RUN, str(page_port), str(port)], env=env,
                                       stdout=subprocess.PIPE, text=True) for port in workspaces}
        for port, run in runs.items():
            seen = run.communicate(timeout=120)[0].split()
            assert seen == [workspaces[port]] * 5, (port, seen)        # every call reached its own run
        assert agent_pause.relay_targets() == {}
    finally:
        page.should_exit = True
        t.join(timeout=10)
        for p in servers:
            p.terminate()
            p.wait(timeout=10)


def test_how_a_request_is_routed(monkeypatch):
    targets = {101: {"to": 9101}, 202: {"to": 9202}}
    monkeypatch.setattr(agent_pause, "relay_targets", lambda: dict(targets))
    monkeypatch.setattr(agent_pause, "_sessions", {"s-b": 9202, "s-gone": 9999})
    monkeypatch.setattr(agent_pause, "serving_port", 8765)
    parents = {555: 101, 777: 1}
    monkeypatch.setattr(agent_pause, "_parent", parents.get)
    monkeypatch.setattr(agent_pause, "caller_pid", lambda port, server: {40001: 555, 40002: 777}.get(port))
    assert agent_pause.route(("127.0.0.1", 40001), "s-b") == 9202            # its session decides
    assert agent_pause.route(("127.0.0.1", 40001), None) == 9101             # else the run that started it
    assert agent_pause.route(("127.0.0.1", 40001), "s-gone") == 9101         # a session of a run that ended
    assert agent_pause.route(("127.0.0.1", 40002), None) is None             # started by no run: not told
    targets.pop(202)
    assert agent_pause.route(("127.0.0.1", 40002), None) == 9101             # one run borrowing: that one


@pytest.mark.skipif(not agent_pause.routes_by_caller(), reason="tells callers apart from /proc (Linux)")
def test_a_test_battery_from_a_terminal_holds_the_address_as_the_page_does(tmp_path, monkeypatch):
    """The owner, 2026-12-06: the page and a terminal must behave the same. A battery started
    from a terminal holds the fixed address itself, so a program connected once runs side
    by side there too, each run reaching its own."""
    from rhythmock import autorun, testbattery
    if autorun._listening(8765):
        pytest.skip("something holds 8765 here (a page?)")
    monkeypatch.setenv("RHYTHMOCK_USER_DATA", str(tmp_path / "ud"))
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")
    monkeypatch.delenv(agent_pause.RELAY_ENV, raising=False)
    monkeypatch.setattr(agent_pause, "serving_port", None)
    monkeypatch.setattr(agent_pause, "_tokens", set())
    monkeypatch.setattr(agent_pause, "_sessions", {})
    conf = tmp_path / "a.toml"
    conf.write_text('[[assistant]]\nname = "Once"\ncommand = ["' + sys.executable.replace("\\", "/") + '"]\n'
                    'setup = "connect it once: once mcp add rhythmock {mcp_url}"\n')
    combos = [{"assistant": "Once", "key": "k"}]
    said = []
    let_go = testbattery._lend_the_fixed_address(combos, None, str(conf), said.append)
    servers = []
    try:
        assert let_go and autorun._listening(8765) and "side by side" in said[0]
        assert testbattery._fixed_address_programs(combos, None, str(conf)) == set()   # no turns
        workspaces = {}
        for name in ("a", "b"):
            ws, port = tmp_path / name, _free_port()
            ws.mkdir()
            servers.append(subprocess.Popen([sys.executable, "-m", "rhythmock.server", "--workspace", str(ws),
                                             "--ui-port", "0", "--transport", "streamable-http", "--port", str(port)],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
            workspaces[port] = str(ws)
        for port, proc in zip(workspaces, servers):
            _wait(port, proc)
        runs = {port: subprocess.Popen([sys.executable, "-c", RUN, "8765", str(port)], stdout=subprocess.PIPE,
                                       text=True, env={**os.environ}) for port in workspaces}
        for port, run in runs.items():
            assert run.communicate(timeout=120)[0].split() == [workspaces[port]] * 5
    finally:
        if let_go:
            let_go()
        for p in servers:
            p.terminate()
            p.wait(timeout=10)
    assert not autorun._listening(8765) and agent_pause.RELAY_ENV not in os.environ


@pytest.mark.skipif(not agent_pause.routes_by_caller(), reason="tells callers apart from /proc (Linux)")
def test_runs_started_from_a_terminal_borrow_the_open_page_s_address(pdk, tmp_path, monkeypatch):
    """The owner, 2026-12-06: every interface the same. With the page open (holding the
    fixed address), runs started from a terminal take the page's offer and borrow its
    address side by side, as the page's own runs do, instead of being refused."""
    monkeypatch.setenv("RHYTHMOCK_USER_DATA", str(tmp_path / "ud"))
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "off")
    monkeypatch.delenv(agent_pause.RELAY_ENV, raising=False)
    monkeypatch.setattr(agent_pause, "_tokens", set())
    monkeypatch.setattr(agent_pause, "_sessions", {})
    page_port = _free_port()
    monkeypatch.setattr(agent_pause, "serving_port", page_port)
    page_ws = tmp_path / "page"
    page_ws.mkdir()
    page = _http_server(build_server(Session(pdk, page_ws), "127.0.0.1", page_port), "127.0.0.1", page_port)
    import anyio
    t = threading.Thread(target=lambda: anyio.run(page.serve), daemon=True)
    t.start()
    agent_pause.offer_relay()                                        # as the page does when it starts
    terminal = "import sys\nfrom rhythmock import agent_pause\nassert agent_pause.borrow_offer(int(sys.argv[1]))\n" + RUN
    env = {k: v for k, v in os.environ.items() if k != agent_pause.RELAY_ENV}     # no token from the page
    servers = []
    try:
        workspaces = {}
        for name in ("a", "b"):
            ws, port = tmp_path / name, _free_port()
            ws.mkdir()
            servers.append(subprocess.Popen([sys.executable, "-m", "rhythmock.server", "--workspace", str(ws),
                                             "--ui-port", "0", "--transport", "streamable-http", "--port", str(port)],
                                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, env=env))
            workspaces[port] = str(ws)
        _wait(page_port)
        for port, proc in zip(workspaces, servers):
            _wait(port, proc)
        runs = {port: subprocess.Popen([sys.executable, "-c", terminal, str(page_port), str(port)], env=env,
                                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for port in workspaces}
        for port, run in runs.items():
            out, err = run.communicate(timeout=120)
            assert out.split() == [workspaces[port]] * 5, err
        assert _workspace(f"http://127.0.0.1:{page_port}/mcp") == str(page_ws)    # done: the page answers again
    finally:
        page.should_exit = True
        t.join(timeout=10)
        for p in servers:
            p.terminate()
            p.wait(timeout=10)
