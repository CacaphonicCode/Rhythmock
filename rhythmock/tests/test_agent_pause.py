"""While the page verifies an agent program, its own MCP server turns agent tool calls away
(they could only come from a program that ignored its run's address) and counts them."""
import asyncio

import pytest

from rhythmock import agent_pause
from rhythmock import assistants as A
from rhythmock.api import Session
from rhythmock.server import build_server

pytest.importorskip("mcp")


def _call(mcp, tool, args=None):
    try:
        return "ok", asyncio.run(mcp.call_tool(tool, args or {}))
    except Exception as e:                      # the SDK's ToolError, as an agent would see it
        return "refused", str(e)


def test_agent_calls_are_turned_away_and_counted_while_paused(pdk, tmp_path):
    S = Session(pdk, tmp_path, role="agent")
    mcp = build_server(S)
    assert _call(mcp, "list_designs")[0] == "ok"
    agent_pause.start("rhythmock is testing an agent program; try again in a few minutes")
    try:
        with pytest.raises(RuntimeError, match="already"):
            agent_pause.start("twice")
        kind, text = _call(mcp, "list_designs")
        assert kind == "refused" and "testing an agent program" in text
        assert _call(mcp, "schematic_new", {"design": "x"})[0] == "refused"         # an edit, too
    finally:
        refused = agent_pause.stop()
    assert [r["tool"] for r in refused] == ["list_designs", "schematic_new"]
    assert "x" not in S.list_designs()["designs"]                       # nothing was changed
    assert _call(mcp, "list_designs")[0] == "ok" and agent_pause.refusing() is None
    # the refusals are in the activity log like any refused call
    acts = [r for r in S._activity() if r.get("tool") == "list_designs" and not r.get("ok")]
    assert acts and "testing an agent program" in (acts[-1].get("error") or "")


def test_a_passed_verify_is_kept_beside_the_lists(tmp_path):
    assert A.recorded_verifications() == {}
    f = A.record_verification("Codex", "codex 0.50, 2026-12-04")
    A.record_verification('Odd "name"', "x, 2026-12-04")
    assert f == A.verified_file() and A.recorded_verifications() == {
        "Codex": "codex 0.50, 2026-12-04", 'Odd "name"': "x, 2026-12-04"}
    conf = tmp_path / "list.toml"
    conf.write_text('[[assistant]]\nname = "Codex"\ncommand = ["codex"]\n'
                    '[[assistant]]\nname = "Mine"\ncommand = ["mine"]\nverified = "own line"\n')
    got = {a["name"]: a["verified"] for a in A.load(conf)}
    assert got == {"Codex": "codex 0.50, 2026-12-04", "Mine": "own line"}
