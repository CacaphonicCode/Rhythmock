"""Graded layout tasks for agent experiments.

A task file (tasks/*.json) describes a starting point: a schematic (from
Verilog or built from primitive operations), optional preparation steps
(e.g. cells already placed), region constraints, and the text handed to the
agent.  `setup` creates the design in a workspace; the agent then works
through the MCP server; `Session.score` reads the outcome.

    virtmock task list
    virtmock --workspace ws task setup tasks/t3_route_counter_obstacles.json
    virtmock-mcp --workspace ws --no-auto --freeze-constraints        # give TASK.md to the agent
    virtmock --workspace ws score t3_route_counter_obstacles
"""
from __future__ import annotations

import json
from pathlib import Path

from .api import ApiError, Session

RULES = """\
## How the work is judged

`design_status("{design}")` must report `"done": true`. That means:

* DRC clean: no violation of the tech-file rules or of the rule deck, nothing off the manufacturing grid;
* no geometry inside a keep-out region and no change inside a locked region (`constraint_list`);
* LVS match ({lvs_level} level): every net connected, no shorts, a label for every port and for the supply nets.

Start with `pdk_info`, `pdk_rules` and `schematic_get`. Coordinates are microns.
"""


def task_dir() -> Path:
    here = Path(__file__).resolve()
    for base in (Path.cwd(), *here.parents):
        if (base / "tasks").is_dir() and any((base / "tasks").glob("*.json")):
            return base / "tasks"
    raise ApiError("no tasks/ directory found; run from the repository or give the path of a task file")


def list_tasks() -> list[dict]:
    out = []
    for f in sorted(task_dir().glob("*.json")):
        t = json.loads(f.read_text(encoding="utf-8"))
        out.append({"name": t["name"], "level": t.get("level"), "title": t.get("title", ""), "file": str(f)})
    return out


def load_task(ref: str) -> tuple[dict, Path]:
    p = Path(ref)
    if not p.exists():
        p = task_dir() / (ref if ref.endswith(".json") else ref + ".json")
    if not p.exists():
        raise ApiError(f"task '{ref}' not found; available: {[t['name'] for t in list_tasks()]}")
    return json.loads(p.read_text(encoding="utf-8")), p.resolve()


def setup(S: Session, ref: str, design: str | None = None) -> dict:
    task, path = load_task(ref)
    design = design or task["name"]
    root = path.parent.parent
    sch = task["schematic"]
    if "verilog" in sch:
        S.synthesize(design, sch["top"], verilog_path=str((root / sch["verilog"]).resolve()))
    elif "netlist" in sch:
        S.schematic_import(design, str((root / sch["netlist"]).resolve()), top=sch.get("top"))
    else:
        S.schematic_new(design)
        S._adopt_schematic(design, S.sch(design), True)          # fresh layout as well
        for op in sch["ops"]:
            S.schematic_edit(design, **op)
    lay = S.lay(design)
    lay.constraints_frozen = False
    for c in task.get("constraints", []):
        S.constraint_add(design, c.get("kind", "keepout"), c["bbox"], c.get("layers", "all"),
                         c.get("mode", "notify"), c.get("note", ""))
    allow, S.allow_auto = S.allow_auto, True
    try:
        for method, kwargs in task.get("prepare", []):
            getattr(S, method)(design, **kwargs)
    finally:
        S.allow_auto = allow
    lay = S.lay(design)
    lay.constraints_frozen = True                                # the agent cannot edit the obstacles
    lay._undo.clear()
    S._save(design)
    s = S.sch(design)
    text = (f"# Task: {task.get('title', task['name'])}\n\nDesign name: `{design}`\n\n{task['goal']}\n\n"
            + RULES.format(design=design, lvs_level="transistor" if s.devices else "cell"))
    out = S._dir(design) / "TASK.md"
    out.write_text(text, encoding="utf-8")
    flags = " ".join(task.get("server_flags", []))
    return {"design": design, "task": task["name"], "prompt_file": str(out),
            "server_command": f"virtmock-mcp --workspace {S.ws} {flags}".strip(),
            "status": {k: v for k, v in S.design_status(design).items() if k in ("done", "unplaced_instances", "n_objects")},
            "constraints": len(S.lay(design).constraints)}
