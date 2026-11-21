"""`rhythmock agent "PROMPT"`: one unattended run of an AI agent on a fresh workspace.

Starts rhythmock (MCP server and web UI) for a new run folder, starts the chosen
agent program from assistants.toml with the request, prints one quiet line per
design-tool call, and at the end prints and saves a report of where every design
stands (design_report). The agent's own output goes to agent.log.

    <runs>/<time>-<words>/      default <runs> = ~/rhythmock-runs (outside the
        workspace/              repository on purpose: agent programs read
        inputs/                 instruction files such as CLAUDE.md from their
        agent.log               working folder and every folder above it)
        server.log
        report.txt, report.json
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
import time
from pathlib import Path

from . import assistants as A

MAX_INLINE_BYTES = 30_000

PREAMBLE = """You are working alone and unattended in rhythmock, a mock of the Cadence Virtuoso chip-layout suite, \
through its MCP tools (server: {mcp_url}). Nobody will answer questions during this run: where the request leaves \
something open, choose sensibly and say what you chose. Do not stop half-way to ask.

Unless the request says otherwise, take the design all the way and check every stage:
  1. Verilog: write it (or use the given file) and simulate it with a self-checking testbench (verilog_simulate).
  2. synthesize it (with `parameters` where the request sets them).
  3. Check the schematic with simulate_logic, giving `expected` output values so the check can pass or fail.
  4. Place, route and fix the layout until design_status says done (DRC clean, LVS match).
  5. simulate_logic with source "both", to compare the layout with the schematic.
  6. design_save with a short label.
Finish with design_report and a short summary of what you did and what, if anything, is not finished.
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


def pick_assistant(found: list[dict], name: str | None, workdir: Path) -> dict:
    """By name (exact, then a unique part of the name or program, any case);
    without a name: the first entry that is installed and not known to be unconnected."""
    if not found:
        raise RunError("no assistants: copy assistants.example.toml to assistants.toml (see `rhythmock assistants`)")
    if name:
        n = name.lower()
        exact = [a for a in found if a["name"].lower() == n]
        part = exact or [a for a in found if n in a["name"].lower() or n in Path(a["command"][0]).name.lower()]
        if len(part) == 1:
            return part[0]
        names = ", ".join(a["name"] for a in found)
        raise RunError(f'"{name}" matches {"no" if not part else "more than one"} assistant; there are: {names}')
    for a in found:
        if a["found"] and A.health(a, "http://127.0.0.1:8765/mcp", workdir).get("ready"):
            return a
    raise RunError("none of the assistants in assistants.toml is installed and connected "
                   "(see `rhythmock assistants`); choose one with -a")


def build_request(prompt: str, inputs: list[Path], mcp_url: str) -> str:
    parts = [PREAMBLE.format(mcp_url=mcp_url), "", "The request:", prompt.strip()]
    for f in inputs:
        parts += ["", f"Provided file: {f}", "(rhythmock's tools read it by this path, e.g. "
                  "synthesize(verilog_path=...) or verilog_simulate(extra_paths=[...]))"]
        data = f.read_bytes()
        if len(data) <= MAX_INLINE_BYTES:
            parts += [f"Its contents:", "```", data.decode("utf-8", "replace").rstrip(), "```"]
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


