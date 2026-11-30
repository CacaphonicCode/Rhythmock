"""The battery of Verilog test cases for agent experiments (rhythmock/battery/).

Each case is a folder `cases/<category>/<name>/` with
    design.v    the Verilog: the reference the result is graded against
    tb.v        a self-checking testbench (module `tb`; prints PASS or FAIL)
    case.toml   top (module), title, kind (combinational | sequential), and for a
                sequential one its clock and its reset (synchronous, active when 1)

The categories are plain labels, in order: 1-trivial, 2-simple, 3-moderate, 4-larger.
`cases(select)` picks cases by category or name, so that a part of the battery can be
run alone.
"""
from __future__ import annotations

import fnmatch
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "battery"
CATEGORIES = ("1-trivial", "2-simple", "3-moderate", "4-larger")


class CaseError(Exception):
    pass


def cases(select: list[str] | None = None, root: Path | None = None) -> list[dict]:
    """The cases, simplest category first. `select`: names, categories ("2-simple" or
    just "2" or "simple"), or patterns ("*adder*"); none = all."""
    base = (root or HERE) / "cases"
    found = []
    for folder in sorted(base.glob("*/*")):
        if folder.parent.name not in CATEGORIES or not (folder / "case.toml").is_file():
            continue
        c = tomllib.loads((folder / "case.toml").read_text(encoding="utf-8"))
        found.append({"name": folder.name, "category": folder.parent.name, "folder": folder,
                      "design": folder / "design.v", "tb": folder / "tb.v", **c})
    if not select:
        return found
    chosen = []
    for want in select:
        hits = [c for c in found if _matches(c, want)]
        if not hits:
            raise CaseError(f"no case matches {want!r}; categories: {', '.join(CATEGORIES)}; "
                            f"cases: {', '.join(c['name'] for c in found)}")
        chosen += [c for c in hits if c not in chosen]
    return sorted(chosen, key=found.index)


def _matches(c: dict, want: str) -> bool:
    cat = c["category"]
    return (fnmatch.fnmatch(c["name"], want) or want == cat or want == cat.split("-", 1)[0]
            or want == cat.split("-", 1)[1])
