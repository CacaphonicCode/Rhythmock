"""The test battery of Verilog test cases for agent experiments (rhythmock/test-battery/).

Each case is a folder `cases/<category>/<name>/` with
    design.v    the Verilog: the reference the result is graded against
    tb.v        a self-checking testbench (module `tb`; prints PASS or FAIL)
    case.toml   top (module), title, kind (combinational | sequential), and for a
                sequential one its clock and its reset (synchronous, active when 1)

The categories are plain labels, in order: 1-trivial, 2-simple, 3-moderate, 4-larger.
`cases(select)` picks cases by category or name, so that a part of the test battery can be
run alone.
"""
from __future__ import annotations

import fnmatch
import tomllib
from pathlib import Path

HERE = Path(__file__).resolve().parents[2] / "test-battery"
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


# ====================================================================== running it
# `pixi run test-battery` (tools/run_test_battery.py) runs an agent on chosen cases, with chosen models,
# effort levels and with or without the automatic helpers; every run is graded here,
# against the case's own design.v, never against the agent's word or its copy.

import itertools
import json
import os
import re
import subprocess
import sys
import time

PROMPT = """Implement the provided Verilog file design.v (top module {top}) as a layout that is correct and \
passes every check. Name the design {top}. The provided testbench tb.v checks the Verilog \
(verilog_simulate with it, and design.v as the design's Verilog).{memory}
Do not change design.v or tb.v: your result is graded against the original files, with a proof that \
the layout does what design.v says (the tool verify_against_verilog; you may run it yourself).{helpers}"""
MEMORY = (" The design has memory: {clock} is the clock and {reset} a synchronous reset (active when 1).")
NO_HELPERS = ("\nThe automatic placement and routing tools are not available in this run: place the cells and "
              "draw the wiring yourself.")

