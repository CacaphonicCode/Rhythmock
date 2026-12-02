"""What the scripts that build an optional program from its source have in common
(tools/fastercap/build.py, tools/magic/build.py).

Each of them has two steps in one file: run plainly, it checks the project folder and
calls itself (`--inside`) with the build tools of its own pixi environment.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path


def why_not_here(project: Path, platform: str, what: str, task: str) -> str | None:
    """Why `what` cannot be built in this project folder on this kind of computer (the
    text to stop with), or None if it can. `task` is the pixi task that builds it."""
    if any(c.isspace() for c in str(project)):
        line = "=" * 78
        return (f"\n{line}\n"
                f"STOP: {what} cannot be built here.\n\n"
                "The project folder's path has a space in it:\n\n"
                f"    {project}\n\n"
                "The compiler that pixi installs fails from any such folder (its error is\n"
                "\"cc1: error: too many filenames given\"); a link to the folder does not help.\n\n"
                "What to do: rename the folder(s) so that the whole path has no space (for\n"
                "example \"my-projects\" in place of \"my projects\"), then in the renamed project:\n\n"
                "    pixi clean                (pixi's environments cannot be moved; this removes them)\n"
                f"    pixi run {task}  (installs them again and builds)\n\n"
                "Nothing was downloaded or changed. Everything else in rhythmock works in a\n"
                "folder with spaces; only the builds from source do not.\n"
                f"{line}\n")
    if not platform.startswith("linux"):
        return f"Building {what} here is set up for Linux only so far."
    return None


def check_and_build(project: Path, script: Path, folder: Path, environment: str, what: str, task: str, tools: str):
    """The outside step: stop where it cannot work, else run `script --inside` with the
    build tools' environment."""
    reason = why_not_here(project, sys.platform, what, task)
    if reason:
        sys.exit(reason)
    folder.mkdir(parents=True, exist_ok=True)
    print(f"Building {what} in {folder}\n(the build tools are downloaded first: {tools})", flush=True)
    done = subprocess.run([pixi(), "run", "--manifest-path", str(project / "pixi.toml"), "--environment", environment,
                           "--locked", "python", str(script), "--inside"])
    if done.returncode:
        sys.exit(done.returncode)


def start_afresh_if_moved(folder: Path, *made: Path) -> bool:
    """A build set up in another place (the project was moved) is started afresh: build
    tools remember their folder (CMake refuses to work in a moved build folder, and the
    built programs name the place they were installed in). `made`: what the build makes,
    removed then; the downloaded sources are kept. A build from before this record
    existed counts as made elsewhere. True if something was removed."""
    stamp = folder / "built-in.txt"
    if stamp.is_file() and stamp.read_text().strip() == str(folder.resolve()):
        return False
    gone = [p for p in made if p.exists()]
    for p in gone:
        shutil.rmtree(p) if p.is_dir() else p.unlink()
    if gone:
        print(f"(built in another place before: starting {', '.join(p.name for p in gone)} afresh)", flush=True)
    return bool(gone)


def mark_built(folder: Path):
    """Record where this build was made (see start_afresh_if_moved)."""
    (folder / "built-in.txt").write_text(str(folder.resolve()) + "\n")


def pixi() -> str:
    found = os.environ.get("PIXI_EXE") or shutil.which("pixi")
    if not found:
        sys.exit("pixi was not found; run this through `pixi run <the build task>`.")
    return found


def fetch(where: Path, origin: str, commit: str, *, whole_history: bool = True) -> bool:
    """The source at exactly this commit (downloaded once). Without `whole_history` only
    that commit is downloaded. True if the folder's content changed."""
    if not (where / ".git").exists():
        if whole_history:
            run(["git", "clone", "--quiet", origin, str(where)])
        else:
            where.mkdir(parents=True, exist_ok=True)
            run(["git", "-C", str(where), "init", "--quiet"])
            run(["git", "-C", str(where), "remote", "add", "origin", origin])
    changed = git(where, "rev-parse", "HEAD") != commit
    if changed:
        run(["git", "-C", str(where), "fetch", "--quiet", *([] if whole_history else ["--depth", "1"]), "origin",
             *([] if whole_history else [commit])])
        run(["git", "-C", str(where), "checkout", "--quiet", "--detach", commit])
    if git(where, "rev-parse", "HEAD") != commit:
        sys.exit(f"{where} is not at {commit}")
    print(f"{where.name} at {commit[:8]}", flush=True)
    return changed


def git(where: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True).stdout.strip()


def run(cmd: list[str], **more):
    print("$ " + " ".join(cmd), flush=True)
    if subprocess.run(cmd, **more).returncode:
        sys.exit(f"failed: {' '.join(cmd)}")
