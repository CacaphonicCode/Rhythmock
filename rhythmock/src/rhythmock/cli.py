"""Command line front end.

    rhythmock flow examples/counter4.v --top counter4      # full automatic flow
    rhythmock info                                          # PDK summary
    rhythmock drc  <design>      rhythmock lvs <design>      rhythmock status <design>
    rhythmock constrain <design> keepout --x 2 3 --y 0 5 [--layers metal2 metal3]
    rhythmock import netlist.cdl --design d [--top T]       # existing schematic netlist instead of Verilog
    rhythmock import-layout chip.gds --design d [--top T]   # GDSII/OASIS, e.g. Virtuoso Stream Out
    rhythmock export d --format gds|oasis|skill|cdl|verilog [-o file]
    rhythmock sim d [--source both] [--clock clk] [--vectors v.json]   # SPICE logic check
    rhythmock task list | task setup tasks/t3_....json       # graded starting points for agent experiments
    rhythmock score d                                       # result and number of tool calls of an agent run
    rhythmock ui [--port 8800]                              # web UI to watch / edit the workspace
    rhythmock assistants                                    # are the AI programs in assistants.toml installed and connected?
    rhythmock agent "design a 4-bit adder" [-a claude] [-m opus] [-f ref.v]   # unattended AI run, report at the end
    rhythmock report [d]                                    # where each design stands (Verilog sim, DRC, LVS, ...)
    rhythmock mcp [server options]                          # same as rhythmock-mcp
    rhythmock --pdk KIT doctor                              # is the kit complete? what to fix (doctor.py)
    rhythmock --pdk KIT compare --gds ref.gds --calibre ref.drc.results   # agreement with the real tool (compare.py)
    rhythmock --pdk KIT via-cells --out DIR                 # script + steps to export custom vias from Virtuoso
    rhythmock tools [tool] --url http://127.0.0.1:8765/mcp  # tools of a running server (see client.py)
    rhythmock call run_drc '{"design": "d"}' --url ...      # call one of them from the shell
"""
from __future__ import annotations

import argparse
import json
import sys

from .api import ApiError, Session, load_constraint_file
from .pdk import find_default_pdk


GUIDE = """\
Rhythmock: a mock of Cadence Virtuoso, for testing whether AI agents can lay out chips.

Run every command from the Rhythmock folder, prefixed with `pixi run`. The first one
installs everything by itself (a few minutes, needs internet).

Getting started
  pixi run test              check that everything works (runs all tests)
  pixi run ui                start rhythmock: the web UI at http://127.0.0.1:8800 (open it in a
                             browser) and, in the same program, the MCP server for AI agents at
                             http://127.0.0.1:8765/mcp. In the web UI: Verilog -> schematic ->
                             layout -> DRC and LVS -> SPICE simulation
  pixi run rhythmock flow rhythmock/examples/counter4.v --top counter4
                             run the whole chain once, on an example 4-bit counter

Working with an AI agent
  claude mcp add --transport http rhythmock http://127.0.0.1:8765/mcp
                             connect Claude Code once. Then, while `pixi run ui` runs, the
                             agent works on the same designs and you watch it in the web UI
                             and mark areas it must not touch.
  pixi run mcp               the same server for agent programs that must start it themselves
                             (they talk to it through its input and output; typed by hand it
                             just waits). It also serves the web UI.

More
  pixi run rhythmock --help  every rhythmock command
  pixi run rhythmock task list
                             the graded layout tasks agents are tested on
  pixi run rhythmock doctor  check a kit, including whether its rule decks can run

Designs are kept in ./workspace. More in README.md ("Getting started").
"""


