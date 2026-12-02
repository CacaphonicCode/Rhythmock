"""Magic, the optional layout tool whose extractor rhythmock's parasitic capacitance
model follows (http://opencircuitdesign.com/magic): a separate program, built on request
by `pixi run build-magic` (tools/magic/build.py) into `.pixi/magic` of the project,
together with its technology file for GF180MCU from open_pdks.

Used to compare with (tests/test_second_opinion.py): `capacitances()` has Magic read a
GDS file, extract it and write a netlist, and returns that netlist's capacitors. Nothing
in rhythmock's own extraction runs Magic.
"""
from __future__ import annotations

import os
import re
import subprocess
import tempfile
from pathlib import Path

HOW_TO_GET = "pixi run build-magic   (once, in the project's top folder; Linux, a few minutes)"


class MagicError(Exception):
    pass


def _built() -> Path | None:
    project = os.environ.get("PIXI_PROJECT_ROOT")       # pixi names the project's folder for everything it runs
    return Path(project) / ".pixi" / "magic" if project else None


def program() -> str | None:
    """The Magic program's path, or None where it has not been built. Looked for in
    RHYTHMOCK_MAGIC, then the project's `.pixi/magic`. A Magic found elsewhere on the
    computer is not used: the technology file needs a recent one."""
    named = os.environ.get("RHYTHMOCK_MAGIC")
    if named:
        return named if Path(named).is_file() else None
    built = _built()
    if built and (built / "inst" / "bin" / "magic").is_file():
        from . import builds                    # rebuilt once by itself if it no longer starts
        exe = built / "inst" / "bin" / "magic"
        return str(exe) if builds.usable("Magic", exe, _starts, "build-magic", built.parents[1], _env(exe)) else None
    return None


def _env(exe: Path | str) -> dict:
    """The environment Magic runs with: CAD_ROOT names the folder of this build's own
    files, so that a build that was moved with the project still finds them (its
    launcher script has the folder it was built in written into it)."""
    lib = Path(exe).resolve().parents[1] / "lib"
    return {**os.environ, "CAD_ROOT": str(lib)}


def _starts(exe: Path, env=None) -> bool:
    from .builds import quiet
    said = quiet([str(exe), "-dnull", "-noconsole"], env, stdin="quit -noprompt\n") or ""
    return "Magic 8.3" in said and "rror" not in said


def technology(name: str) -> str | None:
    """Magic's technology file of this name (for GF180MCU here: "gf180mcuC"), or None.
    Looked for in the folder RHYTHMOCK_MAGIC_TECH, then the project's `.pixi/magic/tech`."""
    folders = [Path(f) for f in (os.environ.get("RHYTHMOCK_MAGIC_TECH"),) if f]
    if _built():
        folders.append(_built() / "tech")
    for folder in folders:
        if (folder / f"{name}.tech").is_file():
            return str(folder / f"{name}.tech")
    return None


def capacitances(gds: Path | str, cell: str, technology_file: Path | str, *, folder: Path | None = None,
                 timeout_s: float = 600) -> list[tuple[str, str, float]]:
    """Magic's parasitic capacitors of a cell of a GDS file, flattened: (node, node, fF),
    none left out however small. The nodes have Magic's names: a net's label; "SUB" for
    the substrate; "<layer>_<x>_<y>#" for what has no label ("w_..." is a well).
    `folder` keeps Magic's files (`run.tcl`, `magic_output.txt`, the .ext and .spice
    files); without it they are temporary."""
    exe = program()
    if exe is None:
        raise MagicError(f"Magic is not built here: {HOW_TO_GET}")
    with tempfile.TemporaryDirectory() as temporary:
        out = Path(folder or temporary).resolve()
        out.mkdir(parents=True, exist_ok=True)
        netlist = out / f"{cell}.spice"
        netlist.unlink(missing_ok=True)
        (out / "run.tcl").write_text("\n".join([          # the commands kpex gives Magic, for the same conventions
            "crashbackups stop", "drc off",
            f"gds read {{{Path(gds).resolve()}}}", f"load {cell}", "select top cell",
            f"flatten {cell}_flat", f"load {cell}_flat", f"cellname delete {cell} -noprompt",
            f"cellname rename {cell}_flat {cell}", "select top cell",
            f"extract path {{{out}}}", "extract do capacitance", "extract do coupling", "extract no resistance",
            "extract all",
            "ext2spice short none", "ext2spice merge none", "ext2spice cthresh 0", "ext2spice subcircuits top on",
            "ext2spice format ngspice", f"ext2spice -p {{{out}}} -o {{{netlist}}}",
            "quit -noprompt"]) + "\n")
        env = _env(exe)                         # this build's own folder, wherever the project is now
        try:
            run = subprocess.run([exe, "-dnull", "-noconsole", "-T", str(technology_file), str(out / "run.tcl")],
                                 cwd=out, env=env, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                 timeout=timeout_s)
        except subprocess.TimeoutExpired:
            raise MagicError(f"Magic did not finish in {timeout_s:.0f} s") from None
        said = run.stdout + run.stderr
        (out / "magic_output.txt").write_text(said)
        if run.returncode or not netlist.is_file():
            raise MagicError(f"Magic wrote no netlist:\n{said[-2000:]}")
        return _capacitors(netlist.read_text())


_IN_FF = {"": 1e15, "p": 1e3, "f": 1.0, "a": 1e-3}       # a value's unit letter (none: farad)


def _capacitors(netlist: str) -> list[tuple[str, str, float]]:
    """The `C<n> node node <value>` lines of Magic's netlist (it writes "0.0859f", and
    a plain "0" for one that rounds to nothing)."""
    found = []
    for line in netlist.splitlines():
        t = line.split()
        if len(t) >= 4 and re.fullmatch(r"C\d+", t[0]):
            value = re.fullmatch(r"([-+0-9.eE]+?)([pfa]?)", t[3])
            if not value:
                raise MagicError(f"a capacitor's value not understood: {line}")
            found.append((t[1], t[2], float(value.group(1)) * _IN_FF[value.group(2)]))
    return found
