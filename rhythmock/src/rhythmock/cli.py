"""Command line front end.

    rhythmock flow examples/counter4.v --top counter4      # full automatic flow
    rhythmock info                                          # summary of the workspace's kit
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
    rhythmock tool --list                                   # every tool an agent has; run one with:
    rhythmock -w NAME tool run_drc design=inv               # tool NAME key=value ... (results as JSON)
    rhythmock agent verify -a NAME [--record]               # test an agent program with rhythmock (TESTING_AGENTS.md)
    rhythmock -w NAME report [--summary | --verbose | --all]  # a run's full log, summary, the agent's reasoning; all runs
    rhythmock pdk list                                      # the kits: folders in USER-DATA/ProcessDesignKit/
    rhythmock pdk new NAME                                  # a new kit: its labeled folders (the kit is stored in them)
    rhythmock -w NAME pdk show | pdk use KIT                # a workspace's kit (use: only while it has no designs)
    rhythmock workspace new NAME [--pdk KIT] [--from OTHER]  |  workspace list  |  workspace show [NAME]  |  workspace delete NAME --yes
    rhythmock -w NAME <command>                             # work in a named workspace (= workspace load NAME <command>)
    rhythmock -w NAME inputs add ref.v                      # files for the agent (or copy them into <workspace>/inputs/)
    rhythmock -w NAME snapshot new|list|restore|diverge|delete ...   # copies of the workspace to go back to
    rhythmock -w NAME agent init claude [-m opus]           # the workspace's AI agent: is it installed? remember it
    rhythmock -w NAME agent prompt "design a 4-bit adder"   # unattended run; waits; summary at the end
    rhythmock agent prompt "..." -a claude [-f ref.v]       # the same in a new workspace
    rhythmock -w NAME summary [d]                           # where each design stands (Verilog sim, DRC, LVS, ...)
    rhythmock -w NAME report [run] [--summary]              # the full log of the latest (or a given) agent run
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


GUIDE = """\
Rhythmock: a mock of Cadence Virtuoso, for testing whether AI agents can lay out chips.

Run every command from the Rhythmock folder, prefixed with `pixi run`. The first one
installs everything by itself (a few minutes, needs internet).

Getting started
  pixi run test              check that everything works (runs all tests)
  pixi run ui                start rhythmock: the web UI at http://127.0.0.1:8800 (open it in a
                             browser once it prints "web UI ready"; the first start can take a
                             minute) and, in the same program, the MCP server for AI agents at
                             http://127.0.0.1:8765/mcp. In the web UI: Verilog -> schematic ->
                             layout -> DRC and LVS -> SPICE simulation
  pixi run rhythmock flow rhythmock/examples/counter4.v --top counter4
                             run the whole chain once, on an example 4-bit counter

Working with an AI agent
  claude mcp add --transport http rhythmock http://127.0.0.1:8765/mcp
                             connect Claude Code once. Then, while `pixi run ui` runs, the
                             agent works on the same designs and you watch it in the web UI
                             and mark areas it must not touch.
  pixi run rhythmock agent prompt -a claude "design a 4-bit adder"
                             let an AI do it alone, in a new workspace; prints a summary at the end
  pixi run rhythmock workspace new NAME, then  pixi run rhythmock -w NAME agent init claude
  and  pixi run rhythmock -w NAME agent prompt "..."
                             named workspaces with snapshots, for scripts (README: "Workspaces")
  pixi run mcp               the same server for agent programs that must start it themselves
                             (they talk to it through its input and output; typed by hand it
                             just waits). It also serves the web UI.

More
  pixi run rhythmock --help  every rhythmock command
  pixi run rhythmock task list
                             the graded layout tasks agents are tested on
  pixi run rhythmock doctor  check a kit, including whether its rule decks can run

