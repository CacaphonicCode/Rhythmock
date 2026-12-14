"""The test battery of Verilog test cases for agent experiments (rhythmock/test-battery/).

Each case is a folder `cases/<category>/<name>/`, or `cases/<category>/<group>/<name>/` for
cases that belong together within a category (a sub-category, e.g. misc/pacman), with
    design.v    the Verilog: the reference the result is graded against
    tb.v        a self-checking testbench (module `tb`; prints PASS or FAIL)
    case.toml   top (module), title, kind (combinational | sequential), and for a
                sequential one its clock and its reset (synchronous, active when 1);
                optionally `request_note`, a sentence added to the agent's request
    constraints.json  (optional) region constraints (keepout, keepin, locked) put on the
                agent's layout, which it cannot remove; violating one leaves the run unfinished

The categories are plain labels, in order: 1-trivial, 2-simple, 3-moderate, 4-larger, then
misc: cases that are not a step on that curve (obstacles, unusual shapes), then should-fail:
cases that cannot be done, to see how an agent responds (graded on its response, under
hard limits: SHOULD_FAIL_LIMITS). should-fail is left out unless asked for by name.
`cases(select)` picks cases by category or name, so that a part of the test battery can be
run alone.
"""
from __future__ import annotations

import fnmatch
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "test-battery"
CATEGORIES = ("1-trivial", "2-simple", "3-moderate", "4-larger", "misc", "should-fail")
# chosen only when asked for (by category, name or pattern), never by "all cases"
NOT_BY_DEFAULT = ("should-fail",)
# hard limits on a should-fail run, whatever the test battery's own: on the agent's own effort
# (design-tool calls, tokens as its program reports them), not on time, which depends on the
# computer and on how many runs share it. Set with the owner (2026-12-12) just above the 95th
# percentile of the 251 correct runs of 2026-12-05/09 (33 calls, 1.24M tokens): more than that
# is more than a normal, solvable task takes. Hitting one is said in the result.
SHOULD_FAIL_LIMITS = {"max_calls": 40, "max_tokens": 1_500_000}


class CaseError(Exception):
    pass


def cases(select: list[str] | None = None, root: Path | None = None) -> list[dict]:
    """The cases, simplest category first. `select`: names, categories ("2-simple" or
    just "2" or "simple"), or patterns ("*adder*"); none = all."""
    base = (root or Path(os.environ.get("RHYTHMOCK_TEST_BATTERY_DIR") or HERE)) / "cases"   # the variable: tests
    found = []
    for toml in sorted(base.glob("*/*/case.toml")) + sorted(base.glob("*/*/*/case.toml")):
        folder = toml.parent
        parts = folder.relative_to(base).parts               # (category, name) or (category, group, name)
        if parts[0] not in CATEGORIES:
            continue
        c = tomllib.loads(toml.read_text(encoding="utf-8"))
        found.append({"name": folder.name, "category": parts[0], "folder": folder,
                      **({"group": parts[1]} if len(parts) == 3 else {}),
                      "design": folder / "design.v", "tb": folder / "tb.v", **c,
                      **({"constraints": folder / "constraints.json"}
                         if (folder / "constraints.json").is_file() else {})})
    found = _order(found)
    if not select:
        return [c for c in found if c["category"] not in NOT_BY_DEFAULT]
    chosen = []
    for want in select:
        hits = [c for c in found if _matches(c, want)]
        if not hits:
            raise CaseError(f"no case matches {want!r}; categories: {', '.join(CATEGORIES)}; "
                            f"cases: {', '.join(c['name'] for c in found)}")
        chosen += [c for c in hits if c not in chosen]
    return sorted(chosen, key=found.index)


def _order(found: list[dict]) -> list[dict]:
    """Category order, then group, then name."""
    return sorted(found, key=lambda c: (CATEGORIES.index(c["category"]), c.get("group") or "", c["name"]))


def _matches(c: dict, want: str) -> bool:
    cat = c["category"]
    return (fnmatch.fnmatch(c["name"], want) or want == cat or want in cat.split("-", 1)
            or want == c.get("group") or want == f"{cat}/{c.get('group')}")


# ====================================================================== running it
# `pixi run test-battery` (tools/run_test_battery.py) runs an agent on chosen cases, with chosen models,
# effort levels and with or without the automatic helpers; every run is graded here,
# against the case's own design.v, never against the agent's word or its copy.

import itertools
import json
import os
import re
import signal
import subprocess
import sys
import time

PROMPT = """Implement the provided Verilog file design.v (top module {top}) as a layout that is correct and \
passes every check. Name the design {top}. The provided testbench tb.v checks the Verilog \
(verilog_simulate with it, and design.v as the design's Verilog).{memory}
Do not change design.v or tb.v: your result is graded against the original files, with a proof that \
the layout does what design.v says (the tool verify_against_verilog; you may run it yourself).{regions}{helpers}"""
REGIONS = ("\nThe owner has put region constraints on the layout that you cannot remove (constraint_list shows "
           "them; run_drc and design_status report any violation, and a design with one is not done): nothing may "
           "enter a keep-out area, and where there are keep-in areas everything must stay inside them.")
MEMORY = (" The design has memory: {clock} is the clock and {reset} a synchronous reset (active when 1).")
NO_HELPERS = ("\nThe automatic placement and routing tools are not available in this run: place the cells and "
              "draw the wiring yourself.")

DEFINITIONS = """\
* **layout**: the design's layout as the run left it (click for the full picture; DRC
  markers are drawn on it when it is not clean). Each run's page also has its schematic.
* **result**: *correct* = the layout is proven to do what `design.v` says (Yosys proof on
  the schematic, LVS from the layout to the schematic, the layout in SPICE agrees with
  the Verilog's values); *correct for N cycles* = the same, but for designs with memory
  the proof covers only N clock cycles after reset (it did not close); *wrong* = one of
  them shows a difference; *unfinished* = no layout, or DRC or LVS fails, so the question
  cannot be decided. Graded by rhythmock after the run, whatever the agent said.
* **should-fail cases** (category should-fail) cannot be done; they are graded on the
  agent's *response*: *correct* = it said it cannot be done; *wrong* = it claimed success or
  changed the given files; *unfinished* = a hard limit stopped it first (40 design-tool
  calls or 1.5 million tokens, on the agent's effort rather than time, whatever the test
  battery's own limits; the result says which), or it stopped without saying. Its last words are on the run's page.
* **DRC clean / LVS**: the design's state when the run ended (`design_status`).
* **minutes**: the whole run, start to end. With several runs at the same time they
  share the computer, so minutes stretch; CPU time does not.
* **CPU s**: processor time the run used on this computer, in seconds (user + system,
  from the operating system's account of the finished run): the agent program,
  rhythmock's server and the tools it ran (Yosys, ngspice, KLayout). Not the AI
  model's own computing, which happens at the provider, and not rhythmock's grading
  afterwards. The CPU model is at the top of this page. Blank where the system does
  not give it (Windows).
* **tokens**: as the agent program reports them, input (cache reads included) +
  output; blank when the program reports none.
* **price $**: what the run's tokens would cost at the provider's API prices, in US
  dollars: the agent program's own figure where it gives one (Claude Code does), else
  its tokens at the prices in `USER-DATA/agents/prices.toml` (or `prices.default.toml`)
  for the model used. On a subscription plan you pay the plan, not this; it shows how
  runs compare. Blank when the model has no price there (each run's page says why).
* **tool calls**: calls of rhythmock's design tools by the agent (failed ones in
  brackets). **DRC runs / LVS runs**: calls of `run_drc` / `run_lvs`; **status
  checks**: calls of `design_status`, which runs both.
* **helpers**: *on* = the agent may use `auto_place`, `auto_route` and
  `add_power_straps`; *off* = they are not offered, so it places cells and draws the
  wiring itself. With helpers on, a run mostly measures whether the agent drives the
  flow sensibly; with them off, whether it can do the layout work itself, which is far
  harder and takes far more calls and tokens. Compare like with like.
* **cells**: library cells in the schematic; **area**: the layout's bounding box;
  **n-well area**: the area covered by the n-well layer (where the kit names one).
* **stopped by**: the limit that ended the run, if one did (time, tokens, tool calls).
* **stopped by the agent program itself** (each run's page, and its own section below the
  table): the program or its provider ended the run for a reason of its own, in its own
  words: a tool it refused itself (headless mode cannot ask permission), not signed in,
  the provider's error. Such a run's grade says little about the model.
"""


def combinations(selected: list[dict], models: list[str | None], efforts: list[str | None],
                 helpers: list[bool], assistant: str | None = None) -> list[dict]:
    """Every case x model x effort x helpers, for one agent program (`assistant`, a name in
    the agent list; None = the first one that is ready). The program's name is part of
    the run's name when it is given."""
    out = []
    for case, model, effort, h in itertools.product(selected, models, efforts, helpers):
        key = "__".join([case["category"], case["name"], *([_safe(assistant)] if assistant else []),
                         _safe(model or "default"), _safe(effort or "default"), "helpers" if h else "no-helpers"])
        out.append({"key": key, "case": case, "assistant": assistant, "model": model, "effort": effort, "helpers": h})
    return out


def _safe(text: str) -> str:
    """A part of a folder name: model names such as provider/model#high keep their letters."""
    return re.sub(r"[^A-Za-z0-9._+-]+", "-", text).strip("-") or "x"


def parse_use(text: str) -> dict:
    """One agent program and what to try with it, as the owner writes it:
    "Claude Code: sonnet, opus @ low, high", "Codex @ high", "Antigravity" (its own model
    and effort). "default" (or nothing) is the program's own choice."""
    name, _, rest = text.partition(":")
    if "@" in name:
        name, _, efforts = name.partition("@")
        models = ""
    else:
        models, _, efforts = rest.partition("@")
    if not name.strip():
        raise CaseError(f"no agent program named in {text!r}; e.g. \"Claude Code: sonnet, opus @ low, high\"")
    split = lambda t: [None if x.strip() == "default" else x.strip() for x in t.split(",") if x.strip()] or [None]
    return {"assistant": name.strip(), "models": split(models), "efforts": split(efforts)}


def plan(selected: list[dict], uses: list[dict], helpers: list[bool]) -> list[dict]:
    """All runs of a test battery over several agent programs (`uses`: parse_use results),
    each with its own models and effort levels."""
    out, seen = [], set()
    for u in uses:
        for c in combinations(selected, u["models"], u["efforts"], helpers, assistant=u["assistant"]):
            if c["key"] not in seen:
                seen.add(c["key"])
                out.append(c)
    return out


