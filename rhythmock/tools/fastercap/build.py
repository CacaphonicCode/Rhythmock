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
the build tools' environment (the steps shared with the other builds: tools/build_from_source.py).
"""
from __future__ import annotations

import argparse
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[2]
FOLDER = PROJECT / ".pixi" / "fastercap"
ENVIRONMENT = "fastercap-build"
TASK = "build-fastercap"

sys.path.insert(0, str(HERE.parent))
import build_from_source as common  # noqa: E402  (tools/build_from_source.py)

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
    common.check_and_build(PROJECT, HERE / "build.py", FOLDER, ENVIRONMENT, "FasterCap", TASK, "about 1.5 GB")
    print(f"\nFasterCap is built: {FOLDER / 'build' / 'FasterCap'}")


def why_not_here(project: Path, platform: str) -> str | None:
    """Why FasterCap cannot be built in this project folder on this kind of computer
    (the text to stop with), or None if it can."""
    reason = common.why_not_here(project, platform, "FasterCap", TASK)
    if reason and "Linux only" in reason:
        reason += " Its README says what a Mac or Windows build needs: https://github.com/iic-jku/FasterCap"
    return reason


# ------------------------------------------------------------- inside: the build
def build(folder: Path):
    sources = folder / "src"
    sources.mkdir(exist_ok=True)
    for name, commit in SOURCES.items():
        fetch(sources / name, ORIGIN.format(name=name), commit)
    out = folder / "build"
    common.start_afresh_if_moved(folder, out)             # CMake will not work in a moved build folder
    prefix = sys.prefix                                   # the build tools' environment
    run(["cmake", "-S", str(sources / "FasterCap"), "-B", str(out), "-G", "Ninja",
         "-DCMAKE_BUILD_TYPE=Release", "-DFASTFIELDSOLVERS_HEADLESS=ON",      # no window: command line only
         f"-DCMAKE_PREFIX_PATH={prefix}", f"-DwxWidgets_CONFIG_EXECUTABLE={prefix}/bin/wx-config"])
    run(["cmake", "--build", str(out)])
    program = out / "FasterCap"
    version = subprocess.run([str(program), "-bv"], capture_output=True, text=True).stdout.strip().splitlines()
    if not version or "FasterCap version" not in version[0]:
        sys.exit(f"{program} was built but does not start: {version}")
    common.mark_built(folder)
    print(version[0])


fetch, run = common.fetch, common.run


if __name__ == "__main__":
    main()
