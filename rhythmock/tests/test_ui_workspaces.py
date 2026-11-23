"""Workspaces and kits in the web UI: listing, making, opening (by restarting the
process in the other workspace, restart.py), and the kit of a workspace."""
import http.client
import json
import os
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from rhythmock import kits as K
from rhythmock import restart as R
from rhythmock import workspaces as W
from rhythmock.api import Session
from rhythmock.ui import serve


def _req(port, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", port, timeout=30)
    c.request(method, path, body=json.dumps(body) if body is not None else None)
    r = c.getresponse()
    return r.status, json.loads(r.read() or b"{}")


@pytest.fixture()
def page(pdk):
    """A UI on the named workspace A (with a design) whose restart only records the call."""
    a = W.create("A")
    s = Session(pdk, a.path)
    s.layout_add_shapes("d", [{"type": "rect", "layer": "metal1", "bbox": [0, 0, 1, 1]}])
    W.create("B")
    calls = []
    httpd = serve(Session(pdk, a.path), port=0, block=False, restart=calls.append)
    yield httpd.server_address[1], calls
    httpd.shutdown()


def test_the_page_lists_makes_and_opens_workspaces(page):
    port, calls = page
    st, v = _req(port, "GET", "/api/workspaces")
    assert st == 200 and v["current"]["name"] == "A" and v["current"]["kit"] == "freepdk45"
    assert [w["name"] for w in v["workspaces"]] == ["A", "B"] and v["workspaces"][0]["designs"] == 1
    assert v["switch"]["ok"] and "technology" in v["folders"]
    assert any(k["name"] == "freepdk45" and k["ready"] for k in v["kits"])
    st, r = _req(port, "POST", "/api/workspaces/new", {"name": "C", "kit": "freepdk45", "open": False})
    assert st == 200 and r["result"]["created"] == "C" and (W.root() / "C" / W.META).exists() and calls == []
    st, r = _req(port, "POST", "/api/workspaces/new", {"name": "D", "copy_from": "A", "open": True})
    assert st == 200 and r["result"]["restarting"] and calls == ["D"]
    assert W.Workspace(W.root() / "D").designs() == ["d"]                       # a copy of A
    st, r = _req(port, "POST", "/api/workspaces/open", {"name": "B"})
    assert st == 200 and calls == ["D", "B"]
    st, r = _req(port, "POST", "/api/workspaces/open", {"name": "nope"})
    assert st == 400 and 'no workspace "nope"' in r["error"]
    st, r = _req(port, "POST", "/api/workspaces/new", {"name": "has space"})
    assert st == 400 and "bad workspace name" in r["error"]
    # the kit cannot change while the workspace has designs
    st, r = _req(port, "POST", "/api/workspace/kit", {"kit": "freepdk45x"})
    assert st == 400


def test_the_page_makes_and_checks_kits_and_changes_an_empty_workspaces_kit(pdk, tmp_path, monkeypatch):
    kits = tmp_path / "kits"
    kits.mkdir()
    (kits / "freepdk45").symlink_to(pdk.dir)
    (kits / "mini").symlink_to(K.PROJECT / "rhythmock" / "tests" / "data" / "minipdk")
    monkeypatch.setenv("RHYTHMOCK_KITS", str(kits))
    e = W.create("Empty")
    calls = []
    httpd = serve(Session(pdk, e.path), port=0, block=False, restart=calls.append)
    port = httpd.server_address[1]
    try:
        st, r = _req(port, "POST", "/api/kits/new", {"name": "Fresh"})
        assert st == 200 and r["result"]["folders"][0] == "technology" and (kits / "Fresh" / "cell_library").is_dir()
        st, v = _req(port, "GET", "/api/workspaces")
        fresh = next(k for k in v["kits"] if k["name"] == "Fresh")
        assert not fresh["ready"] and "technology/" in fresh["problem"]
        st, r = _req(port, "GET", "/api/kits/check?name=Fresh")
        assert st == 200 and "FAIL" in r["text"]                                  # doctor says what is missing
        st, r = _req(port, "GET", "/api/kits/check?name=freepdk45")
        assert st == 200 and r["n_fail"] == 0
        st, r = _req(port, "POST", "/api/workspace/kit", {"kit": "mini"})
        assert st == 200 and r["result"]["pdk"] == "mini" and calls == ["Empty"]
        assert e.meta()["pdk"] == "mini"
    finally:
        httpd.shutdown()


def test_switching_is_refused_where_a_restart_would_hurt(pdk):
    a = W.create("Fixed")
    W.create("Other")
    httpd = serve(Session(pdk, a.path), port=0, block=False, restart=None,
                  restart_refusal="this is the server of an unattended agent run")
    port = httpd.server_address[1]
    try:
        st, v = _req(port, "GET", "/api/workspaces")
        assert not v["switch"]["ok"] and "unattended agent run" in v["switch"]["why_not"]
        st, r = _req(port, "POST", "/api/workspaces/open", {"name": "Other"})
        assert st == 400 and "cannot switch now: this is the server of an unattended agent run" in r["error"]
        st, r = _req(port, "POST", "/api/workspaces/new", {"name": "Made", "open": True})
        assert st == 400 and (W.root() / "Made").exists()                         # made, but not opened
    finally:
        httpd.shutdown()


def test_the_restart_keeps_the_program_and_drops_only_the_workspace_choice():
    f = R.argv_without_workspace
    assert f(["/x/rhythmock", "mcp", "--transport", "streamable-http", "--port", "8765"]) == \
        ["/x/rhythmock", "mcp", "--transport", "streamable-http", "--port", "8765"]
    assert f(["/x/rhythmock", "-w", "A", "--pdk", "k", "mcp", "--workspace=/p", "--port", "1"]) == \
        ["/x/rhythmock", "mcp", "--port", "1"]
    assert f(["/x/rhythmock", "workspace", "load", "A", "ui", "--port", "8800"]) == ["/x/rhythmock", "ui", "--port", "8800"]
    assert f(["-m", "rhythmock.server", "--name", "A", "--transport", "stdio"]) == ["-m", "rhythmock.server",
                                                                                   "--transport", "stdio"]


def _free():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_a_real_server_restarts_in_the_workspace_the_page_opens(tmp_path):
    """The whole program (web UI and MCP server) comes back in the other workspace."""
    W.create("First")
    W.create("Second")
    mcp, ui = _free(), _free()
    env = {**os.environ, "RHYTHMOCK_WORKSPACE": "First", "RHYTHMOCK_DECK_MODE": "off"}
    log = open(tmp_path / "server.log", "w")
    p = subprocess.Popen([sys.executable, "-m", "rhythmock.server", "--transport", "streamable-http",
                          "--port", str(mcp), "--ui-port", str(ui)], env=env, stdout=log, stderr=subprocess.STDOUT)

    def designs():
        try:
            return _req(ui, "GET", "/api/designs")[1]
        except OSError:
            return None
    try:
        t0 = time.time()
        while not (designs() or {}).get("workspace_name"):
            assert time.time() - t0 < 60 and p.poll() is None, (tmp_path / "server.log").read_text()
            time.sleep(0.2)
        assert designs()["workspace_name"] == "First"
        first_start = designs()["server_started"]
        assert (W.root() / "First" / "agent_server.json").exists()
        st, r = _req(ui, "POST", "/api/workspaces/open", {"name": "Second"})
        assert st == 200 and r["result"]["restarting"]
        t0 = time.time()
        while (designs() or {}).get("workspace_name") != "Second":
            assert time.time() - t0 < 60 and p.poll() is None, (tmp_path / "server.log").read_text()
            time.sleep(0.2)
        assert p.poll() is None                                                     # the same process,
        assert designs()["server_started"] != first_start                          # started anew
        t0 = time.time()                                                            # the MCP server is back
        while True:                                                                 # (it starts just after the page)
            try:
                socket.create_connection(("127.0.0.1", mcp), timeout=5).close()
                break
            except OSError:
                assert time.time() - t0 < 30, (tmp_path / "server.log").read_text()
                time.sleep(0.2)
        assert not (W.root() / "First" / "agent_server.json").exists()             # no stale note left behind
        assert "restarting in workspace Second" in (tmp_path / "server.log").read_text()
    finally:
        p.terminate()
        p.wait(timeout=10)
        log.close()


def test_the_workspace_panel_in_a_browser(page, tmp_path):
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser
    port, calls = page
    with pw.sync_playwright() as p:
        browser = _browser(p)
        pg = browser.new_page(viewport={"width": 1400, "height": 950})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"http://127.0.0.1:{port}")
        pg.wait_for_function("document.getElementById('wsname').innerText == 'A'")
        assert "kit freepdk45" in pg.inner_text("#bws")
        pg.click("#bws")
        pg.wait_for_selector("#wsbox h2")
        pg.screenshot(path=str(Path(os.environ.get("RHYTHMOCK_SHOTS", tmp_path)) / "ws_panel.png"))
        text = pg.inner_text("#wsbox").lower()
        for part in ("Open a workspace", "A (open now)", "New workspace", "Kit of this workspace",
                     "cannot change while the workspace has designs", "New kit", "technology/", "cell_library/"):
            assert part.lower() in text, part
        pg.fill("#nwname", "Made")
        pg.click("#wsbox button:has-text('Create')")
        pg.wait_for_selector("#restarting >> text=Restarting rhythmock in workspace Made")
        assert calls == ["Made"] and (W.root() / "Made").exists()
        pg.screenshot(path=str(Path(os.environ.get("RHYTHMOCK_SHOTS", tmp_path)) / "ws_after.png"))
        assert errors == [], errors
        browser.close()


