"""Restarting rhythmock in another workspace: how the web UI switches workspace or kit.

One process serves the web UI and the MCP server for one workspace and its kit,
both fixed when it starts (agents and the page must see the same designs). To
switch, the process replaces itself (os.execve) with the same program and
arguments, minus the ones that chose the workspace or kit, and with
RHYTHMOCK_WORKSPACE naming the new workspace; the kit follows the workspace.
The page reloads when the server answers for the new workspace.

The exit functions run first (atexit is skipped by exec), so the old workspace
does not keep a stale "agent server attached" note.
"""
from __future__ import annotations

import atexit
import os
import sys
import threading
import time

_CHOOSERS = ("-w", "--name", "--workspace", "--pdk")


def argv_without_workspace(args: list[str]) -> list[str]:
    """The program's arguments without those that chose the workspace or the kit."""
    out, i = [], 0
    while i < len(args):
        x = args[i]
        if x in _CHOOSERS:
            i += 2
            continue
        if any(x.startswith(c + "=") for c in _CHOOSERS if c.startswith("--")):
            i += 1
            continue
        if x == "workspace" and args[i + 1:i + 2] == ["load"]:       # `workspace load NAME <command>`
            i += 3
            continue
        out.append(x)
        i += 1
    return out


def restart_in(name: str, delay: float = 0.5):
    """Restarts this process in the named workspace, after `delay` seconds (so that the
    page gets its answer first). Returns at once."""
    args = argv_without_workspace(list(sys.orig_argv[1:]))
    env = {**os.environ, "RHYTHMOCK_WORKSPACE": name}

    def go():
        time.sleep(delay)
        print(f"rhythmock: restarting in workspace {name} ...", file=sys.stderr, flush=True)
        try:
            atexit._run_exitfuncs()
        except Exception:                                   # pragma: no cover - must not stop the restart
            pass
        sys.stdout.flush()
        sys.stderr.flush()
        os.execve(sys.executable, [sys.executable] + args, env)
    threading.Thread(target=go, daemon=True).start()
