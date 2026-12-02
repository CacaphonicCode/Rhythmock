"""Programs rhythmock builds into the project on request (FasterCap, Magic) repair
themselves: before one is used, `usable()` checks that it starts; if it was built
before but no longer starts (the project was moved, or the environment it was built
with was removed), it is built again once, automatically, with its own pixi task.

Set RHYTHMOCK_NO_AUTO_BUILD=1 to turn the automatic rebuild off (the program is then
reported as not built, with the command that builds it).
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

_TRIED: set[str] = set()
TIMEOUT_S = 3600


def usable(name: str, program: Path, starts, task: str, project: Path, env: dict | None = None) -> bool:
    """True if `program` starts (`starts(program, env)` says so). If it exists but does
    not start, rebuild it with `pixi run TASK` once per process and check again."""
    if not program.is_file():
        return False
    if starts(program, env):
        return True
    if os.environ.get("RHYTHMOCK_NO_AUTO_BUILD") == "1" or task in _TRIED:
        return False
    _TRIED.add(task)
    log = project / ".pixi" / f"{task}.log"
    print(f"rhythmock: {name} was built here before but does not start now (the project was moved, or the "
          f"environment it was built with was removed). Rebuilding it once: pixi run {task} "
          f"(a few minutes; log: {log})", file=sys.stderr, flush=True)
    ok = rebuild(task, project, log)
    good = ok and starts(program, env)
    print(f"rhythmock: {name} " + ("is rebuilt and works." if good else f"could not be rebuilt; see {log}"),
          file=sys.stderr, flush=True)
    return good


def rebuild(task: str, project: Path, log: Path) -> bool:
    pixi = os.environ.get("PIXI_EXE") or shutil.which("pixi") or str(Path.home() / ".pixi" / "bin" / "pixi")
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "w") as out:
        try:
            r = subprocess.run(_command(pixi, task, project), stdout=out, stderr=subprocess.STDOUT,
                               stdin=subprocess.DEVNULL, timeout=TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as e:
            out.write(f"\n{type(e).__name__}: {e}\n")
            return False
    return r.returncode == 0


def _command(pixi: str, task: str, project: Path) -> list[str]:
    return [pixi, "run", "--manifest-path", str(project / "pixi.toml"), task]


def quiet(cmd: list[str], env: dict | None = None, stdin: str | None = None, timeout: float = 60) -> str | None:
    """The output of a short command, or None if it could not run."""
    try:
        r = subprocess.run(cmd, input=stdin, capture_output=True, text=True, timeout=timeout, env=env,
                           errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return None
    return r.stdout + r.stderr
