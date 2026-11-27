"""FasterCap, the optional 3D field solver (https://github.com/iic-jku/FasterCap,
LGPL-2.1): a separate program, built on request by `pixi run build-fastercap`
(tools/fastercap/build.py) into `.pixi/fastercap` of the project."""
from __future__ import annotations

import os
import shutil
from pathlib import Path

HOW_TO_GET = "pixi run build-fastercap   (once, in the project's top folder; Linux, a few minutes)"


def program() -> str | None:
    """The FasterCap program's path, or None where it has not been built. Looked for in:
    RHYTHMOCK_FASTERCAP, the project's `.pixi/fastercap` (pixi names the project's folder
    in PIXI_PROJECT_ROOT for everything it runs), then the PATH."""
    named = os.environ.get("RHYTHMOCK_FASTERCAP")
    if named:
        return named if Path(named).is_file() else None
    project = os.environ.get("PIXI_PROJECT_ROOT")
    if project:
        built = Path(project) / ".pixi" / "fastercap" / "build" / "FasterCap"
        if built.is_file():
            return str(built)
    return shutil.which("FasterCap")