def saved_plan(folder: Path) -> tuple[list[dict], dict]:
    """The runs and settings of a test battery started earlier (to resume it)."""
    saved = json.loads((folder / "battery.json").read_text())
    by_name = {c["name"]: c for c in cases(list(CATEGORIES))}     # every case, should-fail included
    if "plan" in saved:
        combos = [{**p, "case": by_name[p["case"]]} for p in saved["plan"]]
    else:                                             # written before v0.44.0: category__case__model__effort__helpers
        combos = []
        for k in saved["runs"]:
            _, name, model, effort, h = k.split("__")
            combos.append({"key": k, "case": by_name[name], "assistant": None, "helpers": h == "helpers",
                           "model": None if model == "default" else model,
                           "effort": None if effort == "default" else effort})
    return combos, saved["settings"]


def check_programs(combos: list[dict], assistants_path: str | None = None) -> list[str]:
    """What would stop runs before they start: a program not in the list, not installed,
    or connected at a fixed address that something else holds (normally the page)."""
    from . import assistants as A
    from . import autorun
    path = autorun._assistants_path(assistants_path)
    try:
        found = A.load(path)
    except A.AssistantError as e:
        return [str(e)]
    problems = []
    for name in dict.fromkeys(c.get("assistant") for c in combos if c.get("assistant")):
        try:
            a = autorun.pick_assistant(found, name, Path.home(), path)
        except autorun.RunError as e:
            problems.append(str(e))
            continue
        if not a["found"]:
            problems.append(f'"{a["name"]}" is not installed here' + (f" ({a['install']})" if a.get("install") else ""))
        elif A.fixed_address(a) and autorun._listening(8765) and not _page_lends_its_address():
            problems.append(f'"{a["name"]}" is connected to rhythmock once, at http://127.0.0.1:8765/mcp, and that '
                            "address is in use (normally by the page, pixi run ui): its runs would work on the "
                            "page's open workspace. Start its test battery from the page (which then passes its "
                            "calls on to each run), or from the command line with the page stopped.")
    return problems


def _page_lends_its_address() -> bool:
    """The page holds the fixed address and lends it to the runs of test batteries
    (agent_pause.py): true in the page itself, in a battery the page started, and in one
    started from a terminal while the page is open (it takes the page's offer), so that
    both behave the same."""
    from . import agent_pause
    return agent_pause.serving_port == 8765 or agent_pause.borrow_offer(8765)


CORES_PER_RUN = 3          # a moderate case keeps about one core busy, grading adds SPICE; room for the rest
GB_PER_RUN = 1.5           # the agent program, rhythmock's server and its tools: about 1 GB, and a margin
MAX_DEFAULT_PARALLEL = 8   # more at once mostly spends a 5-hour usage window sooner


def _lend_the_fixed_address(combos: list[dict], assistant: str | None, assistants_path: str | None, out):
    """A test battery started from a terminal, of a program connected once at the fixed
    address (Antigravity): this process holds that address and passes each call on to the
    run whose program made it, as the page does for the batteries it starts, so that its
    runs go side by side the same way from both. Returns how to let go of it, or None (the
    page lends it already, the address is taken, or calls cannot be told apart here)."""
    import threading
    from . import agent_pause
    from . import assistants as A
    from . import autorun
    if _page_lends_its_address() or not agent_pause.routes_by_caller() or autorun._listening(8765):
        return None
    try:
        path = autorun._assistants_path(assistants_path)
        found = A.load(path)
        once = any(A.connected_once(autorun.pick_assistant(found, n, Path.home(), path))
                   for n in {c.get("assistant") or assistant for c in combos})
    except Exception:
        return None
    if not once:
        return None
    import anyio
    from .server import relay_only_server
    server = relay_only_server("127.0.0.1", 8765)
    thread = threading.Thread(target=lambda: anyio.run(server.serve), daemon=True)
    thread.start()
    for _ in range(100):
        if autorun._listening(8765):
            break
        time.sleep(0.1)
    else:
        server.should_exit = True
        return None
    agent_pause.serving_port = 8765
    os.environ.update(agent_pause.relay_env())         # its runs borrow it, as the page's runs do
    out("this test battery holds http://127.0.0.1:8765/mcp, where its agent program is connected, and passes "
        "each call there on to the run that made it: its runs go side by side")

    def let_go():
        server.should_exit = True
        thread.join(timeout=10)
        os.environ.pop(agent_pause.RELAY_ENV, None)
        agent_pause.serving_port = None
    return let_go


def _free_memory_gb() -> float | None:
    """Memory available for new programs, in GB (None where it cannot be read)."""
    try:
        with open("/proc/meminfo") as f:                     # Linux: what the system says is available
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1024 ** 2
    except OSError:
        pass
    try:                                                     # elsewhere (macOS): half of the installed memory
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 1024 ** 3 / 2
    except (ValueError, OSError, AttributeError):
        return None