def run(prompt: str, *, assistant: str | None = None, model: str | None = None, files: list[str] = (),
        workspace: str | None = None, runs_dir: str | None = None, pdk: str | None = None,
        assistants_path: str | None = None, ui_port: int = 8800, mcp_port: int = 8765,
        timeout_s: float = 3600.0, verbose: bool = False, keep_open: bool = False, out=print) -> int:
    if not prompt or not prompt.strip():
        raise RunError("give the request, e.g. rhythmock agent \"design a 4-bit adder\"")
    apath = Path(assistants_path) if assistants_path else Path.cwd() / "assistants.toml"
    runs = Path(runs_dir).expanduser() if runs_dir else Path.home() / "rhythmock-runs"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    folder = (runs / f"{stamp}-{_slug(prompt)}").resolve()
    a = pick_assistant(A.load(apath), assistant, folder.parent if folder.parent.exists() else Path.home())
    if model:
        if not a.get("model_args"):
            raise RunError(f'"{a["name"]}" has no model_args in {apath}, so a model cannot be chosen; add e.g. '
                           'model_args = ["--model", "{model}"]')
        a = {**a, "command": a["command"] + [c.replace("{model}", model) for c in a["model_args"]]}
    sources = [Path(f).expanduser().resolve() for f in files]
    missing = [str(f) for f in sources if not f.is_file()]
    if missing:
        raise RunError(f"file(s) not found: {', '.join(missing)}")

    folder.mkdir(parents=True)
    ws = Path(workspace).expanduser().resolve() if workspace else folder / "workspace"
    ws.mkdir(parents=True, exist_ok=True)
    inputs = []
    for f in sources:
        (folder / "inputs").mkdir(exist_ok=True)
        dst = folder / "inputs" / f.name
        shutil.copy2(f, dst)
        inputs.append(dst)

    mcp_port = _free_port(mcp_port)
    ui_port = _free_port(ui_port) if ui_port else 0
    mcp_url = f"http://127.0.0.1:{mcp_port}/mcp"
    cmd = [sys.executable, "-m", "rhythmock.server", "--workspace", str(ws), "--transport", "streamable-http",
           "--port", str(mcp_port), "--ui-port", str(ui_port), "--assistants", str(apath)]
    if pdk:
        cmd[3:3] = ["--pdk", pdk]
    server_log = open(folder / "server.log", "w")
    kw = {"start_new_session": True} if os.name != "nt" else \
        {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
    server = subprocess.Popen(cmd, stdout=server_log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, **kw)
    agent_log = folder / "agent.log"
    runner = A.Runner(folder, ws)
    t0 = time.time()
    interrupted, since = False, 0
    try:
        for _ in range(150):
            if _listening(mcp_port):
                break
            if server.poll() is not None:
                break
            time.sleep(0.2)
        if not _listening(mcp_port):
            tail = (folder / "server.log").read_text(errors="replace").splitlines()[-15:]
            raise RunError("rhythmock's server did not start:\n  " + "\n  ".join(tail))

        out(f"rhythmock agent run {folder.name}")
        out(f"  folder    : {folder}")
        out(f"  assistant : {a['name']}" + (f" (model {model})" if model else ""))
        out(f"  web UI    : http://127.0.0.1:{ui_port}   (open it to watch)" if ui_port else "  web UI    : off")
        out(f"  MCP       : {mcp_url}")
        if inputs:
            out(f"  files     : {', '.join(str(p.relative_to(folder)) for p in inputs)}")
        out(f"  agent log : tail -f {agent_log}")
        from .approvals import Approvals
        approvals = Approvals(ws)
        if approvals.asking():
            out("  NOTE      : approval is switched on for this workspace: every change waits for Allow in the web UI")
        out("Working (one line per design-tool call; Ctrl+C stops the agent and still reports)...")

        activity = _Tail(ws / "activity.jsonl")
        runner.start({**a, "context": False, "timeout_s": float(timeout_s)},
                     build_request(prompt, inputs, mcp_url), None, None, mcp_url)
        told = set()
        with open(agent_log, "a", encoding="utf-8") as log:
            while True:
                st = runner.status(since)
                for line in st["lines"]:
                    log.write(line + "\n")
                    if verbose:
                        out(f"    | {line}")
                log.flush()
                since = st["n_lines"]
                for raw in activity.lines():
                    try:
                        r = json.loads(raw)
                    except ValueError:
                        continue
                    if r.get("source") != "mcp":
                        continue
                    m, s = divmod(int(time.time() - t0), 60)
                    what = f"  [{m:02d}:{s:02d}] {r['tool']}" + (f"  {r['design']}" if r.get("design") else "")
                    out(what + ("" if r.get("ok") else f"  ERROR: {str(r.get('error', ''))[:160]}"))
                for p in approvals.pending():
                    if p["id"] not in told:
                        told.add(p["id"])
                        out(f"  waiting for your Allow/Deny in the web UI: {p['tool']} on {p.get('design')}")
                if not st["run"]["running"]:
                    break
                if server.poll() is not None:
                    out("  rhythmock's server stopped unexpectedly (see server.log); stopping the agent")
                    runner.stop()
                time.sleep(0.5)
    except KeyboardInterrupt:
        interrupted = True
        out("\nstopped by you (Ctrl+C); stopping the agent and writing the report...")
        runner.stop()
        for _ in range(50):
            if not (runner.run and runner.run["running"]):
                break
            time.sleep(0.1)
    except Exception:
        runner.stop()
        _stop(server)
        server_log.close()
        raise

    st = runner.status(since) if runner.run else {"run": None}
    if st.get("lines"):                                          # what came after the last look
        with open(agent_log, "a", encoding="utf-8") as log:
            log.write("\n".join(st["lines"]) + "\n")
    from .api import Session
    from .pdk import find_default_pdk
    try:
        rep = Session(pdk or find_default_pdk(), ws).design_report()
    except Exception as e:                                       # the report must not hide the run's outcome
        rep = {"designs": [], "all_done": False, "failed": ["report"],
               "text": f"(the report failed: {type(e).__name__}: {e})"}
    calls = st.get("calls", {"n": 0, "failed": 0})
    run_info = st.get("run") or {}
    minutes = (time.time() - t0) / 60
    head = [f"Run {folder.name}: {a['name']}" + (f" ({model})" if model else "") +
            f", {minutes:.1f} min, {calls['n']} design-tool calls ({calls['failed']} failed), "
            + ("stopped by you" if interrupted else f"agent exit code {run_info.get('exit_code')}")]
    head += [f"Note: {w}" for w in st.get("warnings", [])]
    last = [l for l in (runner.run["lines"] if runner.run else []) if l.strip()][-25:]
    text = "\n".join(head) + "\n\n" + rep["text"] + "\n\n" + "The agent's last words:\n" + \
        ("\n".join("  " + l for l in last) if last else "  (none)") + "\n"
    (folder / "report.txt").write_text(text, encoding="utf-8")
    (folder / "report.json").write_text(json.dumps({
        "run": folder.name, "folder": str(folder), "workspace": str(ws), "assistant": a["name"], "model": model,
        "prompt": prompt, "files": [str(p) for p in inputs], "minutes": round(minutes, 2),
        "interrupted": interrupted, "exit_code": run_info.get("exit_code"), "calls": calls,
        "warnings": st.get("warnings", []), "report": rep}, indent=1, default=str), encoding="utf-8")
    out("\n" + "=" * 72 + "\n" + text + "=" * 72)
    out(f"Saved: {folder / 'report.txt'} (and report.json)")
    out(f"Look at it later: pixi run rhythmock --workspace \"{ws}\" ui")
    if keep_open and ui_port and server.poll() is None:
        out(f"The web UI stays at http://127.0.0.1:{ui_port} until you press Ctrl+C.")
        try:
            while server.poll() is None:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
    _stop(server)
    server_log.close()
    if interrupted:
        return 130
    # success: the agent ended normally, every design is done, and no stage failed
    return 0 if run_info.get("exit_code") == 0 and rep["all_done"] and not rep.get("failed") else 1


def _stop(proc: subprocess.Popen):
    if proc.poll() is not None:
        return
    try:
        if os.name != "nt":
            os.killpg(proc.pid, signal.SIGTERM)
        else:
            proc.terminate()
        proc.wait(timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        proc.kill()
