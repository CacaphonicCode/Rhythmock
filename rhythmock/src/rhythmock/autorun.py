"""The agent of a workspace: `rhythmock agent init | show | prompt`.

    rhythmock workspace new Mult4x8
    rhythmock -w Mult4x8 agent init claude -m opus      # checks the program is there; remembers it
    rhythmock -w Mult4x8 agent prompt "design ..."      # waits until the agent finishes

`agent prompt` starts rhythmock (MCP server and web UI) on the workspace, gives
the agent program from assistants.toml the request (naming every file in
inputs/), prints one quiet line per design-tool call, and at the end prints and
saves a summary of where every design stands. Before it starts, it snapshots
the workspace ("before <run>"), so `snapshot restore` undoes the run. Without
a workspace it makes a new one.

    <workspace>/runs/<time>-<words>/
        prompt.txt      the request as given
        report.txt      the full log, written as the run goes (tail -f it): the
                        request sent, every line of the agent's output and every
                        tool call with its arguments and errors, in order; then
                        the summary
        report.json     the same as data
        summary.txt     the run in a few lines and where each design stands
        summary.json    the same as data
        server.log      rhythmock's own server messages
        activity.jsonl  its design-tool calls (its lines of the workspace's log)
        designs/        the designs it worked on, as they ended
        inputs/         the files it was given
    Paths written in these files are relative to the folder, so it can be moved.

The agent program runs in the run folder, unless the workspace sits inside a
folder with instruction files for agents (CLAUDE.md, AGENTS.md, a git
repository, such as any workspace in this repository's USER-DATA/): those would be read as
instructions, so it then runs in an empty temporary folder.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import assistants as A
from . import workspaces as W

MAX_INLINE_BYTES = 30_000

PREAMBLE = """You are working alone and unattended in rhythmock, a mock of the Cadence Virtuoso chip-layout suite, \
through its MCP tools (server: {mcp_url}). Nobody will answer questions during this run (the tool ask_owner \
reaches the owner only if they watch this run's web page; otherwise it says so at once): where the request leaves \
something open, choose sensibly and say what you chose. Do not stop half-way to ask.

Do what the request asks. If it asks for only a part of the work (for example: route an existing layout, or only \
write and simulate the Verilog), do that part and leave the rest as it is. If it asks for a whole design, or does \
not say, take it all the way and check every stage:
  1. Verilog: write it (or use the given file) and simulate it with a self-checking testbench (verilog_simulate).
  2. synthesize it (with `parameters` where the request sets them).
  3. Check the schematic with simulate_logic, giving `expected` output values so the check can pass or fail.
  4. Place, route and fix the layout until design_status says done (DRC clean, LVS match).
  5. simulate_logic with source "both", to compare the layout with the schematic.
  6. design_save with a short label.
Finish with design_summary and a short account of what you did and what, if anything, is not finished.
The owner can watch your work in rhythmock's web UI as it happens."""


class RunError(Exception):
    pass


def _free_port(start: int) -> int:
    for port in range(start, start + 200):
        with socket.socket() as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    raise RunError(f"no free port from {start} to {start + 199}")


def _listening(port: int) -> bool:
    try:
        socket.create_connection(("127.0.0.1", port), timeout=0.3).close()
        return True
    except OSError:
        return False


def _assistants_path(given: str | None, ws: W.Workspace | None = None) -> Path:
    if given:
        return Path(given).expanduser().resolve()
    remembered = ((ws.meta().get("agent") or {}).get("assistants")) if ws else None
    if remembered:
        from .userdata import user_data
        path = Path(remembered) if Path(remembered).is_absolute() else user_data() / remembered
        if path.is_file():
            return path
    from .userdata import assistants_file
    return assistants_file()


def pick_assistant(found: list[dict], name: str | None, workdir: Path, source: Path | None = None) -> dict:
    """By name (exact, then a unique part of the name or program, any case);
    without a name: the first entry that is installed and not known to be unconnected.
    `source` is the file they were read from (for the message when there are none)."""
    if not found:
        raise RunError(f"no assistants in {source or 'assistants.toml'}: add one (rhythmock assistants add, or the "
                       "page's AI agents tab), or go back to the default list (rhythmock assistants reset)")
    if name:
        n = name.lower()
        exact = [a for a in found if a["name"].lower() == n]
        part = exact or [a for a in found if n in a["name"].lower() or n in Path(a["command"][0]).name.lower()]
        if len(part) == 1:
            return part[0]
        names = ", ".join(a["name"] for a in found)
        raise RunError(f'"{name}" matches {"no" if not part else "more than one"} assistant; there are: {names}. '
                       "A model is chosen separately, e.g. agent init claude -m opus")
    for a in found:
        if a["found"] and A.health(a, "http://127.0.0.1:8765/mcp", workdir).get("ready"):
            return a
    raise RunError("none of the assistants in assistants.toml is installed and connected "
                   "(see `rhythmock assistants`); choose one with -a")


def with_model(a: dict, model: str | None, apath: Path) -> dict:
    if not model:
        return a
    if not a.get("model_args"):
        raise RunError(f'"{a["name"]}" has no model_args in {apath}, so a model cannot be chosen; add e.g. '
                       'model_args = ["--model", "{model}"]')
    return {**a, "command": a["command"] + [c.replace("{model}", model) for c in a["model_args"]]}


def with_model_and_effort(a: dict, model: str | None, effort: str | None, apath: Path) -> dict:
    """The command with the chosen model and effort level, however the program takes them:
    options (model_args, effort_args), or, for a program that takes the level as part of
    the model's name (effort_in_model, e.g. OpenCode's provider/model#high), the model
    with the level added."""
    if model and effort and a.get("model_names_carry_effort"):
        # its model names end in their effort level (Antigravity: gemini-4-hydrogen-high), and it
        # refuses a different --effort beside one ("conflicts with --effort=medium", seen
        # 2026-12-06): the chosen level replaces the name's own, and no effort option is added
        for level in sorted(a.get("efforts") or [], key=len, reverse=True):
            if model.endswith("-" + level):
                return with_model(a, model[:-len(level)] + effort, apath)
    if effort and not a.get("effort_args") and a.get("effort_in_model"):
        if not model:
            raise RunError(f'"{a["name"]}" takes the effort level as part of the model\'s name: choose a model too')
        return with_model(a, model + a["effort_in_model"].replace("{effort}", effort), apath)
    return with_effort(with_model(a, model, apath), effort, apath)


def with_effort(a: dict, effort: str | None, apath: Path) -> dict:
    """The command with an effort level, from the entry's effort_args. Agent programs name
    effort levels differently, or have none (docs/TEST_BATTERY.md)."""
    if not effort:
        return a
    if not a.get("effort_args"):
        raise RunError(f'"{a["name"]}" has no effort_args in {apath}, so an effort level cannot be chosen; '
                       'rhythmock/docs/TESTING_AGENTS.md says how each program takes one, if it has one')
    return {**a, "command": a["command"] + [c.replace("{effort}", effort) for c in a["effort_args"]]}


def with_resume(a: dict, session: str | None, apath: Path) -> dict:
    """The command continuing the program's own conversation `session` (resume_args), put
    just before the request: ahead of the option that takes it (-p), or of the request itself
    (Codex's `exec ... resume <id> <request>` is a subcommand, so its place matters)."""
    if not session:
        return a
    if not a.get("resume_args"):
        raise RunError(f'"{a["name"]}" has no resume_args in {apath}, so its conversation cannot be continued')
    extra = [c.replace("{session}", session) for c in a["resume_args"]]
    cmd = list(a["command"])
    at = next((i for i, c in enumerate(cmd) if "{prompt}" in c), None)
    if at is None:
        return {**a, "command": cmd + extra}
    if at > 0 and cmd[at - 1].startswith("-"):
        at -= 1
    return {**a, "command": cmd[:at] + extra + cmd[at:]}


def used_tokens(tok: dict) -> int | None:
    """One number for a run's token use, as the limits and the test battery count it: the
    program's total if it gives one, else input (cache reads included) + output; None
    when the program reports none."""
    if not tok or not tok.get("reported", tok.get("input") is not None):
        return None
    if tok.get("total"):
        return int(tok["total"])
    parts = [tok.get("input"), tok.get("output")]
    return int(sum(p for p in parts if p)) if any(p is not None for p in parts) else None


def _declare(ws: W.Workspace, a: dict, model: str | None, apath: Path):
    from .userdata import user_data
    try:                                      # inside USER-DATA: kept relative, so it survives a move
        kept = str(Path(apath).resolve().relative_to(user_data().resolve()))
    except ValueError:
        kept = str(apath)
    ws.update_meta(agent={"assistant": a["name"], "model": model, "assistants": kept,
                          "declared": time.strftime("%Y-%m-%d %H:%M:%S")})


# ------------------------------------------------------------------ init / show
def init(ws: W.Workspace, assistant: str, model: str | None = None, assistants_path: str | None = None,
         out=print) -> int:
    """Declares the workspace's agent, after checking that its program is installed and
    connected. Fails (RunError) if it is not."""
    apath = _assistants_path(assistants_path)
    a = pick_assistant(A.load(apath), assistant, Path.home(), apath)
    with_model(a, model, apath)
    h = A.health(a, None, Path.home())
    if not h.get("ready"):
        raise RunError(f'{a["name"]} is not ready: {h.get("hint") or h.get("connection") or "see rhythmock assistants"}')
    _declare(ws, a, model, apath)
    out(f"agent of {ws.name}: {a['name']}" + (f" (model {model})" if model else "")
        + f"; {h.get('version') or 'installed'}" + (f"; {h['connection']}" if h.get("connection") else ""))
    for w in h.get("untested") or []:
        out(w)
    return 0


def list_models(assistant: str | None, assistants_path: str | None = None, ws: W.Workspace | None = None,
                out=print) -> int:
    """`rhythmock agent models [-a NAME]`: the models each agent program offers (the
    same list as the page's model menu)."""
    apath = _assistants_path(assistants_path, ws)
    found = A.load(apath)
    chosen = [pick_assistant(found, assistant, Path.home(), apath)] if assistant else found
    for a in chosen:
        m = A.models(a, Path.home())
        out(f"{a['name']}: " + (", ".join(m["models"]) if m["models"] else "(none listed)")
            + (f"  [{m['note']}]" if m["note"] else ""))
    out("Choose one with -m NAME (agent init / agent prompt), or in the page's model menu; any other name the "
        "program accepts works too.")
    return 0


def show(ws: W.Workspace, out=print) -> int:
    ag = ws.meta().get("agent")
    if not ag:
        out(f"{ws.name} has no agent yet: rhythmock -w {ws.name} agent init <assistant> [-m model]")
        return 1
    from .userdata import assistants_file
    apath = Path(ag.get("assistants") or assistants_file())
    try:
        a = pick_assistant(A.load(apath), ag["assistant"], Path.home(), apath)
        h = A.health(a, None, Path.home())
    except (RunError, A.AssistantError) as e:
        out(f"agent of {ws.name}: {ag['assistant']}, declared {ag.get('declared')}, but: {e}")
        return 1
    out(f"agent of {ws.name}: {ag['assistant']}" + (f" (model {ag['model']})" if ag.get("model") else "")
        + f", declared {ag.get('declared')}, from {apath}")
    out(f"  {'ready' if h.get('ready') else 'NOT READY'}: {h.get('version') or ''} "
        f"{h.get('hint') or h.get('connection') or ''}")
    return 0 if h.get("ready") else 1


# ----------------------------------------------------------------------- prompt
def build_request(prompt: str, inputs: list[Path], mcp_url: str, designs: list[str] = ()) -> str:
    parts = [PREAMBLE.format(mcp_url=mcp_url), ""]
    if designs:
        parts += [f"The workspace already has these designs: {', '.join(designs)}.", ""]
    parts += ["The request:", prompt.strip()]
    for f in inputs:
        parts += ["", f"Provided file: {f}", "(rhythmock's tools read it by this path, e.g. "
                  "synthesize(verilog_path=...) or verilog_simulate(extra_paths=[...]))"]
        data = f.read_bytes()
        if len(data) <= MAX_INLINE_BYTES:
            parts += ["Its contents:", "```", data.decode("utf-8", "replace").rstrip(), "```"]
    return "\n".join(parts)


def _slug(text: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", text.lower())[:5]
    return "-".join(words)[:40] or "run"


class _Tail:
    """New lines of a growing file (the activity log)."""

    def __init__(self, path: Path):
        self.path, self.pos = path, path.stat().st_size if path.exists() else 0

    def lines(self) -> list[str]:
        try:
            with open(self.path, "rb") as f:
                f.seek(self.pos)
                data = f.read()
        except OSError:
            return []
        end = data.rfind(b"\n") + 1
        self.pos += end
        return data[:end].decode("utf-8", "replace").splitlines()


def _last_words(run: dict | None, agent_lines: list[str]) -> list[str]:
    """What the agent said last (not its tool calls or their results), then what the program
    itself reported after that: its errors and final result, and lines that were not its
    JSON (what it printed on stderr). A program that writes JSON reports a usage limit there,
    after the agent's last message (Codex's error and turn.failed, Gemini's and Antigravity's
    errors), so that is where limits.py must read it."""
    events = run["stream"].events if run else []
    said = [i for i, e in enumerate(events) if e.get("kind") == "text" and (e.get("text") or "").strip()]
    if said and events[said[-1]].get("plain"):           # a plain-text program: its last lines
        return [l for l in agent_lines if l.strip()][-25:]
    if not said and not any(e.get("kind") in ("note", "result") for e in events):
        return [l for l in agent_lines if l.strip()][-25:]
    text = events[said[-1]]["text"].strip() if said else ""
    if len(text) > 2500:
        text = text[:2500] + " ..."
    lines = text.splitlines()
    after = [e for e in events[(said[-1] + 1 if said else 0):] if e.get("kind") in ("note", "result")]
    for e in after[-10:]:
        more = (e.get("text") or "").strip()
        if more and more != text:
            lines += [l[:500] for l in more.splitlines()[:5]]
    return lines


class _VerboseLog:
    """verbose-log.txt: the agent's own account, step by step: its reasoning, what it
    says, every tool call and result in full (as the program reports them, in the
    format of its assistants.toml entry). verbose-log.jsonl: the same events with the
    program's own lines, one JSON object per line."""

    def __init__(self, folder: Path, t0: float):
        self.t0, self.i = t0, 0
        self.txt = open(folder / "verbose-log.txt", "a", encoding="utf-8")
        self.jsonl = open(folder / "verbose-log.jsonl", "a", encoding="utf-8")

    def _stamp(self, ts: float) -> str:
        m, s = divmod(max(0, int(ts - self.t0)), 60)
        return f"[{m:02d}:{s:02d}]"

    def header(self, run_name: str, ws_name: str, a: dict, model: str | None, request: str,
               untested: list[str] = ()):
        fmt = a.get("output", "text")
        self.txt.write(f"Verbose log of run {run_name} in workspace {ws_name}: {a['name']}"
                       + (f" (model {model})" if model else "") + "".join(f"\n{w}" for w in untested)
                       + f"\nOutput format: {fmt}"
                       + ("  (plain text: the program's own lines; set output = ... and its JSON flag in "
                          "assistants.toml to see its reasoning and token use)" if fmt == "text" else "")
                       + "\n✻ = reasoning, ● = what it says, ⏺ = a tool call, ⎿ = its result, ■ = the end"
                       + "\n\n----- the request -----\n" + request + "\n\n----- the agent -----\n")
        self.txt.flush()

    def write(self, run: dict | None):
        if not run or self.txt.closed:
            return
        from .agentlog import AgentStream
        events = run["stream"].events
        new, self.i = events[self.i:], len(events)
        for e in new:
            ts = e.get("t", time.time())
            for k, line in enumerate(AgentStream.render(e, full=True)):
                self.txt.write((self._stamp(ts) + " " if k == 0 else " " * 8) + line + "\n")
            self.jsonl.write(json.dumps({"ts": round(ts, 3), **e}, ensure_ascii=False, default=str) + "\n")
        if new:
            self.txt.flush()
            self.jsonl.flush()

    def footer(self, tokens_line: str, end: str, minutes: float):
        if not self.txt.closed:
            self.txt.write(f"\n----- end: {end}, {minutes:.1f} min -----\n{tokens_line}\n")

    def close(self):
        for f in (self.txt, self.jsonl):
            if not f.closed:
                f.close()


class _Log:
    """report.txt, written as things happen, and the same events kept for report.json."""

    def __init__(self, path: Path, t0: float):
        self.f, self.t0, self.events = open(path, "a", encoding="utf-8"), t0, []

    def stamp(self, ts: float) -> str:
        m, s = divmod(max(0, int(ts - self.t0)), 60)
        return f"[{m:02d}:{s:02d}]"

    def text(self, text: str = ""):
        if not self.f.closed:
            self.f.write(text + "\n")
            self.f.flush()

    def event(self, ts: float, kind: str, line: str, **data):
        self.events.append({"ts": round(ts, 3), "kind": kind, "text": line, **data})
        self.text(f"{self.stamp(ts)} {kind:<6} {line}")

    def close(self):
        self.f.close()


def _start_server(ws_path: Path, folder: Path, apath, pdk: str | None, mcp_port: int, ui_port: int,
                  no_helpers: bool = False, constraints: str | Path | None = None):
    """rhythmock's MCP server (and web UI) for the run, in a process group of its own so
    stopping it stops everything it started. Returns (process, its log file)."""
    cmd = [sys.executable, "-m", "rhythmock.server", "--workspace", str(ws_path), "--transport", "streamable-http",
           "--port", str(mcp_port), "--ui-port", str(ui_port), "--assistants", str(apath), "--fixed-workspace",
           "--exit-with-parent", str(os.getpid())]
    if pdk:
        cmd[3:3] = ["--pdk", pdk]
    if no_helpers:
        cmd.append("--no-auto")             # auto_place, auto_route, add_power_straps are not offered
    if constraints:                         # the owner's regions on every new layout; agents cannot remove them
        cmd += ["--constraints", str(constraints), "--freeze-constraints"]
    server_log = open(folder / "server.log", "w")
    kw = {"start_new_session": True} if os.name != "nt" else \
        {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    server = subprocess.Popen(cmd, stdout=server_log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kw)
    return server, server_log


def _own_server(ws_path: Path, folder: Path, apath, pdk: str | None, mcp_port: int, ui_port: int,
                no_helpers: bool = False, tries: int = 5, constraints: str | Path | None = None):
    """The run's server on a free port, made sure to be this run's own: a port free when
    chosen can be taken by another program (another test battery, a test) before the
    server binds it; that server then exits ("address already in use") while the other
    one answers there. Seen 2026-12-05: a battery run's agent got a dead server and was
    stopped at once. So the server must still be running a while after its port
    answers; if it lost the port, the next free one is tried. Returns (process, its log,
    MCP port, UI port)."""
    for attempt in range(tries):
        mcp_port = _free_port(mcp_port)
        ui = _free_port(ui_port) if ui_port else 0
        server, server_log = _start_server(ws_path, folder, apath, pdk, mcp_port, ui, no_helpers, constraints)
        import atexit
        atexit.register(_stop, server, ws_path)         # from its first moment: a stop while it starts ends it too
        try:
            ours = _ours(server, mcp_port)
        except BaseException:                           # a stop (Ctrl+C, the page) while it starts
            _stop(server, ws_path)
            raise
        if ours:
            return server, server_log, mcp_port, ui
        lost = server.poll() is not None and \
            "address already in use" in (folder / "server.log").read_text(errors="replace")
        if not lost or attempt == tries - 1:
            return server, server_log, mcp_port, ui    # another failure: _wait_for_server reports it
        server_log.close()
        mcp_port += 1
    raise AssertionError("unreachable")


def _ours(server, port: int, settle_s: float = 1.5) -> bool:
    """Is `server` the one listening on `port` (still running a while after it answers)?"""
    seen = None
    for _ in range(150):
        if server.poll() is not None:
            return False
        if _listening(port):
            seen = seen or time.time()
            if time.time() - seen >= settle_s:
                return server.poll() is None
        time.sleep(0.1)
    return False


def _wait_for_server(server, mcp_port: int, folder: Path):
    """Up to 30 s for the server to listen; if it does not, the end of its log says why."""
    for _ in range(150):
        if _listening(mcp_port) or server.poll() is not None:
            break
        time.sleep(0.2)
    if not _listening(mcp_port) or server.poll() is not None:
        tail = (folder / "server.log").read_text(errors="replace").splitlines()[-15:]
        raise RunError("rhythmock's server did not start:\n  " + "\n  ".join(tail))


def _banner(run_name, ws, new_ws, a, model, ui_port, mcp_url, inputs, snap, untested, folder) -> list[str]:
    """What the run prints first: where it runs, how to watch it, how to undo it."""
    head = [f"rhythmock agent run {run_name}",
            f"  workspace : {ws.name}  ({ws.path})" + ("  [new]" if new_ws else ""),
            f"  assistant : {a['name']}" + (f" (model {model})" if model else ""),
            f"  web UI    : http://127.0.0.1:{ui_port}   (open it to watch)" if ui_port else "  web UI    : off",
            f"  MCP       : {mcp_url}"]
    from . import agent_pause
    if agent_pause._written:
        head.append(f"              (the program is connected once, at http://127.0.0.1:{A.FIXED_PORT}/mcp: the page "
                    "there passes its calls on to this run)")
    if inputs:
        head.append(f"  inputs    : {', '.join(str(p.relative_to(ws.path)) for p in inputs)}")
    if snap:
        head.append(f"  snapshot  : \"{snap['name']}\" (undo the run: rhythmock -w {ws.name} snapshot restore "
                    f"\"{snap['name']}\")")
    head += ["  " + w for w in untested]
    head.append(f"  full log  : tail -f \"{folder / 'report.txt'}\"")
    head.append(f"  reasoning : tail -f \"{folder / 'verbose-log.txt'}\"")
    return head


def _echo_calls(activity, log, out, now: float):
    """The design-tool calls the agent made since the last look: into the report, one line each on screen."""
    for raw in activity.lines():
        try:
            r = json.loads(raw)
        except ValueError:
            continue
        if r.get("source") != "mcp":
            continue
        where = f"  {r['design']}" if r.get("design") else ""
        err = "" if r.get("ok") else f"  ERROR: {r.get('error', '')}"
        log.event(min(r.get("ts", now), now), "call", f"{r['tool']}{where}  {r.get('args', '')}"
                  + (f"  ({r.get('ms')} ms)" if r.get("ok") else err), call=r)
        out(f"  {log.stamp(r.get('ts', now))} {r['tool']}{where}" + (err[:170] if err else ""))


def prompt(prompt_text: str, *, workspace: str | Path | None = None, assistant: str | None = None,
           model: str | None = None, files: list[str] = (), pdk: str | None = None,
           assistants_path: str | None = None, ui_port: int = 8800, mcp_port: int = 8765,
           timeout_s: float = 3600.0, verbose: bool = False, keep_open: bool = False,
           snapshot: bool = True, out=print, effort: str | None = None, max_tokens: int | None = None,
           max_calls: int | None = None, no_helpers: bool = False, run_name: str | None = None,
           page_paused: bool = False, resume_session: str | None = None,
           agent_workdir: str | Path | None = None, constraints: str | Path | None = None) -> int:
    """One unattended run; see the module text. Returns 0 when the agent exited 0, every
    design is done and no stage failed; 1 otherwise; 130 when stopped with Ctrl+C.
    `effort`: the program's effort level (effort_args in assistants.toml). Limits: the
    agent is stopped when its reported tokens (used_tokens) pass `max_tokens`, or after
    `max_calls` design-tool calls, or after `timeout_s`. `no_helpers`: the automatic
    place-and-route tools are not offered. `resume_session`: continue the program's own
    conversation of an earlier run (its summary.json "session"; resume_args in
    assistants.toml), started in that run's `agent_workdir`: programs find a conversation
    only from the folder it was started in."""
    if not prompt_text or not prompt_text.strip():
        raise RunError('give the request, e.g. rhythmock -w NAME agent prompt "design a 4-bit adder"')
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_name = run_name or f"{stamp}-{_slug(prompt_text)}"
    new_ws = workspace is None
    ws = W.Workspace(workspace) if workspace is not None else None
    apath = _assistants_path(assistants_path, ws)
    declared = (ws.meta().get("agent") or {}) if ws else {}
    a = pick_assistant(A.load(apath), assistant or declared.get("assistant"), Path.home(), apath)
    if not assistant and declared and model is None:
        model = declared.get("model")
    a = with_resume(with_model_and_effort(a, model, effort, apath), resume_session, apath)
    from . import agent_pause
    relayed = A.fixed_address(a) and _listening(A.FIXED_PORT) and agent_pause.borrow_offer(A.FIXED_PORT) \
        and not page_paused
    if A.fixed_address(a) and _listening(A.FIXED_PORT) and not page_paused and not relayed:
        raise RunError(f'"{a["name"]}" is connected to rhythmock once, at a fixed address '
                       f"(http://127.0.0.1:{A.FIXED_PORT}/mcp), and that address is in use, normally by the page "
                       "(pixi run ui). This run would reach that server and work on whatever it has open, not on "
                       "the run's own workspace. Stop the page first (Ctrl+C where pixi run ui runs), then run "
                       "again." + (f" Its entry gives it the run's own address, but that is not confirmed yet: "
                                   f'confirm it once with the page stopped (rhythmock agent verify -a "{a["name"]}" '
                                   "--record); after that it runs from the page and at the same time as others."
                                   if A.per_run_address(a) else
                                   " Programs given the address on each run (Claude Code) are not affected."))
    untested = A.trust(a, A.program_version(a))          # warnings for an untested program (TESTING_AGENTS.md)
    missing = [f for f in files if not Path(f).expanduser().is_file()]
    if missing:
        raise RunError(f"file(s) not found: {', '.join(missing)}")
    from . import kits
    if ws is None:
        ws = W.create(run_name, pdk=pdk)
        _declare(ws, a, model, apath)
    try:
        kits.for_workspace(pdk, ws.path)               # a --pdk that is not the workspace's kit stops here
    except kits.KitError as e:
        raise RunError(str(e)) from None
    ws.path.mkdir(parents=True, exist_ok=True)
    ws.add_inputs(files)
    snap = None
    if snapshot and ws.designs():
        snap = ws.snapshot(ws.free_snapshot_name(f"before {run_name}"), note="made automatically by agent prompt")
    folder = ws.runs_dir / run_name
    folder.mkdir(parents=True)
    (folder / "prompt.txt").write_text(prompt_text.strip() + "\n", encoding="utf-8")
    inputs = ws.inputs()
    tmp_cwd = Path(tempfile.mkdtemp(prefix="rhythmock-agent-")) \
        if W.has_instructions_above(ws.path) and not agent_workdir else None
    # an empty folder of its own: not the run folder, where rhythmock writes the logs of this run;
    # a continued conversation starts where it began, the only place its program looks for it
    cwd = Path(agent_workdir) if agent_workdir else tmp_cwd or folder / "agent-workdir"
    cwd.mkdir(parents=True, exist_ok=True)

    # relayed: the page holds the fixed address; this run's own server is elsewhere (its slot's
    # port in a test battery running several at once)
    own = (mcp_port if mcp_port != A.FIXED_PORT else A.FIXED_PORT + 1) if relayed else mcp_port
    server, server_log, mcp_port, ui_port = _own_server(ws.path, folder, apath, pdk, own, ui_port, no_helpers,
                                                        constraints=constraints)
    mcp_url = f"http://127.0.0.1:{mcp_port}/mcp"
    import atexit
    atexit.register(_stop, server, ws.path)              # also when this ends early (a stop at an awkward moment)
    if relayed:     # the program reaches the page's address; the page passes its calls on to this run's server
        agent_pause.start_relay(A.FIXED_PORT, mcp_port, f'a test run of "{a["name"]}" ({run_name})')
    runner = A.Runner(cwd, ws.path)
    t0 = time.time()
    log = _Log(folder / "report.txt", t0)
    request = build_request(prompt_text, inputs, mcp_url, ws.designs())
    agent_lines: list[str] = []
    interrupted, since, limit_hit = False, 0, None
    vlog = _VerboseLog(folder, t0)
    try:
        _wait_for_server(server, mcp_port, folder)
        head = _banner(run_name, ws, new_ws, a, model, ui_port, mcp_url, inputs, snap, untested, folder)
        for line in head:
            out(line)
        vlog.header(run_name, ws.name, a, model, request, untested)
        log.text("\n".join(head) + f"\n  started   : {time.strftime('%Y-%m-%d %H:%M:%S')}"
                 + f"\n  program   : {a['command'][0]} (working folder {cwd})"
                 + f"\n  command   : {' '.join(c for c in a['command'] if not c.startswith('{\"mcpServers'))}"
                 + "\n\n----- the request sent to the agent -----\n" + request
                 + "\n\n----- the run: agent = the agent's output, call = a design-tool call -----")
        from .approvals import Approvals
        approvals = Approvals(ws.path)
        if approvals.asking():
            out("  NOTE      : approval is switched on for this workspace: every change waits for Allow in the web UI")
        out("Working (one line per design-tool call; Ctrl+C stops the agent and still reports)...")

        activity = _Tail(ws.path / "activity.jsonl")
        runner.start({**a, "context": False, "timeout_s": float(timeout_s)}, request, None, None, mcp_url)
        told = set()
        while True:
            st = runner.status(since)
            now = time.time()
            _echo_calls(activity, log, out, now)
            # the agent's lines after the calls: every call they mention was logged before they were read
            for line in st["lines"]:
                agent_lines.append(line)
                log.event(now, "agent", line)
                if verbose:
                    out(f"    | {line}")
            since = st["n_lines"]
            vlog.write(runner.run)
            for p in approvals.pending():
                if p["id"] not in told:
                    told.add(p["id"])
                    log.event(now, "wait", f"for the owner's Allow/Deny: {p['tool']} on {p.get('design')}")
                    out(f"  waiting for your Allow/Deny in the web UI: {p['tool']} on {p.get('design')}")
            if not st["run"]["running"]:
                break
            if not limit_hit:
                # tokens so far, as the program has reported them (the status carries them only at the end)
                used = used_tokens(runner.run["stream"].tokens()) if max_tokens and runner.run else None
                if max_calls and st["calls"]["n"] >= max_calls:
                    limit_hit = f"limit reached: {st['calls']['n']} design-tool calls (limit {max_calls})"
                elif max_tokens and used is not None and used >= max_tokens:
                    limit_hit = f"limit reached: {used} tokens (limit {max_tokens})"
                elif timeout_s and now - t0 >= timeout_s:
                    limit_hit = f"limit reached: {timeout_s / 60:.0f} minutes"
                if limit_hit:
                    log.event(now, "stop", limit_hit)
                    out(f"  {limit_hit}; stopping the agent")
                    runner.stop()
            if server.poll() is not None:
                log.event(time.time(), "error", "rhythmock's server stopped unexpectedly (see server.log)")
                out("  rhythmock's server stopped unexpectedly (see server.log); stopping the agent")
                runner.stop()
            time.sleep(0.5)
    except KeyboardInterrupt:
        interrupted = True
        out("\nstopped by you (Ctrl+C); stopping the agent and writing the summary...")
        log.event(time.time(), "stop", "stopped by the owner (Ctrl+C)")
        runner.stop()
        for _ in range(50):
            if not (runner.run and runner.run["running"]):
                break
            time.sleep(0.1)
    except Exception:
        runner.stop()
        _stop(server, ws.path)
        server_log.close()
        log.close()
        vlog.close()
        raise
    finally:
        if tmp_cwd:
            shutil.rmtree(tmp_cwd, ignore_errors=True)

    # the run's folder gets what it did (its tool calls, its designs as they ended, its files),
    # so that it is complete by itself: to analyse, or to move to another computer
    try:
        kept = ws.keep_with_run(folder, t0, inputs)
    except OSError as e:
        kept = {"calls": None, "designs": [], "inputs": [], "problem": f"{type(e).__name__}: {e}"}
    st = runner.status(since) if runner.run else {"run": None}
    for line in st.get("lines") or []:                           # what came after the last look
        agent_lines.append(line)
        log.event(time.time(), "agent", line)
    from .agentlog import describe_tokens
    if runner.run:
        vlog.write(runner.run)
    tokens = st.get("tokens") or (runner.run["stream"].tokens() if runner.run else
                                  {"reported": False, "how": "the agent did not start"})
    from .api import Session
    from .kits import for_workspace
    try:
        rep = Session(for_workspace(pdk, ws.path), ws.path).design_summary()
    except Exception as e:                                       # the summary must not hide the run's outcome
        rep = {"designs": [], "all_done": False, "failed": ["summary"],
               "text": f"(the summary failed: {type(e).__name__}: {e})"}
    calls = st.get("calls", {"n": 0, "failed": 0})
    run_info = st.get("run") or {}
    minutes = (time.time() - t0) / 60
    head = list(untested) + [f"Run {run_name} in workspace {ws.name}: {a['name']}" + (f" ({model})" if model else "") +
            f", {minutes:.1f} min, {calls['n']} design-tool calls ({calls['failed']} failed), "
            + ("stopped by you" if interrupted else limit_hit or f"agent exit code {run_info.get('exit_code')}"),
            describe_tokens(tokens)]
    head += [f"Note: {w}" for w in st.get("warnings", [])]
    last = _last_words(runner.run, agent_lines)
    reported_model = next((e.get("model") for e in (runner.run["stream"].events if runner.run else [])
                           if e.get("kind") == "start" and e.get("model")), None)
    from . import limits as _limits
    text = "\n".join(head) + "\n\n" + rep["text"] + "\n\n" + "The agent's last words:\n" + \
        ("\n".join("  " + l for l in last) if last else "  (none)") + "\n"
    ok = not interrupted and not limit_hit and run_info.get("exit_code") == 0 and rep["all_done"] \
        and not rep.get("failed")
    info = {"run": run_name, "paths": "relative to this file's folder (the run's folder), so it can be moved",
            "folder": ".", "workspace": ws.name, "workspace_path": os.path.relpath(ws.path, folder),
            "assistant": a["name"], "model": model, "model_reported": reported_model, "effort": effort,
            "session": runner.run["stream"].session if runner.run else None,
            "agent_workdir": str(cwd), "resumed_session": resume_session,
            "prompt": prompt_text,
            "command": a["command"],          # as given to the program ({prompt} is the request), effort and model included
            "limits": {"tokens": max_tokens, "calls": max_calls, "minutes": round(timeout_s / 60, 1)},
            "stopped_by_limit": limit_hit, "helpers": not no_helpers, "tokens_used": used_tokens(tokens),
            "inputs": kept["inputs"] or [os.path.relpath(p, folder) for p in inputs],
            "kept_here": {"activity": "activity.jsonl", "designs": [f"designs/{d}" for d in kept["designs"]],
                          **({"problem": kept["problem"]} if kept.get("problem") else {})},
            "snapshot_before": snap["name"] if snap else None,
            "minutes": round(minutes, 2), "interrupted": interrupted, "exit_code": run_info.get("exit_code"),
            "success": ok, "calls": calls, "tokens": tokens, "output_format": a.get("output", "text"),
            "last_words": last,
            "cut_off": _limits.cut_off(last, ok),      # stopped by the provider's usage limit (limits.py)
            "untested": [w for w in untested if w.startswith("WARNING")], "notes": untested,
            "verified": a.get("verified"),
            "warnings": st.get("warnings", [])}
    (folder / "summary.txt").write_text(text, encoding="utf-8")
    (folder / "summary.json").write_text(json.dumps({**info, "summary": rep}, indent=1, default=str),
                                         encoding="utf-8")
    end = "stopped by the owner" if interrupted else limit_hit or f"agent exit code {run_info.get('exit_code')}"
    log.text(f"\n----- end: {end}, {minutes:.1f} min -----\n\n----- summary -----\n" + text)
    log.close()
    vlog.footer(describe_tokens(tokens), end, minutes)
    vlog.close()
    (folder / "report.json").write_text(json.dumps({**info, "request": request, "events": log.events,
                                                    "agent_output": agent_lines, "agent_events": "verbose-log.jsonl",
                                                    "summary": rep},
                                                   indent=1, default=str), encoding="utf-8")
    out("\n" + "=" * 72 + "\n" + text + "=" * 72)
    out(f"Saved in {folder}: summary.txt, report.txt (the full log), verbose-log.txt (the agent's reasoning "
        "and every step), and each as .json / .jsonl")
    out(f"Look at it later: pixi run rhythmock -w {ws.name} ui" if ws.path.parent == W.root()
        else f"Look at it later: pixi run rhythmock --workspace \"{ws.path}\" ui")
    if keep_open and ui_port and server.poll() is None:
        out(f"The web UI stays at http://127.0.0.1:{ui_port} until you press Ctrl+C.")
        try:
            while server.poll() is None:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    _stop(server, ws.path)
    server_log.close()
    if interrupted:
        return 130
    return 0 if ok else 1


def _stop(proc: subprocess.Popen, workspace: Path | None = None):
    from . import agent_pause
    agent_pause.end_relay()                           # the page's address is no longer lent to this run
    if proc.poll() is None:
        try:
            if os.name != "nt":
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                proc.terminate()
            proc.wait(timeout=10)
        except (OSError, subprocess.TimeoutExpired):
            proc.kill()
            proc.wait(timeout=10)
    # A server stopped this way cannot remove its "attached" note (agent_server.json) itself,
    # and a script's next command (snapshot restore) would wait for it to go stale.
    if workspace is not None:
        f = workspace / "agent_server.json"
        try:
            if json.loads(f.read_text()).get("pid") == proc.pid:
                f.unlink()
        except (OSError, ValueError, AttributeError):
            pass


VERIFY_CASE = "and_or"        # a test battery case (test-battery/cases/1-trivial): small, graded like any run
RESUME_REQUEST = ("This continues the run you just did. Do not call any tool. Reply with one line: the name of the "
                  "top module of the design you made in that run.")
MENU_REQUEST = ("Call rhythmock's tool pdk_info once, then answer in one line with the kit's name. "
                "Do nothing else.")


def verify(assistant: str | None = None, model: str | None = None, assistants_path: str | None = None,
           record: bool = False, timeout_s: float = 1800.0, ui_port: int = 0, mcp_port: int = 8765,
           out=print, page_paused: bool = False, effort: str | None = None, each_model: bool = False,
           cases_root: Path | None = None) -> int:
    """Tests an agent program with rhythmock (rhythmock/docs/TESTING_AGENTS.md) the way it is
    used: (1) its menus: the model list it gives; (2) a test battery run of one small case,
    through the battery's own code (a separate agent run with the case's files and limits,
    and from the page, its address handling), graded like any battery run: the layout must
    be proven to do what the case's design.v says; (3) a short run with a model and an
    effort level taken from rhythmock's menus, as a battery passes them (each_model: every
    listed model); (4) continuing its own conversation of (2), as a paused test-battery run
    is continued: asked, without tools, what it made, it must know (not required: without it a
    paused run starts over). With record, a passing program is recorded as verified, and what
    (4) found in the [resume] table of the same file. Returns 0 when every required check
    passes, 1 otherwise. Uses the program's AI allowance."""
    from . import agent_pause
    from . import testbattery as B
    from .userdata import user_data
    apath = _assistants_path(assistants_path)
    a = pick_assistant(A.load(apath), assistant, Path.home(), apath)
    if A.fixed_address(a) and _listening(A.FIXED_PORT) and not page_paused \
            and not (A.connected_once(a) and agent_pause.borrow_offer(A.FIXED_PORT)):
        raise RunError(f'"{a["name"]}" reaches rhythmock at the fixed address http://127.0.0.1:{A.FIXED_PORT}/mcp '
                       + ("(or may, until this test has shown that it uses the run's own address), and something "
                          "holds that address, normally the page (pixi run ui). Stop the page first, then test; or use "
                          "Verify on the page's AI agents tab, which turns agent calls at that address away meanwhile."
                          if A.per_run_address(a) else
                          "(it is connected there once), and something holds that address, normally the page "
                          "(pixi run ui). Stop the page first (Ctrl+C where pixi run ui runs), then test; or use "
                          "Verify on the page's AI agents tab, which lends its address to the test meanwhile."))
    if A.per_run_address(a) and mcp_port == A.FIXED_PORT:
        # deliberately not the fixed address: a program that ignored the run's address would find nothing
        # there, make no rhythmock calls and fail the test, instead of passing by luck
        mcp_port = A.FIXED_PORT + 1
    version = A.program_version(a)
    name = f"verify-{_slug(a['name'])}-{time.strftime('%m%d-%H%M%S')}"
    folder = user_data() / "agents" / "verify" / name
    folder.mkdir(parents=True, exist_ok=True)
    out(f"Testing {a['name']} ({version or 'version unknown'}) with rhythmock; output format "
        f"{a.get('output', 'text')}. This uses its AI allowance (a small design and a short request).")
    out(f"Everything of this test: {folder}")
    checks = []          # (text, ok, required)

    # 1. its menus (free)
    menu = A.models(a, Path.home())
    names, efforts = menu.get("models") or [], menu.get("efforts") or []
    listed = bool(a.get("models_command") or a.get("models"))
    out(f"\n1. Its menus: models: {', '.join(names) if names else '(none listed)'}"
        + (f"; effort levels: {', '.join(efforts)}" if efforts else "") + (f"  [{menu['note']}]" if menu.get("note") else ""))
    if listed:
        checks.append((f"its model list was read ({len(names)} model(s))", bool(names), True))

    # 2. a test battery run of one small case, graded
    [case] = B.cases([VERIFY_CASE], root=cases_root)
    out(f"\n2. A test battery run of the case {case['name']} ({case['title']}): the whole design, graded "
        f"as in a test battery. Follow it: tail -f \"{folder / 'design' / 'agent.log'}\"")
    c = {"key": "design", "case": case, "assistant": a["name"], "model": model, "effort": effort, "helpers": True}
    res = B.run_one(folder / "design", c, assistant=a["name"], assistants_path=str(apath), minutes=timeout_s / 60,
                    max_tokens=None, max_calls=None, spice_vectors=24, pdk=None, mcp_port=mcp_port,
                    page_paused=page_paused) or {}
    ws = W.Workspace(folder / "design" / "workspace")
    run = ws.runs()[-1] if (ws.path / "runs").exists() and ws.runs() else None
    if run is None or not (run / "summary.json").exists():
        out("FAILED: the run left no summary; its output: " + str(folder / "design" / "agent.log"))
        return 1
    s = json.loads((run / "summary.json").read_text())
    events = [json.loads(l) for l in (run / "verbose-log.jsonl").read_text().splitlines() if l.strip()] \
        if (run / "verbose-log.jsonl").exists() else []
    mcp_tools = set()
    for line in (ws.path / "activity.jsonl").read_text().splitlines() if (ws.path / "activity.jsonl").exists() else []:
        try:
            r = json.loads(line)
        except ValueError:
            continue
        if r.get("source") == "mcp":
            mcp_tools.add(r.get("tool"))
    fmt = a.get("output", "text")
    parsed = sum(1 for e in events if isinstance(e.get("raw"), dict))
    seen = [e for e in events if e.get("kind") == "tool_call"
            and any(str(e.get("tool", "")).replace("__", ".").split(".")[-1] == t for t in mcp_tools)]
    calls = (s.get("calls") or {}).get("n", 0)
    tok = s.get("tokens") or {}
    outcome = str(res.get("outcome") or "unfinished")
    checks += [
        ("the program ran and exited normally", s.get("exit_code") == 0, True),
        ("it reached rhythmock and used its tools (at least 3 calls)", calls >= 3, True),
        ("it finished the design (every stage passes)", bool(s.get("success")), True),
        (f"the design is graded correct (proven to do what the case's design.v says): {outcome}"
         + (f" ({res['why']})" if res.get("why") else ""), outcome.startswith("correct"), True),
        (f'its output was read in the format "{fmt}"', fmt == "text" or parsed > 0, True),
        ("its rhythmock tool calls appear in its output (the reader sees its actions)",
         fmt == "text" or len(seen) >= max(1, calls // 2), fmt != "text"),
        ("it reported its token use", fmt == "text" or bool(tok.get("reported")), fmt != "text"),
        ("its reasoning appears in the verbose log (not required: some models or settings show none)",
         any(e.get("kind") == "thinking" and "left the text out" not in (e.get("text") or "") for e in events), False),
    ]

    # 3. a model and an effort level from rhythmock's menus, as a test battery passes them
    pick_effort = effort or ("medium" if "medium" in efforts else (efforts[0] if efforts else None))
    targets = list(names) if each_model and names else \
        ([model or names[0]] if menu.get("choosable") and (model or names) else [])
    if not targets and pick_effort and menu.get("effort_choosable"):
        targets = [None]                               # no model to choose: the effort level alone
    if not targets:
        out("\n3. A model and effort level from its menus: nothing to choose for this program; skipped.")
    for m in targets:
        label = f"model {m or '(its default)'}" + (f", effort {pick_effort}" if pick_effort else "")
        out(f"\n3. A short request with {label}, from rhythmock's menus.")
        mws = folder / f"menu-{B._safe(m or 'default')}"
        try:
            prompt(MENU_REQUEST, workspace=mws, assistant=a["name"], model=m, effort=pick_effort,
                   assistants_path=str(apath), ui_port=0, mcp_port=mcp_port, timeout_s=300, snapshot=False,
                   out=lambda *_: None, page_paused=page_paused)
        except RunError as e:
            out(f"   could not start: {e}")
        mrun = W.Workspace(mws).runs()[-1] if (mws / "runs").exists() and W.Workspace(mws).runs() else None
        ms = json.loads((mrun / "summary.json").read_text()) if mrun and (mrun / "summary.json").exists() else {}
        ok = ms.get("exit_code") == 0 and (ms.get("calls") or {}).get("n", 0) >= 1
        said = " ".join(l.strip() for l in ms.get("last_words") or [] if l.strip())
        why = "" if ok else (f" (its last words: {said[-300:]})" if said else " (it did not run)" if not ms else "")
        checks.append((f"it accepts {label} as chosen from rhythmock's menus{why}", ok, True))
        out(f"   {'accepted' if ok else 'NOT accepted'}; run: {mrun or mws}")

    # 4. continuing its own conversation, as a paused test-battery run is continued
    resume_result = None
    if not a.get("resume_args"):
        out("\n4. Continuing its conversation: its entry has no resume_args, so a paused test-battery run of it "
            "starts over.")
    elif not s.get("session"):
        checks.append(("its output names its conversation, so a paused run can continue it", False, False))
        resume_result = "fails: its output named no conversation id"
    else:
        out(f"\n4. Continuing its conversation of step 2 (session {s['session']}), as a paused test-battery run is "
            "continued.")
        try:
            prompt(RESUME_REQUEST, workspace=folder / "design" / "workspace", assistant=a["name"], model=model,
                   effort=effort, assistants_path=str(apath), ui_port=0, mcp_port=mcp_port, timeout_s=300,
                   snapshot=False, out=lambda *_: None, page_paused=page_paused,
                   resume_session=s["session"], agent_workdir=s.get("agent_workdir"))
        except RunError as e:
            out(f"   could not start: {e}")
        rrun = ws.runs()[-1] if ws.runs() else None
        rs = json.loads((rrun / "summary.json").read_text()) if rrun and rrun != run and \
            (rrun / "summary.json").exists() else {}
        said = " ".join(l.strip() for l in rs.get("last_words") or [] if l.strip())
        knew = case["top"].lower() in said.lower()
        looked = (rs.get("calls") or {}).get("n", 0)
        ok = bool(rs) and rs.get("exit_code") == 0 and knew and looked == 0
        why = ("" if ok else " (it did not run)" if not rs else
               f" (it used {looked} design tool(s) to find out: a new conversation, not the old one)" if knew and looked
               else f" (its answer: {said[-200:] or 'none'})")
        checks.append((f"it continues its own conversation: asked without tools what it had made, it knew{why}",
                       ok, False))
        resume_result = (f"works: {version or a['name']}, {time.strftime('%Y-%m-%d')}" if ok else
                         f"fails{why}, {time.strftime('%Y-%m-%d')}")
        out(f"   {'continued' if ok else 'NOT continued'}; run: {rrun}")
    if record and resume_result:
        out(f"Resume check recorded in {A.record_resume(a['name'], resume_result)}: {resume_result}")

    out("\nChecks:")
    for text, ok, required in checks:
        out(f"  [{'pass' if ok else ('FAIL' if required else 'no  ')}] {text}")
    out(f"  tool calls seen in its output: {len(seen)} of {calls} rhythmock calls; "
        f"{describe_tokens_line(tok)}")
    out(f"  run folder: {run}")
    out(f"  look at the finished design: pixi run rhythmock --workspace \"{ws.path}\" ui")
    passed = all(ok for _t, ok, required in checks if required)
    if not passed:
        out("\nNOT VERIFIED. What to do next is in rhythmock/docs/TESTING_AGENTS.md (read the run's verbose-log.jsonl "
            "and the program's raw lines in it, fix the reader in agentlog.py or the entry in assistants.toml).")
        return 1
    stamp = f"{version or a['name']}, {time.strftime('%Y-%m-%d')}"
    out(f'\nVERIFIED. Its assistants.toml entry may now say:  verified = "{stamp}"')
    from .agentlog import VERIFIED_FORMATS
    if fmt not in VERIFIED_FORMATS:
        out(f'The reader for "{fmt}" worked on real output: add it to VERIFIED_FORMATS in agentlog.py with a test '
            f"(rhythmock/docs/TESTING_AGENTS.md, step 5).")
    if record:
        out(f"Recorded in {A.record_verification(a['name'], stamp)} (read with whichever agent list is in use).")
    return 0


def describe_tokens_line(tok: dict) -> str:
    from .agentlog import describe_tokens
    return describe_tokens(tok) if tok else "tokens: none"