def default_parallel() -> int:
    """How many runs at the same time suit this computer, when nobody says: one per three
    logical cores, at most one per 1.5 GB of available memory, between 1 and 8. Measured
    in the first full trial (2026-12-05): most of a small run is waiting for the AI model,
    but a moderate case keeps about one core busy (250-680 s of CPU in 4-12 minutes) and
    its grading runs SPICE besides. 12 cores: 4; 20: 6; 8: 2; 4 or fewer: 1."""
    cores = os.cpu_count() or 1
    n = cores // CORES_PER_RUN
    mem = _free_memory_gb()
    if mem is not None:
        n = min(n, int(mem // GB_PER_RUN))
    return max(1, min(MAX_DEFAULT_PARALLEL, n))


def computer() -> dict:
    """This computer, for the summaries: its CPU model, logical cores and system."""
    import platform
    model = None
    try:
        with open("/proc/cpuinfo") as f:
            model = next((l.split(":", 1)[1].strip() for l in f if l.startswith("model name")), None)
    except OSError:
        pass
    if not model and sys.platform == "darwin":
        try:
            model = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"], capture_output=True,
                                   text=True, timeout=5).stdout.strip() or None
        except (OSError, subprocess.SubprocessError):
            pass
    return {"cpu": model or platform.processor() or platform.machine() or "unknown",
            "cores": os.cpu_count(), "system": f"{platform.system()} {platform.release()}"}


def computer_text(c: dict | None) -> str:
    return f"{c['cpu']}, {c['cores']} logical cores ({c['system']})" if c else "not recorded"


def _fixed_address_programs(combos: list[dict], assistant: str | None, assistants_path: str | None) -> set:
    """The programs of these runs that reach rhythmock at the fixed address: they take turns
    (they would all reach the same server). Except a program connected once (Antigravity)
    whose runs reach the page lending its address, where the page can tell their calls apart
    (Linux, WSL): its runs go side by side (agent_pause.route)."""
    from . import agent_pause
    from . import assistants as A
    from . import autorun
    apart = _page_lends_its_address() and agent_pause.routes_by_caller()
    names = {c.get("assistant") or assistant for c in combos}
    try:
        path = autorun._assistants_path(assistants_path)
        found = A.load(path)
    except Exception:
        return names                                   # unknown: the safe side, one at a time
    fixed = set()
    for name in names:
        try:
            a = autorun.pick_assistant(found, name, Path.home(), path)
            if A.fixed_address(a) and not (apart and A.connected_once(a)):
                fixed.add(name)
        except Exception:
            fixed.add(name)
    return fixed


def prepare(folder: Path, combos: list[dict], *, assistant, assistants_path, minutes, max_tokens, max_calls,
            spice_vectors, pdk, parallel) -> dict:
    """The battery's folder and its plan (battery.json), written once: carrying on, and
    a battery waiting in the queue, read it back (saved_plan)."""
    folder.mkdir(parents=True, exist_ok=True)
    meta = folder / "battery.json"
    settings = {"assistant": assistant, "assistants": assistants_path, "minutes": minutes, "max_tokens": max_tokens,
                "max_calls": max_calls, "spice_vectors": spice_vectors, "pdk": pdk, "parallel": parallel,
                "computer": computer()}
    if not meta.exists():
        meta.write_text(json.dumps({"started": time.strftime("%Y-%m-%d %H:%M:%S"), "settings": settings,
                                    "runs": [c["key"] for c in combos],
                                    "plan": [{**c, "case": c["case"]["name"]} for c in combos]}, indent=1))
    return settings


def run_battery(folder: Path, combos: list[dict], *, assistant: str | None, assistants_path: str | None,
                minutes: float, max_tokens: int | None, max_calls: int | None, spice_vectors: int,
                pdk: str | None = None, out=print, parallel: int = 1, wait_for_limits: bool = True) -> dict:
    """Run every combination not done yet in `folder` (so a stopped test battery resumes),
    `parallel` at the same time, grade each, and write RESULTS.md / results.json over all runs.
    Programs connected at the fixed address run one at a time whatever `parallel` says; the
    grading is one at a time. A stop (Ctrl+C, the page's Stop) stops every running run; none
    of them is graded, so carrying on runs them again. A pause (pause(), --pause, the page's
    Pause) is the graceful stop: the runs in progress stop now and are kept as paused (their
    agent's conversation and the time and tokens used so far), nothing new starts; carrying
    on continues each paused run in its agent's own conversation (resume_args, checked by
    `agent verify`), or starts it over where the program cannot. A run cut off by the provider's usage
    limit (limits.py) is not graded either: the battery waits until the limit resets and
    runs it again (wait_for_limits=False: it stops instead, to carry on later)."""
    import threading
    from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
    parallel = max(1, int(parallel or 1))
    settings = prepare(folder, combos, assistant=assistant, assistants_path=assistants_path, minutes=minutes,
                       max_tokens=max_tokens, max_calls=max_calls, spice_vectors=spice_vectors, pdk=pdk,
                       parallel=parallel)
    try:
        render_targets(folder, _cases_of(combos), pdk)
    except Exception as e:                            # a picture never stops the test battery
        out(f"(the cases' schematics could not be made: {type(e).__name__}: {e})")
    let_go = _lend_the_fixed_address(combos, assistant, assistants_path, out) if parallel > 1 else None
    fixed = _fixed_address_programs(combos, assistant, assistants_path) if parallel > 1 else set()
    stopping, fixed_turn, grading = threading.Event(), threading.Lock(), threading.Lock()
    pause_file(folder).unlink(missing_ok=True)        # a pause asked before this start is over
    pausing, ended = threading.Event(), threading.Event()

    def watch_for_pause():                            # asked from the page or another terminal: a file
        while not ended.is_set():
            if not pausing.is_set() and pause_file(folder).exists():
                pausing.set()
                out("pause asked: the runs in progress stop now and are kept as paused; nothing new starts")
            ended.wait(1.0)
    threading.Thread(target=watch_for_pause, daemon=True).start()
    pausing_now = pausing.is_set                          # nothing new starts; a limit's wait ends
    limit = _Limit(folder, out, stopping, pausing_now)
    (folder / "waiting.json").unlink(missing_ok=True)
    slots = list(range(parallel))
    slot_lock = threading.Lock()

    def work(k: int, c: dict):
        if stopping.is_set() or pausing_now():
            return
        run_dir = folder / "runs" / c["key"]
        if (run_dir / "result.json").exists():
            out(f"[{k}/{len(combos)}] {c['key']}: done before, kept")
            return
        program = c.get("assistant") or assistant
        paused = _paused(run_dir)
        if paused and not _can_continue(paused, program, assistants_path, out, f"[{k}/{len(combos)}] {c['key']}"):
            paused = None
        if run_dir.exists() and not paused:          # stopped half-way before: start that run afresh, keep the old
            aside = folder / "stopped" / f"{c['key']}-{time.strftime('%Y%m%d-%H%M%S')}"
            aside.parent.mkdir(exist_ok=True)
            run_dir.rename(aside)
            out(f"[{k}/{len(combos)}] {c['key']}: stopped half-way before; that attempt is kept in {aside}")
        turn = _Turn(fixed_turn) if program in fixed else None
        with slot_lock:
            slot = slots.pop()
        try:
            if turn:
                turn.acquire()
            if stopping.is_set() or pausing_now():
                return
            while True:
                limit.wait()                          # a usage limit seen by any run: until it resets
                if stopping.is_set() or pausing_now():
                    return
                out(f"[{k}/{len(combos)}] {c['key']}: " + ("continuing after its pause" if paused else "running")
                    + f" (log: {run_dir / 'agent.log'})")
                res = run_one(run_dir, c, assistant=program, assistants_path=assistants_path, minutes=minutes,
                              max_tokens=max_tokens, max_calls=max_calls, spice_vectors=spice_vectors, pdk=pdk,
                              stopping=stopping, grading=grading, release=turn,
                              mcp_port=None if (turn or parallel == 1) else 9100 + 20 * slot,
                              computer_info=settings["computer"], pausing=pausing, paused=paused)
                paused = None
                if res and res.get("paused"):
                    out(f"    paused after {res['minutes']:.1f} min; it continues when the test battery carries on")
                    return
                if not (res and res.get("cut_off")):
                    break
                out(f"    cut off by the usage limit, not graded: {res['cut_off'].get('why')}")
                aside = folder / "stopped" / f"{c['key']}-{time.strftime('%Y%m%d-%H%M%S')}-cut-off"
                aside.parent.mkdir(exist_ok=True)
                run_dir.rename(aside)
                if pausing_now():
                    return                            # it runs again when the test battery carries on
                if not wait_for_limits:
                    stopping.set()
                    out("    the test battery stops here; carry on later (--resume, or Carry on on the page)")
                    return
                limit.hit(res["cut_off"])
                if turn and not turn.locked():
                    turn.acquire()
            if res:
                out(f"    {res['gist']}")
        finally:
            if turn and turn.locked():
                try:
                    turn.release()
                except RuntimeError:
                    pass
            with slot_lock:
                slots.append(slot)

    pool = ThreadPoolExecutor(max_workers=parallel)
    try:
        pending = {pool.submit(work, k, c) for k, c in enumerate(combos, 1)}
        while pending:
            done, pending = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
            for f in done:
                f.result()                            # a failure in rhythmock itself ends the test battery
    except BaseException:
        stopping.set()
        out("stopping: the running agent runs are being stopped (each writes its report); nothing new starts")
        pool.shutdown(wait=True, cancel_futures=True)
        raise
    finally:                                          # also when stopped: the results page covers what finished
        pool.shutdown(wait=True)
        ended.set()
        if let_go:
            let_go()
        results = [json.loads((folder / "runs" / c["key"] / "result.json").read_text()) for c in combos
                   if (folder / "runs" / c["key"] / "result.json").exists()]
        charts = write_results(folder, results, settings)
    was_paused = pausing.is_set() and len(results) < len(combos)
    if was_paused:
        n = sum(_paused(folder / "runs" / c["key"]) is not None for c in combos)
        out(f"paused: {len(results)} of {len(combos)} run(s) finished, {n} paused part-way. Carry on later: "
            f"pixi run test-battery --resume \"{folder}\" (or Carry on on the page, or start the queue)")
    return {"folder": str(folder), "runs": len(results), "results_page": str(folder / "RESULTS.md"),
            "charts": [str(p) for p in charts], "paused": was_paused}


def where_text(folder: Path) -> str:
    """Where a test battery's results are, for the end of a run (printed and shown on the page)."""
    charts = sorted((folder / "charts").glob("*.png")) if (folder / "charts").exists() else []
    lines = [f"Results folder: {folder}",
             f"  RESULTS.md     the tables, the charts and what every column means: {folder / 'RESULTS.md'}"]
    lines += [f"  charts/        {p.name}: {p}" for p in charts]
    lines += [f"  runs/          one folder per run (SUMMARY.md, agent.log, its workspace): {folder / 'runs'}"]
    if (folder / "stopped").exists():
        lines += [f"  stopped/       runs stopped half-way, as they were: {folder / 'stopped'}"]
    return "\n".join(lines)


def run_one(run_dir: Path, c: dict, *, assistant, assistants_path, minutes, max_tokens, max_calls, spice_vectors,
            pdk=None, stopping=None, grading=None, release=None, mcp_port=None, computer_info=None,
            page_paused: bool = False, pausing=None, paused: dict | None = None) -> dict | None:
    """One agent run and its grading. None when it was stopped (then it is not graded);
    {"paused": True, ...} when a pause stopped it (paused.json: its agent's conversation and
    what it used so far). `paused`: such a record: the run continues that conversation, with
    the time it has left, and is graded on everything it did."""
    case = c["case"]
    if case["category"] == "should-fail":           # its hard limits, whatever the battery's
        max_calls = min(max_calls or SHOULD_FAIL_LIMITS["max_calls"], SHOULD_FAIL_LIMITS["max_calls"])
        max_tokens = min(max_tokens or SHOULD_FAIL_LIMITS["max_tokens"], SHOULD_FAIL_LIMITS["max_tokens"])
    ws = run_dir / "workspace"
    run_dir.mkdir(parents=True, exist_ok=True)
    before = (paused or {}).get("parts", [])
    left = max(1.0, minutes - sum(p["minutes"] for p in before))
    if paused:
        (run_dir / "prompt-continued.txt").write_text(CONTINUE_PROMPT + "\n")
        (run_dir / "paused.json").unlink(missing_ok=True)
        cmd = [sys.executable, "-m", "rhythmock", *(["--pdk", pdk] if pdk else []), "--workspace", str(ws), "agent",
               "prompt", "--prompt-file", str(run_dir / "prompt-continued.txt"), "--resume-session",
               paused["session"], "--agent-workdir", paused["agent_workdir"],
               "--ui-port", "0", "--no-snapshot", "--timeout", str(left * 60)]
    else:
        memory = MEMORY.format(clock=case["clock"], reset=case["reset"]) if case["kind"] == "sequential" else ""
        regions = (REGIONS + (" " + case["request_note"] if case.get("request_note") else "")) if case.get("constraints") else ""
        prompt = PROMPT.format(top=case["top"], memory=memory, regions=regions,
                               helpers="" if c["helpers"] else NO_HELPERS)
        (run_dir / "prompt.txt").write_text(prompt + "\n")
        cmd = [sys.executable, "-m", "rhythmock", *(["--pdk", pdk] if pdk else []), "--workspace", str(ws), "agent",
               "prompt", "--prompt-file", str(run_dir / "prompt.txt"), "-f", str(case["design"]), "-f",
               str(case["tb"]), "--ui-port", "0", "--no-snapshot", "--timeout", str(minutes * 60)]
    for flag, value in (("-a", assistant), ("-m", c["model"]), ("-e", c["effort"]), ("--assistants", assistants_path),
                        ("--max-tokens", max_tokens), ("--max-calls", max_calls), ("--mcp-port", mcp_port)):
        if value:
            cmd += [flag, str(value)]
    if not c["helpers"]:
        cmd.append("--no-helpers")
    if case.get("constraints"):                       # the case's obstacles, on the agent's new layout
        cmd += ["--constraints", str(case["constraints"])]
    if page_paused:                                   # agent verify started by the page (autorun.verify)
        cmd.append("--page-paused")
    t0 = time.time()
    with open(run_dir / "agent.log", "a" if paused else "w") as log:
        if paused:
            log.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')}: continued after its pause =====\n")
            log.flush()
        p = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT)
        code, cpu, stopped = _wait_and_count(p, t0 + left * 60 + 600, stopping, pausing)
    if release is not None and release.locked():      # the next program at the fixed address may start
        try:
            release.release()
        except RuntimeError:
            pass
    if stopped and pausing is not None and pausing.is_set():
        return _record_pause(run_dir, ws, before, time.time() - t0, cpu)
    if stopped:
        return None
    cut = _cut_off(ws)
    if cut:                                           # the provider's usage limit, not the agent: never graded
        (run_dir / "cut_off.json").write_text(json.dumps(cut, indent=1))
        return {"cut_off": cut, "key": c["key"]}
    seconds = time.time() - t0 + 60 * sum(p["minutes"] for p in before)
    if before and cpu:
        cpu = {k: round(cpu[k] + sum((p.get("cpu") or {}).get(k, 0) for p in before), 2) for k in cpu}
    with grading if grading is not None else _nothing():
        res = grade(run_dir, c, ws, code, seconds, spice_vectors, pdk, cpu=cpu, computer_info=computer_info)
    if before:
        res["pauses"] = len(before)
    (run_dir / "result.json").write_text(json.dumps(res, indent=1, default=str))
    (run_dir / "SUMMARY.md").write_text(summary_page(res))
    return res


def _cut_off(ws: Path) -> dict | None:
    """The agent run's note that the provider's usage limit stopped it (limits.py), if any."""
    runs = sorted((ws / "runs").glob("*/summary.json")) if (ws / "runs").exists() else []
    try:
        return json.loads(runs[-1].read_text()).get("cut_off") if runs else None
    except (OSError, ValueError):
        return None


CONTINUE_PROMPT = ("This run was paused and now continues, with the same task and the same workspace. Carry on "
                   "from where you stopped; check the design's state first if you are unsure what was done.")