def _fake_run(ws_path, name, **info):
    f = ws_path / "runs" / name
    f.mkdir(parents=True)
    (f / "prompt.txt").write_text("Route it.\n")
    (f / "summary.txt").write_text(f"Run {name}: the summary\ntokens: 1,234 total\n")
    (f / "report.txt").write_text("the full log\n")
    (f / "verbose-log.txt").write_text("✻ Thinking: route the clock first\n")
    (f / "summary.json").write_text(json.dumps({"run": name, "assistant": "Claude Code", "model": "haiku",
                                                "minutes": 0.7, "calls": {"n": 14, "failed": 1}, "success": True,
                                                "tokens": {"total": 1234, "input": 1200, "output": 34}, **info}))
    return f


def test_the_page_lists_ai_runs_and_shows_their_files(page, tmp_path):
    port, calls = page
    a = W.root() / "A"
    _fake_run(a, "20261123-101500-route-it")
    _fake_run(a, "20261123-111500-web-check-it", source="web page", untested=["WARNING: x"])
    st, v = _req(port, "GET", "/api/workspaces")
    rows = v["runs"]
    assert [r["run"] for r in rows] == ["20261123-101500-route-it", "20261123-111500-web-check-it"]
    assert rows[0]["source"] == "agent prompt" and rows[1]["source"] == "web page" and rows[1]["untested"]
    assert rows[0]["tokens"] == 1234 and rows[0]["calls"] == 14 and "verbose-log.txt" in rows[0]["files"]
    st, r = _req(port, "GET", "/api/runs/file?run=20261123-101500-route-it&file=verbose-log.txt")
    assert st == 200 and "route the clock first" in r["text"]
    st, r = _req(port, "GET", "/api/runs/file?run=20261123-101500-route-it&file=../../workspace.json")
    assert st == 400 and "not a run file" in r["error"]
    st, r = _req(port, "GET", "/api/runs/file?run=route&file=summary.txt")       # a part of a name is not enough
    assert st == 404
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser
    with pw.sync_playwright() as p:
        browser = _browser(p)
        pg = browser.new_page(viewport={"width": 1400, "height": 950})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.goto(f"http://127.0.0.1:{port}")
        pg.click("#bws")
        pg.wait_for_selector("#wsbox table.runs")
        table = pg.inner_text("#wsbox table.runs")
        assert "2026-11-23 11:15" in table and "web page" in table and "1,234" in table and "haiku" in table
        assert table.index("11:15") < table.index("10:15")                         # newest first
        pg.click("#wsbox table.runs tr:has-text('10:15') button:has-text('Reasoning')")
        pg.wait_for_selector("#runview >> text=route the clock first")
        pg.click("#wsbox table.runs tr:has-text('10:15') button:has-text('Summary')")
        pg.wait_for_selector("#runview >> text=the summary")
        assert errors == [], errors
        browser.close()


