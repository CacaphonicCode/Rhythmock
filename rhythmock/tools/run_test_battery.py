"""Run AI agents on the Verilog test battery (rhythmock/test-battery/cases) and grade every run.

    pixi run test-battery --cases 1 --models sonnet --dry-run      # what would run; nothing is started
    pixi run test-battery --cases 1 2 --models sonnet,opus --effort low,high --helpers both
    pixi run test-battery --cases 1 --use "Claude Code: sonnet, opus @ low, high" --use "Codex: gpt-5.5 @ medium"
    pixi run test-battery --resume USER-DATA/test-battery/<folder>      # carry on after a stop
    pixi run test-battery --pause <folder name>     # pause: running runs stop and are kept as paused
    pixi run test-battery --pause                   # the same for the queue (start it again to carry on)

Every combination of case x agent program x model x effort x helpers on/off is one unattended
agent run (`rhythmock agent prompt`) in a workspace of its own, then graded by rhythmock against
the case's design.v (verify_against_verilog). Results: USER-DATA/test-battery/<time>-<name>/
RESULTS.md (a table over all runs, and what the columns mean) and runs/<run>/SUMMARY.md.
Runs one at a time. Every run uses the agent program's allowance (tokens, money).
The same can be started from the web page (AI agents tab, "Test battery").
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parents[1]


def main(argv=None) -> int:
    from rhythmock import testbattery as B
    from rhythmock.userdata import user_data
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0], epilog="Categories: " + ", ".join(B.CATEGORIES))
    ap.add_argument("--cases", nargs="*", help="categories (2-simple, 2, simple), names or patterns; default: all")
    ap.add_argument("--models", default="", help="comma-separated, e.g. sonnet,opus; default: the program's own")
    ap.add_argument("--effort", default="", help="comma-separated effort levels, e.g. low,high; default: the program's own")
    ap.add_argument("--helpers", choices=["on", "off", "both"], default="both",
                    help="the automatic place-and-route tools: offered, not offered, or both (default)")
    ap.add_argument("--use", action="append", default=[], metavar='"PROGRAM: MODELS @ EFFORTS"',
                    help='an agent program and what to try with it, e.g. "Claude Code: sonnet, opus @ low, high", '
                         '"Codex @ high" or "Antigravity"; give --use once per program. Instead of -a, --models, --effort')
    ap.add_argument("-a", "--assistant", help="one agent program, by its name in the agent list (default: the first that is ready)")
    ap.add_argument("--assistants", help="the assistants.toml to use (default: USER-DATA/agents/assistants.toml)")
    ap.add_argument("--minutes", type=float, default=30, help="time limit per run (default 30)")
    ap.add_argument("--parallel", type=int, help="how many runs at the same time (default: what suits this computer, one per three cores and "
                    "1.5 GB of free memory, 1 to 8; most of a run is waiting for the AI model). Programs that reach "
                    "rhythmock only at the fixed address (Antigravity, and programs not yet verified) run one at a time")
    ap.add_argument("--max-tokens", type=int, help="token limit per run (as the program reports them)")
    ap.add_argument("--max-calls", type=int, help="design-tool call limit per run")
    ap.add_argument("--spice-vectors", type=int, default=24, help="steps of the SPICE second opinion when grading (0: skip)")
    ap.add_argument("--name", default="battery", help="a word for the results folder")
    ap.add_argument("--resume", help="a results folder of an earlier battery: run what it has not finished")
    ap.add_argument("--pdk", help="kit (default: freepdk45, the one the cases are checked on)")
    ap.add_argument("--folder", help="the results folder (default: USER-DATA/test-battery/<time>-<name>)")
    ap.add_argument("--dry-run", action="store_true", help="list the runs and stop")
    ap.add_argument("--queue-add", action="store_true",
                    help="do not run it now: put it at the end of the queue (run the queue with --queue)")
    ap.add_argument("--queue", action="store_true",
                    help="run the queued test batteries one after another, first in the queue first (a usage "
                         "limit holds it until the limit resets)")
    ap.add_argument("--queue-list", action="store_true", help="show the queue")
    ap.add_argument("--no-wait", action="store_true",
                    help="at a usage limit, stop (carry on later with --resume) instead of waiting until it resets")
    ap.add_argument("--render", metavar="FOLDER", help="a results folder of an earlier battery: bring its pages up to "
                                                       "date (pictures of the designs, the schematic of what each case "
                                                       "asks for, each run's price); the grades are not touched")
    ap.add_argument("--pause", nargs="?", const="", metavar="NAME",
                    help="pause a running test battery (its folder name): the runs in progress stop now and are kept "
                         "as paused, nothing new starts; without a name, the queue. Carrying on (--resume, --queue, "
                         "the page) continues each paused run in its agent's own conversation where the program can "
                         "(agent verify checks it), else starts it over. (Ctrl+C stops instead: those runs start over.)")
    a = ap.parse_args(argv)
    if a.pause is not None:
        try:
            r = B.queue_pause() if not a.pause else B.pause(Path(a.pause).name)
        except B.CaseError as e:
            sys.exit(str(e))
        print(("Pausing: " + r["how"] + ".") if r.get("pausing") else f"Nothing to pause: {r['why']}.")
        return 0
    if a.render:
        B.render_battery(Path(a.render).resolve())
        return 0
    if a.queue_list:
        v = B.queue_view()
        print(f"The queue ({'running' if v['running'] else 'not running'}; its log: {v['log']}):")
        for i, b in enumerate(v["batteries"], 1):
            print(f"  {i}. {b['name']}: {b['done']} of {b['runs']} run(s) done, {b['state']}")
        return 0
    if a.queue:
        marker = B.results_root() / "queue-process"
        marker.mkdir(parents=True, exist_ok=True)
        import json as _j
        import os as _os
        (marker / "process.json").write_text(_j.dumps({"pid": _os.getpid(), "started": time.time()}))
        return B.run_queue()

    if a.resume:
        folder = Path(a.resume).resolve()
        combos, saved = B.saved_plan(folder)
        a.assistant, a.minutes, a.max_tokens = saved["assistant"], saved["minutes"], saved["max_tokens"]
        a.max_calls, a.spice_vectors, a.pdk = saved["max_calls"], saved["spice_vectors"], saved.get("pdk")
        a.assistants = a.assistants or saved.get("assistants")
        a.parallel = a.parallel or saved.get("parallel")
    else:
        try:
            chosen = B.cases(a.cases or None)
            uses = [B.parse_use(u) for u in a.use]
        except B.CaseError as e:
            sys.exit(str(e))
        if uses and (a.assistant or a.models or a.effort):
            sys.exit("give either --use (one per program) or -a / --models / --effort, not both")
        helpers = {"on": [True], "off": [False], "both": [True, False]}[a.helpers]
        combos = (B.plan(chosen, uses, helpers) if uses else
                  B.combinations(chosen, _list(a.models), _list(a.effort), helpers, assistant=a.assistant))
        folder = Path(a.folder).resolve() if a.folder else \
            user_data() / "test-battery" / f"{time.strftime('%Y%m%d-%H%M')}-{a.name}"
    print(f"{len(combos)} run(s), at most {a.minutes:g} min each, {a.parallel or B.default_parallel()} at the same time:")
    for c in combos:
        print("  " + c["key"])
    if a.dry_run:
        return 0
    problems = B.check_programs(combos, a.assistants)
    if problems:
        sys.exit("Not started:\n  " + "\n  ".join(problems))
    if a.queue_add:
        if folder.exists() and not a.resume:
            k = 2
            while (folder.parent / f"{folder.name}-{k}").exists():
                k += 1
            folder = folder.parent / f"{folder.name}-{k}"
        B.prepare(folder, combos, assistant=a.assistant, assistants_path=a.assistants, minutes=a.minutes,
                  max_tokens=a.max_tokens, max_calls=a.max_calls, spice_vectors=a.spice_vectors, pdk=a.pdk,
                  parallel=a.parallel or B.default_parallel())
        names = B.queue_add(folder)
        print(f"\nQueued as number {names.index(folder.name) + 1} of {len(names)}: {folder.name}. "
              f"Run the queue: pixi run test-battery --queue")
        return 0
    print(f"\nResults: {folder}/RESULTS.md (written at the end; each run's SUMMARY.md as it finishes)")
    try:
        done = B.run_battery(folder, combos, assistant=a.assistant, assistants_path=a.assistants, minutes=a.minutes,
                             max_tokens=a.max_tokens, max_calls=a.max_calls, spice_vectors=a.spice_vectors, pdk=a.pdk,
                             parallel=a.parallel or B.default_parallel(), wait_for_limits=not a.no_wait)
    except KeyboardInterrupt:
        finished = sum((folder / "runs" / c["key"] / "result.json").exists() for c in combos)
        print(f"\nStopped: {finished} of {len(combos)} run(s) finished. "
              f"Carry on later: pixi run test-battery --resume \"{folder}\"\n" + B.where_text(folder))
        return 130
    print(f"\n{done['runs']} run(s) graded.\n" + B.where_text(folder))
    return 0


def _list(text: str) -> list[str | None]:
    items = [x.strip() for x in (text or "").split(",") if x.strip()]
    return [None if x == "default" else x for x in items] or [None]


if __name__ == "__main__":
    sys.exit(main())