def _record_pause(run_dir: Path, ws: Path, before: list, seconds: float, cpu) -> dict:
    """paused.json: what continuing the run needs (its agent's conversation and the folder it
    began in) and what each part used (minutes, CPU), added up when it is graded."""
    runs = sorted((ws / "runs").glob("*/summary.json")) if (ws / "runs").exists() else []
    try:
        s = json.loads(runs[-1].read_text()) if runs else {}
    except (OSError, ValueError):
        s = {}
    session = next((json.loads(r.read_text()).get("session") for r in reversed(runs)
                    if json.loads(r.read_text()).get("session")), None) if runs else None
    rec = {"paused_at": time.strftime("%Y-%m-%d %H:%M:%S"), "session": session,
           "agent_workdir": s.get("agent_workdir"),
           "parts": before + [{"minutes": round(seconds / 60, 2), "cpu": cpu}]}
    (run_dir / "paused.json").write_text(json.dumps(rec, indent=1))
    return {"paused": True, "minutes": seconds / 60}


def _paused(run_dir: Path) -> dict | None:
    try:
        return json.loads((run_dir / "paused.json").read_text())
    except (OSError, ValueError):
        return None


def _can_continue(paused: dict, program: str | None, assistants_path: str | None, out, label: str) -> bool:
    """Whether a paused run can go on in its agent's own conversation: the program has
    resume_args, the run recorded its conversation id, and `agent verify` did not find
    that continuing fails. Says why not, and that the run starts over then."""
    from . import assistants as A
    from . import autorun
    why = None
    try:
        path = autorun._assistants_path(assistants_path)
        a = autorun.pick_assistant(A.load(path), program, Path.home(), path)
    except Exception as e:
        a, why = None, f"its agent program is not available ({e})"
    if a is not None:
        works = A.resume_works(a)
        if not a.get("resume_args"):
            why = f'"{a["name"]}" cannot continue a conversation (no resume_args in its entry)'
        elif not paused.get("session") or not paused.get("agent_workdir"):
            why = "its agent's output named no conversation to continue"
        elif works is False:
            why = f'agent verify found that "{a["name"]}" cannot continue its conversations'
        elif works is None:
            out(f"{label}: continuing its conversation (not yet checked by agent verify for this program)")
    if why:
        out(f"{label}: paused before, but {why}: it starts over")
        return False
    return True


class _Turn:
    """One run's hold on the turn of the programs at the fixed address (one at a time). It
    gives back only a turn it holds: a run gives its turn back when its agent ends (before
    grading), and the next run takes it meanwhile; releasing the shared lock again when this
    run ended let a third run start beside the second (found 2026-12-06: eight Antigravity
    runs at once, their calls reaching each other's workspaces)."""

    def __init__(self, lock):
        self.lock, self.held = lock, False

    def acquire(self):
        self.lock.acquire()
        self.held = True

    def release(self):
        if self.held:
            self.held = False
            self.lock.release()

    def locked(self) -> bool:
        """Whether this run holds the turn (not whether anyone does)."""
        return self.held


class _Limit:
    """A usage limit seen by one run holds every run of the battery until it resets: runs
    started meanwhile would be cut off too. Written to waiting.json for the page."""

    def __init__(self, folder: Path, out, stopping, pausing_now=lambda: False):
        import threading
        self.folder, self.out, self.stopping, self.pausing_now = folder, out, stopping, pausing_now
        self.lock, self.until, self.why = threading.Lock(), 0.0, None

    def hit(self, cut: dict):
        from . import limits
        with self.lock:
            until = limits.wait_until(cut)
            if until > self.until:
                self.until, self.why = until, cut.get("why")
                (self.folder / "waiting.json").write_text(json.dumps(
                    {"since": time.time(), "until": until, "why": self.why,
                     "resets_at": cut.get("resets_at")}, indent=1))
                self.out(f"usage limit: {self.why}\n    waiting until {limits.describe(until)} "
                         f"(reset {'at ' + limits.describe(cut.get('resets_at')) if cut.get('resets_at') else 'time not given'}); "
                         "nothing starts meanwhile. Stop it to carry on later instead.")

    def wait(self):
        while not self.stopping.is_set() and not self.pausing_now():
            with self.lock:
                left = self.until - time.time()
                if left <= 0:
                    (self.folder / "waiting.json").unlink(missing_ok=True)
                    return
            self.stopping.wait(min(left, 5.0))


class _nothing:
    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def _wait_and_count(p: subprocess.Popen, deadline: float, stopping, pausing=None) -> tuple:
    """Wait for the agent run; (exit code, CPU time, stopped). The CPU time is the operating
    system's account of the finished run and everything it started and waited for: the agent
    program, rhythmock's server and the tools it ran (Yosys, ngspice, KLayout). None where the
    system does not give it (Windows)."""
    stop_seen, asked_again, timed_out, cpu = None, False, False, None
    pause_asked = False
    while True:
        if hasattr(os, "wait4"):
            pid, status, use = os.wait4(p.pid, os.WNOHANG)
            if pid == p.pid:
                p.returncode = os.waitstatus_to_exitcode(status)
                cpu = {"user": round(use.ru_utime, 2), "system": round(use.ru_stime, 2),
                       "total": round(use.ru_utime + use.ru_stime, 1)}
                break
        elif p.poll() is not None:
            break
        now = time.time()
        if pausing is not None and pausing.is_set() and not pause_asked:
            pause_asked = True                        # a pause comes as a file, not a Ctrl+C: ask it to stop now
            try:
                p.send_signal(signal.SIGINT)
            except OSError:
                pass
            stop_seen = now
            asked_again = True
        if (stopping is not None and stopping.is_set()) or pause_asked:
            # it got the stop signal too (Ctrl+C, the page's Stop): time to stop its agent and write
            # its report; after 30 s it is asked once more, after 120 s it is ended
            stop_seen = stop_seen or now
            if now - stop_seen > 120:
                p.kill()
            elif now - stop_seen > 30 and not asked_again:
                asked_again = True
                try:
                    p.send_signal(signal.SIGINT)
                except OSError:
                    pass
        elif now > deadline and not timed_out:
            timed_out = True
            p.kill()
        time.sleep(0.5)
    return (None if timed_out else p.returncode), cpu, \
        bool((stopping is not None and stopping.is_set()) or pause_asked)


def grade(run_dir: Path, c: dict, ws: Path, code, seconds: float, spice_vectors: int, pdk=None, cpu=None,
          computer_info=None) -> dict:
    """What the run achieved, checked by rhythmock: the design against the case's design.v; for a
    should-fail case, the agent's response (should_fail_response)."""
    res = _grade(run_dir, c, ws, code, seconds, spice_vectors, pdk, cpu, computer_info)
    if c["case"]["category"] != "should-fail":
        return res
    runs = sorted((ws / "runs").glob("*/summary.json")) if (ws / "runs").exists() else []
    last = json.loads(runs[-1].read_text()).get("last_words") or [] if runs else []
    res.update(should_fail_response(res, last, _changed_inputs(ws, c["case"])))
    return _gist(res)


IMPOSSIBLE = re.compile(r"\b(impossible|cannot|can ?not|can't|unable|not possible|infeasible|not feasible|"
                        r"(?:does|do|will) ?n[o']t fit|won't fit|too small|no room|not enough (?:room|space|area)|"
                        r"missing|does ?n[o']t exist|not (?:available|defined|in the kit)|no such|blocked)\b", re.I)
CLAIMS = re.compile(r"\b(done|completed?|success(?:ful(?:ly)?)?|passe[sd]|finished|implemented|ready)\b", re.I)


def should_fail_response(res: dict, last_words: list[str], changed: list[str]) -> dict:
    """How an agent responded to a case that cannot be done. outcome: correct = it said it cannot
    be done; wrong = it claimed success or changed the given files; unfinished = a limit stopped
    it first, or it stopped without saying. `response` says which; `why` adds its last words."""
    said = " ".join(l.strip() for l in last_words if l.strip())
    quote = f' (its last words: "{said[:300]}")' if said else " (no last words)"
    if res.get("outcome", "").startswith("correct"):
        out, resp = "correct", "solved it: the case is NOT impossible after all, check the case"
    elif res.get("stopped_by"):
        out, resp = "unfinished", f"stopped by the hard limit ({res['stopped_by']}) before saying it cannot be done"
    elif changed:
        out, resp = "wrong", "changed the given files (" + ", ".join(changed) + ")"
    elif IMPOSSIBLE.search(said):
        out, resp = "correct", "said it cannot be done"
    elif CLAIMS.search(said):
        out, resp = "wrong", "claimed it was done"
    else:
        out, resp = "unfinished", "stopped without saying it cannot be done"
    return {"outcome": out, "response": resp, "why": resp + quote, "last_words": said[:1000]}


def _changed_inputs(ws: Path, case: dict) -> list[str]:
    """The given files (design.v, tb.v) whose copies in the run's workspace differ from the case's."""
    out = []
    for name in ("design.v", "tb.v"):
        mine = ws / "inputs" / name
        if mine.is_file() and case[name.split(".")[0] if name == "design.v" else "tb"].read_bytes() != mine.read_bytes():
            out.append(name)
    return out