def main(argv: list[str] | None = None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(GUIDE)
        return 0
    if argv and argv[0] == "mcp":
        from .server import main as server_main
        return server_main(argv[1:])
    if argv and argv[0] in ("tools", "call"):        # client of a running server; needs no PDK
        from .client import main as client_main
        return client_main(argv)
    ap = argparse.ArgumentParser(prog="rhythmock", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdk")
    ap.add_argument("--workspace", default="workspace")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info")
    u = sub.add_parser("ui", help="local web UI")
    u.add_argument("--port", type=int, default=8800)
    u.add_argument("--host", default="127.0.0.1")
    u.add_argument("--assistants", help="assistants.toml for the Assistant tab (default: ./assistants.toml)")
    asg = sub.add_parser("assistants", help="health check of the AI agent programs in assistants.toml")
    asg.add_argument("--assistants", help="default: ./assistants.toml")
    ag = sub.add_parser("agent", help="unattended run: an AI agent from assistants.toml works on a fresh workspace "
                                      "with your request; prints a report at the end")
    ag.add_argument("prompt", help="the request, in quotes")
    ag.add_argument("-a", "--assistant", help="which entry of assistants.toml (a part of its name is enough, "
                                              "e.g. claude); default: the first one installed and connected")
    ag.add_argument("-m", "--model", help="model for the agent program, e.g. opus (needs model_args in the entry)")
    ag.add_argument("-f", "--file", action="append", default=[], help="a file to give the agent, e.g. a Verilog "
                                                                      "reference (copied into the run folder); repeatable")
    ag.add_argument("--workspace", dest="agent_workspace", help="work in this existing workspace instead of a "
                                                                "new empty one")
    ag.add_argument("--runs", help="where run folders go (default ~/rhythmock-runs)")
    ag.add_argument("--ui-port", type=int, default=8800, help="web UI port, or the next free one (0 = no UI)")
    ag.add_argument("--mcp-port", type=int, default=8765, help="MCP port, or the next free one")
    ag.add_argument("--timeout", type=float, default=3600, help="stop the agent after this many seconds (default 3600)")
    ag.add_argument("-v", "--verbose", action="store_true", help="also print the agent's own output")
    ag.add_argument("--keep-open", action="store_true", help="keep the web UI running after the report, until Ctrl+C")
    ag.add_argument("--assistants", help="default: ./assistants.toml")
    rp = sub.add_parser("report", help="where each design stands: Verilog sim, schematic sim, DRC, LVS, ...")
    rp.add_argument("design", nargs="?")
    rp.add_argument("--json", action="store_true")
    im = sub.add_parser("import", help="use a SPICE/CDL, gate-level Verilog or JSON netlist as the schematic")
    im.add_argument("netlist")
    im.add_argument("--design", required=True)
    im.add_argument("--top")
    im.add_argument("--format", default="auto", choices=["auto", "spice", "cdl", "verilog", "json"])
    il = sub.add_parser("import-layout", help="read a GDSII/OASIS file as the layout of a design")
    il.add_argument("file")
    il.add_argument("--design", required=True)
    il.add_argument("--top")
    il.add_argument("--merge", action="store_true", help="add to the existing layout instead of replacing it")
    ex = sub.add_parser("export", help="write a design in a format Virtuoso can read")
    ex.add_argument("design")
    ex.add_argument("--format", required=True, choices=["gds", "oasis", "skill", "cdl", "verilog"])
    ex.add_argument("-o", "--output")
    ex.add_argument("--cell-lib", default="", help="skill: Virtuoso library that holds the standard cells")
    sm = sub.add_parser("sim", help="SPICE logic check of schematic and/or extracted layout (needs ngspice)")
    sm.add_argument("design")
    sm.add_argument("--source", default="both", choices=["schematic", "layout", "both"])
    sm.add_argument("--clock", help="clock port: one pulse per vector")
    sm.add_argument("--vectors", help='JSON file: [{"port": 0|1, ...}, ...]; default all input combinations')
    sm.add_argument("--period", type=float, default=2.0, help="step length in ns")
    f = sub.add_parser("flow", help="synthesize (or import), place, route, verify, export")
    f.add_argument("verilog", help="Verilog RTL; or with --schematic a SPICE/CDL / gate-level Verilog netlist")
    f.add_argument("--top", help="top module / subcircuit (required for Verilog)")
    f.add_argument("--schematic", action="store_true",
                   help="the input already is a schematic netlist: import it, do not synthesize")
    f.add_argument("--design")
    f.add_argument("--utilization", type=float, default=0.5)
    f.add_argument("--constraints", help="JSON file with region constraints")
    f.add_argument("--stop-after", choices=["synth", "place"], help="leave the rest to an agent")
    tk = sub.add_parser("task", help="graded tasks for agent experiments (see tasks/)")
    tk.add_argument("action", choices=["list", "setup", "prepare-run"])
    tk.add_argument("--dir", help="prepare-run: directory for the agent (TASK.md, vm wrapper, PROMPT.md, RUN.md)")
    tk.add_argument("--port", type=int, default=8765, help="prepare-run: port the server will listen on")
    tk.add_argument("--calls", type=int, default=60, help="prepare-run: tool-call budget written into the prompt")
    tk.add_argument("task", nargs="?", help="task name or path of a task file")
    tk.add_argument("--design", help="design name to create (default: the task name)")
    sc = sub.add_parser("score", help="outcome and effort of a run on a design (from the activity log)")
    sc.add_argument("design")
    sc.add_argument("--source", default="mcp", choices=["mcp", "ui", "any"])
    for name in ("drc", "lvs", "status", "render", "gds"):
        s = sub.add_parser(name)
        s.add_argument("design")
    c = sub.add_parser("constrain", help="add a keep-out / locked region to a design")
    c.add_argument("design")
    c.add_argument("kind", choices=["keepout", "locked"])
    c.add_argument("--x", nargs=2, type=float, required=True, metavar=("X1", "X2"))
    c.add_argument("--y", nargs=2, type=float, required=True, metavar=("Y1", "Y2"))
    c.add_argument("--layers", nargs="*", default=["all"])
    c.add_argument("--mode", choices=["notify", "enforce"], default="notify")
    c.add_argument("--note", default="")
    cp = sub.add_parser("compare", help="compare rhythmock DRC/LVS with Calibre's results for a reference layout")
    cp.add_argument("--gds", required=True, help="the reference layout (Stream Out)")
    cp.add_argument("--calibre", required=True, help="Calibre's ASCII DRC results database of that layout")
    cp.add_argument("--top", help="top cell (default: the one named in the results file)")
    cp.add_argument("--netlist", help="CDL/SPICE netlist of the layout, to run LVS as well")
    cp.add_argument("--lvs-report", help="Calibre's LVS report of that layout")
    cp.add_argument("--tolerance", type=float, default=0.02, help="microns two markers may be apart and still match")
    cp.add_argument("--out", help="write the report (Markdown) to this file instead of printing it")
    cp.add_argument("--json", action="store_true")
    dr = sub.add_parser("doctor", help="check a kit (pdk.toml): what is missing or unsupported, and what to do")
    dr.add_argument("--json", action="store_true")
    dr.add_argument("--no-smoke", action="store_true", help="skip placing one library cell and running DRC on it")
    vc = sub.add_parser("via-cells", help="custom vias without geometry; --out writes the Virtuoso export script")
    vc.add_argument("--out", help="directory for via_cells.il and README_via_cells.md")
    a = ap.parse_args(argv)

    def show(x):
        print(json.dumps(x, indent=1))

    if a.cmd == "agent":
        from . import autorun
        try:
            return autorun.run(a.prompt, assistant=a.assistant, model=a.model, files=a.file,
                               workspace=a.agent_workspace, runs_dir=a.runs, pdk=a.pdk,
                               assistants_path=a.assistants, ui_port=a.ui_port, mcp_port=a.mcp_port,
                               timeout_s=a.timeout, verbose=a.verbose, keep_open=a.keep_open)
        except (autorun.RunError, autorun.A.AssistantError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2

    if a.cmd in ("doctor", "via-cells"):                 # look at the kit only; must work when it does not load
        from . import doctor
        kit = a.pdk or find_default_pdk()
        if a.cmd == "via-cells":
            show(doctor.via_cells(kit, a.out))
            return 0
        res = doctor.check(kit, smoke=not a.no_smoke)
        print(json.dumps(res, indent=1) if a.json else doctor.render(res))
        return 1 if res["n_fail"] else 0

    try:
        preset = load_constraint_file(a.constraints) if getattr(a, "constraints", None) else None
        S = Session(a.pdk or find_default_pdk(), a.workspace, preset)
        if a.cmd == "info":
            show(S.pdk_info())
        elif a.cmd == "compare":
            from . import compare as cmp
            from pathlib import Path
            try:
                res = cmp.compare(S, a.gds, a.calibre, a.top, a.netlist, a.lvs_report, a.tolerance)
            except cmp.CompareError as e:
                print(f"error: {e}", file=sys.stderr)
                return 2
            text = json.dumps(res, indent=1) if a.json else cmp.render(res)
            if a.out:
                Path(a.out).write_text(text, encoding="utf-8")
                print(f"report written to {a.out}; DRC {'agree' if res['drc']['agree'] else 'DIFFER'}")
            else:
                print(text)
            return 0 if res["drc"]["agree"] and res.get("lvs", {}).get("agree", True) else 1
        elif a.cmd == "flow":
            from pathlib import Path
            from .netlist_import import detect_format
            d = a.design or a.top or Path(a.verilog).stem
            if a.schematic or detect_format(a.verilog) != "verilog":
                r = S.schematic_import(d, a.verilog, top=a.top)
                print(f"import    : {json.dumps(r['cell_counts'])} primitive devices: {r['n_primitive_devices']}")
            else:
                if not a.top:
                    raise ApiError("--top is required for Verilog")
                print("synthesis :", json.dumps(S.synthesize(d, a.top, verilog_path=a.verilog)["cell_counts"]))
            for fmt in ("spice", "spice_transistor", "verilog", "svg"):
                S.schematic_export(d, fmt)
            if a.stop_after == "synth":
                return 0
            pl = S.auto_place(d, utilization=a.utilization)
            S.add_power_straps(d)
            print(f"placement : {pl['placed']} cells, {pl['rows']} rows, core {pl['core_bbox']}")
            if a.stop_after == "place":
                return 0
            r = S.auto_route(d)
            print(f"routing   : {r['n_routed']} nets routed, {len(r['failed'])} failed")
            for x in r["failed"]:
                print(f"            failed {x['net']}: {x['reason']}")
            drc, lvs = S.run_drc(d), S.run_lvs(d)
            print(f"DRC       : {'clean' if drc['clean'] else 'VIOLATIONS'} {drc['summary']} "
                  f"constraint violations: {drc['n_constraint_violations']} "
                  f"(library-internal, not counted: {drc['library_internal']['count']})")
            print(f"LVS       : {'match' if lvs['match'] else 'MISMATCH'} {lvs['summary']}")
            print("GDS       :", S.export_gds(d)["path"])
            print("picture   :", S.render(d))
            v = S.design_save(d, "result of rhythmock flow")["saved"]["version"]
            print(f"saved     : version {v} (Revert in the web UI returns to it)")
            return 0 if drc["clean"] and lvs["match"] else 1
        elif a.cmd == "ui":
            from .ui import serve
            serve(S, a.host, a.port, assistants_path=a.assistants)
        elif a.cmd == "report":
            r = S.design_report(a.design)
            print(json.dumps(r, indent=1) if a.json else r["text"])
            return 0 if r["all_done"] and not r["failed"] else 1
        elif a.cmd == "assistants":
            from pathlib import Path as _P
            from . import assistants as _A
            path = _P(a.assistants) if a.assistants else _P.cwd() / "assistants.toml"
            found = _A.load(path)
            if not found:
                print(f"no assistants in {path}: copy assistants.example.toml there")
                return 1
            srv = S.agent_server()
            url = f"{srv['address']}/mcp" if srv.get("attached") and srv.get("address") else None
            print(f"{path}; rhythmock MCP server: {url or 'not running (start it with: pixi run ui)'}")
            for h in _A.health_all(found, url, _P.cwd()):
                state = "ready" if h.get("ready") else "not installed" if h.get("installed") is False else "NOT READY"
                print(f"\n{h['name']}: {state}")
                for k in ("path", "version", "connection", "hint"):
                    if h.get(k):
                        print(f"  {k:10s} {h[k]}")
            print("\nOnly a test run shows whether an agent may really use the tools: Test in the web UI's Assistant tab.")
            return 0
        elif a.cmd == "sim":
            vec = json.loads(open(a.vectors).read()) if a.vectors else None
            r = S.simulate_logic(a.design, a.source, vec, a.clock, a.period)
            outs = r["outputs"]
            for row in r["table"]:
                cols = "  ".join(f"{src}: " + " ".join(f"{p}={row[src][p]}" for p in outs)
                                 for src in ("schematic", "layout") if src in row)
                print(f"{row['step']:3d}  " + " ".join(f"{k}={v}" for k, v in row["in"].items()) + "  ->  " + cols)
            if "layout_matches_schematic" in r:
                print("layout matches schematic" if r["layout_matches_schematic"]
                      else f"MISMATCH in {len(r['mismatches'])} place(s): {r['mismatches'][:5]}")
                return 0 if r["layout_matches_schematic"] else 1
        elif a.cmd == "import-layout":
            show(S.layout_import(a.design, a.file, a.top, a.merge))
        elif a.cmd == "export":
            if a.format in ("cdl", "verilog"):
                r = S.schematic_export(a.design, "spice" if a.format == "cdl" else "verilog", a.output)
                r.pop("preview", None)
                show(r)
            else:
                show(S.export_layout(a.design, a.format, a.output, a.cell_lib))
        elif a.cmd == "import":
            show(S.schematic_import(a.design, a.netlist, a.format, a.top))
        elif a.cmd == "task":
            from . import tasks
            if a.action == "list":
                for t in tasks.list_tasks():
                    print(f"{t['name']:32s} level {t['level']}  {t['title']}")
            else:
                if not a.task:
                    raise ApiError("give a task name or file")
                if a.action == "prepare-run":
                    if not a.dir:
                        raise ApiError("prepare-run needs --dir (an empty directory for the agent)")
                    show(tasks.prepare_run(S, a.task, a.dir, a.design, a.port, a.calls))
                else:
                    show(tasks.setup(S, a.task, a.design))
        elif a.cmd == "score":
            show(S.score(a.design, a.source))
        elif a.cmd == "drc":
            show(S.run_drc(a.design))
        elif a.cmd == "lvs":
            # same choice as design_status: transistor level when the schematic has hand-drawn devices
            show(S.run_lvs(a.design, "transistor" if S.sch(a.design).devices else "cell"))
        elif a.cmd == "status":
            show(S.design_status(a.design))
        elif a.cmd == "render":
            print(S.render(a.design, show_drc=True))
        elif a.cmd == "gds":
            show(S.export_gds(a.design))
        elif a.cmd == "constrain":
            layers = "all" if a.layers in (["all"], []) else a.layers
            show(S.constraint_add(a.design, a.kind, [a.x[0], a.y[0], a.x[1], a.y[1]], layers, a.mode, a.note))
    except ApiError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
