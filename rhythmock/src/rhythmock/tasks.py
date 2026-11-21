"""Graded layout tasks for agent experiments.

A task file (tasks/*.json) describes a starting point: a schematic (from
Verilog or built from primitive operations), optional preparation steps
(e.g. cells already placed), region constraints, and the text handed to the
agent.  `setup` creates the design in a workspace; the agent then works
through the MCP server; `Session.score` reads the outcome.

    rhythmock task list
    rhythmock --workspace ws task setup tasks/t3_route_counter_obstacles.json
    rhythmock-mcp --workspace ws --no-auto --freeze-constraints        # give TASK.md to the agent
    rhythmock --workspace ws score t3_route_counter_obstacles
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
    S._save(design)
    # the starting point, as a saved version: the owner can always return to it, and the
    # setup steps are the owner's, so the agent cannot undo them
    S.design_save(design, "task start")
    s = S.sch(design)
    text = (f"# Task: {task.get('title', task['name'])}\n\nDesign name: `{design}`\n\n{task['goal']}\n\n"
            + RULES.format(design=design, lvs_level="transistor" if s.devices else "cell"))
    out = S._dir(design) / "TASK.md"
    out.write_text(text, encoding="utf-8")
    flags = " ".join(task.get("server_flags", []))
    return {"design": design, "task": task["name"], "prompt_file": str(out),
            "server_command": f"rhythmock-mcp --workspace {S.ws} {flags}".strip(),
            "status": {k: v for k, v in S.design_status(design).items() if k in ("done", "unplaced_instances", "n_objects")},
            "constraints": len(S.lay(design).constraints)}


# ------------------------------------------------------------------------------------------------
# An agent run without a native MCP client: directory, wrapper, prompt (how the runs of 2026-11-15 were made)

_PROMPT = """You are helping to test a piece of software: a mock chip-layout environment (a stand-in for Cadence Virtuoso) that an AI agent operates through tools. Your job is to do one layout task with those tools and then report honestly where the software (tool descriptions, error messages, tool results) was confusing, misleading or broken. The software is what is being tested, not you.

Working directory: {dir}  (cd there first; stay there)

Files there:
- TASK.md : the task. Read it first.
- vm      : a small script, the ONLY way you may reach the layout environment:
    {vm} tools                 -> usage notes of the environment and the list of tools with their parameters
    {vm} tools NAME            -> full description and parameters of one tool
    {vm} call NAME '{{"json": "arguments"}}'     -> call a tool (arguments may also be @file.json)
  Exit status 1 with a message on stderr means the tool reported an error.

Rules:
1. Use only `{vm}` to learn about and operate the environment. Do NOT read, list or search any files outside {dir} (no source code, no documentation, no workspace files), and do not run the `rhythmock` command directly. The point is to find out whether the tools explain themselves well enough.
2. You may use the shell or python for arithmetic and for writing JSON argument files in the working directory.
3. Budget: at most about {calls} `{vm} call` invocations. If you are not finished by then, stop and report. Read the usage notes first, look up the rules of the layers you use (pdk_rules with a layer), plan coordinates before drawing, draw several shapes per call, and use the DRC / LVS / constraint answers to correct.
4. The task is finished when `{vm} call design_status '{{"design": "{design}"}}'` reports "done": true.

When you stop, reply with a report in exactly this form (plain text, concise):

RESULT: done=true/false, number of {vm} call invocations used (approximate is fine)
WHAT I DID: 3-10 lines, the approach and the final geometry you drew
PROBLEMS WITH THE SOFTWARE: a numbered list. For each item: the tool, what you sent (briefly), what came back (quote the relevant part of the message), why it was confusing/misleading/wrong, and what would have helped. Include things you had to guess, information you looked for and could not find, results that were too long or too terse, error messages that did not say how to fix the problem, and anything that looked like a bug. If something worked notably well, one line on that at the end is welcome.
OPEN STATE: if not done, what is still failing (paste the relevant part of design_status and of the last run_drc / run_lvs / constraint_list answer).
"""

_RUN = """# Agent run: {task}