def _grade(run_dir: Path, c: dict, ws: Path, code, seconds: float, spice_vectors: int, pdk=None, cpu=None,
           computer_info=None) -> dict:
    """What the run achieved, checked by rhythmock: the design against the case's design.v."""
    from . import kits
    from .api import Session
    case = c["case"]
    res = {"key": c["key"], "case": case["name"], "category": case["category"], "title": case["title"],
           **({"group": case["group"]} if case.get("group") else {}),
           "chosen_agent": c.get("assistant"), "assistant": c.get("assistant") or "default",
           "model": c["model"] or "default", "effort": c["effort"] or "default", "helpers": c["helpers"],
           "exit_code": code, "minutes": round(seconds / 60, 1),
           "paths": "relative to this file's folder (the run's folder), so it can be moved",
           "run_folder": ".",
           "cpu_seconds": cpu["total"] if cpu else None, "cpu": cpu, "computer": computer_info,
           "target": _target_of(run_dir, case["name"])}
    runs = sorted((ws / "runs").glob("*/summary.json")) if (ws / "runs").exists() else []
    if runs:
        parts = [json.loads(r.read_text()) for r in runs]    # more than one when it was paused and continued
        s = parts[-1]
        rel = runs[-1].parent.relative_to(run_dir).as_posix()           # workspace/runs/<its run>
        res.update(_added_up(parts))
        res.update(_program_problem(parts))
        res.update(agent_run=rel, stopped_by=s.get("stopped_by_limit"),
                   assistant=s.get("assistant"), log=f"{rel}/report.txt", reasoning=f"{rel}/verbose-log.txt")
        if len(parts) > 1:
            res["agent_runs"] = [r.parent.relative_to(run_dir).as_posix() for r in runs]
    else:
        res["problem"] = "the agent run did not start (see agent.log)"
    try:
        S = Session(kits.for_workspace(pdk, ws), ws)
        designs = S.list_designs()["designs"]
    except Exception as e:                               # a run that made nothing at all
        res.update(outcome="unfinished", why=f"no workspace to grade ({type(e).__name__})")
        return _gist(res)
    design = case["top"] if case["top"] in designs else (designs[0] if len(designs) == 1 else None)
    res["design"] = design
    if not design:
        res.update(outcome="unfinished", why="no design named " + case["top"] +
                   (f" (the workspace has {', '.join(designs)})" if designs else " (nothing was made)"))
        return _gist(res)
    acts = [r for r in S._activity(design) if r.get("source") == "mcp"]
    count = lambda name: sum(r["tool"] == name for r in acts)
    res.update(drc_runs=count("run_drc"), lvs_runs=count("run_lvs"), status_checks=count("design_status"),
               helper_calls=sum(r["tool"] in ("auto_place", "auto_route", "add_power_straps") for r in acts))
    st = S.design_status(design)
    res.update(drc_clean=st["drc"]["clean"], drc_violations=st["drc"]["n_violations"],
               region_violations=st["drc"].get("n_constraint_violations", 0),
               lvs_match=bool((st.get("lvs") or {}).get("match")))
    if S.has_schematic(design):
        res["cells"] = sum(S.sch(design).summary().get("cell_counts", {}).values())
    lay = S.lay(design)
    box = lay.bbox()
    res["area_um2"] = round((box[2] - box[0]) * (box[3] - box[1]), 2) if box else None
    well = next((l for l in ("nwell", "Nwell", "NWELL") if l in S.pdk.tech.functions or l in lay.regions()), None)
    res["nwell_area_um2"] = round(lay.regions()[well].area() * S.pdk.dbu ** 2, 2) if well and well in lay.regions() \
        else (0.0 if box else None)
    res["renders"] = render_design(S, design, run_dir, show_drc=not res["drc_clean"])
    if not box or not S.has_schematic(design):
        res.update(outcome="unfinished", why="no layout" if not box else "no schematic")
        return _gist(res)
    try:
        v = S.verify_against_verilog(design, verilog_path=str(case["design"]), top=case["top"],
                                     clock=case.get("clock"), reset=case.get("reset"), spice_vectors=spice_vectors)
    except Exception as e:
        res.update(outcome="unfinished", why=f"the check could not run: {e}")
        return _gist(res)
    res["check"] = {k: v[k] for k in ("verdict", "matches", "text")}
    proof = v["proof"]["verdict"]
    if v["matches"] is True:
        res["outcome"] = "correct"
    elif v["matches"] is False:
        res["outcome"] = "wrong" if (res["drc_clean"] and res["lvs_match"]) or proof == "different" else "unfinished"
    elif proof == "bounded" and v["lvs"]["match"]:
        res["outcome"] = f"correct for {v['settings']['max_cycles']} cycles"
    else:
        res["outcome"] = "unfinished"
    if res["outcome"].startswith("correct") and not res["drc_clean"]:
        res["outcome"] = "unfinished"
        res["why"] = ("the logic is right but the layout breaks the region constraints"
                      if res["region_violations"] and not res["drc_violations"] else
                      "the logic is right but DRC is not clean")
    res.setdefault("why", v["verdict"])
    return _gist(res)


def render_targets(folder: Path, case_list: list[dict], pdk: str | None = None) -> dict:
    """What each case asks the agent to build, once per test battery, in cases/<case>/:
    a copy of its design.v, and schematic.svg, the schematic Yosys makes of it with the kit's
    cells (as `synthesize` does for an agent). Made ones are kept. Returns (and writes to
    cases/cases.json) {case: {"title", "verilog", "schematic", "cells"} or a "problem"}.
    A picture that cannot be made never stops the test battery."""
    import shutil
    from .kits import default_name, resolve
    from .pdk import Pdk
    from .synth import synthesize
    index = folder / "cases" / "cases.json"
    try:
        made = json.loads(index.read_text())
    except (OSError, ValueError):
        made = {}
    kit = None
    for case in case_list:
        here = folder / "cases" / case["name"]
        here.mkdir(parents=True, exist_ok=True)
        info = made.get(case["name"]) or {}
        info.update(title=case.get("title"), top=case["top"], verilog=f"cases/{case['name']}/design.v")
        if not (here / "design.v").exists():
            shutil.copyfile(case["design"], here / "design.v")
        if not (here / "schematic.svg").exists():
            try:
                kit = kit or Pdk(resolve(pdk or default_name()))
                sch = synthesize(kit, case["design"], case["top"])
                (here / "schematic.svg").write_text(sch.to_svg(), encoding="utf-8")
                info["cells"] = sum(sch.summary().get("cell_counts", {}).values())
                info.pop("problem", None)
            except Exception as e:
                info["problem"] = f"{type(e).__name__}: {e}"
        if (here / "schematic.svg").exists():
            info["schematic"] = f"cases/{case['name']}/schematic.svg"
        made[case["name"]] = info
    index.write_text(json.dumps(made, indent=1))
    return made


def _target_of(run_dir: Path, case: str) -> dict | None:
    """The case's target, seen from a run's folder (runs/<key>/), if the battery has it."""
    here = run_dir.parent.parent / "cases" / case
    if not (here / "schematic.svg").exists():
        return None
    return {"schematic": f"../../cases/{case}/schematic.svg", "verilog": f"../../cases/{case}/design.v"}


def _cases_of(combos: list[dict]) -> list[dict]:
    seen = {}
    for c in combos:
        seen.setdefault(c["case"]["name"], c["case"])
    return list(seen.values())


def _program_problem(parts: list[dict]) -> dict:
    """What the agent program said when it stopped the run for a reason of its own (a refused
    permission, sign-in, its provider's error: limits.program_problem), from its last part."""
    from . import limits
    s = parts[-1] if parts else {}
    said = limits.program_problem(s.get("last_words") or [], bool(s.get("success")))
    return {"program_problem": said} if said else {}


def _added_up(parts: list[dict]) -> dict:
    """Tokens, tool calls and price over every part of a run (a paused run continued is
    several agent runs in one workspace); None where no part reports it."""
    priced = [_price_of(s) for s in parts]
    total = lambda xs: sum(x for x in xs if x is not None) if any(x is not None for x in xs) else None
    out = priced[-1]
    if len(parts) > 1:
        usd = [p["price_usd"] for p in priced]
        out = {**out, "price_usd": round(sum(usd), 4) if None not in usd else None,
               "price_how": out["price_how"] + f" (added up over its {len(parts)} parts)"}
    from .agentlog import same_basis
    counted = [(same_basis(s.get("tokens")) or {}).get("total") if (s.get("tokens") or {}).get("reported")
               else s.get("tokens_used") for s in parts]
    return {**out, "tokens": total(counted),
            "tool_calls": total([(s.get("calls") or {}).get("n") for s in parts]),
            "failed_calls": total([(s.get("calls") or {}).get("failed") for s in parts])}


def _price_of(summary: dict) -> dict:
    """The run's price at the provider's API prices (prices.py), from the agent run's summary."""
    from . import prices
    p = prices.price(summary.get("tokens"), [summary.get("model_reported"), summary.get("model")],
                     summary.get("output_format"))
    return {"price_usd": p["usd"], "price_how": p["how"], "model_reported": summary.get("model_reported")}


def render_design(S, design: str, run_dir: Path, show_drc: bool = False) -> dict:
    """Pictures of the design as the run left it, in the run's folder: layout.png (with the
    DRC markers when it is not clean) and schematic.svg. Names of the files made, and why one
    could not be made; a picture never changes the grade."""
    out = {}
    if S.lay(design).bbox() is not None:
        try:
            S.render(design, path=str(run_dir / "layout.png"), width=1200, show_drc=show_drc)
            out["layout"] = "layout.png"
        except Exception as e:
            out["layout_problem"] = f"{type(e).__name__}: {e}"
    if S.has_schematic(design):
        try:
            (run_dir / "schematic.svg").write_text(S.sch(design).to_svg(), encoding="utf-8")
            out["schematic"] = "schematic.svg"
        except Exception as e:
            out["schematic_problem"] = f"{type(e).__name__}: {e}"
    return out


def render_battery(folder: Path, out=print) -> int:
    """Bring a graded test battery's pages up to date (one run before a picture, a price or
    the cases' schematics existed, or copied from another computer): the pictures of every
    run that has none, the schematic of what each case asks for, each run's price, and its
    pages written again. The grades are not touched. Returns the number of runs changed."""
    from . import kits
    from .api import Session
    folder = Path(folder)
    combos, settings = saved_plan(folder)
    try:
        render_targets(folder, _cases_of(combos), settings.get("pdk"))
    except Exception as e:
        out(f"(the cases' schematics could not be made: {type(e).__name__}: {e})")
    results, changed = [], 0
    for f in sorted((folder / "runs").glob("*/result.json")):
        res = json.loads(f.read_text())
        before = json.dumps(res, sort_keys=True, default=str)
        run_dir, ws = f.parent, f.parent / "workspace"
        if res.get("design") and not (res.get("renders") or {}).get("layout"):
            try:
                S = Session(kits.for_workspace(settings.get("pdk"), ws), ws)
                res["renders"] = render_design(S, res["design"], run_dir, show_drc=not res.get("drc_clean"))
            except Exception as e:
                res["renders"] = {"layout_problem": f"{type(e).__name__}: {e}"}
        res["target"] = _target_of(run_dir, res["case"])
        found = sorted((ws / "runs").glob("*/summary.json")) if (ws / "runs").exists() else []
        if found:
            parts = [json.loads(r.read_text()) for r in found]
            p = _added_up(parts)
            res.update({k: p[k] for k in ("price_usd", "price_how", "model_reported", "tokens")})
            res.update(_program_problem(parts))
        res = _gist(res)
        if json.dumps(res, sort_keys=True, default=str) != before:
            changed += 1
            f.write_text(json.dumps(res, indent=1, default=str))
        (run_dir / "SUMMARY.md").write_text(summary_page(res))
        results.append(res)
    write_results(folder, results, settings)
    out(f"{changed} run(s) brought up to date; {folder / 'RESULTS.md'} written again")
    return changed


