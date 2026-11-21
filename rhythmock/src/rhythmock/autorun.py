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
through its MCP tools (server: {mcp_url}). Nobody will answer questions during this run: where the request leaves \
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
    if remembered and Path(remembered).is_file():
        return Path(remembered)
    from .userdata import assistants_file
    return assistants_file()


def pick_assistant(found: list[dict], name: str | None, workdir: Path) -> dict:
    """By name (exact, then a unique part of the name or program, any case);
    without a name: the first entry that is installed and not known to be unconnected."""
    if not found:
        raise RunError(f"no assistants in {apath}: copy assistants.example.toml (next to it, in USER-DATA/agents/) "
                       "to assistants.toml (see `rhythmock assistants`)")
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


def _declare(ws: W.Workspace, a: dict, model: str | None, apath: Path):
    ws.update_meta(agent={"assistant": a["name"], "model": model, "assistants": str(apath),
                          "declared": time.strftime("%Y-%m-%d %H:%M:%S")})


# ------------------------------------------------------------------ init / show
def init(ws: W.Workspace, assistant: str, model: str | None = None, assistants_path: str | None = None,
         out=print) -> int:
    """Declares the workspace's agent, after checking that its program is installed and
    connected. Fails (RunError) if it is not."""
    apath = _assistants_path(assistants_path)
    a = pick_assistant(A.load(apath), assistant, Path.home())
    with_model(a, model, apath)
    h = A.health(a, None, Path.home())
    if not h.get("ready"):
        raise RunError(f'{a["name"]} is not ready: {h.get("hint") or h.get("connection") or "see rhythmock assistants"}')
    _declare(ws, a, model, apath)
    out(f"agent of {ws.name}: {a['name']}" + (f" (model {model})" if model else "")
        + f"; {h.get('version') or 'installed'}" + (f"; {h['connection']}" if h.get("connection") else ""))
    return 0


def show(ws: W.Workspace, out=print) -> int:
    ag = ws.meta().get("agent")
    if not ag:
        out(f"{ws.name} has no agent yet: rhythmock -w {ws.name} agent init <assistant> [-m model]")
        return 1
    from .userdata import assistants_file
    apath = Path(ag.get("assistants") or assistants_file())
    try:
        a = pick_assistant(A.load(apath), ag["assistant"], Path.home())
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