Prepared by `rhythmock task prepare-run`. Design `{design}` in workspace `{ws}`.
This reproduces how the runs recorded in HANDOFF.md ("Agent runs") were made:
the agent gets only TASK.md and the `vm` wrapper, i.e. the server's usage notes,
the tool descriptions and the tool answers.

1. Start the server (leave it running; `--no-auto` hides the automatic placer and
   router so that the agent has to do the layout itself):

       {server}

2. Start the agent with the text of `PROMPT.md` as its instructions. Use a
   standard model at moderate effort; the point is to test the software.
   An agent with native MCP support can be attached to the same server instead
   (`claude mcp add --transport http rhythmock {url}`); then give it TASK.md only.
3. When it stops, check the result yourself. An agent's "done" is only as good
   as the checks behind it:

       rhythmock --pdk {pdk} --workspace {ws} score {design}
       rhythmock --pdk {pdk} --workspace {ws} render {design}      # then LOOK at the picture

4. Read the agent's "PROBLEMS WITH THE SOFTWARE". For every point decide whether
   the software misled it. If so: fix the tool text or the code, add a test to
   `tests/test_agent_feedback.py`, and record the run (model, calls, outcome,
   fixes) in HANDOFF.md under "Agent runs". Keep `{ws}/activity.jsonl` and the
   layout under `examples/agent_runs/` if the run taught something.
   Larger tasks (t2 to t4) need far more calls than t1/t5: raise --calls
   (try 150 to 300) and expect the run to cost accordingly.
"""


def prepare_run(S: Session, ref: str, out_dir: str | Path, design: str | None = None, port: int = 8765,
                calls: int = 60) -> dict:
    """Set the task up and write TASK.md, the `vm` wrapper, PROMPT.md and RUN.md into `out_dir`."""
    import os
    import stat
    res = setup(S, ref, design)
    design = res["design"]
    out = Path(out_dir).resolve()
    out.mkdir(parents=True, exist_ok=True)
    url = f"http://127.0.0.1:{port}/mcp"
    (out / "TASK.md").write_text((S._dir(design) / "TASK.md").read_text(encoding="utf-8"), encoding="utf-8")
    windows = os.name == "nt"
    if windows:
        (out / "vm.cmd").write_text(
            "@echo off\r\nrem The only way to reach the layout environment in this experiment.\r\n"
            'if not "%1"=="tools" if not "%1"=="call" (echo usage: vm tools [NAME] ^| vm call NAME JSON 1>&2 & exit /b 2)\r\n'
            f"set RHYTHMOCK_URL={url}\r\nrhythmock %*\r\n", encoding="utf-8")
    else:
        w = out / "vm"
        w.write_text("#!/bin/sh\n# The only way to reach the layout environment in this experiment.\n"
                     'case "$1" in tools|call) ;; *) echo "usage: ./vm tools [NAME] | ./vm call NAME \'JSON\'" >&2; exit 2;; esac\n'
                     f'RHYTHMOCK_URL={url} exec rhythmock "$@"\n', encoding="utf-8")
        w.chmod(w.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    vm = "vm" if windows else "./vm"
    server = (f"rhythmock-mcp --pdk {S.pdk.dir} --workspace {S.ws} --no-auto --freeze-constraints "
              f"--transport streamable-http --port {port}")
    (out / "PROMPT.md").write_text(_PROMPT.format(dir=out, vm=vm, calls=calls, design=design), encoding="utf-8")
    (out / "RUN.md").write_text(_RUN.format(task=res.get("task", ref), design=design, ws=S.ws, server=server, url=url,
                                            pdk=S.pdk.dir), encoding="utf-8")
    return {"design": design, "dir": str(out), "files": sorted(p.name for p in out.iterdir()),
            "start_server": server, "then": f"give the agent the text of {out / 'PROMPT.md'}; steps are in RUN.md"}
