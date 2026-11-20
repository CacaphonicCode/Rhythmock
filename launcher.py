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
  D. build it again (python -m venv, then pip install -e "rhythmock[dev,browser]",
     and Playwright's Chromium for the web-UI tests);
  E. check again and run the command.

Whether the environment "fails" is decided by the check in B, not by the exit
code of the command: a DRC that finds errors, or a mistyped argument, must not
cause a rebuild that takes minutes. The command's own exit code is passed on.

(Developer notes. Users: run ./launcher.py without arguments for the guide, USAGE below.)

Launcher options (first argument only; everything else goes to `rhythmock`):
  --rebuild        delete and rebuild the environment, then stop
  --test [args]    run the test suite (pytest, inside rhythmock/)
  --check          list the optional programs outside the environment and how
                   to install the missing ones; exit code 1 if one is missing
  (no arguments)   print this help

Optional programs outside the environment (Linux and WSL; see README.md, "What
you need"): ngspice for SPICE simulation, and the KLayout application for rule
decks. Rhythmock works without them; the features that need them say so. The
launcher lists them after a build, with --test and with --check; on other
starts it prints one line, only if one is missing.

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

LAUNCHER_VERSION = 2            # bump to force a rebuild of every environment after a launcher change
MIN_PYTHON = (3, 10)
HERE = Path(__file__).resolve().parent
PKG = HERE / "rhythmock"
ENV = HERE / "RhythmockVirtEnv"
MARKER = ENV / "made-by-rhythmock-launcher.txt"
STAMP = ENV / "rhythmock-stamp.json"
LOG = ENV / "build.log"
EXTERNAL = ENV / "external-programs.json"       # cached KLayout check (re-done when the program changes)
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
        ("installing rhythmock and its packages (klayout, yowasp-yosys, mcp, pytest, playwright)",
         pip + ["install", "-e", ".[dev,browser]"], True),
        ("preparing Yosys (compiled once, so the first synthesis is not slow)",
         [str(env_python()), "-c", "import sys, yowasp_yosys; sys.exit(yowasp_yosys.run_yosys(['-V']))"], False),
        ("downloading the browser for the web-UI tests (Playwright's Chromium, once per computer)",
         [str(env_python()), "-m", "playwright", "install", "chromium"], False),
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


def ensure() -> bool:
    """Steps A-E up to the point where the command can run. True if it (re)built."""
    reason = problem()
    if reason is None:
        return False
    if ENV.exists():
        say(f"the environment in {ENV.name}/ cannot be used: {reason}. Deleting it and building it again.")
        wipe()
    build()
    reason = problem()
    if reason is not None:
        die(f"the environment was rebuilt but still cannot be used: {reason}. Build log: {LOG}")
    say("environment ready")
    return True


# ------------------------------------------------- optional programs outside the environment
KLAYOUT_HOWTO = ("download the .deb for your Ubuntu version from https://www.klayout.de/build.html "
                 "(tested: 0.30.13), then: sudo apt install ./klayout_<version>_amd64.deb. "
                 "Ubuntu 22.04's own `apt install klayout` gives 0.26.2, which crashes")


def _klayout_status() -> dict:
    """rhythmock.deck.klayout_app() run in the environment, cached until the program file changes."""
    exe = shutil.which("klayout")
    key = None
    if exe:
        st = os.stat(exe)
        key = [os.path.realpath(exe), st.st_mtime_ns, st.st_size]
    try:
        cached = json.loads(EXTERNAL.read_text())
        if cached.get("key") == key:
            return cached["status"]
    except (OSError, ValueError, KeyError):
        pass
    code = "import json; from rhythmock.deck import klayout_app; print(json.dumps(klayout_app()))"
    try:
        p = subprocess.run([str(env_python()), "-c", code], capture_output=True, text=True, timeout=300,
                           stdin=subprocess.DEVNULL)
        status = json.loads(p.stdout.strip().splitlines()[-1])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as e:
        status = {"works": False, "version": None, "reason": f"the check itself failed ({type(e).__name__})"}
    try:
        EXTERNAL.write_text(json.dumps({"key": key, "status": status}))
    except OSError:
        pass
    return status


def external_programs() -> list[dict]:
    """[{name, ok, detail, needed_for, install}] for the programs rhythmock uses but cannot install."""
    ng = shutil.which("ngspice")
    kl = _klayout_status()
    return [
        {"name": "ngspice", "ok": bool(ng), "detail": ng or "not on PATH",
         "needed_for": "SPICE simulation: simulate, simulate_logic and section 5 of the web UI",
         "install": "sudo apt install ngspice"},
        {"name": "KLayout application", "ok": bool(kl.get("works")),
         "detail": kl.get("version") if kl.get("works") else (kl.get("reason") or "not working").split(". Install")[0],
         "needed_for": "rule decks in run_drc (a second, independent rule check); the deck tests",
         "install": KLAYOUT_HOWTO},
    ]


def report_external(full: bool) -> bool:
    """Print the optional programs (all of them if `full`, else one line if one is missing). True if all ok."""
    progs = external_programs()
    missing = [p for p in progs if not p["ok"]]
    if full:
        say("optional programs outside the environment (Linux / WSL):")
        for p in progs:
            print(f"    {'ok     ' if p['ok'] else 'MISSING'}  {p['name']}: {p['detail']}", file=sys.stderr)
            if not p["ok"]:
                print(f"             needed for: {p['needed_for']}", file=sys.stderr)
                print(f"             install: {p['install']}", file=sys.stderr)
        if missing:
            say("rhythmock works without them; only the features named above are unavailable.")
    elif missing:
        say("missing optional program(s): " + ", ".join(p["name"] for p in missing)
            + ". Details and how to install: ./launcher.py --check")
    sys.stderr.flush()
    return not missing


def run(cmd: list[str], cwd: Path | None) -> int:
    p = subprocess.Popen(cmd, cwd=str(cwd) if cwd else None)
    while True:
        try:
            return p.wait()
        except KeyboardInterrupt:       # Ctrl+C reaches the child too; let it finish its own way
            continue


USAGE = """\
Rhythmock: a mock of Cadence Virtuoso, for testing whether AI agents can lay out chips.

Usage:  ./launcher.py <command>          (Windows: python launcher.py <command>)
The first command sets everything up by itself (about 3 minutes, needs internet).

Getting started
  ./launcher.py --test       check that everything works (runs all tests)
  ./launcher.py ui           open the web UI at http://127.0.0.1:8800 and do everything there:
                             Verilog -> schematic -> layout -> DRC and LVS -> SPICE simulation
  ./launcher.py flow rhythmock/examples/counter4.v --top counter4
                             run the whole chain once, on an example 4-bit counter

Working with an AI agent
  ./launcher.py mcp          start the MCP server an agent talks to (usually its program does this)
  claude mcp add rhythmock -- "$PWD/launcher.py" mcp --workspace "$PWD/workspace"
                             connect Claude Code once, from this folder. Then run
                             ./launcher.py ui in a second window to watch the agent and
                             mark areas it must not touch.

More
  ./launcher.py --help       every rhythmock command
  ./launcher.py task list    the graded layout tasks agents are tested on
  ./launcher.py --check      which optional programs (ngspice, KLayout) are installed
  ./launcher.py --rebuild    set up the Python environment again from scratch

Designs are kept in ./workspace. More in README.md ("Getting started").
"""


def main(argv: list[str]) -> int:
    if not argv:
        print(USAGE)
        return 0
    if argv[0] == "--rebuild":
        if ENV.exists():
            say(f"deleting {ENV.name}/ as asked")
            wipe()
        ensure()
        report_external(full=True)
        return 0
    built = ensure()
    if argv[0] == "--check":
        return 0 if report_external(full=True) else 1
    report_external(full=built or argv[0] == "--test")
    if argv[0] == "--test":
        return run([str(env_python()), "-m", "pytest", *argv[1:]], PKG)
    return run([str(env_script("rhythmock")), *argv], None)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
