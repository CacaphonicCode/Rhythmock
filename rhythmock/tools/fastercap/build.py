"""Build FasterCap, the 3D field solver the second-opinion tests can use.

    pixi run -e extract build-fastercap          (in the project's top folder)

FasterCap (https://github.com/iic-jku/FasterCap, LGPL-2.1) has no ready-made package.
This downloads its source at a fixed version and builds it with the tools of
pixi.toml in this folder; nothing is installed on the computer itself.

Where: the build folder is `.pixi/fastercap` in the project, unless that path has a
space in it (conda's compiler cannot work from such a folder); then it is
`~/.cache/rhythmock/fastercap`. The program's place is written to
`.pixi/fastercap.path` in the project, where tests/test_second_opinion.py finds it.
Deleting the build folder removes everything this made.

Two steps, one file: run plainly, it prepares the build folder and calls itself there
(`--inside`) with the build tools' environment.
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
PATH_FILE = PROJECT / ".pixi" / "fastercap.path"

# The version built: FasterCap 6.4.0 and the two libraries it is built with, by commit.
SOURCES = {
    "FasterCap": "171f2462fc33b1e67e8d02227c7d141fe95ee3ee",        # tag v6.4.0
    "LinAlgebra": "4da8bf29cb004239ba8152bd6afd4b1f7e8a2821",
    "Geometry": "426c1970ab71a4a1cf75bc15ff55d28b6281dde6",
}
ORIGIN = "https://github.com/iic-jku/{name}.git"


def main():
    args = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    args.add_argument("--inside", metavar="FOLDER", help="(used by this script) build in FOLDER, with its tools")
    inside = args.parse_args().inside
    if inside:
        build(Path(inside))
    else:
        prepare_and_build()


# ------------------------------------------------------------ outside: the folder
def prepare_and_build():
    if not sys.platform.startswith("linux"):
        sys.exit("Building FasterCap here is set up for Linux only so far. Its README says what a Mac or "
                 "Windows build needs: https://github.com/iic-jku/FasterCap")
    folder = build_folder()
    folder.mkdir(parents=True, exist_ok=True)
    for name in ("pixi.toml", "pixi.lock", "build.py"):
        shutil.copyfile(HERE / name, folder / name)
    print(f"Building FasterCap in {folder}\n(the build tools are downloaded there first: about 1.5 GB)", flush=True)
    done = subprocess.run([pixi(), "run", "--manifest-path", str(folder / "pixi.toml"), "--locked",
                           "python", str(folder / "build.py"), "--inside", str(folder)])
    if done.returncode:
        sys.exit(done.returncode)
    program = folder / "build" / "FasterCap"
    PATH_FILE.parent.mkdir(exist_ok=True)
    PATH_FILE.write_text(str(program) + "\n")
    print(f"\nFasterCap is built: {program}\n(its place is noted in {PATH_FILE})")


def build_folder() -> Path:
    inside_project = PROJECT / ".pixi" / "fastercap"
    if " " not in str(inside_project):
        return inside_project
    cache = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache") / "rhythmock" / "fastercap"
    if " " in str(cache):
        sys.exit(f"No folder without a space in its path to build in: tried {inside_project} and {cache}.")
    return cache


def pixi() -> str:
    found = os.environ.get("PIXI_EXE") or shutil.which("pixi")
    if not found:
        sys.exit("pixi was not found; run this through `pixi run -e extract build-fastercap`.")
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