DEFINITIONS = """\
* **result**: *correct* = the layout is proven to do what `design.v` says (Yosys proof on
  the schematic, LVS from the layout to the schematic, the layout in SPICE agrees with
  the Verilog's values); *correct for N cycles* = the same, but for designs with memory
  the proof covers only N clock cycles after reset (it did not close); *wrong* = one of
  them shows a difference; *unfinished* = no layout, or DRC or LVS fails, so the question
  cannot be decided. Graded by rhythmock after the run, whatever the agent said.
* **DRC clean / LVS**: the design's state when the run ended (`design_status`).
* **minutes**: the whole run, start to end. **tokens**: as the agent program reports
  them, input (cache reads included) + output; blank when the program reports none.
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
    by_name = {c["name"]: c for c in cases()}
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
        elif A.fixed_address(a) and autorun._listening(8765):
            problems.append(f'"{a["name"]}" is connected to rhythmock once, at http://127.0.0.1:8765/mcp, and that '
                            "address is in use (normally by the page, pixi run ui): its runs would work on the "
                            "page's open workspace. Run its test battery from the command line with the page "
                            "stopped. (Claude Code is given the address on each run and can run from the page.)")
    return problems


def run_battery(folder: Path, combos: list[dict], *, assistant: str | None, assistants_path: str | None,
                minutes: float, max_tokens: int | None, max_calls: int | None, spice_vectors: int,
                pdk: str | None = None, out=print) -> dict:
    """Run every combination not done yet in `folder` (so a stopped battery resumes), grade
    each, and write RESULTS.md / results.json over all runs."""
    folder.mkdir(parents=True, exist_ok=True)
    meta = folder / "battery.json"
    settings = {"assistant": assistant, "assistants": assistants_path, "minutes": minutes, "max_tokens": max_tokens,
                "max_calls": max_calls, "spice_vectors": spice_vectors, "pdk": pdk}
    if not meta.exists():
        meta.write_text(json.dumps({"started": time.strftime("%Y-%m-%d %H:%M:%S"), "settings": settings,
                                    "runs": [c["key"] for c in combos],
                                    "plan": [{**c, "case": c["case"]["name"]} for c in combos]}, indent=1))
    for k, c in enumerate(combos, 1):
        run_dir = folder / "runs" / c["key"]
        if (run_dir / "result.json").exists():
            out(f"[{k}/{len(combos)}] {c['key']}: done before, kept")
            continue
        out(f"[{k}/{len(combos)}] {c['key']}: running (log: {run_dir / 'agent.log'})")
        res = run_one(run_dir, c, assistant=c.get("assistant") or assistant, assistants_path=assistants_path, minutes=minutes,
                      max_tokens=max_tokens, max_calls=max_calls, spice_vectors=spice_vectors, pdk=pdk)
        out(f"    {res['gist']}")
    results = [json.loads((folder / "runs" / c["key"] / "result.json").read_text()) for c in combos
               if (folder / "runs" / c["key"] / "result.json").exists()]
    write_results(folder, results, settings)
    return {"folder": str(folder), "runs": len(results), "results_page": str(folder / "RESULTS.md")}


def run_one(run_dir: Path, c: dict, *, assistant, assistants_path, minutes, max_tokens, max_calls, spice_vectors,
            pdk=None) -> dict:
    case = c["case"]
    ws = run_dir / "workspace"
    run_dir.mkdir(parents=True, exist_ok=True)
    memory = MEMORY.format(clock=case["clock"], reset=case["reset"]) if case["kind"] == "sequential" else ""
    prompt = PROMPT.format(top=case["top"], memory=memory, helpers="" if c["helpers"] else NO_HELPERS)
    (run_dir / "prompt.txt").write_text(prompt + "\n")
    cmd = [sys.executable, "-m", "rhythmock", *(["--pdk", pdk] if pdk else []), "--workspace", str(ws), "agent",
           "prompt", "--prompt-file", str(run_dir / "prompt.txt"), "-f", str(case["design"]), "-f", str(case["tb"]),
           "--ui-port", "0", "--no-snapshot", "--timeout", str(minutes * 60)]
    for flag, value in (("-a", assistant), ("-m", c["model"]), ("-e", c["effort"]), ("--assistants", assistants_path),
                        ("--max-tokens", max_tokens), ("--max-calls", max_calls)):
        if value:
            cmd += [flag, str(value)]
    if not c["helpers"]:
        cmd.append("--no-helpers")
    t0 = time.time()
    with open(run_dir / "agent.log", "w") as log:
        try:
            p = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=minutes * 60 + 600)
            code = p.returncode
        except subprocess.TimeoutExpired:
            code = None
    res = grade(run_dir, c, ws, code, time.time() - t0, spice_vectors, pdk)
    (run_dir / "result.json").write_text(json.dumps(res, indent=1, default=str))
    (run_dir / "SUMMARY.md").write_text(summary_page(res))
    return res


def grade(run_dir: Path, c: dict, ws: Path, code, seconds: float, spice_vectors: int, pdk=None) -> dict:
    """What the run achieved, checked by rhythmock: the design against the case's design.v."""
    from . import kits
    from .api import Session
    case = c["case"]
    res = {"key": c["key"], "case": case["name"], "category": case["category"], "title": case["title"],
           "chosen_agent": c.get("assistant"), "assistant": c.get("assistant") or "default",
           "model": c["model"] or "default", "effort": c["effort"] or "default", "helpers": c["helpers"],
           "exit_code": code, "minutes": round(seconds / 60, 1), "run_folder": str(run_dir)}
    runs = sorted((ws / "runs").glob("*/summary.json")) if (ws / "runs").exists() else []
    if runs:
        s = json.loads(runs[-1].read_text())
        res.update(agent_run=str(runs[-1].parent), tokens=s.get("tokens_used"), stopped_by=s.get("stopped_by_limit"),
                   tool_calls=(s.get("calls") or {}).get("n"), failed_calls=(s.get("calls") or {}).get("failed"),
                   assistant=s.get("assistant"), log=str(runs[-1].parent / "report.txt"),
                   reasoning=str(runs[-1].parent / "verbose-log.txt"))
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
               lvs_match=bool((st.get("lvs") or {}).get("match")))
    if S.has_schematic(design):
        res["cells"] = sum(S.sch(design).summary().get("cell_counts", {}).values())
    lay = S.lay(design)
    box = lay.bbox()
    res["area_um2"] = round((box[2] - box[0]) * (box[3] - box[1]), 2) if box else None
    well = next((l for l in ("nwell", "Nwell", "NWELL") if l in S.pdk.tech.functions or l in lay.regions()), None)
    res["nwell_area_um2"] = round(lay.regions()[well].area() * S.pdk.dbu ** 2, 2) if well and well in lay.regions() \
        else (0.0 if box else None)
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
        res["why"] = "the logic is right but DRC is not clean"
    res.setdefault("why", v["verdict"])
    return _gist(res)


