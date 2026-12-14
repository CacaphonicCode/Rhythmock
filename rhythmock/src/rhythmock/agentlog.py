"""Reading an AI agent program's output: its reasoning, actions and token use.

rhythmock knows no provider. Each entry of assistants.toml may say which
output format its command produces (`output = "..."`, with the matching flag in
its command); this module turns every output line into events and a readable
rendering, and adds up the tokens the program reports:

    text                 plain text (the default): every line is shown as it is;
                         token use is not known
    claude-stream-json   Claude Code: --output-format stream-json --verbose
    codex-json           Codex: codex exec --json
    gemini-stream-json   Gemini CLI: --output-format stream-json
    opencode-json        OpenCode: opencode run --format json
    antigravity-stream-json  Antigravity CLI (Gemini CLI's successor): agy -p ...
                         --output-format stream-json
    json-lines           any other program that writes one JSON object per line
                         (best effort: text fields are shown, token counts found
                         by their usual names)

Events: {"kind": start | thinking | text | tool_call | tool_result | result |
note, ...}. Every event keeps the program's own line in "raw".

Tokens are normalized so that runs of different programs can be compared:
input (every prompt token the model read, including those served from a
cache), cache_read and cache_write (parts of input), output, reasoning (part
of output, when reported), total (input + output), cost_usd (when the program
reports it). The program's own numbers are kept in "raw". Programs count
differently; "how" says what was added up.
"""
from __future__ import annotations

import json

FORMATS = ("text", "claude-stream-json", "codex-json", "gemini-stream-json", "opencode-json",
           "antigravity-stream-json", "json-lines")

# Readers checked against a real program's output (format: what it was checked with).
# A reader not listed here follows the program's documentation only: runs with it get
# a warning that token counts and the reasoning log may be wrong
# (rhythmock/docs/TESTING_AGENTS.md says how to check one and add it here).
VERIFIED_FORMATS = {
    "text": "plain text needs no reader",
    "claude-stream-json": "Claude Code 2.1.330, 2026-11-21",
    "codex-json": "Codex 0.174.0, 2026-12-05",
    "antigravity-stream-json": "Antigravity 1.5.25, 2026-12-05",
}

SHORT = 300            # characters of a tool argument or result in the short rendering


def _s(x, limit: int | None = None) -> str:
    if x is None:
        return ""
    t = x if isinstance(x, str) else json.dumps(x, ensure_ascii=False, default=str)
    t = t.strip()
    if limit and len(t) > limit:
        t = t[:limit] + f"... ({len(t) - limit} more characters)"
    return t


def _tool_name(name: str) -> str:
    """mcp__rhythmock__synthesize -> rhythmock.synthesize"""
    if name and name.startswith("mcp__"):
        parts = name.split("__")
        if len(parts) >= 3:
            return f"{parts[1]}.{'__'.join(parts[2:])}"
    return name or "?"


def _mcp_tool_name(name: str) -> str:
    """An MCP tool's name in the forms programs write it, as server.tool:
    mcp__rhythmock__synthesize, mcp_rhythmock_synthesize, rhythmock/synthesize,
    rhythmock:synthesize, rhythmock.synthesize. Other names are kept as they are."""
    import re
    if not name:
        return "?"
    if name.startswith("mcp__"):
        return _tool_name(name)
    m = re.fullmatch(r"(?:mcp_)?(rhythmock)[/:._](\w+)", name)
    return f"{m.group(1)}.{m.group(2)}" if m else name


def _content_text(c) -> str:
    """Text of a tool result's content: a string, or a list of {type: text, text}."""
    if isinstance(c, str):
        return c
    if isinstance(c, list):
        return "\n".join(_content_text(x) for x in c)
    if isinstance(c, dict):
        if c.get("type") == "text":
            return c.get("text", "")
        if c.get("type") == "image":
            return "[image]"
        return _s(c)
    return _s(c)


def _num(d: dict, *keys) -> int | None:
    for k in keys:
        v = d.get(k)
        if isinstance(v, (int, float)) and not isinstance(v, bool):
            return int(v)
    return None



