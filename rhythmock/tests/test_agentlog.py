"""Reading agent programs' output (agentlog.py): reasoning, actions, token use.
The lines are hand-written in each program's documented shape (Claude Code's
checked against a real run of version 2.1.330)."""
import json

import pytest

from rhythmock.agentlog import AgentStream, describe_tokens


def feed(fmt, records):
    s = AgentStream(fmt)
    for r in records:
        s.feed(r if isinstance(r, str) else json.dumps(r))
    s.finish()
    return s


def kinds(s):
    return [e["kind"] for e in s.events]


CLAUDE = [
    {"type": "system", "subtype": "init", "model": "claude-haiku-5-5", "session_id": "s1", "tools": []},
    {"type": "assistant", "message": {"id": "m1", "content": [
        {"type": "thinking", "thinking": "The design needs synthesis first.\nThen placement."},
        {"type": "text", "text": "I'll synthesize the AND gate."},
        {"type": "tool_use", "id": "t1", "name": "mcp__rhythmock__synthesize",
         "input": {"design": "and2", "top": "and2"}}],
        "usage": {"input_tokens": 2, "cache_creation_input_tokens": 3976, "cache_read_input_tokens": 3474,
                  "output_tokens": 1}}},
    {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1",
                                              "content": [{"type": "text", "text": '{"n_instances": 1}'}]}]}},
    {"type": "rate_limit_event", "rate_limit_info": {}},
    {"type": "assistant", "message": {"id": "m2", "content": [{"type": "text", "text": "Done."}],
                                      "usage": {"input_tokens": 5, "output_tokens": 3}}},
    {"type": "result", "subtype": "success", "is_error": False, "num_turns": 2, "result": "Done.",
     "total_cost_usd": 0.00123,
     "usage": {"input_tokens": 7, "cache_creation_input_tokens": 3976, "cache_read_input_tokens": 3474,
               "output_tokens": 40, "output_tokens_details": {"thinking_tokens": 12}}},
]


def test_claude_code_stream_json():
    s = feed("claude-stream-json", CLAUDE)
    assert kinds(s) == ["start", "thinking", "text", "tool_call", "tool_result", "text", "result"]
    call = s.events[3]
    assert call["tool"] == "rhythmock.synthesize" and call["args"] == {"design": "and2", "top": "and2"}
    assert s.events[4]["tool"] == "rhythmock.synthesize" and "n_instances" in s.events[4]["text"]
    t = s.tokens()
    # the final record counts, not the partial per-message numbers
    assert t["reported"] and t["input"] == 7 + 3976 + 3474 and t["cache_read"] == 3474 and t["cache_write"] == 3976
    assert t["output"] == 40 and t["reasoning"] == 12 and t["cost_usd"] == 0.00123 and t["turns"] == 2
    assert t["total"] == t["input"] + 40
    line = describe_tokens(t)
    assert "7,497 total, 7,457 in (3,474 read from cache)" in line and "40 out (of which 12 reasoning)" in line and "$0.0012" in line
    # rendering, like Claude Code shows it
    lines = [l for e in s.events for l in AgentStream.render(e)]
    assert "✻ Thinking: The design needs synthesis first." in lines and "  Then placement." in lines
    assert "⏺ rhythmock.synthesize(design=and2, top=and2)" in lines
    assert '  ⎿ {"n_instances": 1}' in lines and "■ finished, 2 turns: Done." in lines


def test_claude_code_stopped_early_still_counts_the_messages_seen():
    s = feed("claude-stream-json", CLAUDE[:5])
    t = s.tokens()
    assert t["reported"] and "did not finish" in t["how"]
    assert t["output"] == 1 + 3 and t["input"] == 2 + 3976 + 3474 + 5