def _gist(res: dict) -> dict:
    bits = [f"{res['case']} ({res['chosen_agent'] + ', ' if res.get('chosen_agent') else ''}{res['model']}, effort {res['effort']}, helpers {'on' if res['helpers'] else 'off'}): "
            f"{res.get('outcome', 'unfinished').upper()}"]
    if res.get("why") and not res.get("outcome", "").startswith("correct"):
        bits.append(res["why"])
    facts = [f"{res['minutes']} min"]
    if res.get("tokens") is not None:
        facts.append(f"{res['tokens'] / 1000:.0f}k tokens")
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
            ("minutes", res["minutes"]), ("tokens", res.get("tokens")),
            ("tool calls (failed)", f"{res.get('tool_calls')} ({res.get('failed_calls')})"),
            ("DRC runs / LVS runs / status checks", f"{res.get('drc_runs')} / {res.get('lvs_runs')} / {res.get('status_checks')}"),
            ("automatic helpers used", res.get("helper_calls")),
            ("DRC clean / LVS match", f"{res.get('drc_clean')} / {res.get('lvs_match')}"),
            ("cells", res.get("cells")), ("layout area (um2)", res.get("area_um2")),
            ("n-well area (um2)", res.get("nwell_area_um2")), ("stopped by a limit", res.get("stopped_by") or "no")]
    text = [f"# {res['key']}", "", res["gist"], "", "| | |", "|---|---|"]
    text += [f"| {k} | {v if v is not None else ''} |" for k, v in rows]
    if res.get("check"):
        text += ["", "## The check against design.v", "", "```", res["check"]["text"], "```"]
    text += ["", "## Where to read more", "",
             f"* every step and every tool call, in order: `{res.get('log', '(none)')}`",
             f"* the agent's reasoning step by step: `{res.get('reasoning', '(none)')}`",
             f"* the request it was given: `{Path(res['run_folder']) / 'prompt.txt'}`",
             f"* the workspace (open it: `pixi run rhythmock --workspace \"{Path(res['run_folder']) / 'workspace'}\" ui`)"]
    return "\n".join(text) + "\n"


def write_results(folder: Path, results: list[dict], settings: dict):
    (folder / "results.json").write_text(json.dumps(results, indent=1, default=str))
    head = ["case", "category", "agent", "model", "effort", "helpers", "result", "minutes", "tokens (k)", "tool calls",
            "DRC runs", "LVS runs", "status checks", "cells", "area um2", "n-well um2", "stopped by"]
    fmt = lambda v: "" if v is None else (f"{v / 1000:.0f}" if isinstance(v, int) and v > 10000 else str(v))
    lines = [f"# Test battery results: {folder.name}", "",
             f"{len(results)} runs. Settings: limit {settings['minutes']} min per run"
             + (f", {settings['max_tokens']} tokens" if settings.get("max_tokens") else "")
             + (f", {settings['max_calls']} tool calls" if settings.get("max_calls") else "")
             + f"; SPICE check on {settings['spice_vectors']} steps.", "",
             "## By setup", "",
             "| agent | model | effort | helpers | runs | correct | wrong | unfinished | median minutes |",
             "|---|---|---|---|---|---|---|---|---|"]
    groups: dict = {}
    for r in results:
        groups.setdefault((r.get("assistant") or "default", r["model"], r["effort"], r["helpers"]), []).append(r)
    for (a, m, e, h), rs in sorted(groups.items(), key=lambda x: (x[0][0], x[0][1], x[0][2], not x[0][3])):
        ok = sum(r.get("outcome", "").startswith("correct") for r in rs)
        wrong = sum(r.get("outcome") == "wrong" for r in rs)
        mins = sorted(r["minutes"] for r in rs)
        lines.append(f"| {a} | {m} | {e} | {'on' if h else 'off'} | {len(rs)} | {ok} | {wrong} | {len(rs) - ok - wrong} | "
                     f"{mins[len(mins) // 2]} |")
    lines += ["", "## Every run", "", "| " + " | ".join(head) + " |", "|" + "---|" * len(head)]
    for r in sorted(results, key=lambda r: (r["category"], r["case"], r.get("assistant") or "", r["model"], r["effort"],
                                            not r["helpers"])):
        tok = r.get("tokens")
        cells = [f"[{r['case']}](runs/{r['key']}/SUMMARY.md)", r["category"], r.get("assistant") or "default", r["model"], r["effort"],
                 "on" if r["helpers"] else "off", r.get("outcome", "unfinished"), r["minutes"],
                 f"{tok / 1000:.0f}" if tok is not None else "", f"{r.get('tool_calls', '')} ({r.get('failed_calls', '')})",
                 r.get("drc_runs"), r.get("lvs_runs"), r.get("status_checks"), r.get("cells"), r.get("area_um2"),
                 r.get("nwell_area_um2"), r.get("stopped_by") or ""]
        lines.append("| " + " | ".join(fmt(v) if not isinstance(v, str) else v for v in cells) + " |")
    lines += ["", "## What the columns mean", "", DEFINITIONS,
              "Each run's own page (the case name above) has its summary, the check's full answer, and where its "
              "complete log and the agent's step-by-step reasoning are."]
    (folder / "RESULTS.md").write_text("\n".join(lines) + "\n")
