"""The server over HTTP and the command-line bridge to it (`rhythmock tools`, `rhythmock call`).

Also guards a bug found on the first try of the bridge: with mcp 2.x the
server ignored --host/--port and listened on the SDK default port 8000.
"""
import json
import os
import socket
import subprocess
import sys
import time

import pytest

pytest.importorskip("mcp")
from rhythmock import client  # noqa: E402


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def server(tmp_path_factory):
    ws = tmp_path_factory.mktemp("ws")
    port = _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "rhythmock.server", "--workspace", str(ws), "--no-auto", "--ui-port", "0",
                             "--transport", "streamable-http", "--port", str(port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            # this file tests the HTTP bridge, not the rule deck (rhythmock/deck.py)
                            env={**os.environ, "RHYTHMOCK_DECK_MODE": "off"})
    url = f"http://127.0.0.1:{port}/mcp"
    try:
        for _ in range(100):                     # wait until the requested port answers
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                break
            except OSError:
                assert proc.poll() is None, "server exited"
                time.sleep(0.2)
        else:
            pytest.fail(f"server does not listen on the requested port {port}")
        yield url, ws
    finally:
        proc.terminate()
        proc.wait(timeout=10)


def _cli(url, *args, cwd=None):
    return subprocess.run([sys.executable, "-m", "rhythmock.cli", *args, "--url", url],
                          capture_output=True, text=True, cwd=cwd)


def test_library_calls(server):
    url, _ = server
    tools = {t["name"]: t for t in client.list_tools(url)}
    assert {"pdk_info", "layout_add_shapes", "run_drc", "design_status"} <= set(tools)
    assert "auto_route" not in tools                      # --no-auto reaches the HTTP server too
    assert "design" in tools["run_drc"]["parameters"]["properties"]
    r = client.call_tool(url, "pdk_info")
    assert not r["error"] and "metal1" in json.loads(r["text"])["drawable_layers"]
    r = client.call_tool(url, "run_drc", {"design": "nosuch"})
    assert r["error"] and "nosuch" in r["text"]


def test_command_line(server, tmp_path):
    url, ws = server
    r = _cli(url, "tools")
    assert r.returncode == 0 and "layout_add_shapes" in r.stdout
    r = _cli(url, "tools", "layout_add_shapes")
    assert r.returncode == 0 and "shapes: array (required)" in r.stdout
    assert _cli(url, "tools", "nosuch").returncode == 2

    r = _cli(url, "call", "schematic_new", '{"design": "d"}')
    assert r.returncode == 0, r.stderr
    f = tmp_path / "args.json"                            # arguments from a file
    f.write_text(json.dumps({"design": "d", "shapes": [{"type": "rect", "layer": "metal1", "bbox": [0, 0, 1, 1]}]}))
    r = _cli(url, "call", "layout_add_shapes", f"@{f}")
    assert r.returncode == 0 and json.loads(r.stdout)["added"][0]["id"]
    r = _cli(url, "call", "render", '{"design": "d"}', "--out-dir", str(tmp_path / "pics"))
    assert r.returncode == 0 and (tmp_path / "pics" / "render.png").read_bytes()[:4] == b"\x89PNG"

    r = _cli(url, "call", "layout_add_shapes",          # tool error: exit 1, message on stderr
             '{"design": "d", "shapes": [{"type": "rect", "layer": "nosuch", "bbox": [0, 0, 1, 1]}]}')
    assert r.returncode == 1 and "unknown layer" in r.stderr and r.stdout == ""
    r = _cli(url, "call", "run_drc", "{not json")
    assert r.returncode == 1 and "not valid JSON" in r.stderr
    r = _cli("http://127.0.0.1:1/mcp", "call", "pdk_info")  # nothing listens there
    assert r.returncode == 2 and "could not talk to the server" in r.stderr

    # calls made through the bridge are in the activity log like any MCP call
    log = [json.loads(x) for x in (ws / "activity.jsonl").read_text().splitlines()]
    assert {"schematic_new", "layout_add_shapes", "render"} <= {x["tool"] for x in log}
    assert all(x["source"] == "mcp" for x in log)


def test_bad_calls_are_explained_and_logged(server):
    """First agent run: a missing argument came back as raw validation-library text and was
    not in the activity log; an unknown argument name was ignored."""
    url, ws = server
    r = client.call_tool(url, "schematic_get", {"part": "all"})
    assert r["error"] and "missing required argument 'design'" in r["text"]
    assert "Usage: schematic_get(design: str, part: str = 'summary')" in r["text"] and "pydantic" not in r["text"]
    r = client.call_tool(url, "pdk_rules", {"layers": "metal1"})
    assert r["error"] and "unknown argument 'layers'" in r["text"]
    r = client.call_tool(url, "pdk_rules", {"detail": "perhaps"})       # wrong type: the SDK's check, plus the usage
    assert r["error"] and "Usage: pdk_rules(" in r["text"]
    log = [json.loads(x) for x in (ws / "activity.jsonl").read_text().splitlines()]
    bad = [x for x in log if not x["ok"] and x["tool"] in ("schematic_get", "pdk_rules")]
    assert len(bad) >= 3 and any("missing required" in x["error"] for x in bad)


def test_answers_are_compact_json_text(server):
    url, _ = server
    text = client.call_tool(url, "pdk_rules", {"layer": "metal1"})["text"]
    assert '{"id": "minWidth(metal1)", "value": 0.065}' in text        # one rule per line
    assert json.loads(text)["n"] == text.count('{"id": "min')              # tech-file rules; deck rules follow
    assert '{"id": "FreePDK45:METAL1.1", "text": ' in text
    r = _cli(url, "tools")
    assert "schematic_get(design, part=\"summary\")" in r.stdout and "takes `design`" in r.stdout


def test_one_program_serves_the_web_ui_and_agents(tmp_path):
    """`pixi run ui` runs the MCP server over HTTP, which also serves the web UI: the
    person opens the page, an agent connects to the URL, both in one program. The page
    can tell a server that is merely ready from one an agent is using."""
    import json as _json
    import os
    import urllib.request
    port, ui_port = _free_port(), _free_port()
    proc = subprocess.Popen([sys.executable, "-m", "rhythmock.server", "--workspace", str(tmp_path),
                             "--transport", "streamable-http", "--port", str(port), "--ui-port", str(ui_port)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            env={**os.environ, "RHYTHMOCK_DECK_MODE": "off"})
    try:
        for _ in range(100):
            try:
                socket.create_connection(("127.0.0.1", port), timeout=0.2).close()
                socket.create_connection(("127.0.0.1", ui_port), timeout=0.2).close()
                break
            except OSError:
                assert proc.poll() is None, "server exited"
                time.sleep(0.1)
        page = urllib.request.urlopen(f"http://127.0.0.1:{ui_port}/", timeout=10).read().decode()
        assert "<title>rhythmock</title>" in page
        designs = lambda: _json.loads(urllib.request.urlopen(f"http://127.0.0.1:{ui_port}/api/designs", timeout=10).read())
        a = designs()["agent_server"]
        assert a["attached"] and a["transport"] == "streamable-http" and "seconds_since_agent_call" not in a
        client.call_tool(f"http://127.0.0.1:{port}/mcp", "pdk_info")      # an agent's call
        assert designs()["agent_server"]["seconds_since_agent_call"] < 60
    finally:
        proc.terminate()
        proc.wait(timeout=10)