def test_codex_exec_json():
    s = feed("codex-json", [
        {"type": "thread.started", "thread_id": "th1"},
        {"type": "turn.started"},
        {"type": "item.started", "item": {"id": "i0", "type": "reasoning", "text": ""}},
        {"type": "item.completed", "item": {"id": "i0", "type": "reasoning", "text": "**Planning** the layout"}},
        {"type": "item.completed", "item": {"id": "i1", "type": "mcp_tool_call", "server": "rhythmock",
                                            "tool": "run_drc", "arguments": {"design": "and2"}, "status": "completed",
                                            "result": {"content": [{"type": "text", "text": '{"clean": true}'}]}}},
        {"type": "item.completed", "item": {"id": "i2", "type": "command_execution", "command": "ls",
                                            "aggregated_output": "a.v\n", "exit_code": 0, "status": "completed"}},
        {"type": "item.completed", "item": {"id": "i3", "type": "agent_message", "text": "DRC is clean."}},
        {"type": "turn.completed", "usage": {"input_tokens": 24763, "cached_input_tokens": 24448,
                                             "output_tokens": 122, "reasoning_output_tokens": 64}},
    ])
    assert kinds(s) == ["start", "thinking", "tool_call", "tool_result", "tool_call", "tool_result", "text"]
    assert s.events[2]["tool"] == "rhythmock.run_drc" and s.events[3]["text"] == '{"clean": true}'
    t = s.tokens()
    assert (t["input"], t["cache_read"], t["output"], t["reasoning"]) == (24763, 24448, 122, 64)
    assert t["total"] == 24885 and t["cost_usd"] is None


def test_gemini_stream_json_joins_text_pieces():
    s = feed("gemini-stream-json", [
        {"type": "init", "session_id": "g1", "model": "gemini-3-pro"},
        {"type": "message", "role": "user", "content": "go"},
        {"type": "message", "role": "assistant", "content": "Let me ", "delta": True},
        {"type": "message", "role": "assistant", "content": "check DRC.", "delta": True},
        {"type": "tool_use", "tool_name": "run_drc", "tool_id": "c1", "parameters": {"design": "and2"}},
        {"type": "tool_result", "tool_id": "c1", "status": "success", "output": "clean"},
        {"type": "message", "role": "assistant", "content": "All good.", "delta": True},
        {"type": "result", "status": "success",
         "stats": {"total_tokens": 1500, "input_tokens": 1200, "output_tokens": 300, "duration_ms": 900}},
    ])
    assert kinds(s) == ["start", "text", "tool_call", "tool_result", "text", "result"]
    assert s.events[1]["text"] == "Let me check DRC." and s.events[4]["text"] == "All good."
    assert s.events[3]["tool"] == "run_drc"
    t = s.tokens()
    assert (t["input"], t["output"], t["total"]) == (1200, 300, 1500)


def test_opencode_json():
    s = feed("opencode-json", [
        {"type": "step_start", "part": {}},
        {"type": "reasoning", "part": {"text": "Route the nets."}},
        {"type": "tool_use", "part": {"tool": "rhythmock_auto_route", "callID": "x",
                                      "state": {"status": "completed", "input": {"design": "and2"},
                                                "output": '{"failed": []}'}}},
        {"type": "step_finish", "part": {"reason": "tool-calls", "cost": 0.01,
                                         "tokens": {"input": 100, "output": 20, "reasoning": 5,
                                                    "cache": {"read": 1000, "write": 50}}}},
        {"type": "text", "part": {"text": "Routed."}},
        {"type": "step_finish", "part": {"reason": "stop", "cost": 0.002,
                                         "tokens": {"input": 10, "output": 4, "reasoning": 0,
                                                    "cache": {"read": 1100, "write": 0}}}},
    ])
    assert kinds(s) == ["thinking", "tool_call", "tool_result", "text"]
    t = s.tokens()
    assert t["input"] == 110 + 2100 + 50 and t["cache_read"] == 2100 and t["output"] == 24
    assert t["cost_usd"] == pytest.approx(0.012)


def test_other_json_programs_and_plain_text():
    s = feed("json-lines", [{"type": "assistant.message", "content": "Working on it"},
                            {"type": "usage", "usage": {"inputTokens": 900, "outputTokens": 80}},
                            {"type": "usage", "usage": {"inputTokens": 1800, "outputTokens": 150}}])
    assert s.events[0] == {"kind": "text", "text": "Working on it", "raw": {"type": "assistant.message",
                                                                          "content": "Working on it"}}
    t = s.tokens()
    assert t["reported"] and (t["input"], t["output"]) == (1800, 150) and "best effort" in t["how"]
    # a program that prints one pretty-printed JSON document at the end (gemini --output-format json)
    doc = json.dumps({"response": "ok", "stats": {"models": {"m": {"tokens": {"prompt": 50, "candidates": 7}}}}},
                     indent=2)
    s = feed("json-lines", doc.splitlines())
    assert s.events[-1]["kind"] == "result" and (s.tokens()["input"], s.tokens()["output"]) == (50, 7)
    s = feed("text", ["I will place the cells.", "", "Done."])
    assert [e["text"] for e in s.events] == ["I will place the cells.", "", "Done."]
    assert AgentStream.render(s.events[0]) == ["I will place the cells."]         # shown as printed
    t = s.tokens()
    assert not t["reported"] and "plain text" in t["how"] and describe_tokens(t).startswith("tokens: unknown")
    with pytest.raises(ValueError, match="unknown output format"):
        AgentStream("yaml")


