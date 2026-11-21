"""Owner approval of agent changes in the web UI (approvals.py): the agent program trusts
the rhythmock tools, and rhythmock asks the owner, whichever provider the agent is from."""
import threading
import time

import pytest

from rhythmock.approvals import READ_ONLY, Approvals
from rhythmock.api import Session
from rhythmock.server import build_server


def _answer_when_asked(ap, allow, note="", timeout=20):
    """Plays the owner at the page: waits for a request, then answers it."""
    def run():
        t0 = time.time()
        while time.time() - t0 < timeout:
            p = ap.pending()
            if p:
                ap.answer(p[0]["id"], allow, note)
                return
            time.sleep(0.05)
    t = threading.Thread(target=run, daemon=True)
    t.start()
    return t


def test_requests_wait_for_the_owners_answer(tmp_path):
    ap = Approvals(tmp_path)
    assert not ap.asking() and ap.status()["pending"] == []
    ap.set_asking(True)
    assert ap.asking() and ap.needs("layout_add_shapes") and not ap.needs("run_drc")
    _answer_when_asked(ap, True)
    rid = ap.request("layout_add_shapes", {"design": "d", "shapes": []})
    assert ap.wait(rid)["allow"] and ap.pending() == []                     # answered, and tidied up
    _answer_when_asked(ap, False, "not that layer")
    ans = ap.wait(ap.request("layout_delete", {"design": "d", "ids": ["S1"]}))
    assert not ans["allow"] and "not that layer" in Approvals.refusal("layout_delete", ans)
    quick = Approvals(tmp_path, timeout_s=0.3)                              # nobody answers: refused
    assert "nobody answered" in quick.wait(quick.request("layout_clear", {"design": "d"}))["note"]
    assert ap.answer("nosuch", True)["answered"] is False


def test_turning_asking_off_lets_waiting_changes_through(tmp_path):
    ap = Approvals(tmp_path)
    ap.set_asking(True)
    rid = ap.request("synthesize", {"design": "d"})
    ap.set_asking(False)
    assert ap.wait(rid)["allow"]


def test_read_only_names_are_real_tools(pdk, tmp_path):
    import asyncio
    tools = {t.name for t in asyncio.run(build_server(Session(pdk, tmp_path, role="agent")).list_tools())}
    assert READ_ONLY <= tools, sorted(READ_ONLY - tools)
    # everything that edits, saves, imports or exports asks
    assert {"layout_add_shapes", "synthesize", "undo", "design_save", "export_gds", "layout_import"} <= tools - READ_ONLY


pytest.importorskip("mcp")
from test_client_http import server  # noqa: E402,F401  (a real MCP server over HTTP)
from rhythmock import client  # noqa: E402


def test_an_agent_over_mcp_waits_and_is_told_when_refused(server):
    url, ws = server
    ap = Approvals(ws)
    ap.set_asking(True)
    try:
        shape = {"design": "ap", "shapes": [{"type": "rect", "layer": "metal1", "bbox": [0, 0, 1, 1]}]}
        _answer_when_asked(ap, False)
        r = client.call_tool(url, "layout_add_shapes", shape)
        assert r["error"] and "did not approve" in r["text"] and "Nothing was changed" in r["text"]
        assert "ap" not in client.call_tool(url, "list_designs")["text"]    # reading never waits
        _answer_when_asked(ap, True)
        r = client.call_tool(url, "layout_add_shapes", shape)
        assert not r["error"], r["text"]
        # while one call waits for the owner, other agents' calls still get answers
        waiting = threading.Thread(target=client.call_tool, args=(url, "layout_delete", {"design": "ap", "ids": ["S1"]}))
        waiting.start()
        t0 = time.time()
        while not ap.pending():
            assert time.time() - t0 < 20
            time.sleep(0.05)
        t1 = time.time()
        assert not client.call_tool(url, "design_status", {"design": "ap"})["error"] and time.time() - t1 < 10
        ap.answer(ap.pending()[0]["id"], True)
        waiting.join(20)
        assert not waiting.is_alive()
    finally:
        ap.set_asking(False)
