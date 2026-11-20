#!/usr/bin/env python3
# Copyright (c) 2026 the owner of the Rhythmock repository (GitHub user CacaphonicCode).
# Licensed under the GNU GPL, version 3 or later.
# See LICENSE in the Rhythmock repository.
"""Rhythmock launcher: runs rhythmock from its own Python environment, which it
builds, checks and repairs by itself. Nothing needs to be installed or activated
by hand; only Python 3.10 or newer (and internet access the first time).

    ./launcher.py --test              Linux, macOS, WSL (this file is executable)
    python launcher.py --test         Windows (if `python` is not found: py launcher.py ...)

The commands worth knowing are listed in README.md, "Getting started".

On every start:
  A. use the environment in RhythmockVirtEnv/ next to this file, if there is one;
  B. check it: its Python starts, every package imports, it was built for this
     folder and from the current rhythmock/pyproject.toml. If it passes, run the
     command;
  C. if it fails, delete it;
  D. build it again (python -m venv, then pip install -e "rhythmock[dev]");
  E. check again and run the command.

Whether the environment "fails" is decided by the check in B, not by the exit
code of the command: a DRC that finds errors, or a mistyped argument, must not
cause a rebuild that takes minutes. The command's own exit code is passed on.

Launcher options (first argument only; everything else goes to `rhythmock`):
  --rebuild        delete and rebuild the environment, then stop
  --test [args]    run the test suite (pytest, inside rhythmock/)
  (no arguments)   print this help

Messages from the launcher go to stderr and pip's output to a log file, so
stdout carries only rhythmock's own output (`rhythmock mcp` speaks the MCP
protocol on stdout). Standard library only, on purpose: this file has to run
before any environment exists.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

LAUNCHER_VERSION = 1            # bump to force a rebuild of every environment after a launcher change
MIN_PYTHON = (3, 10)
HERE = Path(__file__).resolve().parent
PKG = HERE / "rhythmock"
ENV = HERE / "RhythmockVirtEnv"
MARKER = ENV / "made-by-rhythmock-launcher.txt"
STAMP = ENV / "rhythmock-stamp.json"
LOG = ENV / "build.log"
WINDOWS = os.name == "nt"

CHECK = r"""
import importlib.util, json, sys
out = {}
try:
    import klayout.db, klayout.rdb, mcp, rhythmock, rhythmock.cli, rhythmock.server
    out["rhythmock"] = rhythmock.__file__
    out["missing"] = [m for m in ("yowasp_yosys", "pytest") if importlib.util.find_spec(m) is None]
except Exception as e:
    out["error"] = "%s: %s" % (type(e).__name__, e)