def test_non_json_lines_in_a_json_stream_are_kept():
    s = feed("claude-stream-json", ["Warning: something on stderr", CLAUDE[0]])
    assert s.events[0] == {"kind": "note", "text": "Warning: something on stderr"}
    assert AgentStream.render(s.events[0]) == ["Warning: something on stderr"]


# Antigravity CLI (agy -p ... --output-format stream-json). The shape of the events is its
# headless documentation's; the text pieces are lines of a real run (another user, 2026-11-30).
def test_antigravity_stream_json():
    su = lambda i, **kw: {"event": "step_update", "step_update": {"conversation_id": "c1", "step_index": i, **kw}}
    s = feed("antigravity-stream-json", [
        {"event": "init", "conversation_id": "c1", "init": {"cwd": "/w", "tools": ["run_command"],
                                                          "permission_mode": "request-review", "model": "gemini-4-hydrogen-medium"}},
        su(0, state="DONE", step_type="user_input"),
        su(1, state="ACTIVE", step_type="agent_response", text_delta="Let me "),
        su(1, state="ACTIVE", step_type="agent_response", text_delta="check DRC."),
        su(1, state="DONE", step_type="agent_response", duration_seconds=1.2,
           usage={"input_tokens": 900, "output_tokens": 40, "total_tokens": 940}),
        su(2, state="ACTIVE", step_type="tool", tool_name="rhythmock/run_drc"),
        su(2, state="DONE", step_type="tool", tool_name="rhythmock/run_drc",
           tool_info={"name": "rhythmock/run_drc", "parameters": {"design": "and2"}, "output": '{"clean": true}'}),
        su(3, state="DONE", step_type="tool", tool_name="mcp_rhythmock_run_lvs",
           tool_info={"name": "mcp_rhythmock_run_lvs", "parameters": {"design": "and2"},
                      "error": {"type": "TOOL_ERROR", "message": "no layout"}}),
        su(4, state="DONE", step_type="checkpoint", usage={"input_tokens": 10, "output_tokens": 1, "total_tokens": 11}),
        {"event": "result", "result": {"conversation_id": "c1", "status": "SUCCESS", "response": "The 2-input AND gate is done.",
                                       "duration_seconds": 66.0, "num_turns": 1,
                                       "usage": {"input_tokens": 56977, "output_tokens": 8243, "thinking_tokens": 1200,
                                                 "cache_read_tokens": 30000, "total_tokens": 65220}}},
    ])
    assert kinds(s) == ["start", "text", "tool_call", "tool_result", "tool_call", "tool_result", "result"]
    assert s.events[0]["model"] == "gemini-4-hydrogen-medium"
    assert s.events[1]["text"] == "Let me check DRC."                 # pieces joined, said once
    assert s.events[2]["tool"] == "rhythmock.run_drc" and s.events[2]["args"] == {"design": "and2"}
    assert s.events[3]["text"] == '{"clean": true}' and not s.events[3]["error"]
    assert s.events[4]["tool"] == "rhythmock.run_lvs" and s.events[5]["error"] and "no layout" in s.events[5]["text"]
    assert s.events[6]["text"] == "The 2-input AND gate is done." and not s.events[6]["error"]
    t = s.tokens()
    # counted like the other programs: cache reads in the input, thinking in the output
    assert (t["input"], t["output"], t["reasoning"], t["cache_read"], t["total"]) == \
        (56977 + 30000, 8243 + 1200, 1200, 30000, 56977 + 30000 + 8243 + 1200)
    assert t["how"].startswith("Antigravity's result record")