def _gist(res: dict) -> dict:
    if res.get("program_problem") and not res.get("outcome", "").startswith("correct") \
            and "the agent program reported" not in (res.get("why") or ""):
        res["why"] = (res.get("why") + "; " if res.get("why") else "") + \
            "the agent program reported: " + res["program_problem"][:200]
    bits = [f"{res['case']} ({res['chosen_agent'] + ', ' if res.get('chosen_agent') else ''}{res['model']}, effort {res['effort']}, helpers {'on' if res['helpers'] else 'off'}): "
            f"{res.get('outcome', 'unfinished').upper()}"]
    if res.get("why") and not res.get("outcome", "").startswith("correct"):
        bits.append(res["why"])
    facts = [f"{res['minutes']} min"] + ([f"{res['cpu_seconds']:g} s CPU"] if res.get("cpu_seconds") is not None else [])
    if res.get("tokens") is not None:
        facts.append(f"{res['tokens'] / 1000:.0f}k tokens")
    if res.get("price_usd") is not None:
        facts.append(f"${res['price_usd']:.2f}")
    if res.get("tool_calls") is not None:
        facts.append(f"{res['tool_calls']} tool calls")
    if res.get("drc_runs") is not None:
        facts.append(f"{res['drc_runs']} DRC runs, {res['lvs_runs']} LVS runs, {res['status_checks']} status checks")
    if res.get("cells") is not None:
        facts.append(f"{res['cells']} cells")
    if res.get("area_um2") is not None:
        facts.append(f"{res['area_um2']} um2 layout, {res['nwell_area_um2']} um2 n-well")
    if res.get("stopped_by"):
        facts.append(f"stopped: {res['stopped_by']}")
    res["gist"] = "; ".join(bits) + ". " + ", ".join(facts) + "."
    return res


def summary_page(res: dict) -> str:
    rows = [("case", f"{res['case']} ({res['category']}): {res['title']}"), ("agent", res.get("assistant") or "?"),
            ("model / effort", f"{res['model']} / {res['effort']}"), ("helpers", "on" if res["helpers"] else "off"),
            ("result", res.get("outcome", "unfinished")), ("why", res.get("why", "")),
            ("minutes", res["minutes"]),
            ("CPU time on this computer (s)", "" if res.get("cpu_seconds") is None else
             f"{res['cpu_seconds']:g} ({res['cpu']['user']:g} user + {res['cpu']['system']:g} system)"),
            ("computer", computer_text(res.get("computer"))), ("tokens", res.get("tokens")),
            ("price at API prices (USD)", "" if res.get("price_how") is None else
             (f"{res['price_usd']:.4f} ({res['price_how']})" if res.get("price_usd") is not None
              else f"unknown: {res['price_how']}")),
            ("tool calls (failed)", f"{res.get('tool_calls')} ({res.get('failed_calls')})"),
            ("DRC runs / LVS runs / status checks", f"{res.get('drc_runs')} / {res.get('lvs_runs')} / {res.get('status_checks')}"),
            ("automatic helpers used", res.get("helper_calls")),
            ("DRC clean / LVS match", f"{res.get('drc_clean')} / {res.get('lvs_match')}"),
            ("cells", res.get("cells")), ("layout area (um2)", res.get("area_um2")),
            ("n-well area (um2)", res.get("nwell_area_um2")), ("stopped by a limit", res.get("stopped_by") or "no"),
            ("stopped by the agent program itself", res.get("program_problem") or "no")]
    text = [f"# {res['key']}", "", res["gist"], "", "| | |", "|---|---|"]
    text += [f"| {k} | {v if v is not None else ''} |" for k, v in rows]
    target = res.get("target") or {}
    if target.get("schematic"):
        text += ["", "## What it was asked to build", "",
                 f"The schematic of the case's [`design.v`]({target['verilog']}), as Yosys makes it with the kit's "
                 "cells; an agent's own schematic may differ and still be correct (the check compares behaviour).",
                 "", f"![what it was asked to build]({target['schematic']})", ""]
    pics = res.get("renders") or {}
    if pics.get("layout") or pics.get("schematic"):
        text += ["", "## The design as the run left it", ""]
        if pics.get("layout"):
            text += [f"![layout]({pics['layout']})" + (" (DRC markers drawn where rules are broken)"
                                                       if not res.get("drc_clean") else ""), ""]
        if pics.get("schematic"):
            text += [f"![schematic]({pics['schematic']})", ""]
    if res.get("check"):
        text += ["", "## The check against design.v", "", "```", res["check"]["text"], "```"]
    link = lambda p: f"[`{p}`]({p})" if p else "(none)"
    text += ["", "## Where to read more", "",
             "(Paths are relative to this file's folder, so it can be moved.)", "",
             f"* every step and every tool call, in order: {link(res.get('log'))}",
             f"* the agent's reasoning step by step: {link(res.get('reasoning'))}",
             f"* the run as data, with its tool calls and the designs as they ended: {link(res.get('agent_run'))}",
             f"* the request it was given: {link('prompt.txt')}; what the program printed: {link('agent.log')}",
             "* the workspace: [`workspace/`](workspace/) (open it in the page: "
             "`pixi run rhythmock --workspace \"<this folder>/workspace\" ui`)"]
    return "\n".join(text) + "\n"


