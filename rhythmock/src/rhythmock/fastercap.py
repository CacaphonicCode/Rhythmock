"""FasterCap, the optional 3D field solver (https://github.com/iic-jku/FasterCap,
LGPL-2.1): a separate program, built on request by `pixi run build-fastercap`
(tools/fastercap/build.py) into `.pixi/fastercap` of the project.

It computes the capacitance between conductors from their surfaces alone: each
conductor is given as flat panels (rectangles or triangles in space), all in one
insulator. `solve()` writes its input files, runs it and reads the result.

How exact it is: it refines its mesh until the result moves by less than the
tolerance from one refinement to the next. That is not the error: the result comes
from below, and on shapes with a known answer (a cube, a square plate:
tests/test_fastercap.py) it is 3 to 6 % low at tolerance 0.05, 1 to 3 % low at 0.01,
under 1 % at 0.002, each step costing several times the time of the one before.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

HOW_TO_GET = "pixi run build-fastercap   (once, in the project's top folder; Linux, a few minutes)"

Point = tuple[float, float, float]
Panel = tuple[Point, ...]            # 3 or 4 corners, in one plane


class FasterCapError(Exception):
    pass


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
            from . import builds                # rebuilt once by itself if it no longer starts
            return str(built) if builds.usable("FasterCap", built, _starts, "build-fastercap", Path(project)) else None
    return shutil.which("FasterCap")


def _starts(program: Path, env=None) -> bool:
    from .builds import quiet
    return "FasterCap version" in (quiet([str(program), "-bv"], env) or "")


class Solution:
    """The solved capacitances, in farad."""

    def __init__(self, names: list[str], matrix: list[list[float]]):
        self.names = names
        self._at = {n: k for k, n in enumerate(names)}
        self._matrix = matrix

    def between(self, a: str, b: str) -> float:
        """The capacitance between two conductors (0 for one that is not in the model)."""
        if a not in self._at or b not in self._at or a == b:
            return 0.0
        i, j = self._at[a], self._at[b]
        return -(self._matrix[i][j] + self._matrix[j][i]) / 2        # the solver's two values differ in the last digits

    def alone(self, a: str) -> float:
        """A conductor's whole capacitance with all the others held at 0 V."""
        return self._matrix[self._at[a]][self._at[a]]


def solve(conductors: dict[str, list[Panel]], *, unit_m: float, permittivity: float = 1.0,
          tolerance: float = 0.01, folder: Path | None = None, timeout_s: float = 1800) -> Solution:
    """Run FasterCap on conductors given as panels (coordinates in units of `unit_m`
    metres) in an insulator of the given relative permittivity. `folder` keeps the
    input files and the solver's output (`fastercap_output.txt`); without it they
    are temporary."""
    exe = program()
    if exe is None:
        raise FasterCapError(f"FasterCap is not built here. To build it: {HOW_TO_GET}")
    names = [n for n, panels in conductors.items() if panels]
    if not names:
        return Solution([], [])
    with tempfile.TemporaryDirectory() as temporary:
        where = Path(folder) if folder else Path(temporary)
        where.mkdir(parents=True, exist_ok=True)
        _write_input(where, [conductors[n] for n in names], permittivity)
        try:
            run = subprocess.run([exe, "model.lst", "-b", f"-a{tolerance:g}"], cwd=where,
                                 capture_output=True, text=True, timeout=timeout_s)
        except subprocess.TimeoutExpired:
            raise FasterCapError(f"FasterCap did not finish within {timeout_s:g} s "
                                 f"({sum(len(conductors[n]) for n in names)} panels, {len(names)} conductors)") from None
        (where / "fastercap_output.txt").write_text(run.stdout + run.stderr)
        matrix = _read_matrix(run.stdout, len(names))
        if matrix is None:
            raise FasterCapError("FasterCap gave no result: " + (run.stdout + run.stderr).strip()[-600:])
    return Solution(names, [[v * unit_m for v in row] for row in matrix])


def _write_input(where: Path, conductors: list[list[Panel]], permittivity: float):
    """One file of panels per conductor and the list that names them (FasterCap's
    "generic" format: Q = four corners, T = three)."""
    listed = ["* written by rhythmock"]
    for k, panels in enumerate(conductors):
        lines = [f"0 conductor {k}"]
        for panel in panels:
            if len(panel) not in (3, 4):
                raise FasterCapError(f"a panel has {len(panel)} corners; FasterCap takes 3 or 4")
            lines.append(("Q" if len(panel) == 4 else "T") + f" c{k} "
                         + " ".join(f"{v:.9g}" for corner in panel for v in corner))
        (where / f"c{k}.txt").write_text("\n".join(lines) + "\n")
        listed.append(f"C c{k}.txt {permittivity:g} 0 0 0")
    (where / "model.lst").write_text("\n".join(listed) + "\n")


def _read_matrix(output: str, n: int) -> list[list[float]] | None:
    """The last capacitance matrix FasterCap printed (the finest mesh): rows
    "g<number>_<name>  value value ...", in the order the conductors were listed."""
    at = output.rfind("Capacitance matrix is:")
    if at < 0:
        return None
    rows = [line.split() for line in output[at:].splitlines()[1:] if re.match(r"g\d+_", line)][:n]
    if len(rows) != n or [int(re.match(r"g(\d+)_", r[0]).group(1)) for r in rows] != list(range(1, n + 1)):
        return None
    try:
        matrix = [[float(v) for v in r[1:]] for r in rows]
    except ValueError:
        return None
    return matrix if all(len(r) == n for r in matrix) else None