def test_snapshots_on_the_page_take_restore_and_branch_off(page, pdk):
    port, calls = page
    a = W.root() / "A"
    st, r = _req(port, "POST", "/api/workspaces/snapshot/new", {"name": "before routing"})
    assert st == 200 and r["result"]["snapshot"] == "before routing"
    st, v = _req(port, "GET", "/api/workspaces")
    assert [s["name"] for s in v["snapshots"]] == ["before routing"] and v["snapshots"][0]["designs"] == ["d"]
    st, r = _req(port, "POST", "/api/workspaces/snapshot/new", {"name": "before routing"})
    assert st == 400 and "already has a snapshot" in r["error"]
    Session(pdk, a).layout_add_shapes("e", [{"type": "rect", "layer": "metal1", "bbox": [0, 0, 1, 1]}])
    assert W.Workspace(a).designs() == ["d", "e"]
    # an agent that was busy a moment ago: the restore asks for "anyway"
    s = Session(pdk, a)
    s.announce_agent_server({"transport": "streamable-http"})
    s.log_call("mcp", "run_drc", {"design": "e"}, True)
    st, r = _req(port, "POST", "/api/workspaces/snapshot/restore", {"name": "before routing"})
    assert st == 400 and "restore anyway" in r["error"] and calls == []
    st, r = _req(port, "POST", "/api/workspaces/snapshot/restore", {"name": "before routing", "force": True})
    assert st == 200 and r["result"]["restarting"] and calls == ["A"]
    assert W.Workspace(a).designs() == ["d"]                                   # back as it was
    assert r["result"]["saved_current_as"].startswith("before restoring")     # and undoable
    s.withdraw_agent_server()
    st, r = _req(port, "POST", "/api/workspaces/snapshot/diverge",
                 {"name": "before routing", "new_workspace": "A2", "open": True})
    assert st == 200 and r["result"]["created"] == "A2" and calls == ["A", "A2"]
    assert W.Workspace(W.root() / "A2").designs() == ["d"]