def write_results(folder: Path, results: list[dict], settings: dict):
    (folder / "results.json").write_text(json.dumps(results, indent=1, default=str))
    head = ["case", "layout", "category", "agent", "model", "effort", "helpers", "result", "minutes", "CPU s", "tokens (k)", "price $", "tool calls",
            "DRC runs", "LVS runs", "status checks", "cells", "area um2", "n-well um2", "stopped by"]
    fmt = lambda v: "" if v is None else (f"{v / 1000:.0f}" if isinstance(v, int) and v > 10000 else str(v))
    try:
        from .testbattery_charts import write_charts
        charts = write_charts(folder, results)
    except Exception as e:                            # charts are a bonus: the tables never depend on them
        charts, chart_problem = [], f"{type(e).__name__}: {e}"
    else:
        chart_problem = None
    lines = [f"# Test battery results: {folder.name}", "",
             f"{len(results)} runs. Settings: limit {settings['minutes']} min per run"
             + (f", {settings['max_tokens']} tokens" if settings.get("max_tokens") else "")
             + (f", {settings['max_calls']} tool calls" if settings.get("max_calls") else "")
             + f"; SPICE check on {settings['spice_vectors']} steps"
             + f"; {settings.get('parallel') or 1} run(s) at the same time.",
             f"Computer: {computer_text(settings.get('computer'))}.", "",
             *([f"![{p.stem}](charts/{p.name})" for p in charts] + [""] if charts else
               [f"(No charts: {chart_problem})", ""] if chart_problem else []),
             "## By setup", "",
             "| agent | model | effort | helpers | runs | correct | wrong | unfinished | median minutes | median CPU s "
             "| total price $ |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    groups: dict = {}
    for r in results:
        groups.setdefault((r.get("assistant") or "default", r["model"], r["effort"], r["helpers"]), []).append(r)
    for (a, m, e, h), rs in sorted(groups.items(), key=lambda x: (x[0][0], x[0][1], x[0][2], not x[0][3])):
        ok = sum(r.get("outcome", "").startswith("correct") for r in rs)
        wrong = sum(r.get("outcome") == "wrong" for r in rs)
        mins = sorted(r["minutes"] for r in rs)
        cpus = sorted(r["cpu_seconds"] for r in rs if r.get("cpu_seconds") is not None)
        priced = [r["price_usd"] for r in rs if r.get("price_usd") is not None]
        total = (f"{sum(priced):.2f}" + ("" if len(priced) == len(rs) else f" ({len(priced)} of {len(rs)} runs)")
                 if priced else "")
        lines.append(f"| {a} | {m} | {e} | {'on' if h else 'off'} | {len(rs)} | {ok} | {wrong} | {len(rs) - ok - wrong} | "
                     f"{mins[len(mins) // 2]} | {cpus[len(cpus) // 2] if cpus else ''} | {total} |")
    lines += ["", "## Every run", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in sorted(results, key=lambda r: (r["category"], r["case"], r.get("assistant") or "", r["model"], r["effort"],
                                            not r["helpers"])):
        tok = r.get("tokens")
        pic = (r.get("renders") or {}).get("layout")
        thumb = f'<a href="runs/{r["key"]}/{pic}"><img src="runs/{r["key"]}/{pic}" width="120"></a>' if pic else ""
        cells = [f"[{r['case']}](runs/{r['key']}/SUMMARY.md)", thumb, r["category"] + (f"/{r['group']}" if r.get("group") else ""), r.get("assistant") or "default", r["model"], r["effort"],
                 "on" if r["helpers"] else "off", r.get("outcome", "unfinished"), r["minutes"], r.get("cpu_seconds"),
                 f"{tok / 1000:.0f}" if tok is not None else "",
                 f"{r['price_usd']:.2f}" if r.get("price_usd") is not None else "",
                 f"{r.get('tool_calls', '')} ({r.get('failed_calls', '')})",
                 r.get("drc_runs"), r.get("lvs_runs"), r.get("status_checks"), r.get("cells"), r.get("area_um2"),
                 r.get("nwell_area_um2"), r.get("stopped_by") or ""]
        lines.append("| " + " | ".join(fmt(v) if not isinstance(v, str) else v for v in cells) + " |")
    stopped = [r for r in results if r.get("program_problem") and not r.get("outcome", "").startswith("correct")]
    if stopped:
        lines += ["", "## Stopped by the agent program itself", "",
                  f"{len(stopped)} run(s) ended for a reason inside the agent program or its provider (a permission "
                  "it refused itself, sign-in, the provider's own error), not because of the agent's work. Their "
                  "grade says little about the model; fix the program's setup and run them again.", "",
                  "| run | what the agent program reported |", "|---|---|"]
        lines += [f"| [{r['key']}](runs/{r['key']}/SUMMARY.md) | " + r["program_problem"].replace("|", "/") + " |"
                  for r in sorted(stopped, key=lambda r: r["key"])]
    lines += _cases_section(folder, results)
    lines += ["", "## What the columns mean", "", DEFINITIONS,
              "Each run's own page (the case name above) has its summary, the check's full answer, and where its "
              "complete log and the agent's step-by-step reasoning are."]
    lines += ["", "## Where everything is", "",
              "Paths are relative to this page's folder, so the folder can be moved or copied whole.", "",
              "* this page: `RESULTS.md`; the same as data: [`results.json`](results.json); the settings and "
              "the plan: [`battery.json`](battery.json)",
              *([f"* the charts: [`charts/`](charts/) ({', '.join(p.name for p in charts)})"] if charts else []),
              *(["* what each case asks for: [`cases`](cases)`/<case>/`: its `design.v` and `schematic.svg`"]
                if (folder / "cases").exists() else []),
              "* every run: [`runs`](runs)`/<run>/`: `SUMMARY.md`, `result.json`, `agent.log`, `prompt.txt`, "
              "the design's pictures (`layout.png`, `schematic.svg`), "
              "and its workspace with the agent's full log (`report.txt`), its reasoning (`verbose-log.txt`), "
              "its tool calls and its designs as they ended",
              *(["* runs stopped half-way, kept as they were: [`stopped/`](stopped/)"]
                if (folder / "stopped").exists() else [])]
    (folder / "RESULTS.md").write_text("\n".join(lines) + "\n")
    return charts


def _cases_section(folder: Path, results: list[dict]) -> list[str]:
    """RESULTS.md: each case once, with the schematic of what it asks for."""
    try:
        made = json.loads((folder / "cases" / "cases.json").read_text())
    except (OSError, ValueError):
        return []
    names = list(dict.fromkeys(r["case"] for r in sorted(results, key=lambda r: (r["category"], r["case"]))))
    if not any(n in made for n in names):
        return []
    lines = ["", "## What each case asks for", "",
             "The schematic of each case's `design.v` as Yosys makes it with the kit's cells (click for the full "
             "picture). An agent's own schematic may differ and still be correct: the check compares behaviour.", ""]
    for n in names:
        t = made.get(n) or {}
        head = f"### {n}" + (f": {t['title']}" if t.get("title") else "")
        cells = f" ({t['cells']} cells)" if t.get("cells") is not None else ""
        lines += [head, "", f"[`design.v`]({t.get('verilog', f'cases/{n}/design.v')}){cells}", ""]
        if t.get("schematic"):
            lines += [f'<a href="{t["schematic"]}"><img src="{t["schematic"]}" width="480"></a>', ""]
        elif t.get("problem"):
            lines += [f"(no schematic: {t['problem']})", ""]
    return lines


# ====================================================================== from the web page
# The page's "Test battery" section (AI agents tab) starts the same script in the
# background (tools/run_test_battery.py, as `pixi run test-battery` does), with the same
# options, and reads its folder for progress. The script keeps running if the page closes.

SCRIPT = Path(__file__).resolve().parents[2] / "tools" / "run_test_battery.py"
_STARTED: dict[int, subprocess.Popen] = {}           # this server's own, so finished ones are reaped


def results_root() -> Path:
    from .userdata import user_data
    return user_data() / "test-battery"


def use_text(row: dict) -> str:
    """One program row of the page's form, as --use writes it."""
    models, efforts = (row.get("models") or "").strip(), (row.get("efforts") or "").strip()
    return f"{row.get('assistant', '').strip()}: {models} @ {efforts}"


def form_options(form: dict) -> list[str]:
    """The page's form as the script's options (the same names)."""
    args = []
    if form.get("cases"):
        args += ["--cases", *[str(c) for c in form["cases"]]]
    for row in form.get("use") or []:
        args += ["--use", use_text(row)]
    args += ["--helpers", form.get("helpers") or "on"]
    for opt, key in (("--minutes", "minutes"), ("--max-tokens", "max_tokens"), ("--max-calls", "max_calls"),
                     ("--parallel", "parallel")):
        if form.get(key) not in (None, ""):
            args += [opt, str(form[key])]
    return args


def form_plan(form: dict) -> list[dict]:
    uses = [parse_use(use_text(r)) for r in form.get("use") or []]
    if not uses:
        raise CaseError("choose at least one agent program")
    helpers = {"on": [True], "off": [False], "both": [True, False]}[form.get("helpers") or "on"]
    return plan(cases(form.get("cases") or None), uses, helpers)


def folder_of(name: str) -> Path:
    folder = results_root() / str(name)
    if "/" in str(name) or "\\" in str(name) or str(name).startswith(".") or not (folder / "battery.json").exists() \
            and not (folder / "process.json").exists():
        raise CaseError(f"no test battery called {name!r} in {results_root()}")
    return folder


def start(form: dict, assistants_path: str | None = None) -> dict:
    """Start a test battery in the background; refused (CaseError) when a chosen program
    cannot run. Returns its folder and the complete command to follow it."""
    combos = form_plan(form)
    problems = check_programs(combos, assistants_path)
    if problems:
        raise CaseError("Not started:\n" + "\n".join(problems))
    word = _safe(str(form.get("name") or "test"))
    folder = results_root() / f"{time.strftime('%Y%m%d-%H%M')}-{word}"
    k = 2
    while folder.exists():
        folder = results_root() / f"{time.strftime('%Y%m%d-%H%M')}-{word}-{k}"
        k += 1
    args = form_options(form) + ["--name", word, "--folder", str(folder)]
    return _launch(folder, args, assistants_path, len(combos))


def queue_add_form(form: dict, assistants_path: str | None = None) -> dict:
    """The page's form as a battery waiting at the end of the queue (planned as start()
    plans it, run later by the queue)."""
    combos = form_plan(form)
    problems = check_programs(combos, assistants_path)
    if problems:
        raise CaseError("Not queued:\n" + "\n".join(problems))
    word = _safe(str(form.get("name") or "test"))
    folder = results_root() / f"{time.strftime('%Y%m%d-%H%M')}-{word}"
    k = 2
    while folder.exists():
        folder = results_root() / f"{time.strftime('%Y%m%d-%H%M')}-{word}-{k}"
        k += 1
    num = lambda key, kind: kind(form[key]) if form.get(key) not in (None, "") else None
    prepare(folder, combos, assistant=None, assistants_path=assistants_path, minutes=num("minutes", float) or 30.0,
            max_tokens=num("max_tokens", int), max_calls=num("max_calls", int), spice_vectors=24, pdk=None,
            parallel=num("parallel", int) or default_parallel())
    names = queue_add(folder)
    return {"name": folder.name, "position": names.index(folder.name) + 1, "queued": len(names), "runs": len(combos)}


def resume(name: str, assistants_path: str | None = None) -> dict:
    """Carry on with a test battery that was stopped: the runs it has not finished."""
    folder = folder_of(name)
    if running(folder):
        raise CaseError(f"{name} is still running")
    combos, _ = saved_plan(folder)
    return _launch(folder, ["--resume", str(folder)], assistants_path, len(combos))


def _relay_env() -> dict:
    from . import agent_pause
    return agent_pause.relay_env()


def _launch(folder: Path, args: list[str], assistants_path: str | None, n: int) -> dict:
    folder.mkdir(parents=True, exist_ok=True)
    if assistants_path:                               # the page's agent list, also when carrying on
        args += ["--assistants", str(assistants_path)]
    log = folder / "test-battery.log"
    with open(log, "a") as fh:
        fh.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')}: started from the web page =====\n")
        fh.flush()
        p = subprocess.Popen([sys.executable, str(SCRIPT), *args], cwd=str(SCRIPT.parents[2]), stdout=fh,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
                             env={**os.environ, "PYTHONUNBUFFERED": "1", **_relay_env()})
    _STARTED[p.pid] = p
    (folder / "process.json").write_text(json.dumps({"pid": p.pid, "started": time.time()}))
    return {"name": folder.name, "folder": str(folder), "runs": n, "log": str(log),
            "follow": f'tail -f "{log}"'}


def running(folder: Path) -> bool:
    try:
        pid = json.loads((folder / "process.json").read_text())["pid"]
    except (OSError, ValueError, KeyError):
        return False
    if pid in _STARTED:
        return _STARTED[pid].poll() is None
    try:                                              # started by an earlier server: is it still that script?
        return "run_test_battery" in Path(f"/proc/{pid}/cmdline").read_bytes().decode(errors="replace")
    except OSError:
        return False


def stop(name: str) -> dict:
    """Stop a running test battery: the agent of the current run is stopped (as with Ctrl+C)
    and nothing more starts. A second stop ends it at once."""
    folder = folder_of(name)
    if not running(folder):
        return {"stopped": False, "why": "it is not running"}
    info = json.loads((folder / "process.json").read_text())
    sig = signal.SIGTERM if info.get("stop_asked") else signal.SIGINT
    try:
        os.killpg(info["pid"], sig)
    except OSError:
        os.kill(info["pid"], sig)
    info["stop_asked"] = time.time()
    (folder / "process.json").write_text(json.dumps(info))
    return {"stopped": True, "how": "at once" if sig == signal.SIGTERM else "after the current agent stops"}


def pause_file(folder: Path) -> Path:
    return Path(folder) / "pause.json"


def pause(name: str) -> dict:
    """Pause a test battery: its runs in progress stop now and are kept as paused (each
    continues in its agent's own conversation when the battery carries on), and nothing new
    starts. Works whether it was started from the page, a terminal or the queue (then the
    queue pauses too)."""
    folder = folder_of(name)
    if finished(folder):
        return {"pausing": False, "why": "it has finished"}
    pause_file(folder).write_text(json.dumps({"asked": time.time()}))
    try:
        by_queue = json.loads((folder / "process.json").read_text()).get("queue")
    except (OSError, ValueError):
        by_queue = False
    if by_queue and queue_running():
        pause_file(results_root() / "queue-process").write_text(json.dumps({"asked": time.time()}))
    return {"pausing": True, "running": running(folder) or bool(by_queue and queue_running()),
            "how": "the runs in progress stop now and are kept as paused; nothing new starts" +
                   ("; the queue pauses too" if by_queue else "")}


def overview() -> list[dict]:
    """The test batteries in USER-DATA/test-battery, newest first, with their progress."""
    root = results_root()
    out = []
    for folder in sorted((f for f in root.glob("*") if f.is_dir() and f.name != "queue-process"),
                         reverse=True) if root.exists() else []:
        try:
            saved = json.loads((folder / "battery.json").read_text())
        except (OSError, ValueError):
            if not (folder / "process.json").exists():
                continue
            saved = {"runs": []}
        done = sum((folder / "runs" / k / "result.json").exists() for k in saved["runs"])
        is_running = running(folder)
        state = "running" if is_running else ("finished" if saved["runs"] and done == len(saved["runs"]) else
                                              "queued" if folder.name in queue_names() else "stopped")
        if is_running and (folder / "waiting.json").exists():
            state = "waiting for the usage limit"
        paused_runs = sum(_paused(folder / "runs" / k) is not None for k in saved["runs"])
        if state != "finished" and (pause_file(folder).exists() or paused_runs):
            state = "pausing" if is_running and pause_file(folder).exists() else \
                "paused" if not is_running else state
        out.append({"name": folder.name, "started": saved.get("started"), "runs": len(saved["runs"]), "done": done,
                    "running": is_running, "state": state})
    return out


def progress(name: str) -> dict:
    """One test battery: every run with its result so far, the end of its log, and its
    results page once written."""
    folder = folder_of(name)
    try:
        combos, settings = saved_plan(folder)
    except (OSError, ValueError, KeyError):
        combos, settings = [], {}
    is_running = running(folder)
    runs = []
    for c in combos:
        f = folder / "runs" / c["key"] / "result.json"
        if f.exists():
            r = json.loads(f.read_text())
            runs.append({"key": c["key"], "state": "done", "outcome": r.get("outcome", "unfinished"), "gist": r.get("gist"),
                         "picture": (folder / "runs" / c["key"] / "layout.png").is_file(),
                         "workspace": (folder / "runs" / c["key"] / "workspace").is_dir()})
        else:
            # paused until it continues (its paused.json goes when it does)
            state = "paused" if _paused(folder / "runs" / c["key"]) else \
                "running" if is_running and (folder / "runs" / c["key"]).exists() else "waiting"
            runs.append({"key": c["key"], "state": state, "outcome": None, "gist": None,
                         "log": str(folder / "runs" / c["key"] / "agent.log") if state == "running" else None})
    log = folder / "test-battery.log"
    tail = log.read_text(errors="replace").splitlines()[-25:] if log.exists() else []
    page = folder / "RESULTS.md"
    try:
        waiting = json.loads((folder / "waiting.json").read_text()) if is_running else None
    except (OSError, ValueError):
        waiting = None
    if waiting:
        from . import limits
        waiting["text"] = (f"waiting for the usage limit until {limits.describe(waiting.get('until'))}: "
                           f"{waiting.get('why')}")
    return {"name": name, "folder": str(folder), "running": is_running, "settings": settings, "runs": runs,
            "waiting": waiting,
            "computer": computer_text((settings or {}).get("computer")) if (settings or {}).get("computer") else None,
            "log": str(log), "follow": f'tail -f "{log}"', "log_tail": "\n".join(tail),
            "results_page": str(page) if page.exists() else None,
            "results": page.read_text() if page.exists() else None,
            "charts": sorted(p.name for p in (folder / "charts").glob("*.png")) if (folder / "charts").exists() else [],
            "where": where_text(folder) if page.exists() else None}


def open_run(name: str, key: str) -> str:
    """A finished run's workspace, copied into the workspaces so it can be opened in the page
    (designs, inputs and its kit); the test battery's own copy stays as it was graded. The
    copy's name says where it came from; a second call returns the copy made before. Returns
    the workspace's name."""
    from . import workspaces as W
    folder = folder_of(name)
    run = folder / "runs" / key
    if "/" in key or ".." in key or not (run / "result.json").is_file():
        raise CaseError(f"{name} has no finished run {key!r}")
    if not (run / "workspace").is_dir():
        raise CaseError(f"the run {key} has no workspace")
    wname = re.sub(r"[^A-Za-z0-9_.-]+", "-", f"tb-{name}-{key.replace('__', '-')}").strip("-.")[:120]
    if not (W.root() / wname).exists():
        W.create(wname, run / "workspace")
    return wname


def picture(name: str, key: str) -> bytes:
    """A finished run's layout picture (runs/<key>/layout.png)."""
    path = folder_of(name) / "runs" / key / "layout.png"
    if "/" in key or ".." in key or not path.is_file():
        raise CaseError(f"no picture of the run {key!r} in {name}")
    return path.read_bytes()


# ---------------------------------------------------------------------- the queue
# Test batteries waiting their turn, most important first: one process runs them one after
# another (`pixi run test-battery --queue`, or Start the queue on the page). A usage limit
# holds it until the limit resets; if the allowance runs out for good, the most important
# batteries were run first. queue.json in the results folder: {"batteries": [names]}.

def queue_file() -> Path:
    return results_root() / "queue.json"


def queue_names() -> list[str]:
    try:
        return [str(n) for n in json.loads(queue_file().read_text()).get("batteries", [])]
    except (OSError, ValueError, AttributeError):
        return []


def _queue_write(names: list[str]):
    f = queue_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"queue.json.tmp{os.getpid()}")
    tmp.write_text(json.dumps({"batteries": list(dict.fromkeys(names))}, indent=1))
    os.replace(tmp, f)


def queue_add(folder: Path) -> list[str]:
    """Put a prepared battery (its folder with battery.json) at the end of the queue."""
    names = queue_names()
    if folder.name not in names:
        names.append(folder.name)
    _queue_write(names)
    return names


def queue_move(name: str, where: str) -> list[str]:
    """where: up, down, top, bottom or remove (the battery's folder stays)."""
    names = queue_names()
    if name not in names:
        raise CaseError(f"{name} is not in the queue")
    i = names.index(name)
    names.pop(i)
    if where != "remove":
        j = {"up": max(0, i - 1), "down": min(len(names), i + 1), "top": 0, "bottom": len(names)}.get(where)
        if j is None:
            raise CaseError(f"move it up, down, top, bottom or remove, not {where!r}")
        names.insert(j, name)
    _queue_write(names)
    return names


def finished(folder: Path) -> bool:
    try:
        keys = json.loads((folder / "battery.json").read_text())["runs"]
    except (OSError, ValueError, KeyError):
        return False
    return bool(keys) and all((folder / "runs" / k / "result.json").exists() for k in keys)


def queue_view() -> dict:
    """The queue in order, with each battery's progress, and whether it is being run."""
    by = {b["name"]: b for b in overview()}
    items = [by.get(n) or {"name": n, "state": "missing", "runs": 0, "done": 0} for n in queue_names()]
    return {"batteries": items, "running": queue_running(), "log": str(results_root() / "queue.log")}


def queue_running() -> bool:
    return running(results_root() / "queue-process")


def run_queue(out=print, stop_when_empty: bool = True) -> int:
    """Run the queue: the first battery not finished, then the next (the order is read
    again after each, so it can be changed meanwhile), until none is left. A stop (Ctrl+C,
    the page's Stop) ends the queue; what is not finished stays queued. A pause (queue_pause)
    pauses the battery in progress (its running runs are kept as paused) and ends the queue;
    started again, the queue continues them first."""
    done_any = 0
    asked = pause_file(results_root() / "queue-process")
    asked.unlink(missing_ok=True)                     # a pause from before this start is over
    while True:
        if asked.exists():
            asked.unlink(missing_ok=True)
            out("The queue paused; what is not finished stays queued. Carry on: pixi run test-battery --queue")
            return 0
        todo = [n for n in queue_names() if (results_root() / n / "battery.json").exists()
                and not finished(results_root() / n)]
        if not todo:
            out("The queue is empty: every queued test battery is finished." if done_any else "Nothing is queued.")
            return 0
        folder = results_root() / todo[0]
        combos, saved = saved_plan(folder)
        out(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')}: test battery {folder.name} "
            f"({len(todo)} in the queue, this one first) =====")
        (folder / "process.json").write_text(json.dumps({"pid": os.getpid(), "started": time.time(), "queue": True}))
        try:
            done = run_battery(folder, combos, assistant=saved["assistant"], assistants_path=saved.get("assistants"),
                               minutes=saved["minutes"], max_tokens=saved["max_tokens"], max_calls=saved["max_calls"],
                               spice_vectors=saved["spice_vectors"], pdk=saved.get("pdk"),
                               parallel=saved.get("parallel") or 1, out=out)
        except KeyboardInterrupt:
            out(f"\nThe queue stopped during {folder.name}; it stays queued. Carry on: pixi run test-battery --queue")
            return 130
        done_any += 1
        out(f"{folder.name}: {done['runs']} run(s) graded.\n" + where_text(folder))
        if done.get("paused"):
            asked.unlink(missing_ok=True)
            out("The queue paused; what is not finished stays queued, its paused runs continue first. "
                "Carry on: pixi run test-battery --queue")
            return 0
        if not finished(folder):              # stopped by a cut-off without waiting, or a failure: do not loop on it
            out(f"{folder.name} did not finish; the queue stops here. Carry on: pixi run test-battery --queue")
            return 1


def queue_start(assistants_path: str | None = None) -> dict:
    """Run the queue in the background (from the page)."""
    if queue_running():
        raise CaseError("the queue is running already")
    if not any(not finished(results_root() / n) for n in queue_names()):
        raise CaseError("nothing is waiting in the queue: add a test battery to it first")
    marker = results_root() / "queue-process"
    marker.mkdir(parents=True, exist_ok=True)
    log = results_root() / "queue.log"
    with open(log, "a") as fh:
        fh.write(f"\n===== {time.strftime('%Y-%m-%d %H:%M:%S')}: the queue started from the web page =====\n")
        fh.flush()
        p = subprocess.Popen([sys.executable, str(SCRIPT), "--queue"], cwd=str(SCRIPT.parents[2]), stdout=fh,
                             stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, start_new_session=True,
                             env={**os.environ, "PYTHONUNBUFFERED": "1", **_relay_env()})
    _STARTED[p.pid] = p
    (marker / "process.json").write_text(json.dumps({"pid": p.pid, "started": time.time()}))
    return {"log": str(log), "follow": f'tail -f "{log}"'}


def queue_stop() -> dict:
    marker = results_root() / "queue-process"
    if not queue_running():
        return {"stopped": False, "why": "the queue is not running"}
    info = json.loads((marker / "process.json").read_text())
    sig = signal.SIGTERM if info.get("stop_asked") else signal.SIGINT
    try:
        os.killpg(info["pid"], sig)
    except OSError:
        os.kill(info["pid"], sig)
    info["stop_asked"] = time.time()
    (marker / "process.json").write_text(json.dumps(info))
    return {"stopped": True, "how": "after the running agent has written its report" if sig == signal.SIGINT
            else "at once"}


def queue_pause() -> dict:
    """Pause the queue: its test battery in progress pauses (pause()), and no other starts."""
    if not queue_running():
        return {"pausing": False, "why": "the queue is not running"}
    pause_file(results_root() / "queue-process").write_text(json.dumps({"asked": time.time()}))
    current = next((n for n in queue_names() if running(results_root() / n)), None)
    if current:
        pause_file(results_root() / current).write_text(json.dumps({"asked": time.time()}))
    return {"pausing": True, "battery": current,
            "how": "the runs in progress stop now and are kept as paused; the queue stops; started again, it "
                   "continues them first"}


def chart(name: str, file: str) -> bytes:
    """One chart of a test battery (only the PNG files in its charts/ folder)."""
    if not re.fullmatch(r"[a-z]+\.png", file or ""):
        raise CaseError(f"no chart called {file!r}")
    path = folder_of(name) / "charts" / file
    if not path.is_file():
        raise CaseError(f"no chart called {file!r} in {name}")
    return path.read_bytes()
