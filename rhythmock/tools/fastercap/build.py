"""Build FasterCap, the 3D field solver rhythmock can take capacitance from.

    pixi run build-fastercap          (in the project's top folder)

FasterCap (https://github.com/iic-jku/FasterCap, LGPL-2.1) has no ready-made package.
This downloads its source at a fixed version and builds it with the compiler and
libraries of the pixi environment `fastercap-build` (pixi.toml in the top folder);
nothing is installed on the computer itself. Everything it makes is in `.pixi/fastercap`
in the project; the program is `.pixi/fastercap/build/FasterCap`, where
rhythmock.fastercap.program() finds it.

The project folder's path must not have a space in it: the compiler pixi installs cannot
work from such a folder. The build then stops before it downloads anything.

Two steps, one file: run plainly, it checks the folder and calls itself (`--inside`) with
the build tools' environment.
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
FOLDER = PROJECT / ".pixi" / "fastercap"
ENVIRONMENT = "fastercap-build"

# The version built: FasterCap 6.4.0 and the two libraries it is built with, by commit.
SOURCES = {
    "FasterCap": "171f2462fc33b1e67e8d02227c7d141fe95ee3ee",        # tag v6.4.0
    "LinAlgebra": "4da8bf29cb004239ba8152bd6afd4b1f7e8a2821",
    "Geometry": "426c1970ab71a4a1cf75bc15ff55d28b6281dde6",
}
ORIGIN = "https://github.com/iic-jku/{name}.git"


def main():
    args = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    args.add_argument("--inside", action="store_true", help="(used by this script) build, with the tools at hand")
    if args.parse_args().inside:
        build(FOLDER)
    else:
        check_and_build()


# ------------------------------------------------------------- outside: the check
def check_and_build():
    reason = why_not_here(PROJECT, sys.platform)
    if reason:
        sys.exit(reason)
    FOLDER.mkdir(parents=True, exist_ok=True)
    print(f"Building FasterCap in {FOLDER}\n(the build tools are downloaded first: about 1.5 GB)", flush=True)
    done = subprocess.run([pixi(), "run", "--manifest-path", str(PROJECT / "pixi.toml"), "--environment", ENVIRONMENT,
                           "--locked", "python", str(HERE / "build.py"), "--inside"])
    if done.returncode:
        sys.exit(done.returncode)
    print(f"\nFasterCap is built: {FOLDER / 'build' / 'FasterCap'}")


def why_not_here(project: Path, platform: str) -> str | None:
    """Why FasterCap cannot be built in this project folder on this kind of computer
    (the text to stop with), or None if it can."""
    if any(c.isspace() for c in str(project)):
        line = "=" * 78
        return (f"\n{line}\n"
                "STOP: FasterCap cannot be built here.\n\n"
                "The project folder's path has a space in it:\n\n"
                f"    {project}\n\n"
                "The compiler that pixi installs fails from any such folder (its error is\n"
                "\"cc1: error: too many filenames given\"); a link to the folder does not help.\n\n"
                "What to do: rename the folder(s) so that the whole path has no space (for\n"
                "example \"my-projects\" in place of \"my projects\"), then in the renamed project:\n\n"
                "    pixi clean                (pixi's environments cannot be moved; this removes them)\n"
                "    pixi run build-fastercap  (installs them again and builds)\n\n"
                "Nothing was downloaded or changed. Everything else in rhythmock works in a\n"
                "folder with spaces; only this build does not.\n"
                f"{line}\n")
    if not platform.startswith("linux"):
        return ("Building FasterCap here is set up for Linux only so far. Its README says what a Mac or "
                "Windows build needs: https://github.com/iic-jku/FasterCap")
    return None


def pixi() -> str:
    found = os.environ.get("PIXI_EXE") or shutil.which("pixi")
    if not found:
        sys.exit("pixi was not found; run this through `pixi run build-fastercap`.")
    return found


# ------------------------------------------------------------- inside: the build
def build(folder: Path):
    sources = folder / "src"
    sources.mkdir(exist_ok=True)
    for name, commit in SOURCES.items():
        fetch(sources / name, ORIGIN.format(name=name), commit)
    out = folder / "build"
    prefix = sys.prefix                                   # the build tools' environment
    run(["cmake", "-S", str(sources / "FasterCap"), "-B", str(out), "-G", "Ninja",
         "-DCMAKE_BUILD_TYPE=Release", "-DFASTFIELDSOLVERS_HEADLESS=ON",      # no window: command line only
         f"-DCMAKE_PREFIX_PATH={prefix}", f"-DwxWidgets_CONFIG_EXECUTABLE={prefix}/bin/wx-config"])
    run(["cmake", "--build", str(out)])
    program = out / "FasterCap"
    version = subprocess.run([str(program), "-bv"], capture_output=True, text=True).stdout.strip().splitlines()
    if not version or "FasterCap version" not in version[0]:
        sys.exit(f"{program} was built but does not start: {version}")
    print(version[0])


def fetch(where: Path, origin: str, commit: str):
    """The source at exactly this commit (downloaded once)."""
    if not (where / ".git").exists():
        run(["git", "clone", "--quiet", origin, str(where)])
    if git(where, "rev-parse", "HEAD") != commit:
        run(["git", "-C", str(where), "fetch", "--quiet", "origin"])
        run(["git", "-C", str(where), "checkout", "--quiet", "--detach", commit])
    if git(where, "rev-parse", "HEAD") != commit:
        sys.exit(f"{where} is not at {commit}")
    print(f"{where.name} at {commit[:8]}", flush=True)


def git(where: Path, *args: str) -> str:
    return subprocess.run(["git", "-C", str(where), *args], capture_output=True, text=True).stdout.strip()


def run(cmd: list[str]):
    print("$ " + " ".join(cmd), flush=True)
    if subprocess.run(cmd).returncode:
        sys.exit(f"failed: {' '.join(cmd)}")


if __name__ == "__main__":
    main()