def test_antigravity_calls_mcp_tools_through_call_mcp_tool():
    """In the shape of a real run's lines (Antigravity 1.5.25, 2026-12-05; values made up):
    every MCP call is a step of the tool call_mcp_tool, whose parameters name the server and tool."""
    lines = [
        {"event": "step_update", "step_update": {"conversation_id": "c1", "step_index": 2, "state": "DONE",
         "step_type": "tool", "tool_name": "read_file", "duration_seconds": 0.6, "tool_info": {"name": "read_file",
         "parameters": {"Path": "/home/me/notes.md"}, "output": "5 lines, 80 bytes"}}},
        {"event": "step_update", "step_update": {"conversation_id": "c1", "step_index": 12, "state": "DONE",
         "step_type": "tool", "tool_name": "call_mcp_tool", "duration_seconds": 0.73, "tool_info": {"name": "call_mcp_tool",
         "parameters": {"Arguments": {}, "ServerName": "rhythmock", "ToolName": "pdk_info"},
         "output": "{\n \"name\": \"a kit\"\n}"}}},
        {"event": "step_update", "step_update": {"conversation_id": "c1", "step_index": 20, "state": "DONE",
         "step_type": "tool", "tool_name": "call_mcp_tool", "tool_info": {"name": "call_mcp_tool",
         "parameters": {"Arguments": {"design": "and2"}, "ServerName": "rhythmock", "ToolName": "run_drc"},
         "output": "{\n \"clean\": true\n}"}}},
        {"event": "step_update", "step_update": {"conversation_id": "c1", "step_index": 21, "state": "DONE",
         "step_type": "tool", "tool_name": "call_mcp_tool", "tool_info": {"name": "call_mcp_tool",
         "parameters": {"Arguments": {"q": 1}, "ServerName": "other", "ToolName": "lookup"}, "output": "x"}}},
    ]
    s = feed("antigravity-stream-json", lines)
    calls = [e for e in s.events if e["kind"] == "tool_call"]
    assert [c["tool"] for c in calls] == ["read_file", "rhythmock.pdk_info", "rhythmock.run_drc", "other/lookup"]
    assert calls[2]["args"] == {"design": "and2"} and calls[1]["args"] == {}
    results = [e for e in s.events if e["kind"] == "tool_result"]
    assert results[2]["tool"] == "rhythmock.run_drc" and '"clean": true' in results[2]["text"] and not results[2]["error"]


def test_antigravity_stopped_early_and_failed_runs():
    su = lambda i, **kw: {"event": "step_update", "step_update": {"step_index": i, **kw}}
    s = feed("antigravity-stream-json", [
        su(0, state="DONE", step_type="agent_response", text_delta="Working.",
           usage={"input_tokens": 100, "output_tokens": 5, "total_tokens": 105}),
        su(1, state="DONE", step_type="checkpoint", usage={"input_tokens": 50, "output_tokens": 2, "total_tokens": 52}),
    ])
    t = s.tokens()
    assert (t["input"], t["output"], t["total"]) == (150, 7, 157) and "did not finish" in t["how"]
    bad = feed("antigravity-stream-json", [{"event": "result", "result": {"status": "ERROR",
                                                                          "error": {"message": "model not found"}}}])
    assert bad.events[0]["error"] and bad.events[0]["text"] == "ERROR: model not found"


def test_mcp_tool_names_in_the_forms_programs_write_them():
    from rhythmock.agentlog import _mcp_tool_name
    for name in ("mcp__rhythmock__synthesize", "mcp_rhythmock_synthesize", "rhythmock/synthesize",
                 "rhythmock:synthesize", "rhythmock.synthesize"):
        assert _mcp_tool_name(name) == "rhythmock.synthesize", name
    assert _mcp_tool_name("run_command") == "run_command"


@pytest.mark.parametrize("fmt,line,session", [
    ("claude-stream-json", {"type": "system", "subtype": "init", "session_id": "c-1", "model": "m"}, "c-1"),
    ("codex-json", {"type": "thread.started", "thread_id": "019a-thread"}, "019a-thread"),
    ("gemini-stream-json", {"type": "init", "session_id": "g-1", "model": "m"}, "g-1"),
    ("antigravity-stream-json", {"event": "init", "conversation_id": "a-1", "init": {"model": "m"}}, "a-1"),
    ("opencode-json", {"type": "step_start", "sessionID": "ses_4f2a", "part": {}}, "ses_4f2a"),
    ("json-lines", {"type": "session.start", "sessionId": "cp-1"}, "cp-1"),
])
def test_the_program_s_conversation_id_is_read_so_a_paused_run_can_continue_it(fmt, line, session):
    s = AgentStream(fmt)
    s.feed(json.dumps(line))
    s.feed(json.dumps({"type": "later", "session_id": "not this one"}))
    assert s.session == session