def same_basis(t: dict | None) -> dict | None:
    """A token record counted the way every program's is compared: input with the cache reads
    in it, output with the thinking in it, total = input + output (Claude Code and Codex count
    so themselves). Antigravity counts both apart: in each of the 44 runs checked (2026-12-14)
    its cache reads were larger than its input, and its total was input + output alone, so it
    leaves out the cache reads (most of a run's tokens) and the thinking. Records saved before
    this correction are corrected when read again (prices, a battery's --render); a record
    already corrected is returned as it is."""
    if not t or t.get("same_basis") or "Antigravity" not in (t.get("how") or ""):
        return t
    x = t.get("raw") or {}
    if not isinstance(x, dict) or x.get("input_tokens") is None:
        return t
    inp = (x.get("input_tokens") or 0) + (x.get("cache_read_tokens") or 0)
    out = (x.get("output_tokens") or 0) + (x.get("thinking_tokens") or 0)
    return {**t, "input": inp, "output": out, "total": inp + out, "same_basis": True,
            "how": t["how"] + "; its separate cache reads and thinking added in, as the other programs count"}

class AgentStream:
    def __init__(self, fmt: str | None = "text", program: str = ""):
        fmt = fmt or "text"
        if fmt not in FORMATS:
            raise ValueError(f'unknown output format "{fmt}"; use one of: {", ".join(FORMATS)}')
        self.fmt, self.program = fmt, program
        self.events: list[dict] = []
        self._usage = {}              # what the program reported, by kind
        self._tools: dict[str, str] = {}
        self._pending = ""            # Gemini sends assistant text in pieces
        self._steps: dict = {}         # Antigravity: text pieces and what was told, per step
        self._unparsed: list[str] = []
        self.n_json = 0
        self.session: str | None = None   # the program's id of this conversation, to resume it (resume_args)

    # ---------------------------------------------------------------- input
    def feed(self, line: str) -> list[dict]:
        """Events of one output line (also appended to self.events)."""
        out: list[dict] = []
        stripped = line.strip()
        d = None
        if self.fmt != "text" and stripped.startswith("{"):
            try:
                d = json.loads(stripped)
            except ValueError:
                d = None
        if not isinstance(d, dict):
            if stripped and self.fmt != "text":
                self._unparsed.append(line)
            out = [{"kind": "text", "text": line, "plain": True} if self.fmt == "text" else
                   {"kind": "note", "text": line}] if stripped or self.fmt == "text" else []
        else:
            self.n_json += 1
            out = getattr(self, "_" + self.fmt.replace("-", "_"))(d)
            for e in out:
                e.setdefault("raw", d)
            if self.session is None:
                self.session = next((e["session"] for e in out if e.get("kind") == "start" and e.get("session")),
                                    None) or _session_in(d)
        if self.fmt == "gemini-stream-json" and d is not None and not (d.get("type") == "message"):
            out = self._flush() + out
        self.events += out
        return out

    def finish(self) -> list[dict]:
        out = self._flush()
        # a program that printed one (pretty-printed) JSON document at the end
        if self.fmt != "text" and not self.n_json and self._unparsed:
            try:
                d = json.loads("\n".join(self._unparsed))
            except ValueError:
                d = None
            if isinstance(d, dict):
                self._generic_usage(d)
                text = d.get("response") or d.get("result") or d.get("text")
                if isinstance(text, str):
                    out.append({"kind": "result", "text": text, "raw": d})
        self.events += out
        return out

    def _flush(self) -> list[dict]:
        if not self._pending:
            return []
        e = {"kind": "text", "text": self._pending}
        self._pending = ""
        return [e]

    # ---------------------------------------------------------------- formats
    def _claude_stream_json(self, d: dict) -> list[dict]:
        t = d.get("type")
        if t == "system" and d.get("subtype") == "init":
            return [{"kind": "start", "model": d.get("model"), "session": d.get("session_id")}]
        if t in ("assistant", "user"):
            msg = d.get("message") or {}
            out = []
            for c in msg.get("content") or []:
                if not isinstance(c, dict):
                    continue
                ct = c.get("type")
                if ct == "text" and t == "assistant":
                    out.append({"kind": "text", "text": c.get("text", "")})
                elif ct in ("thinking", "redacted_thinking"):
                    out.append({"kind": "thinking", "text": c.get("thinking") or
                                "(the program left the text out; Claude Code includes it with "
                                "--thinking-display summarized)"})
                elif ct in ("tool_use", "server_tool_use"):
                    self._tools[c.get("id", "")] = c.get("name", "")
                    out.append({"kind": "tool_call", "tool": _tool_name(c.get("name", "")), "args": c.get("input"),
                                "id": c.get("id")})
                elif ct == "tool_result":
                    out.append({"kind": "tool_result", "id": c.get("tool_use_id"),
                                "tool": _tool_name(self._tools.get(c.get("tool_use_id", ""), "")),
                                "text": _content_text(c.get("content")), "error": bool(c.get("is_error"))})
            if t == "assistant" and isinstance(msg.get("usage"), dict):
                self._usage.setdefault("messages", {})[msg.get("id") or len(self._usage.get("messages", {}))] = \
                    msg["usage"]
            return out
        if t == "result":
            self._usage["result"] = {"usage": d.get("usage") or {}, "cost": d.get("total_cost_usd"),
                                     "turns": d.get("num_turns")}
            return [{"kind": "result", "text": d.get("result") if isinstance(d.get("result"), str) else "",
                     "error": bool(d.get("is_error")), "turns": d.get("num_turns")}]
        return []                                     # rate limits, partial chunks, ...

    def _codex_json(self, d: dict) -> list[dict]:
        t = d.get("type", "")
        if t == "thread.started":
            return [{"kind": "start", "session": d.get("thread_id")}]
        if t in ("turn.completed", "turn.failed"):
            if isinstance(d.get("usage"), dict):
                self._usage.setdefault("turns", []).append(d["usage"])
            if t == "turn.failed":
                return [{"kind": "result", "error": True, "text": _s((d.get("error") or {}).get("message")
                                                                       or d.get("error"))}]
            return []
        if t == "error":
            return [{"kind": "note", "text": "error: " + _s(d.get("message") or d)}]
        if t != "item.completed":
            return []                                  # item.started / item.updated: the completed one follows
        it = d.get("item") or {}
        kind = it.get("type") or it.get("item_type") or ""
        if kind in ("agent_message", "assistant_message"):
            return [{"kind": "text", "text": it.get("text", "")}]
        if kind == "reasoning":
            return [{"kind": "thinking", "text": it.get("text", "")}]
        if kind == "mcp_tool_call":
            name = f"{it.get('server', '?')}.{it.get('tool', '?')}"
            res = it.get("result")
            if isinstance(res, dict) and "content" in res:
                res = _content_text(res["content"])
            err = it.get("error") or (it.get("status") == "failed")
            return [{"kind": "tool_call", "tool": name, "args": it.get("arguments"), "id": it.get("id")},
                    {"kind": "tool_result", "tool": name, "id": it.get("id"),
                     "text": _s(it.get("error")) if it.get("error") else _s(res), "error": bool(err)}]
        if kind == "command_execution":
            return [{"kind": "tool_call", "tool": "shell", "args": it.get("command"), "id": it.get("id")},
                    {"kind": "tool_result", "tool": "shell", "id": it.get("id"),
                     "text": _s(it.get("aggregated_output")), "error": it.get("exit_code") not in (0, None)}]
        return [{"kind": "note", "text": f"{kind}: {_s({k: v for k, v in it.items() if k not in ('id', 'type')}, SHORT)}"}]

    def _gemini_stream_json(self, d: dict) -> list[dict]:
        t = d.get("type")
        if t == "init":
            return [{"kind": "start", "model": d.get("model"), "session": d.get("session_id")}]
        if t == "message":
            if d.get("role") == "assistant":
                if d.get("delta"):
                    self._pending += d.get("content") or ""
                    return []
                return [{"kind": "text", "text": d.get("content") or ""}]
            return []
        if t == "tool_use":
            self._tools[d.get("tool_id", "")] = d.get("tool_name", "")
            return [{"kind": "tool_call", "tool": d.get("tool_name", "?"), "args": d.get("parameters"),
                     "id": d.get("tool_id")}]
        if t == "tool_result":
            return [{"kind": "tool_result", "id": d.get("tool_id"), "tool": self._tools.get(d.get("tool_id", ""), ""),
                     "text": _s(d.get("output") if d.get("output") is not None else d.get("error")),
                     "error": d.get("status") == "error"}]
        if t == "error":
            return [{"kind": "note", "text": "error: " + _s(d.get("message") or d)}]
        if t == "result":
            self._usage["stats"] = d.get("stats") or {}
            return [{"kind": "result", "error": d.get("status") == "error", "text": _s(d.get("error"))}]
        return []

    def _antigravity_stream_json(self, d: dict) -> list[dict]:
        """Antigravity CLI, --output-format stream-json (its headless documentation): one
        `init`, then `step_update` events ({"event": "step_update", "step_update": {...}}:
        step_index, state ACTIVE / DONE, step_type user_input | agent_response | tool |
        checkpoint, text_delta, tool_info {name, parameters, output, error}, usage), and
        one `result` (status, response, usage). A step is reported once, when DONE. An MCP
        tool is called through its own tool `call_mcp_tool`, whose parameters name the
        server and the tool (its real output, 1.5.25; the documentation does not say)."""
        ev = d.get("event")
        if ev == "init":
            i = d.get("init") or {}
            return [{"kind": "start", "model": i.get("model"), "session": d.get("conversation_id")}]
        if ev == "result":
            r = d.get("result") or {}
            self._usage["ag_result"] = r.get("usage") or {}
            ok = r.get("status") == "SUCCESS"
            err = r.get("error")
            return [{"kind": "result", "error": not ok,
                     "text": _s(r.get("response")) if ok else f"{r.get('status')}: {_s(err.get('message') if isinstance(err, dict) else err)}"}]
        if ev != "step_update":
            return [{"kind": "note", "text": _s(d, SHORT)}] if ev else []
        st = d.get("step_update") or {}
        key = st.get("step_index")
        step = self._steps.setdefault(key, {"text": "", "told": False})
        if st.get("usage"):
            self._usage.setdefault("ag_steps", {})[key] = st["usage"]
        kind = st.get("step_type")
        if st.get("text_delta"):
            step["text"] += st["text_delta"]
        if st.get("state") != "DONE" or step["told"]:
            return []
        step["told"] = True
        if kind == "agent_response":
            return [{"kind": "text", "text": step["text"]}] if step["text"].strip() else []
        if kind in ("thinking", "reasoning", "planner_response") and step["text"].strip():
            return [{"kind": "thinking", "text": step["text"]}]
        if kind == "tool":
            info = st.get("tool_info") or {}
            name = info.get("name") or st.get("tool_name") or ""
            args = info.get("parameters")
            if name == "call_mcp_tool" and isinstance(args, dict) and args.get("ToolName"):
                # every MCP call goes through one tool of its own (seen 2026-12-05, 1.5.25):
                # {"ServerName": "rhythmock", "ToolName": "pdk_info", "Arguments": {...}}
                server = args.get("ServerName")
                name, args = (f"{server}/{args['ToolName']}" if server else args["ToolName"]), args.get("Arguments")
            name = _mcp_tool_name(name)
            err = info.get("error")
            return [{"kind": "tool_call", "tool": name, "args": args, "id": key},
                    {"kind": "tool_result", "tool": name, "id": key, "error": bool(err),
                     "text": _s(f"{err.get('type', 'error')}: {err.get('message')}" if isinstance(err, dict) else
                                (err if err else info.get("output")))}]
        if st.get("subagent_info"):
            return [{"kind": "note", "text": "subagents: " + _s(st["subagent_info"], SHORT)}]
        return []

    def _opencode_json(self, d: dict) -> list[dict]:
        t = d.get("type")
        p = d.get("part") or {}
        if t == "text":
            return [{"kind": "text", "text": p.get("text", "")}]
        if t == "reasoning":
            return [{"kind": "thinking", "text": p.get("text", "")}]
        if t == "tool_use":
            st = p.get("state") or {}
            name = p.get("tool", "?")
            return [{"kind": "tool_call", "tool": name, "args": st.get("input"), "id": p.get("callID")},
                    {"kind": "tool_result", "tool": name, "id": p.get("callID"),
                     "text": _s(st.get("output") if st.get("output") is not None else st.get("error")),
                     "error": st.get("status") == "error"}]
        if t == "step_finish":
            self._usage.setdefault("steps", []).append({"tokens": p.get("tokens") or {}, "cost": p.get("cost")})
            return []
        if t == "error":
            return [{"kind": "note", "text": "error: " + _s(d.get("error") or p or d)}]
        return []

    def _json_lines(self, d: dict) -> list[dict]:
        self._generic_usage(d)
        for k in ("text", "content", "message", "response", "result"):
            v = d.get(k)
            if isinstance(v, str) and v.strip():
                return [{"kind": "text", "text": v}]
        return [{"kind": "note", "text": _s(d, SHORT)}]

    def _generic_usage(self, d):
        """Token counts under their usual names, anywhere in a JSON document; the largest
        value of each kind is kept (totals only grow)."""
        names = {"input": ("input_tokens", "inputTokens", "prompt_tokens", "promptTokens", "prompt"),
                 "output": ("output_tokens", "outputTokens", "completion_tokens", "completionTokens", "candidates"),
                 "cache_read": ("cached_input_tokens", "cache_read_input_tokens", "cacheReadInputTokens", "cached"),
                 "reasoning": ("reasoning_tokens", "reasoning_output_tokens", "thoughts", "thinkingTokens"),
                 "total": ("total_tokens", "totalTokens"),
                 "cost_usd": ("total_cost_usd", "cost_usd", "costUSD", "cost")}
        g = self._usage.setdefault("generic", {})

        def walk(x):
            if isinstance(x, dict):
                for norm, keys in names.items():
                    for k in keys:
                        v = x.get(k)
                        if isinstance(v, (int, float)) and not isinstance(v, bool):
                            g[norm] = max(g.get(norm, 0), v)
                for v in x.values():
                    walk(v)
            elif isinstance(x, list):
                for v in x:
                    walk(v)
        walk(d)

    # ---------------------------------------------------------------- tokens
    def tokens(self) -> dict:
        """Token use of the run as reported by the program (normalized; see the module text)."""
        u, f = self._usage, self.fmt
        r = {"input": None, "cache_read": None, "cache_write": None, "output": None, "reasoning": None,
             "total": None, "cost_usd": None, "reported": False, "how": "", "raw": None}
        if f == "claude-stream-json" and (u.get("result") or u.get("messages")):
            if u.get("result"):
                x, r["how"] = u["result"]["usage"], "Claude Code's final result record"
                r["cost_usd"], r["turns"] = u["result"]["cost"], u["result"]["turns"]
            else:                                   # stopped before the end: add up the messages seen
                x, r["how"] = {}, "sum of the messages seen (the run did not finish, so no final record)"
                for m in u["messages"].values():
                    for k in ("input_tokens", "cache_creation_input_tokens", "cache_read_input_tokens", "output_tokens"):
                        x[k] = x.get(k, 0) + (m.get(k) or 0)
            cr, cw = x.get("cache_read_input_tokens") or 0, x.get("cache_creation_input_tokens") or 0
            r.update(input=(x.get("input_tokens") or 0) + cr + cw, cache_read=cr, cache_write=cw,
                     output=x.get("output_tokens") or 0,
                     reasoning=(x.get("output_tokens_details") or {}).get("thinking_tokens"), raw=x)
        elif f == "codex-json" and u.get("turns"):
            s = {}
            for t in u["turns"]:
                for k, v in t.items():
                    if isinstance(v, (int, float)):
                        s[k] = s.get(k, 0) + v
            r.update(input=s.get("input_tokens"), cache_read=s.get("cached_input_tokens"),
                     output=s.get("output_tokens"), reasoning=s.get("reasoning_output_tokens"), raw=u["turns"],
                     how=f"sum of Codex's {len(u['turns'])} turn.completed record(s)")
        elif f == "gemini-stream-json" and u.get("stats"):
            st = u["stats"]
            r.update(input=_num(st, "input_tokens", "inputTokens", "prompt_tokens"),
                     cache_read=_num(st, "cached", "cached_tokens", "cachedTokens"),
                     output=_num(st, "output_tokens", "outputTokens", "candidates_tokens"),
                     reasoning=_num(st, "thoughts", "thoughts_tokens", "thoughtsTokens"),
                     total=_num(st, "total_tokens", "totalTokens"), raw=st, how="Gemini CLI's result record")
            if r["input"] is None and r["output"] is None:
                self._generic_usage(st)
                g = u.get("generic") or {}
                r.update({k: g.get(k) for k in ("input", "output", "cache_read", "reasoning", "total")})
        elif f == "opencode-json" and u.get("steps"):
            s = {"input": 0, "output": 0, "reasoning": 0, "read": 0, "write": 0}
            cost = 0.0
            for st in u["steps"]:
                t = st["tokens"]
                s["input"] += t.get("input") or 0
                s["output"] += t.get("output") or 0
                s["reasoning"] += t.get("reasoning") or 0
                s["read"] += (t.get("cache") or {}).get("read") or 0
                s["write"] += (t.get("cache") or {}).get("write") or 0
                cost += st.get("cost") or 0
            # OpenCode lists cache reads and writes beside its input count
            r.update(input=s["input"] + s["read"] + s["write"], cache_read=s["read"], cache_write=s["write"],
                     output=s["output"], reasoning=s["reasoning"], cost_usd=round(cost, 6), raw=u["steps"],
                     how=f"sum of OpenCode's {len(u['steps'])} step_finish record(s)")
        elif f == "antigravity-stream-json" and (u.get("ag_result") or u.get("ag_steps")):
            if u.get("ag_result"):
                x, how = u["ag_result"], "Antigravity's result record"
            else:                                   # stopped before the end: add up the steps seen
                x, how = {}, "sum of the steps seen (the run did not finish, so no result record)"
                for one in u["ag_steps"].values():
                    for k, v in one.items():
                        if isinstance(v, (int, float)):
                            x[k] = x.get(k, 0) + v
            r.update(input=x.get("input_tokens"), cache_read=x.get("cache_read_tokens"), output=x.get("output_tokens"),
                     reasoning=x.get("thinking_tokens"), total=x.get("total_tokens"), raw=x, how=how)
            r.update(same_basis(r))
        elif u.get("generic"):
            g = u["generic"]
            r.update({k: g.get(k) for k in ("input", "output", "cache_read", "reasoning", "total", "cost_usd")})
            r.update(raw=g, how="best effort: the usual token field names found in the program's JSON output")
        if r["input"] is not None or r["output"] is not None or r["total"] is not None:
            r["reported"] = True
            if r["total"] is None:
                r["total"] = (r["input"] or 0) + (r["output"] or 0)
        else:
            r["how"] = ("this program's output does not report token use" if f != "text" else
                        "not known: the program's output is plain text (set output = ... and its JSON flag in "
                        "assistants.toml if the program can report it)")
        return r

    # ---------------------------------------------------------------- rendering
    @staticmethod
    def render(e: dict, full: bool = False) -> list[str]:
        """Readable lines of an event: short (report.txt, the web UI) or full (verbose log)."""
        lim = None if full else SHORT
        k = e.get("kind")
        if k == "start":
            bits = [b for b in (f"model {e['model']}" if e.get("model") else "",
                                f"session {e['session']}" if e.get("session") and full else "") if b]
            return ["● started" + (f" ({', '.join(bits)})" if bits else "")]
        if k == "thinking":
            text = _s(e.get("text"), lim)
            lines = text.splitlines() or [""]
            return ["✻ Thinking: " + lines[0]] + ["  " + l for l in lines[1:]]
        if k == "text" and e.get("plain"):
            return [e.get("text") or ""]                  # a plain-text program's own line, as printed
        if k == "text":
            text = e.get("text") or ""
            if not full and len(text) > 4 * SHORT:
                text = text[:4 * SHORT] + "..."
            lines = text.splitlines() or [""]
            return ["● " + lines[0]] + ["  " + l for l in lines[1:]]
        if k == "tool_call":
            args = e.get("args")
            if isinstance(args, dict):
                a = ", ".join(f"{n}={_s(v, None if full else 80)}" for n, v in args.items())
            else:
                a = _s(args, lim)
            if not full and len(a) > SHORT:
                a = a[:SHORT] + "..."
            return [f"⏺ {e.get('tool', '?')}({a})"]
        if k == "tool_result":
            text = _s(e.get("text"), lim)
            lines = text.splitlines() or ["(nothing)"]
            head = "  ⎿ " + ("error: " if e.get("error") else "")
            return [head + lines[0]] + ["    " + l for l in lines[1:]]
        if k == "result":
            bits = ["failed" if e.get("error") else "finished"]
            if e.get("turns"):
                bits.append(f"{e['turns']} turns")
            text = _s(e.get("text"), lim)
            return [f"■ {', '.join(bits)}" + (f": {text.splitlines()[0]}" if text else "")] + \
                (["  " + l for l in text.splitlines()[1:]] if full and text else [])
        return [e.get("text", "")]


SESSION_KEYS = ("session_id", "sessionID", "sessionId", "conversation_id", "conversationId", "thread_id")


def _session_in(d: dict) -> str | None:
    """A conversation id under one of the usual names at the top of a record (OpenCode puts
    its sessionID on every event; Copilot's JSON has no published schema)."""
    for k in SESSION_KEYS:
        v = d.get(k)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return None


def describe_tokens(t: dict) -> str:
    """One line for summaries."""
    if not t.get("reported"):
        return f"tokens: unknown ({t.get('how')})"
    parts = [f"{t['total']:,} total", f"{(t['input'] or 0):,} in"]
    if t.get("cache_read"):
        parts[-1] += f" ({t['cache_read']:,} read from cache)"
    parts.append(f"{(t['output'] or 0):,} out")
    if t.get("reasoning"):
        parts[-1] += f" (of which {t['reasoning']:,} reasoning)"
    if t.get("cost_usd") is not None:
        parts.append(f"${t['cost_usd']:.4f} as reported")
    return "tokens: " + ", ".join(parts) + f"  [{t.get('how')}]"