def test_restoring_is_refused_where_switching_is(pdk):
    a = W.create("NoSwitch")
    a.snapshot("s")
    httpd = serve(Session(pdk, a.path), port=0, block=False, restart=None,
                  restart_refusal="this is the server of an unattended agent run")
    port = httpd.server_address[1]
    try:
        st, r = _req(port, "POST", "/api/workspaces/snapshot/restore", {"name": "s"})
        assert st == 400 and "cannot restore here" in r["error"] and "snapshot restore" in r["error"]
    finally:
        httpd.shutdown()


def test_the_snapshot_section_in_a_browser(page):
    pw = pytest.importorskip("playwright.sync_api")
    from test_ui_browser import _browser
    port, calls = page
    with pw.sync_playwright() as p:
        browser = _browser(p)
        pg = browser.new_page(viewport={"width": 1400, "height": 950})
        errors = []
        pg.on("pageerror", lambda e: errors.append(str(e)))
        pg.on("dialog", lambda d: d.accept())                                      # "Put the designs back?"
        pg.goto(f"http://127.0.0.1:{port}")
        pg.click("#bws")
        pg.wait_for_selector("#snname")
        pg.fill("#snname", "first try")
        pg.click("#wsbox button:has-text('Take a snapshot')")
        pg.wait_for_selector("#wsbox tr:has-text('first try')")
        pg.click("#wsbox tr:has-text('first try') button:has-text('Restore')")
        pg.wait_for_selector("#restarting >> text=Restarting rhythmock in workspace A")
        assert calls == ["A"]
        assert errors == [], errors
        browser.close()