Designs are kept in USER-DATA/workspaces/default unless -w NAME chooses another. More in README.md ("Getting started").
"""


def _expand_load(argv: list[str]) -> list[str]:
    """`workspace load NAME <command ...>` is another way to write `-w NAME <command ...>`."""
    for i, x in enumerate(argv):
        if x == "workspace" and argv[i + 1:i + 2] == ["load"]:
            if len(argv) < i + 4:
                raise SystemExit("usage: rhythmock workspace load NAME <command ...>, "
                                 "e.g. rhythmock workspace load MyRun snapshot list")
            return argv[:i] + ["-w", argv[i + 2]] + argv[i + 3:]
        if not x.startswith("-") and (i == 0 or argv[i - 1] not in ("--pdk", "--workspace", "-w")):
            break                       # the first word that is a command, not an option
    return argv


def _attached(path) -> str | None:
    """Who is working on a workspace right now (a live MCP server), if anyone."""
    import time
    from pathlib import Path
    try:
        info = json.loads((Path(path) / "agent_server.json").read_text())
    except (OSError, ValueError):
        return None
    if time.time() - float(info.get("heartbeat", 0)) > 15:
        return None
    return f"an MCP server (process {info.get('pid')}, started {info.get('started')})"


def _tool_command(a, S, show):
    from . import clitool as T
    from .ui import tool_table
    tools = tool_table(S)
    try:
        if a.list or not a.name:
            items = T.listing(tools)
            if a.json:
                show(items)
            else:
                print(f"{len(items)} tools (rhythmock tool NAME --doc for one in full):")
                for t in items:
                    print(f"  {t['usage']}\n      {t['summary']}")
            return 0
        if a.doc:
            if a.name not in tools:
                raise T.ToolUsageError(f'no tool "{a.name}" (rhythmock tool --list shows all)')
            print(T.describe(tools, a.name))
            return 0
        res = T.call(S, tools, a.name, T.parse_arguments(tools[a.name], a.arguments, a.args_json)
                     if a.name in tools else {})
    except T.ToolUsageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    show(res)
    return 0


def _pdk_command(a, W, show, chosen):
    from pathlib import Path
    from . import kits as K
    out = (lambda x, text: show(x) if a.json else print(text))
    if a.action == "list":
        ks = K.list_kits()
        mine = K.describe(a.workspace)["path"] if chosen else None
        lines = [f"kits in {K.kits_dir()}:"]
        for k in ks:
            state = k["title"] if k["ready"] else f"not ready: {k['problem']}"
            tags = [t for t, on in (("default", k["default"]), ("this workspace", k["path"] == mine)) if on]
            lines.append(f"  {k['name']:<20} {state}" + (f"  ({', '.join(tags)})" if tags else ""))
        if not ks:
            lines.append("  none: each kit is one folder there with a pdk.toml (docs/PDK_GUIDE.md)")
        out(ks, "\n".join(lines))
        return 0
    if a.action == "new":
        if not a.kit:
            raise K.KitError("give the new kit a name: rhythmock pdk new NAME")
        r = K.new(a.kit)
        out(r, f"kit {r['kit']}: {r['path']}\n  put its files in its folders: "
            + ", ".join(f"{f}/" for f in r["folders"]) + "\n  (rhythmock reads them from there; nothing to register)"
            + f"\n  then: rhythmock --pdk {r['kit']} doctor")
        return 0
    if not (Path(a.workspace) / W.META).exists() and not chosen:
        raise K.KitError("which workspace? rhythmock -w NAME pdk " + a.action)
    if a.action == "use":
        if not a.kit:
            raise K.KitError("which kit? rhythmock -w NAME pdk use KIT (rhythmock pdk list shows them)")
        who = _attached(Path(a.workspace))
        if who:
            raise W.WorkspaceError(f"{who} is working on this workspace with its current kit; stop it first")
        r = K.use(a.workspace, a.kit)
        out(r, f"workspace {r['workspace']} now uses the kit {r['pdk']}" + (f" (was {r['was']})" if r["was"] else ""))
        return 0
    d = K.describe(a.workspace)                                                    # show
    out(d, f"workspace {d['workspace']} uses the kit {d['pdk']}" + (f" ({d['title']})" if d["title"] else "")
        + f"\n  folder: {d['path']}\n  {d['how']}")
    return 0


def _workspace_command(a, W, show):
    from pathlib import Path
    out = (lambda x, text: show(x) if getattr(a, "json", False) else print(text))
    if a.cmd == "workspace":
        if a.action == "list":
            ws = W.list_all()
            lines = [f"{w['name']:<28} {len(w['designs'])} design(s), kit {w.get('pdk') or '(not recorded yet)'}"
                     + (f", agent {w['agent']['assistant']}" if w.get("agent") else "") for w in ws]
            out(ws, "\n".join(lines) if ws else f"no named workspaces yet in {W.root()} "
                                                 "(make one: rhythmock workspace new NAME)")
            return 0
        if a.action == "new":
            if not a.name:
                raise W.WorkspaceError("give the new workspace a name: rhythmock workspace new NAME")
            w = W.create(a.name, W.find(a.copy_from) if a.copy_from else None, pdk=a.kit or a.pdk)
            out(w.show(), f"workspace {w.name}: {w.path}" + (f" (a copy of {a.copy_from})" if a.copy_from else "")
                + f"\n  kit: {w.meta().get('pdk')}"
                + f"\n  put files for the agent in {w.inputs_dir}"
                + f"\n  use it with: rhythmock -w {w.name} <command>")
            return 0
        if a.action == "delete":
            if not a.name:
                raise W.WorkspaceError("which workspace? rhythmock workspace delete NAME --yes")
            if _attached(W.find(a.name)):
                raise W.WorkspaceError(f"{_attached(W.find(a.name))} is working on {a.name}; stop it first")
            if not a.yes:
                raise W.WorkspaceError(f"this deletes {W.find(a.name)} with all its designs, runs and snapshots; "
                                       "add --yes if you mean it")
            out(W.delete(a.name), f"deleted workspace {a.name}")
            return 0
        w = W.Workspace(W.find(a.name) if a.name else Path(a.workspace))      # show
        i = w.show()
        lines = [f"workspace {i['name']}: {i['path']}"]
        if i.get("from"):
            f = i["from"]
            lines.append(f"  made from : workspace {f.get('workspace')}"
                         + (f", snapshot \"{f['snapshot']}\"" if f.get("snapshot") else ""))
        ag = i.get("agent")
        lines.append("  kit       : " + (i.get("pdk") or "not recorded yet (the default is used, then recorded)"))
        lines.append("  agent     : " + (f"{ag['assistant']}" + (f" (model {ag['model']})" if ag.get("model") else "")
                                         if ag else "none declared (rhythmock agent init ...)"))
        lines.append("  designs   : " + (", ".join(i["designs"]) or "none"))
        lines.append("  inputs    : " + (", ".join(i["inputs"]) or "none"))
        lines.append("  snapshots : " + ("; ".join(f"{s['name']} ({s['created']})" for s in i["snapshots"]) or "none"))
        lines.append("  runs      : " + (", ".join(i["runs"]) or "none"))
        out(i, "\n".join(lines))
        return 0

    w = W.Workspace(a.workspace)
    if a.cmd == "inputs":
        if a.action == "add":
            if not a.files:
                raise W.WorkspaceError("which files? rhythmock -w NAME inputs add FILE...")
            for f in w.add_inputs(a.files):
                print(f"added {f}")
        else:
            for f in w.inputs():
                print(f)
        return 0

    if a.action == "list":                                      # snapshot ...
        snaps = w.snapshots()
        out(snaps, "\n".join(f"{s['created']}  {s['name']}  ({', '.join(s['designs']) or 'no designs'})"
                             for s in snaps) or f"no snapshots in {w.name}")
        return 0
    if not a.name:
        raise W.WorkspaceError(f"which snapshot? rhythmock -w NAME snapshot {a.action} \"SNAPSHOT NAME\"")
    if a.action == "new":
        s = w.snapshot(a.name)
        out(s, f"snapshot \"{s['name']}\" of {w.name}: {', '.join(s['designs']) or 'no designs'}"
               + (f"; inputs {', '.join(s['inputs'])}" if s["inputs"] else ""))
    elif a.action == "restore":
        who = _attached(w.path)
        if who and not a.force:
            raise W.WorkspaceError(f"{who} is working on this workspace; stop it first "
                                   "(or add --force; the web UI picks the restored files up by itself)")
        r = w.restore(a.name)
        out(r, f"restored \"{r['restored']}\" in {w.name}; designs now: {', '.join(r['designs']) or 'none'}\n"
               f"  the state before it is kept as snapshot \"{r['saved_current_as']}\"")
    elif a.action == "diverge":
        if not a.new_workspace:
            raise W.WorkspaceError("name the new workspace: snapshot diverge \"SNAPSHOT\" NEW_WORKSPACE")
        n = w.diverge(a.name, a.new_workspace)
        out(n.show(), f"new workspace {n.name} from snapshot \"{a.name}\" of {w.name}: {n.path}\n"
                      f"  ({w.name} itself is unchanged)")
    else:
        out(w.delete_snapshot(a.name), f"deleted snapshot \"{a.name}\" of {w.name}")
    return 0


def _report(a, W):
    w = W.Workspace(a.workspace)
    if a.all:
        rows = w.run_rows()
        if a.json:
            print(json.dumps(rows, indent=1))
            return 0
        if not rows:
            print(f"no runs yet in {w.name}")
            return 0
        print(f"{'run':<44} {'agent':<22} {'min':>5} {'calls':>6} {'tokens':>11} {'in':>11} {'out':>8}  done")
        for x in rows:
            agent = ("! " if x["untested"] else "") + (x["assistant"] or "?") + (f" ({x['model']})" if x["model"] else "")
            num = (lambda v, w_: f"{v:>{w_},}" if isinstance(v, (int, float)) else f"{'-':>{w_}}")
            print(f"{x['run'][:44]:<44} {agent[:22]:<22} {x['minutes'] if x['minutes'] is not None else '-':>5} "
                  f"{x['calls'] if x['calls'] is not None else '-':>6} {num(x['tokens'], 11)} {num(x['tokens_in'], 11)} "
                  f"{num(x['tokens_out'], 8)}  {'yes' if x['success'] else 'no'}")
        if any(x["untested"] for x in rows):
            print("! = an agent program not tested with rhythmock: its results and token counts are not confirmed "
                  "(see the WARNING in that run's summary)")
        return 0
    run = w.find_run(a.run)
    if a.verbose:
        name = "verbose-log.jsonl" if a.json else "verbose-log.txt"
    else:
        name = ("summary" if a.summary else "report") + (".json" if a.json else ".txt")
    f = run / name
    if not f.exists():
        raise W.WorkspaceError(f"{f} does not exist (the run may still be going, or was cut off)"
                               if a.json or a.summary else f"{f} does not exist")
    print(f.read_text(encoding="utf-8"), end="")
    if not a.json:
        try:
            ok = json.loads((run / "summary.json").read_text())["success"]
        except (OSError, ValueError, KeyError):
            return 1
        return 0 if ok else 1
    return 0


def _parser() -> argparse.ArgumentParser:
    """Every command and its options."""
    ap = argparse.ArgumentParser(prog="rhythmock", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdk", help="kit: a folder name in ProcessDesignKit/ (rhythmock pdk list) or a path; "
                                   "default: the workspace's kit")
    ap.add_argument("-w", dest="ws_name", metavar="NAME",
                    help="a named workspace (rhythmock workspace list); default $RHYTHMOCK_WORKSPACE")
    ap.add_argument("--workspace", help="a workspace folder by path (default: the named workspace \"default\")")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info")
    u = sub.add_parser("ui", help="local web UI")
    u.add_argument("--port", type=int, default=8800)
    u.add_argument("--host", default="127.0.0.1")
    u.add_argument("--assistants", help="assistants.toml for the Assistant tab (default: USER-DATA/agents/assistants.toml)")
    asg = sub.add_parser("assistants", help="the AI agent programs: check (default: are they installed and "
                                            "connected) | add (one more, to your own list) | reset (back to the "
                                            "default list) | path (which list is in use)")
    asg.add_argument("action", nargs="?", default="check", choices=["check", "add", "reset", "path"])
    asg.add_argument("--assistants", help="the list to use (default: your own USER-DATA/agents/assistants.toml, "
                                          "else the default list)")
    for flag, text in (("--name", "add: shown in the list"), ("--command", 'add: the command, e.g. "myagent -p {prompt}"'),
                       ("--output", "add: the format its program writes (text if unsure)"),
                       ("--model-option", "add: the option that chooses a model, e.g. --model-option=--model"),
                       ("--models", "add: models to offer, comma-separated"),
                       ("--effort-option", "add: the option for the effort level, e.g. --effort-option=--effort"),
                       ("--efforts", "add: its effort levels, comma-separated"),
                       ("--setup", "add: how to connect it to rhythmock"), ("--install", "add: where to get it")):
        asg.add_argument(flag, help=text)
    wsp = sub.add_parser("workspace", help="named workspaces: new | list | show | delete "
                                           "(and `workspace load NAME <command>`, the same as -w NAME)")
    wsp.add_argument("action", choices=["new", "list", "show", "delete"])
    wsp.add_argument("name", nargs="?", help="new/delete: the workspace; show: default the chosen one")
    wsp.add_argument("--from", dest="copy_from", help="new: start as a copy of this workspace's current state")
    wsp.add_argument("--pdk", dest="kit", help="new: the kit it uses (rhythmock pdk list; default freepdk45)")
    wsp.add_argument("--yes", action="store_true", help="delete: really delete it, with its runs and snapshots")
    wsp.add_argument("--json", action="store_true")
    kp = sub.add_parser("pdk", help="kits (folders in USER-DATA/ProcessDesignKit/): list | new NAME "
                                    "| show | use KIT (a workspace's kit; use only while it has no designs)")
    kp.add_argument("action", choices=["list", "new", "show", "use"])
    kp.add_argument("kit", nargs="?", help="new/use: the kit's folder name in USER-DATA/ProcessDesignKit/ "
                                           "(use also takes a path)")
    kp.add_argument("--json", action="store_true")
    inp = sub.add_parser("inputs", help="files for the agent (Verilog, testbenches): add FILE... | list")
    inp.add_argument("action", choices=["add", "list"])
    inp.add_argument("files", nargs="*")
    sn = sub.add_parser("snapshot", help="copies of the workspace: new NAME | list | restore NAME | "
                                         "diverge NAME NEW_WORKSPACE | delete NAME")
    sn.add_argument("action", choices=["new", "list", "restore", "diverge", "delete"])
    sn.add_argument("name", nargs="?")
    sn.add_argument("new_workspace", nargs="?", help="diverge: name of the new workspace")
    sn.add_argument("--force", action="store_true", help="restore even while an agent server is attached")
    sn.add_argument("--json", action="store_true")
    ag = sub.add_parser("agent", help='the AI agent of a workspace: init ASSISTANT [-m MODEL] | show | models | '
                                      'prompt "REQUEST" (waits until it finishes; prints a summary) | '
                                      'verify -a ASSISTANT (test a program with rhythmock: docs/TESTING_AGENTS.md)')
    ag.add_argument("action", choices=["init", "show", "prompt", "verify", "models"])
    ag.add_argument("text", nargs="?", help="init: which entry of assistants.toml (a part of its name is enough, "
                                            "e.g. claude); prompt: the request, in quotes")
    ag.add_argument("-m", "--model", help="model for the agent program, e.g. opus (needs model_args in the entry)")
    ag.add_argument("-e", "--effort", help="prompt: effort level, e.g. low, high (needs effort_args in the entry; "
                                           "Claude Code: low, medium, high, xhigh, max)")
    ag.add_argument("--max-tokens", type=int, help="prompt: stop the agent once it has used this many tokens "
                                                   "(as its program reports them)")
    ag.add_argument("--max-calls", type=int, help="prompt: stop the agent after this many design-tool calls")
    ag.add_argument("--no-helpers", action="store_true",
                    help="prompt: do not offer the automatic helpers (auto_place, auto_route, add_power_straps)")
    ag.add_argument("-a", "--assistant", help="prompt: use this assistant instead of the workspace's own")
    ag.add_argument("--constraints", help="prompt: JSON file of region constraints (keepout, keepin, locked) put on "
                                          "every new layout of the run; the agent cannot remove them")
    ag.add_argument("-f", "--file", action="append", default=[],
                    help="prompt: copy a file into the workspace's inputs/ first (repeatable)")
    ag.add_argument("--prompt-file", help="prompt: read the request from this file")
    ag.add_argument("--no-snapshot", action="store_true", help="prompt: do not snapshot the workspace first")
    ag.add_argument("--page-paused", action="store_true", help=argparse.SUPPRESS)
    ag.add_argument("--resume-session", metavar="ID",
                    help="prompt: continue the agent program's own conversation of an earlier run (its summary.json "
                         "\"session\"; needs resume_args in assistants.toml); give --agent-workdir too")
    ag.add_argument("--agent-workdir", metavar="FOLDER",
                    help="prompt: the folder to start the program in (an earlier run's summary.json \"agent_workdir\", "
                         "where its conversation began)")   # verify started by the page, which turns agent calls at the fixed address away meanwhile
    ag.add_argument("--each-model", action="store_true",
                    help="verify: try every model in the program's menu with a short request (one small run each)")
    ag.add_argument("--record", action="store_true",
                    help='verify: when it passes, record it (USER-DATA/agents/verified.toml, read with whichever agent list is in use)')
    ag.add_argument("--ui-port", type=int, default=8800, help="web UI port, or the next free one (0 = no UI)")
    ag.add_argument("--mcp-port", type=int, default=8765, help="MCP port, or the next free one")
    ag.add_argument("--timeout", type=float, default=3600, help="stop the agent after this many seconds")
    ag.add_argument("-v", "--verbose", action="store_true", help="also print the agent's own output")
    ag.add_argument("--keep-open", action="store_true", help="keep the web UI running after the summary, until Ctrl+C")
    ag.add_argument("--assistants", help="the assistants.toml to use (default: the one remembered by agent init, "
                                         "else USER-DATA/agents/assistants.toml)")
    rl = sub.add_parser("report", help="the full log of an agent run in this workspace (default: the latest)")
    rl.add_argument("run", nargs="?", help="the run's folder name, or a part of it")
    rl.add_argument("--json", action="store_true")
    rl.add_argument("--summary", action="store_true", help="only the run's summary")
    rl.add_argument("--verbose", action="store_true", help="the agent's own step-by-step log (verbose-log.txt)")
    rl.add_argument("--all", action="store_true", help="one line per run: agent, minutes, calls, tokens, success")
    rp = sub.add_parser("summary", help="where each design stands: Verilog sim, schematic sim, DRC, LVS, ...")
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
    sm.add_argument("--parasitics", default="all",
                    help="layout: all | none | a comma list of wire_r, via_r, ground_c, coupling_c, junction_c")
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
    c = sub.add_parser("constrain", help="add a keep-out / keep-in / locked region to a design")
    c.add_argument("design")
    c.add_argument("kind", choices=["keepout", "keepin", "locked"])
    c.add_argument("--x", nargs=2, type=float, required=True, metavar=("X1", "X2"))
    c.add_argument("--y", nargs=2, type=float, required=True, metavar=("Y1", "Y2"))
    c.add_argument("--layers", nargs="*", default=["all"])
    c.add_argument("--mode", choices=["notify", "enforce"], default="notify")
    c.add_argument("--note", default="")
    tl = sub.add_parser("tool", help="run any tool an agent has (the same ones, same checks): "
                                     "tool NAME key=value ... | tool --list | tool NAME --doc",
                        description="Every tool of the MCP server, from the command line, as the owner. "
                                    "Values are JSON when valid (numbers, true, [lists], {objects}), else text; "
                                    "key=@file.json reads a value from a file. Prints the result as JSON.")
    tl.add_argument("name", nargs="?", help="the tool, e.g. synthesize, auto_place, run_drc (tool --list)")
    tl.add_argument("arguments", nargs="*", metavar="key=value")
    tl.add_argument("--list", action="store_true", help="every tool with its arguments")
    tl.add_argument("--doc", action="store_true", help="the tool's arguments and full description")
    tl.add_argument("--args", dest="args_json", help="all arguments as one JSON object (or @file.json)")
    tl.add_argument("--json", action="store_true", help="with --list: as JSON")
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
    return ap


def _agent(a, W, chosen: bool) -> int:
    """Run, set up or verify an AI agent on the workspace."""
    from . import autorun as R
    if a.action in ("verify", "prompt") and sys.platform != "win32":
        import signal                       # a SIGTERM (the page's second Stop of a test battery) ends the run
        def _as_interrupt(*_):              # like Ctrl+C: the agent and rhythmock's server are stopped cleanly
            raise KeyboardInterrupt
        signal.signal(signal.SIGTERM, _as_interrupt)
    ws = W.Workspace(a.workspace)
    if a.action == "init":
        if not a.text:
            raise R.RunError("which assistant? e.g. rhythmock -w NAME agent init claude -m opus")
        return R.init(ws, a.text, a.model, a.assistants)
    if a.action == "show":
        return R.show(ws)
    if a.action == "models":
        return R.list_models(a.assistant or a.text, a.assistants, ws)
    if a.action == "verify":
        return R.verify(a.assistant or a.text, a.model, a.assistants, record=a.record,
                        timeout_s=a.timeout, ui_port=a.ui_port if a.ui_port else 0, mcp_port=a.mcp_port,
                        page_paused=a.page_paused, effort=a.effort, each_model=a.each_model)
    text = a.text
    if a.prompt_file:
        from pathlib import Path
        text = Path(a.prompt_file).expanduser().read_text(encoding="utf-8")
    return R.prompt(text or "", workspace=ws.path if chosen else None, assistant=a.assistant,
                    model=a.model, files=a.file, pdk=a.pdk, assistants_path=a.assistants,
                    ui_port=a.ui_port, mcp_port=a.mcp_port, timeout_s=a.timeout, verbose=a.verbose,
                    effort=a.effort, max_tokens=a.max_tokens, max_calls=a.max_calls, no_helpers=a.no_helpers,
                    keep_open=a.keep_open, snapshot=not a.no_snapshot,
                    resume_session=a.resume_session, agent_workdir=a.agent_workdir,
                    constraints=getattr(a, "constraints", None))


def _kit_check(a, show) -> int:
    """doctor and via-cells: look at the kit only; they must work when it does not load."""
    from . import kits as K
    from . import doctor
    try:
        kit = K.resolve(a.pdk, need_config=False) if a.pdk else K.for_workspace(None, a.workspace)
    except K.KitError as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    if a.cmd == "via-cells":
        show(doctor.via_cells(kit, a.out))
        return 0
    res = doctor.check(kit, smoke=not a.no_smoke)
    print(json.dumps(res, indent=1) if a.json else doctor.render(res))
    return 1 if res["n_fail"] else 0


def _compare(a, S, show) -> int:
    """Compare a layout's DRC/LVS verdicts with the real tools' reports."""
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
    return 0


def _flow(a, S, show) -> int:
    """Synthesize or import, place, route, check, export: the whole flow in one command."""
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
    return 0


def _assistants(a, S, show) -> int:
    """Health check of the AI agent programs in assistants.toml."""
    from pathlib import Path as _P
    from . import assistants as _A
    from .userdata import assistants_default, assistants_file, assistants_own
    path = _P(a.assistants) if a.assistants else assistants_file()
    own = _P(a.assistants) if a.assistants else assistants_own()
    if a.action == "path":
        print(f"{path} ({'your own list' if path == own else 'the default list that comes with rhythmock'})")
        return 0
    if a.action == "reset":
        kept = _A.reset_list(own)
        print(f"back to the default list ({assistants_default()})" + (f"; yours is kept as {kept}" if kept else
                                                                      " (you had no list of your own)"))
        return 0
    if a.action == "add":
        try:
            added = _A.add_entry({"name": a.name, "command": a.command, "output": a.output or "text",
                                  "model_option": a.model_option, "models": a.models, "effort_option": a.effort_option,
                                  "efforts": a.efforts, "setup": a.setup, "install": a.install}, own, assistants_default())
        except _A.AssistantError as e:
            print(f"not added: {e}")
            return 2
        print(f'added "{added["name"]}" to {own}; check it: pixi run rhythmock assistants')
        return 0
    found = _A.load(path)
    if not found:
        print(f"no assistants in {path}: add one (rhythmock assistants add, or on the page: AI agents tab), or go "
              "back to the default list (rhythmock assistants reset)")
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
        for w in h.get("untested") or []:
            print(f"  {w}")
    print("\nOnly a test run shows whether an agent may really use the tools: Test in the web UI's Assistant tab.")
    return 0
    return 0


def _sim(a, S, show) -> int:
    """Logic check by SPICE: one line per step, schematic and layout side by side."""
    vec = json.loads(open(a.vectors).read()) if a.vectors else None
    r = S.simulate_logic(a.design, a.source, vec, a.clock, a.period, parasitics=a.parasitics)
    outs = r["outputs"]
    for row in r["table"]:
        cols = "  ".join(f"{src}: " + " ".join(f"{p}={row[src][p]}" for p in outs)
                         for src in ("schematic", "layout") if src in row)
        print(f"{row['step']:3d}  " + " ".join(f"{k}={v}" for k, v in row["in"].items()) + "  ->  " + cols)
    if "layout_matches_schematic" in r:
        print("layout matches schematic" if r["layout_matches_schematic"]
              else f"MISMATCH in {len(r['mismatches'])} place(s): {r['mismatches'][:5]}")
        return 0 if r["layout_matches_schematic"] else 1
    return 0


def _export(a, S, show) -> int:
    """Write a design in a format Virtuoso can read."""
    if a.format in ("cdl", "verilog"):
        r = S.schematic_export(a.design, "spice" if a.format == "cdl" else "verilog", a.output)
        r.pop("preview", None)
        show(r)
    else:
        show(S.export_layout(a.design, a.format, a.output, a.cell_lib))
    return 0


def _task(a, S, show) -> int:
    """Prepared exercises for AI agents: list, set up, prepare a run."""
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
    return 0


def main(argv: list[str] | None = None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(GUIDE)
        return 0
    argv = _expand_load(argv)
    k = 0                               # global options before the command go to the server too
    while k + 1 < len(argv) and argv[k] in ("--pdk", "--workspace", "-w"):
        k += 2
    if argv[k:k + 1] == ["mcp"]:
        from .server import main as server_main
        return server_main(argv[:k] + argv[k + 1:])
    if argv and argv[0] in ("tools", "call"):        # client of a running server; needs no PDK
        from .client import main as client_main
        return client_main(argv)
    a = _parser().parse_args(argv)

    def show(x):
        print(json.dumps(x, indent=1))

    from . import workspaces as W
    from . import autorun as R
    from . import kits as K
    import os
    chosen = bool(a.ws_name or a.workspace or os.environ.get("RHYTHMOCK_WORKSPACE"))
    try:
        # commands that do not work on the chosen workspace do not make "default"
        about_others = (a.cmd == "workspace" and (a.action in ("new", "list", "delete") or a.name)) or \
            (a.cmd == "pdk" and a.action in ("list", "new")) or (a.cmd == "agent" and a.action == "verify") or (a.cmd in ("doctor", "via-cells") and a.pdk)
        a.workspace = W.choose(a.ws_name, a.workspace, make_default=not about_others)
        if a.cmd in ("workspace", "inputs", "snapshot"):
            return _workspace_command(a, W, show)
        if a.cmd == "pdk":
            return _pdk_command(a, W, show, chosen)
        if a.cmd == "report":
            return _report(a, W)
        if a.cmd == "agent":
            return _agent(a, W, chosen)
    except (W.WorkspaceError, K.KitError, R.RunError, R.A.AssistantError, OSError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2

    if a.cmd in ("doctor", "via-cells"):                 # look at the kit only; must work when it does not load
        return _kit_check(a, show)

    try:
        preset = load_constraint_file(a.constraints) if getattr(a, "constraints", None) else None
        S = Session(K.for_workspace(a.pdk, a.workspace), a.workspace, preset)
        if a.cmd == "tool":
            return _tool_command(a, S, show)
        if a.cmd == "info":
            show(S.pdk_info())
        elif a.cmd == "compare":
            return _compare(a, S, show)
        elif a.cmd == "flow":
            return _flow(a, S, show)
        elif a.cmd == "ui":
            from .ui import serve
            from .restart import restart_in
            serve(S, a.host, a.port, assistants_path=a.assistants, restart=restart_in)
        elif a.cmd == "summary":
            r = S.design_summary(a.design)
            print(json.dumps(r, indent=1) if a.json else r["text"])
            return 0 if r["all_done"] and not r["failed"] else 1
        elif a.cmd == "assistants":
            return _assistants(a, S, show)
        elif a.cmd == "sim":
            return _sim(a, S, show)
        elif a.cmd == "import-layout":
            show(S.layout_import(a.design, a.file, a.top, a.merge))
        elif a.cmd == "export":
            return _export(a, S, show)
        elif a.cmd == "import":
            show(S.schematic_import(a.design, a.netlist, a.format, a.top))
        elif a.cmd == "task":
            return _task(a, S, show)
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
    except (ApiError, K.KitError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
