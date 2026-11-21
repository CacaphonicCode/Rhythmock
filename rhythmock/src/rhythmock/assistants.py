"""Assistants: AI agent programs the web UI can start on request, from any provider.

rhythmock knows nothing about providers. `assistants.toml` lists programs by name
and command line; `{prompt}` marks where the request goes (as one argument, never
through a shell). Without `{prompt}` the request is written to the program's
standard input. The program is expected to be connected to rhythmock's MCP server
(its own configuration), so it reads and changes designs through the same tools as
any agent: its edits appear live, count as an agent's, and can be undone.

    [[assistant]]
    name = "My agent"
    command = ["my-agent", "--print", "{prompt}"]
    # cwd = "/some/folder"      working folder (default: where rhythmock runs)
    # timeout_s = 1800          stopped after this long
    # context = true            prepend what the owner has open (design, selection, MCP URL)

Placeholders in `command`: {prompt}, {design}, {mcp_url}. The same values are in the
environment as RHYTHMOCK_PROMPT, RHYTHMOCK_DESIGN, RHYTHMOCK_MCP_URL.
"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:                     # Python 3.10
    import tomli as tomllib

MAX_LINES = 5000


class AssistantError(Exception):
    pass


def load(path: Path) -> list[dict]:
    """The assistants listed in `path`; [] when the file does not exist."""
    if not path.exists():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise AssistantError(f"{path}: {e}") from e
    out, names = [], set()
    for i, a in enumerate(data.get("assistant", []), 1):
        name, cmd = a.get("name"), a.get("command")
        if not isinstance(name, str) or not name.strip():
            raise AssistantError(f"{path}: assistant {i} has no name")
        if not (isinstance(cmd, list) and cmd and all(isinstance(c, str) for c in cmd)):
            raise AssistantError(f'{path}: assistant "{name}": command must be a list of strings, '
                                 'e.g. ["my-agent", "--print", "{prompt}"]')
        if name in names:
            raise AssistantError(f'{path}: two assistants are called "{name}"')
        names.add(name)
        out.append({"name": name, "command": cmd, "cwd": a.get("cwd"), "timeout_s": float(a.get("timeout_s", 1800)),
                    "context": bool(a.get("context", True)),
                    "found": bool(shutil.which(cmd[0]) or Path(cmd[0]).is_file())})
    return out


def build_prompt(request: str, design: str | None, selected: dict | None, mcp_url: str | None,
                 context: bool = True) -> str:
    if not context:
        return request
    lines = ["You are assisting the owner of a rhythmock workspace (rhythmock is a mock of Cadence Virtuoso "
             "for chip layout). Use the rhythmock MCP tools to look at or change designs"
             + (f" (server: {mcp_url})." if mcp_url else ".")
             + " Your edits appear in the owner's web UI as they happen and can be undone there. "
               "Answer briefly and say what you changed."]
    if design:
        lines.append(f'The owner has the design "{design}" open.')
    if selected:
        what = {k: selected[k] for k in ("id", "type", "layer", "viadef", "name", "master", "text", "net", "bbox_abs")
                if selected.get(k) is not None}
        lines.append(f"They have this object selected: {what}.")
    lines += ["", "Their request:", request]
    return "\n".join(lines)


class Runner:
    """At most one assistant run at a time, per web server."""

    def __init__(self, workdir: Path):
        self.workdir = workdir
        self.lock = threading.Lock()
        self.run: dict | None = None
        self.proc: subprocess.Popen | None = None
        self.n = 0

    def start(self, a: dict, request: str, design: str | None, selected: dict | None, mcp_url: str | None) -> dict:
        if not request.strip():
            raise AssistantError("the request is empty")
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                raise AssistantError(f'"{self.run["name"]}" is still working; stop it first')
            prompt = build_prompt(request, design, selected, mcp_url, a["context"])
            values = {"prompt": prompt, "design": design or "", "mcp_url": mcp_url or ""}
            uses_prompt = any("{prompt}" in c for c in a["command"])
            argv = [c.replace("{prompt}", values["prompt"]).replace("{design}", values["design"])
                     .replace("{mcp_url}", values["mcp_url"]) for c in a["command"]]
            env = {**os.environ, "RHYTHMOCK_PROMPT": prompt, "RHYTHMOCK_DESIGN": values["design"],
                   "RHYTHMOCK_MCP_URL": values["mcp_url"]}
            kw = {"start_new_session": True} if os.name != "nt" else \
                {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
            try:
                proc = subprocess.Popen(argv, cwd=a.get("cwd") or self.workdir, env=env,
                                        stdin=subprocess.PIPE if not uses_prompt else subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
            except OSError as e:
                raise AssistantError(f'could not start "{a["name"]}" ({argv[0]}): {e}') from e
            self.n += 1
            self.proc = proc
            self.run = {"id": self.n, "name": a["name"], "design": design, "request": request,
                        "started": time.time(), "lines": [], "running": True, "exit_code": None, "stopped": False}
            run = self.run
        if not uses_prompt:
            try:
                proc.stdin.write(prompt.encode())
                proc.stdin.close()
            except OSError:
                pass
        threading.Thread(target=self._read, args=(proc, run), daemon=True).start()
        threading.Thread(target=self._watch, args=(proc, run, a["timeout_s"]), daemon=True).start()
        return {"id": run["id"], "name": run["name"]}

    def _read(self, proc, run):
        for raw in proc.stdout:
            line = raw.decode("utf-8", "replace").rstrip("\n")
            run["lines"].append(line)
            if len(run["lines"]) > MAX_LINES:
                del run["lines"][:len(run["lines"]) - MAX_LINES]
        run["exit_code"] = proc.wait()
        run["running"] = False

    def _watch(self, proc, run, timeout_s):
        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            run["lines"].append(f"[rhythmock: stopped after {timeout_s:.0f} s (timeout_s in assistants.toml)]")
            self._kill(proc)

    @staticmethod
    def _kill(proc):
        try:
            if os.name != "nt":
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                proc.kill()
        except (OSError, ProcessLookupError):
            pass

    def stop(self) -> dict:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                return {"stopped": False, "note": "nothing is running"}
            self.run["stopped"] = True
            self.run["lines"].append("[rhythmock: stopped by the owner]")
            self._kill(self.proc)
        return {"stopped": True}

    def status(self, since: int = 0) -> dict:
        r = self.run
        if r is None:
            return {"run": None}
        lines = r["lines"]
        return {"run": {k: r[k] for k in ("id", "name", "design", "request", "running", "exit_code", "stopped")},
                "seconds": round(time.time() - r["started"], 1), "n_lines": len(lines),
                "lines": lines[since:] if since < len(lines) else []}