print(json.dumps(out))
"""


def say(msg: str) -> None:
    print(f"rhythmock launcher: {msg}", file=sys.stderr, flush=True)


def die(msg: str) -> NoReturn:
    say(msg)
    sys.exit(1)


def env_python() -> Path:
    return ENV / ("Scripts/python.exe" if WINDOWS else "bin/python")


def env_script(name: str) -> Path:
    return ENV / (f"Scripts/{name}.exe" if WINDOWS else f"bin/{name}")


def wanted_stamp() -> dict:
    return {"launcher": LAUNCHER_VERSION, "folder": str(HERE),
            "pyproject_sha256": hashlib.sha256((PKG / "pyproject.toml").read_bytes()).hexdigest()}


def problem() -> str | None:
    """Why the environment cannot be used, or None if it can (step B)."""
    if not ENV.exists():
        return "there is none yet"
    if not env_python().exists():
        return "it has no Python in it (unfinished build?)"
    try:
        stamp = json.loads(STAMP.read_text())
    except (OSError, ValueError):
        return "its build never finished"
    want = wanted_stamp()
    if stamp.get("folder") != want["folder"]:
        return f"it was built in another folder ({stamp.get('folder')}); environments cannot be moved"
    if stamp.get("pyproject_sha256") != want["pyproject_sha256"]:
        return "rhythmock/pyproject.toml (the list of packages) changed since it was built"
    if stamp.get("launcher") != want["launcher"]:
        return "it was built by an older version of this launcher"
    try:
        p = subprocess.run([str(env_python()), "-c", CHECK], capture_output=True, text=True,
                           timeout=300, stdin=subprocess.DEVNULL)
        res = json.loads(p.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as e:
        return f"its Python does not start or answer ({type(e).__name__})"
    if res.get("error"):
        return f"a package does not load ({res['error']})"
    if res.get("missing"):
        return f"packages are missing: {', '.join(res['missing'])}"
    src = os.path.normcase(str((PKG / "src").resolve()))
    if not os.path.normcase(str(Path(res["rhythmock"]).resolve())).startswith(src):
        return f"it runs a rhythmock from somewhere else ({res['rhythmock']})"
    return None


def wipe() -> None:
    """Step C. Deletes only what is recognisably a Python environment."""
    if not ENV.exists():
        return
    known = ENV.is_dir() and (MARKER.exists() or (ENV / "pyvenv.cfg").exists() or not any(ENV.iterdir()))
    if not known:
        die(f"{ENV} exists but is not a Python environment; it was left alone. Move it away and try again.")

    def retry_writable(func, path, _exc):           # Windows marks some files read-only
        os.chmod(path, stat.S_IWRITE)
        func(path)
    try:
        if sys.version_info >= (3, 12):
            shutil.rmtree(ENV, onexc=retry_writable)
        else:
            shutil.rmtree(ENV, onerror=retry_writable)
    except OSError as e:
        die(f"could not delete {ENV} ({e}). Is rhythmock still running from it (an MCP server or the "
            "web UI)? Stop it and try again.")


def base_python() -> str:
    """The Python that builds the environment: this one if it is new enough, else a newer one on PATH."""
    if sys.version_info[:2] >= MIN_PYTHON:
        return getattr(sys, "_base_executable", None) or sys.executable
    for name in ("python3.14", "python3.13", "python3.12", "python3.11", "python3.10"):
        found = shutil.which(name)
        if found:
            return found
    die("rhythmock needs Python %d.%d or newer; this is %d.%d and no newer one is on PATH."
        % (MIN_PYTHON + sys.version_info[:2]))


def follow_command() -> str:
    if WINDOWS:
        return f'powershell Get-Content -Wait "{LOG}"'
    return f"tail -f '{LOG}'"


def build() -> None:
    """Step D."""
    py = base_python()
    ENV.mkdir(parents=True)
    MARKER.write_text("Made by launcher.py. Safe to delete: the launcher rebuilds it when needed.\n")
    say(f"building the environment in {ENV.name}/ with {py}. This takes a few minutes and needs internet.")
    say(f"progress: {follow_command()}")
    pip = [str(env_python()), "-m", "pip", "--disable-pip-version-check"]
    steps = [
        ("creating the environment", [py, "-m", "venv", str(ENV)], True),
        ("updating pip", pip + ["install", "--upgrade", "--retries", "0", "--timeout", "10", "pip"], False),
        ("installing rhythmock and its packages (klayout, yowasp-yosys, mcp, pytest)",
         pip + ["install", "-e", ".[dev]"], True),
        ("preparing Yosys (compiled once, so the first synthesis is not slow)",
         [str(env_python()), "-c", "import sys, yowasp_yosys; sys.exit(yowasp_yosys.run_yosys(['-V']))"], False),
    ]
    with open(LOG, "w", encoding="utf-8") as log:
        for k, (what, cmd, needed) in enumerate(steps, 1):
            say(f"{k}/{len(steps)} {what}")
            log.write(f"\n### {what}\n$ {' '.join(cmd)}\n")
            log.flush()
            code = subprocess.call(cmd, cwd=str(PKG), stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL)
            if code == 0:
                continue
            if not needed:
                log.write(f"(exit {code}; not needed, continuing)\n")
                continue
            log.close()
            tail = LOG.read_text(encoding="utf-8", errors="replace").splitlines()[-15:]
            print("\n".join("    " + line for line in tail), file=sys.stderr)
            hint = ""
            if k == 1 and "ensurepip" in "\n".join(tail):
                hint = " On Debian/Ubuntu/WSL the venv module is a separate package: sudo apt install python3-venv."
            elif k == 3:
                hint = (" pip needs internet access to PyPI; without it see rhythmock/RESTART_GUIDE.md, "
                        "section 3.4.")
            die(f"step {k} ({what}) failed; full log: {LOG}.{hint}")
    STAMP.write_text(json.dumps(wanted_stamp(), indent=1) + "\n")


def ensure() -> None:
    """Steps A-E up to the point where the command can run."""
    reason = problem()
    if reason is None:
        return
    if ENV.exists():
        say(f"the environment in {ENV.name}/ cannot be used: {reason}. Deleting it and building it again.")
        wipe()
    build()
    reason = problem()
    if reason is not None:
        die(f"the environment was rebuilt but still cannot be used: {reason}. Build log: {LOG}")
    say("environment ready")


def run(cmd: list[str], cwd: Path | None) -> int:
    p = subprocess.Popen(cmd, cwd=str(cwd) if cwd else None)
    while True:
        try:
            return p.wait()
        except KeyboardInterrupt:       # Ctrl+C reaches the child too; let it finish its own way
            continue


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__)
        return 0
    if argv[0] == "--rebuild":
        if ENV.exists():
            say(f"deleting {ENV.name}/ as asked")
            wipe()
        ensure()
        return 0
    ensure()
    if argv[0] == "--test":
        return run([str(env_python()), "-m", "pytest", *argv[1:]], PKG)
    return run([str(env_script("rhythmock")), *argv], None)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