def prompt(prompt_text: str, *, workspace: str | Path | None = None, assistant: str | None = None,
           model: str | None = None, files: list[str] = (), pdk: str | None = None,
           assistants_path: str | None = None, ui_port: int = 8800, mcp_port: int = 8765,
           timeout_s: float = 3600.0, verbose: bool = False, keep_open: bool = False,
           snapshot: bool = True, out=print) -> int:
    """One unattended run; see the module text. Returns 0 when the agent exited 0, every
    design is done and no stage failed; 1 otherwise; 130 when stopped with Ctrl+C."""
    if not prompt_text or not prompt_text.strip():
        raise RunError('give the request, e.g. rhythmock -w NAME agent prompt "design a 4-bit adder"')
    stamp = time.strftime("%Y%m%d-%H%M%S")
    run_name = f"{stamp}-{_slug(prompt_text)}"
    new_ws = workspace is None
    ws = W.Workspace(workspace) if workspace is not None else None
    apath = _assistants_path(assistants_path, ws)
    declared = (ws.meta().get("agent") or {}) if ws else {}
    a = pick_assistant(A.load(apath), assistant or declared.get("assistant"), Path.home())
    if not assistant and declared and model is None:
        model = declared.get("model")
    a = with_model(a, model, apath)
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
    tmp_cwd = Path(tempfile.mkdtemp(prefix="rhythmock-agent-")) if W.has_instructions_above(ws.path) else None
    cwd = tmp_cwd or folder

    mcp_port = _free_port(mcp_port)
    ui_port = _free_port(ui_port) if ui_port else 0
    mcp_url = f"http://127.0.0.1:{mcp_port}/mcp"
    cmd = [sys.executable, "-m", "rhythmock.server", "--workspace", str(ws.path), "--transport", "streamable-http",
           "--port", str(mcp_port), "--ui-port", str(ui_port), "--assistants", str(apath)]
    if pdk:
        cmd[3:3] = ["--pdk", pdk]
    server_log = open(folder / "server.log", "w")
    kw = {"start_new_session": True} if os.name != "nt" else \
        {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    server = subprocess.Popen(cmd, stdout=server_log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kw)
    runner = A.Runner(cwd, ws.path)
    t0 = time.time()
    log = _Log(folder / "report.txt", t0)
    request = build_request(prompt_text, inputs, mcp_url, ws.designs())
    agent_lines: list[str] = []
    interrupted, since = False, 0
    try:
        for _ in range(150):
            if _listening(mcp_port) or server.poll() is not None:
                break
            time.sleep(0.2)
        if not _listening(mcp_port):
            tail = (folder / "server.log").read_text(errors="replace").splitlines()[-15:]
            raise RunError("rhythmock's server did not start:\n  " + "\n  ".join(tail))

        head = [f"rhythmock agent run {run_name}",
                f"  workspace : {ws.name}  ({ws.path})" + ("  [new]" if new_ws else ""),
                f"  assistant : {a['name']}" + (f" (model {model})" if model else ""),
                f"  web UI    : http://127.0.0.1:{ui_port}   (open it to watch)" if ui_port else "  web UI    : off",
                f"  MCP       : {mcp_url}"]
        if inputs:
            head.append(f"  inputs    : {', '.join(str(p.relative_to(ws.path)) for p in inputs)}")
        if snap:
            head.append(f"  snapshot  : \"{snap['name']}\" (undo the run: rhythmock -w {ws.name} snapshot restore "
                        f"\"{snap['name']}\")")
        head.append(f"  full log  : tail -f \"{folder / 'report.txt'}\"")
        for line in head:
            out(line)
        log.text("\n".join(head) + f"\n  started   : {time.strftime('%Y-%m-%d %H:%M:%S')}"
                 + f"\n  program   : {a['command'][0]} (working folder {cwd})"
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
            # the agent's lines after the calls: every call they mention was logged before they were read
            for line in st["lines"]:
                agent_lines.append(line)
                log.event(now, "agent", line)
                if verbose:
                    out(f"    | {line}")
            since = st["n_lines"]
            for p in approvals.pending():
                if p["id"] not in told:
                    told.add(p["id"])
                    log.event(now, "wait", f"for the owner's Allow/Deny: {p['tool']} on {p.get('design')}")
                    out(f"  waiting for your Allow/Deny in the web UI: {p['tool']} on {p.get('design')}")
            if not st["run"]["running"]:
                break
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
        raise
    finally:
        if tmp_cwd:
            shutil.rmtree(tmp_cwd, ignore_errors=True)

    st = runner.status(since) if runner.run else {"run": None}
    for line in st.get("lines") or []:                           # what came after the last look
        agent_lines.append(line)
        log.event(time.time(), "agent", line)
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
    head = [f"Run {run_name} in workspace {ws.name}: {a['name']}" + (f" ({model})" if model else "") +
            f", {minutes:.1f} min, {calls['n']} design-tool calls ({calls['failed']} failed), "
            + ("stopped by you" if interrupted else f"agent exit code {run_info.get('exit_code')}")]
    head += [f"Note: {w}" for w in st.get("warnings", [])]
    last = [l for l in agent_lines if l.strip()][-25:]
    text = "\n".join(head) + "\n\n" + rep["text"] + "\n\n" + "The agent's last words:\n" + \
        ("\n".join("  " + l for l in last) if last else "  (none)") + "\n"
    ok = not interrupted and run_info.get("exit_code") == 0 and rep["all_done"] and not rep.get("failed")
    info = {"run": run_name, "folder": str(folder), "workspace": ws.name, "workspace_path": str(ws.path),
            "assistant": a["name"], "model": model, "prompt": prompt_text,
            "inputs": [str(p) for p in inputs], "snapshot_before": snap["name"] if snap else None,
            "minutes": round(minutes, 2), "interrupted": interrupted, "exit_code": run_info.get("exit_code"),
            "success": ok, "calls": calls, "warnings": st.get("warnings", [])}
    (folder / "summary.txt").write_text(text, encoding="utf-8")
    (folder / "summary.json").write_text(json.dumps({**info, "summary": rep}, indent=1, default=str),
                                         encoding="utf-8")
    end = "stopped by the owner" if interrupted else f"agent exit code {run_info.get('exit_code')}"
    log.text(f"\n----- end: {end}, {minutes:.1f} min -----\n\n----- summary -----\n" + text)
    log.close()
    (folder / "report.json").write_text(json.dumps({**info, "request": request, "events": log.events,
                                                    "agent_output": agent_lines, "summary": rep},
                                                   indent=1, default=str), encoding="utf-8")
    out("\n" + "=" * 72 + "\n" + text + "=" * 72)
    out(f"Saved in {folder}: summary.txt, report.txt (the full log), and both as .json")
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
