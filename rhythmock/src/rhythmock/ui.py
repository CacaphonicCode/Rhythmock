"""Small local web UI for watching and editing a workspace.

    rhythmock ui --workspace workspace --port 8800      -> http://127.0.0.1:8800
    rhythmock-mcp ...                                   (the MCP server serves the same UI on 8800 by default)

It reads and writes the same workspace files as the MCP server, so it
shows an agent's edits within about a second and an agent sees yours on
its next call.  Standard library only.
"""
from __future__ import annotations

import base64
import inspect
import json
import os
import tempfile
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import agent_pause
from .api import ORIENTS, ApiError, Session
from .approvals import Approvals
from .tools import build_tools, check_arguments

def tool_table(S: Session) -> dict:
    """Every tool of the MCP server, callable from the page. The person at the
    UI is the owner, so the helper and constraint tools are always included."""
    return {fn.__name__: fn for fn in build_tools(S, allow_auto=True, allow_constraints=True)}


def describe_tools(tools: dict) -> list[dict]:
    out = []
    for name, fn in tools.items():
        params = []
        for pname, par in inspect.signature(fn).parameters.items():
            ann = par.annotation if isinstance(par.annotation, str) else getattr(par.annotation, "__name__", str(par.annotation))
            params.append({"name": pname, "type": ann, "required": par.default is inspect.Parameter.empty,
                           "default": None if par.default is inspect.Parameter.empty else par.default})
        out.append({"name": name, "doc": inspect.getdoc(fn) or "", "params": params,
                    "image": bool(getattr(fn, "returns_image", False))})
    return out


def _state(S: Session, design: str) -> dict:
    l = S.lay(design)
    d = S.run_drc(design, limit=60)
    out = {"design": design, "rev": S.revision(design), "bbox": l.bbox(), "grid": S.pdk.mfg_grid,
           # top of the chip first, then the markers (the drawing layer menu)
           "layers": [o["layer"] for o in reversed(S.pdk.layer_order()) if o["on_chip"]]
           + [o["layer"] for o in S.pdk.layer_order() if not o["on_chip"]],
           "via_defs": sorted(S.pdk.tech.via_defs) + sorted(n for n, v in S.pdk.fixed_vias().items() if v["placeable"]),
           "orients": list(ORIENTS),
           "counts": S.layout_query(design, limit=0)["object_counts"],
           "constraints": [{k: v for k, v in c.items() if k != "snapshot"} for c in l.constraints],
           "frozen": l.constraints_frozen,
           "drc": {k: d[k] for k in ("clean", "n_violations", "summary", "violations", "constraint_violations",
                                     "n_constraint_violations", "unsupported_rules", "decks")},
           "library_internal": d["library_internal"]["count"], "lvs": None, "schematic": None, "unplaced": [],
           "history": S.design_history(design, limit=15), "legend": _legend(S),
           "verilog": S.verilog_get(design)}
    if S.has_schematic(design):
        s = S.sch(design)
        out["schematic"] = s.summary()
        out["unplaced"] = sorted((set(s.instances) | set(s.pcells())) - {o["name"] for o in l.instances()})
        out["lvs"] = S.lvs_summary(design, n_errors=60)
    out["done"] = bool(out["drc"]["clean"] and out["lvs"] and out["lvs"]["match"])
    return out


def _legend(S: Session) -> list[dict]:
    """The drawable layers as the pictures show them, for the page's legend."""
    from .render import _HATCH, _HOLLOW, _metal_colors, layer_style
    mc = _metal_colors(S.pdk)
    out = []
    for o in S.pdk.layer_order():                      # bottom of the chip to the top, then markers
        s = layer_style(S.pdk, o["layer"], mc)
        out.append({"layer": o["layer"], "on_chip": o["on_chip"], "color": f"#{s['fill']:06x}",
                    "look": {_HOLLOW: "outline", _HATCH: "hatched"}.get(s["pattern"], "solid")})
    return out


LOOPBACK = {"127.0.0.1", "localhost", "::1"}

# When this process started: the page compares it to see that a restart (restart.py) is done.
STARTED = f"{os.getpid()}-{time.time():.3f}"


def make_handler(S: Session, lock: threading.Lock, assistants_path: Path | None = None, host: str = "127.0.0.1",
                 restart=None, restart_refusal: str | None = None):
    """restart(name): restarts the process in the named workspace (restart.restart_in);
    None when this process may not switch, with restart_refusal saying why."""
    from . import assistants as _assist
    from . import testbattery as _tb
    from . import workspaces as _ws
    tools = tool_table(S)
    from .userdata import assistants_file
    # the list in use, looked up on every request: saving the owner's own list takes effect at once
    apath = lambda: Path(assistants_path) if assistants_path else assistants_file()
    from .userdata import assistants_default, assistants_own
    own_list = lambda: Path(assistants_path) if assistants_path else assistants_own()   # what saving writes
    verify_job: dict = {}           # Verify on the AI agents tab (= rhythmock agent verify --record), one at a time

    def verifying() -> bool:
        return bool(verify_job) and verify_job["proc"].poll() is None

    def verify_status() -> dict:
        from . import agent_pause
        if not verify_job:
            return {"job": None}
        j, running = verify_job, verifying()
        log = Path(j["log"])
        tail = log.read_text(errors="replace").splitlines()[-60:] if log.exists() else []
        refused = agent_pause.refused() if running and j["paused"] else j.get("refused", [])
        return {"job": {"name": j["name"], "model": j["model"], "running": running,
                        "code": None if running else j["proc"].returncode, "log": j["log"],
                        "follow": f'tail -f "{j["log"]}"', "tail": "\n".join(tail), "paused": j["paused"],
                        "refused": len(refused), "refused_tools": sorted({r["tool"] for r in refused}),
                        "started": j["started"]}}

    def start_verify(name: str, model: str | None) -> dict:
        import re as _re
        import subprocess as _sp
        import sys as _sys
        from . import agent_pause
        from . import autorun as _R
        from .userdata import PROJECT, user_data
        if verifying():
            raise _assist.AssistantError(f'"{verify_job["name"]}" is being verified; wait for it or stop it')
        if (runner.status().get("run") or {}).get("running"):
            raise _assist.AssistantError("an agent task from this page is still working; wait for it or stop it")
        found = {a["name"]: a for a in _assist.load(apath())}
        if name not in found:
            raise _assist.AssistantError(f"no agent program called {name!r} in {apath()}")
        here = agent_pause.serving_port == _assist.FIXED_PORT          # this page holds the fixed address
        once = _assist.connected_once(found[name])   # lend the address (relay) instead of turning calls away
        if not here and _assist.fixed_address(found[name]) and _R._listening(_assist.FIXED_PORT):
            raise _assist.AssistantError(
                f"another program holds the fixed address (port {_assist.FIXED_PORT}), not this page, so its agent "
                "calls cannot be turned away during the test; stop it, or verify from a terminal")
        folder = user_data() / "agents" / "verify"
        folder.mkdir(parents=True, exist_ok=True)
        log = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{_re.sub(r'[^A-Za-z0-9]+', '-', name).strip('-')}.log"
        cmd = [_sys.executable, "-m", "rhythmock", "agent", "verify", "-a", name, "--assistants", str(apath()),
               "--record", "--ui-port", "0", *(["-m", model] if model else []),
               *(["--page-paused"] if here and not once else [])]
        if here and not once:
            agent_pause.start(f'rhythmock is verifying the agent program "{name}" from its page (a few minutes); '
                              "agent calls at this address are turned away until it ends, so that the test cannot "
                              "change the open workspace. Try again in a few minutes.")
        try:
            with open(log, "w") as fh:
                proc = _sp.Popen(cmd, cwd=str(PROJECT), stdout=fh, stderr=_sp.STDOUT, stdin=_sp.DEVNULL,
                                 start_new_session=True,
                                 env={**os.environ, "PYTHONUNBUFFERED": "1", **agent_pause.relay_env()})
        except OSError:
            if here and not once:
                agent_pause.stop()
            raise
        verify_job.clear()
        verify_job.update(name=name, model=model, proc=proc, log=str(log), paused=here and not once,
                          started=time.time())

        def finish():
            proc.wait()
            if here and not once:
                verify_job["refused"] = agent_pause.stop()
        threading.Thread(target=finish, daemon=True).start()
        return {"name": name, "log": str(log), "follow": f'tail -f "{log}"', "paused": here and not once}
    # agents start in the workspace's runs/web/, or in a temporary folder when the
    # project's instruction files (CLAUDE.md, AGENTS.md, ...) are above the workspace
    runner = _assist.Runner(_ws.agent_folder(Path(S.ws) / "runs" / "web", Path(S.ws)), S.ws, record_runs=True)
    approvals = Approvals(S.ws)

    def why_not_switch() -> str | None:
        if restart is None:
            return restart_refusal or "this rhythmock was started for one workspace and cannot switch"
        if runner.proc is not None and runner.proc.poll() is None:
            return "an AI agent started from this page is still working; stop it first"
        return None

    def workspaces_view() -> dict:
        from . import kits as _kits
        from .kitlayout import FOLDERS
        cur = Path(S.ws).resolve()
        named = cur.parent == _ws.root() and (cur / _ws.META).exists()
        items = []
        for w in _ws.list_all():
            items.append({"name": w["name"], "kit": w.get("pdk"), "designs": len(w["designs"]),
                          "runs": len(_ws.Workspace(w["path"]).runs()), "current": Path(w["path"]).resolve() == cur})
        why = why_not_switch()
        return {"current": {"name": cur.name if named else None, "path": str(cur), "named": named,
                            "kit": _kits.label(S.pdk.dir), "kit_title": S.pdk.name,
                            "designs": S.list_designs()["designs"]},
                "workspaces": items, "root": str(_ws.root()), "kits": _kits.list_kits(),
                "runs": _ws.Workspace(cur).run_rows(),
                "snapshots": [{k: s.get(k) for k in ("name", "created", "designs", "note")}
                              for s in _ws.Workspace(cur).snapshots()] if named else [],
                "kits_dir": str(_kits.kits_dir()), "folders": FOLDERS,
                "switch": {"ok": why is None, "why_not": why}}

    def switch_to(name: str) -> dict:
        why = why_not_switch()
        if why:
            raise _ws.WorkspaceError(f"cannot switch now: {why}")
        _ws.find(name)                                      # exists?
        restart(name)
        return {"restarting": True, "workspace": name}

    def mcp_url():
        a = S.agent_server()
        return f"{a['address']}/mcp" if a.get("attached") and a.get("address") else None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):          # keep stdout/stderr quiet (stdio MCP uses them)
            pass

        def _trusted(self) -> bool:
            """Only this page may use the API. A web site open in the same browser could
            otherwise send requests to 127.0.0.1 (changing designs, starting an assistant);
            and a site whose name resolves to 127.0.0.1 ("DNS rebinding") arrives with its
            own name in Host. So: Host must be this machine (or the address rhythmock was
            told to listen on), and a browser's Origin, when sent, must be the same."""
            h = urlparse("//" + (self.headers.get("Host") or ""))
            if host not in ("0.0.0.0", "::") and (h.hostname or "") not in LOOPBACK | {host}:
                return False
            origin = self.headers.get("Origin")
            if origin and origin != "null":
                o = urlparse(origin)
                if (o.hostname, o.port) != (h.hostname, h.port):
                    return False
            return self.headers.get("Sec-Fetch-Site", "same-origin") in ("same-origin", "none")

        def _send(self, code: int, body: bytes, ctype: str, headers: dict | None = None):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(body)

        def _json(self, obj, code: int = 200):
            self._send(code, json.dumps(obj).encode(), "application/json")

        def do_GET(self):
            u = urlparse(self.path)
            q = {k: v[0] for k, v in parse_qs(u.query).items()}
            if not self._trusted():
                return self._json({"error": "refused: request from another site"}, 403)
            try:
                if u.path == "/api/assistants":
                    try:
                        found, err = _assist.load(apath()), None
                    except _assist.AssistantError as e:
                        found, err = [], str(e)
                    return self._json({"config": str(apath()), "exists": apath().exists(), "error": err,
                                       "own": apath() == own_list() and own_list().exists(),
                                       "default_list": str(assistants_default()),
                                       "mcp_url": mcp_url(), "running": runner.status()["run"],
                                       "workspace_name": Path(S.ws).name,
                                       "assistants": [{"name": a["name"], "program": a["command"][0],
                                                       "found": a["found"], "untested": _assist.trust(a),
                                                       "install": a.get("install"),
                                                       "setup": (a.get("setup") or "").replace(
                                                           "{mcp_url}", mcp_url() or "http://127.0.0.1:8765/mcp"),
                                                       "models": bool(a.get("model_args")),
                                                       "output": a.get("output", "text")}
                                                      for a in found]})
                if u.path == "/api/assistant/run":
                    return self._json(runner.status(int(q.get("since", 0))))
                if u.path == "/api/assistants/list":       # the whole list, to edit it on the page
                    from .agentlog import FORMATS
                    return self._json({"path": str(apath()), "own": own_list().exists(), "save_to": str(own_list()),
                                       "text": _assist.list_text(own_list(), assistants_default()),
                                       "formats": list(FORMATS)})
                if u.path == "/api/assistant/models":
                    try:
                        found = {a["name"]: a for a in _assist.load(apath())}
                    except _assist.AssistantError as e:
                        return self._json({"error": str(e)}, 400)
                    if q.get("name") not in found:
                        return self._json({"error": f"no assistant called {q.get('name')!r}"}, 404)
                    return self._json(_assist.models(found[q["name"]], Path.home()))
                # the test battery (= pixi run test-battery; started in the background, not an MCP tool)
                if u.path == "/api/testbattery":
                    return self._json({"cases": [{"name": c["name"], "category": c["category"], "title": c["title"]}
                                                 for c in _tb.cases(list(_tb.CATEGORIES))],
                                       "categories": list(_tb.CATEGORIES), "folder": str(_tb.results_root()),
                                       "batteries": _tb.overview(), "parallel": _tb.default_parallel(),
                                       "computer": _tb.computer_text(_tb.computer())})
                if u.path == "/api/testbattery/chart":
                    try:
                        return self._send(200, _tb.chart(q.get("name", ""), q.get("file", "")), "image/png")
                    except _tb.CaseError as e:
                        return self._json({"error": str(e)}, 404)
                if u.path == "/api/testbattery/picture":
                    try:
                        return self._send(200, _tb.picture(q.get("name", ""), q.get("key", "")), "image/png")
                    except _tb.CaseError as e:
                        return self._json({"error": str(e)}, 404)
                if u.path == "/api/testbattery/queue":
                    return self._json(_tb.queue_view())
                if u.path == "/api/testbattery/runs":
                    try:
                        return self._json(_tb.progress(q.get("name", "")))
                    except _tb.CaseError as e:
                        return self._json({"error": str(e)}, 404)
                if u.path == "/api/assistants/verify":       # = rhythmock agent verify --record, started here
                    return self._json(verify_status())
                if u.path == "/api/assistants/check":
                    try:
                        found = _assist.load(apath())
                    except _assist.AssistantError as e:
                        return self._json({"error": str(e)}, 400)
                    return self._json({"results": _assist.health_all(found, mcp_url(), Path.cwd())})
                if u.path == "/api/approvals":
                    return self._json(approvals.status())
                if u.path == "/api/questions":           # the page looks: the owner counts as watching
                    from .questions import Questions
                    qs = Questions(S.ws)
                    qs.seen()
                    return self._json({"pending": qs.pending()})
                if u.path == "/":
                    return self._send(200, PAGE.encode(), "text/html; charset=utf-8")
                if u.path == "/favicon.ico":
                    return self._send(204, b"", "image/x-icon")
                with lock:
                    if u.path == "/api/designs":
                        from .kits import label as _label
                        return self._json({**S.list_designs(), "pdk": S.pdk.name, "kit": _label(S.pdk.dir),
                                           "workspace_name": Path(S.ws).name, "server_started": STARTED})
                    if u.path == "/api/workspaces":
                        return self._json(workspaces_view())
                    if u.path == "/api/runs/file":
                        w = _ws.Workspace(S.ws)
                        name = q.get("file", "summary.txt")
                        if name not in _ws.RUN_FILES:
                            return self._json({"error": f"not a run file: {name}"}, 400)
                        try:
                            f = w.find_run(q.get("run"))
                        except _ws.WorkspaceError as e:
                            return self._json({"error": str(e)}, 400)
                        if f.name != q.get("run") or not (f / name).exists():
                            return self._json({"error": f"{name} of run {q.get('run')} does not exist (yet)"}, 404)
                        return self._json({"run": f.name, "file": name,
                                           "text": (f / name).read_text(encoding="utf-8", errors="replace")})
                    if u.path == "/api/kits/check":
                        from . import doctor, kits as _kits
                        try:
                            res = doctor.check(_kits.resolve(q["name"], need_config=False), smoke=False)
                        except _kits.KitError as e:
                            return self._json({"error": str(e)}, 400)
                        return self._json({**res, "text": doctor.render(res)})
                    if u.path == "/api/tools":
                        return self._json({"tools": describe_tools(tools)})
                    if u.path == "/api/activity":
                        return self._json(S.activity(q.get("design") or None, int(q.get("limit", 25))))
                    if u.path == "/api/rev":
                        return self._json({"rev": S.revision(q["design"])})
                    if u.path == "/api/state":
                        return self._json(_state(S, q["design"]))
                    if u.path == "/schematic.svg":
                        return self._send(200, S.sch(q["design"]).to_svg().encode(), "image/svg+xml")
                    if u.path == "/img":
                        bbox = [float(x) for x in q["bbox"].split(",")] if q.get("bbox") else None
                        layers = [x for x in q.get("layers", "").split(",") if x] or None
                        w = int(q.get("w", 1000))
                        box = bbox or S.lay(q["design"]).bbox()
                        if q.get("maxh") and box:       # fit the picture into the visible area
                            aspect = max(box[2] - box[0], 1e-6) / max(box[3] - box[1], 1e-6)
                            w = max(200, min(w, int(int(q["maxh"]) * aspect)))
                        with tempfile.TemporaryDirectory() as td:
                            p = S.render(q["design"], bbox, layers, w,
                                         q.get("drc") == "1", str(Path(td) / "v.png"))
                            data = Path(p).read_bytes()
                        # the layer list's numbers, for exactly the area this picture shows
                        use = S.layer_use(q["design"], S.last_view.get("view"))
                        return self._send(200, data, "image/png", {"X-View": json.dumps(S.last_view),
                                                                   "X-Layers": json.dumps(use, separators=(",", ":"))})
                self._json({"error": "not found"}, 404)
            except (ApiError, KeyError, ValueError) as e:
                self._json({"error": str(e)}, 400)
            except Exception as e:      # pragma: no cover
                traceback.print_exc()
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

        def do_POST(self):
            u = urlparse(self.path)
            if not self._trusted():
                return self._json({"error": "refused: request from another site"}, 403)
            try:
                n = int(self.headers.get("Content-Length", 0))
                req = json.loads(self.rfile.read(n) or b"{}")
                if u.path == "/api/assistants/verify":
                    try:
                        return self._json({"result": start_verify(str(req.get("name", "")), req.get("model") or None)})
                    except _assist.AssistantError as e:
                        return self._json({"error": str(e)}, 400)
                if u.path == "/api/assistants/verify/stop":
                    if not verifying():
                        return self._json({"result": {"stopped": False, "why": "no verify is running"}})
                    import signal as _signal
                    try:
                        os.killpg(verify_job["proc"].pid, _signal.SIGINT)
                    except OSError:
                        verify_job["proc"].send_signal(_signal.SIGINT)
                    return self._json({"result": {"stopped": True}})
                if u.path == "/api/assistant/ask" and agent_pause.relaying():
                    return self._json({"error": f"this page's agent address is lent to {agent_pause.relaying()}: "
                                                "agent tasks from the page wait until it ends"}, 400)
                if u.path == "/api/assistant/ask" and verifying():
                    return self._json({"error": f'"{verify_job["name"]}" is being verified; agent calls at this '
                                                "page are turned away until it ends: wait for it or stop it"}, 400)
                if u.path == "/api/assistant/ask":
                    # the command comes from assistants.toml only; the page sends the request text
                    try:
                        found = {a["name"]: a for a in _assist.load(apath())}
                        if req.get("name") not in found:
                            raise _assist.AssistantError(f"no assistant called {req.get('name')!r} in {apath()}")
                        a = found[req["name"]]
                        if req.get("model") or req.get("effort"):
                            from .autorun import RunError, with_model_and_effort
                            try:
                                a = with_model_and_effort(a, str(req.get("model") or "").strip() or None,
                                                          str(req.get("effort") or "").strip() or None, apath())
                            except RunError as e:
                                raise _assist.AssistantError(str(e)) from None
                        if req.get("context") is False:
                            a = {**a, "context": False}
                        return self._json({"result": runner.start(a, str(req.get("request", "")),
                                                                  req.get("design"), req.get("selected"), mcp_url(),
                                                                  test=bool(req.get("test")),
                                                                  model=(req.get("model") or None),
                                                                  effort=(req.get("effort") or None))})
                    except _assist.AssistantError as e:
                        return self._json({"error": str(e)}, 400)
                # the test battery (= pixi run test-battery --dry-run / a run / --resume / Ctrl+C)
                try:
                    if u.path == "/api/testbattery/plan":
                        combos = _tb.form_plan(req)
                        return self._json({"result": {"runs": [c["key"] for c in combos],
                                                      "problems": _tb.check_programs(combos, str(apath()))}})
                    if u.path == "/api/testbattery/start":
                        return self._json({"result": _tb.start(req, str(apath()))})
                    if u.path == "/api/testbattery/resume":
                        return self._json({"result": _tb.resume(str(req.get("name", "")), str(apath()))})
                    if u.path == "/api/testbattery/queue/add":
                        return self._json({"result": _tb.queue_add_form(req, str(apath()))})
                    if u.path == "/api/testbattery/queue/move":
                        return self._json({"result": _tb.queue_move(str(req.get("name", "")), str(req.get("where", "")))})
                    if u.path == "/api/testbattery/queue/start":
                        return self._json({"result": _tb.queue_start(str(apath()))})
                    if u.path == "/api/testbattery/queue/stop":
                        return self._json({"result": _tb.queue_stop()})
                    if u.path == "/api/testbattery/queue/pause":
                        return self._json({"result": _tb.queue_pause()})
                    if u.path == "/api/testbattery/open":
                        wname = _tb.open_run(str(req.get("name", "")), str(req.get("key", "")))
                        return self._json({"result": {"copied_as": wname, **switch_to(wname)}})
                    if u.path == "/api/testbattery/stop":
                        return self._json({"result": _tb.stop(str(req.get("name", "")))})
                    if u.path == "/api/testbattery/pause":
                        return self._json({"result": _tb.pause(str(req.get("name", "")))})
                except (_tb.CaseError, _ws.WorkspaceError) as e:     # e.g. the page cannot switch now
                    return self._json({"error": str(e)}, 400)
                # the owner's agent list (= rhythmock assistants add | reset, or editing the file)
                try:
                    if u.path == "/api/assistants/list":
                        found = _assist.save_list(str(req.get("text", "")), own_list())
                        return self._json({"result": {"saved": str(own_list()), "agents": [a["name"] for a in found]}})
                    if u.path == "/api/assistants/add":
                        a = _assist.add_entry(req.get("fields") or {}, own_list(), assistants_default())
                        return self._json({"result": {"saved": str(own_list()), "added": a["name"]}})
                    if u.path == "/api/assistants/reset":
                        kept = _assist.reset_list(own_list())
                        return self._json({"result": {"kept_as": str(kept) if kept else None, "now": str(apath())}})
                except _assist.AssistantError as e:
                    return self._json({"error": str(e)}, 400)
                if u.path == "/api/assistant/stop":
                    return self._json({"result": runner.stop()})
                if u.path.startswith(("/api/workspaces/", "/api/kits/", "/api/workspace/")):
                    from . import kits as _kits
                    try:
                        if u.path == "/api/workspaces/new":
                            src = _ws.find(req["copy_from"]) if req.get("copy_from") else None
                            w = _ws.create(str(req.get("name", "")).strip(), src, pdk=req.get("kit") or None)
                            out = {"created": w.name, "kit": w.meta().get("pdk")}
                            if req.get("open"):
                                out.update(switch_to(w.name))
                            return self._json({"result": out})
                        if u.path == "/api/workspaces/open":
                            return self._json({"result": switch_to(str(req.get("name", "")))})
                        if u.path.startswith("/api/workspaces/snapshot"):
                            cur = Path(S.ws).resolve()
                            if not (cur / _ws.META).exists():
                                raise _ws.WorkspaceError("this is not a named workspace, so it has no snapshots; "
                                                         "open or make a named one")
                            w = _ws.Workspace(cur)
                            if u.path == "/api/workspaces/snapshot/new":
                                s = w.snapshot(str(req.get("name", "")), note=str(req.get("note") or "made in the web UI"))
                                return self._json({"result": {"snapshot": s["name"]}})
                            if u.path == "/api/workspaces/snapshot/diverge":
                                n = w.diverge(str(req.get("name", "")), str(req.get("new_workspace", "")).strip())
                                out = {"created": n.name}
                                if req.get("open"):
                                    out.update(switch_to(n.name))
                                return self._json({"result": out})
                            if u.path == "/api/workspaces/snapshot/restore":
                                why = why_not_switch()
                                if why:
                                    raise _ws.WorkspaceError(f"cannot restore here: {why} (the command line can: "
                                                             f"rhythmock -w {cur.name} snapshot restore NAME)")
                                busy = (S.agent_server() or {}).get("seconds_since_agent_call")
                                if busy is not None and busy < 60 and not req.get("force"):
                                    raise _ws.WorkspaceError(f"an AI agent used this workspace {busy:.0f} s ago; "
                                                             "restoring now would pull its work away. Stop it first, "
                                                             "or restore anyway")
                                r = w.restore(str(req.get("name", "")))
                                restart(cur.name)          # nothing stale stays in memory
                                return self._json({"result": {**{k: v for k, v in r.items() if k != "folder"},
                                                              "restarting": True, "workspace": cur.name}})
                        if u.path == "/api/kits/new":
                            return self._json({"result": _kits.new(str(req.get("name", "")).strip())})
                        if u.path == "/api/workspace/kit":
                            cur = Path(S.ws).resolve()
                            why = why_not_switch()
                            if why:
                                raise _ws.WorkspaceError(f"cannot change the kit now: {why}")
                            r = _kits.use(cur, str(req.get("kit", "")))
                            restart(cur.name)
                            return self._json({"result": {**r, "restarting": True}})
                    except (_ws.WorkspaceError, _kits.KitError, KeyError) as e:
                        return self._json({"error": str(e)}, 400)
                    return self._json({"error": f"no such request: {u.path}"}, 404)
                if u.path == "/api/approvals/answer":
                    return self._json({"result": approvals.answer(str(req["id"]), bool(req["allow"]),
                                                                  "" if req["allow"] else str(req.get("note", "")))})
                if u.path == "/api/questions/answer":
                    from .questions import Questions
                    return self._json({"result": Questions(S.ws).answer(str(req.get("id", "")), str(req.get("answer", "")))})
                if u.path == "/api/approvals/settings":
                    return self._json({"result": approvals.set_asking(bool(req["ask"]))})
                method, args = req.get("method"), req.get("args", {})
                if urlparse(self.path).path != "/api/call" or method not in tools:
                    return self._json({"error": f"no such tool: {method}"}, 400)
                fn = tools[method]
                problem = check_arguments(fn, args)
                if problem:
                    S.log_call("ui", method, args, False, problem, 0.0)
                    return self._json({"error": problem}, 400)
                t0 = time.perf_counter()
                try:
                    with lock:
                        if method in ("constraint_add", "constraint_remove"):
                            # the person at the UI owns the obstacles, even when they are frozen for agents
                            l = S.lay(args["design"], create=method == "constraint_add")
                            frozen, l.constraints_frozen = l.constraints_frozen, False
                            try:
                                res = fn(**args)
                            finally:
                                l.constraints_frozen = frozen
                                S._save(args["design"])
                        else:
                            allow, S.allow_auto = S.allow_auto, True
                            try:
                                res = fn(**args)
                            finally:
                                S.allow_auto = allow
                        if getattr(fn, "returns_image", False):
                            res = {"path": res, "image_png_base64": base64.b64encode(Path(res).read_bytes()).decode()}
                except Exception as e:
                    S.log_call("ui", method, args, False, str(e), (time.perf_counter() - t0) * 1000)
                    raise
                S.log_call("ui", method, args, True, None, (time.perf_counter() - t0) * 1000)
                self._json({"result": res})
            except (ApiError, KeyError, TypeError, ValueError) as e:
                self._json({"error": str(e)}, 400)
            except Exception as e:      # pragma: no cover
                traceback.print_exc()
                self._json({"error": f"{type(e).__name__}: {e}"}, 500)

    return Handler


def serve(session: Session, host: str = "127.0.0.1", port: int = 8800, block: bool = True,
          assistants_path: Path | str | None = None, restart=None, restart_refusal: str | None = None):
    """assistants_path: the assistants.toml for the Assistant tab (default:
    USER-DATA/agents/assistants.toml). restart: see make_handler (None: the page cannot
    switch workspace or kit)."""
    httpd = ThreadingHTTPServer((host, port), make_handler(session, threading.Lock(), assistants_path, host,
                                                           restart, restart_refusal))
    httpd.daemon_threads = True
    if block:
        print(f"rhythmock UI: http://{host}:{httpd.server_address[1]}  (workspace {session.ws})")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            pass
        return httpd
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    return httpd


PAGE = r"""<!doctype html><html><head><meta charset="utf-8"><title>rhythmock</title>
<style>
:root{--ink:#1c2330;--muted:#667085;--line:#d9dee7;--soft:#f4f6f9;--accent:#2563eb;--accent-soft:#e8efff;--ok:#11602a;--okbg:#d7f5df;--bad:#8f1d1d;--badbg:#fde0e0;--warn:#7a5200;--warnbg:#fff1cc}
*{box-sizing:border-box} html,body{height:100%} body{margin:0;font:13px/1.45 system-ui,-apple-system,"Segoe UI",sans-serif;color:var(--ink);background:var(--soft);display:flex;flex-direction:column}
html,body{overflow-x:hidden}
header{display:flex;flex-wrap:wrap;gap:6px 8px;align-items:center;padding:7px 12px;background:#1c2330;color:#fff;white-space:nowrap;min-height:46px}
header b{font-size:15px;letter-spacing:.02em;margin-right:4px} header select{font:inherit}
header .pill,header button{white-space:nowrap}
#bws{max-width:26vw;overflow:hidden;text-overflow:ellipsis} #bws .k{color:#aab3c2;font-weight:400}
#wsdlg{position:fixed;inset:0;background:rgba(20,25,35,.45);display:none;z-index:80;align-items:flex-start;justify-content:center;padding-top:5vh}
#wsdlg.on{display:flex}
#wsbox{background:#fff;border-radius:10px;width:min(860px,95vw);max-height:88vh;overflow:auto;padding:12px 18px 18px;box-shadow:0 8px 30px rgba(0,0,0,.3)}
#wsbox h2{font-size:16px;margin:4px 0 8px;display:flex;align-items:center} #wsbox h2 button{margin-left:auto}
#wsbox td.cur{font-weight:600} #wsbox table.runs td{font-size:12px;white-space:nowrap} #wsbox table.runs button{padding:0 6px;font-size:12px} #wsbox .folders td:first-child{white-space:nowrap;font-family:ui-monospace,monospace}
#restarting{position:fixed;inset:0;background:rgba(255,255,255,.85);z-index:90;display:none;align-items:center;justify-content:center;font-size:16px}
header button{background:#2c3646;color:#fff;border-color:#4a576d} header button:hover:not(:disabled){background:#3a475c}
.sep{width:1px;height:22px;background:#3c475a;margin:0 2px}
#savebar{display:flex;gap:6px;align-items:center}
#wrap{display:flex;flex:1;min-height:0}
#layerpanel{width:196px;display:flex;flex-direction:column;border-right:1px solid var(--line);background:#fff;min-height:0}
#layerpanel.folded{width:30px} #layerpanel.folded #lplist,#layerpanel.folded .lpbtns,#layerpanel.folded #lpuse,#layerpanel.folded #lptitle{display:none}
#lphead{display:flex;align-items:center;gap:4px;padding:8px 6px 4px 8px} #lptitle{font-weight:600;flex:1}
#lphead button{padding:0 6px} .lpbtns{display:flex;gap:4px;padding:0 8px 6px} .lpbtns button{flex:1;padding:1px 4px;font-size:12px}
#lplist{overflow:auto;flex:1;padding:0 6px 10px 8px;font-size:12.5px}
#lplist label{display:flex;align-items:center;gap:6px;padding:2px 0;cursor:pointer;white-space:nowrap}
#lplist .lname{flex:1;min-width:0;overflow:hidden;text-overflow:ellipsis}
#lplist .luse{flex:none;color:var(--muted);font-size:11px;font-variant-numeric:tabular-nums} .luse b{color:var(--ink)}
#lplist label.unused .lname{color:#a9b1bd} #lplist label.unused .lsw{opacity:.3} #lplist label.unused .luse{color:#c3c9d2}
.lpuse{text-align:right;color:var(--muted);font-size:11px;padding:0 8px 3px;cursor:help}
.lpsec{color:var(--muted);font-size:11px;margin:4px 0 2px} .lpmark{margin-top:10px;border-top:1px solid var(--line);padding-top:6px}
.lsw{display:inline-block;width:14px;height:10px;border:1.5px solid;flex:none}
#left{flex:1;min-width:0;display:flex;flex-direction:column;padding:8px 8px 8px 10px;gap:6px}
.bar{display:flex;gap:6px;flex-wrap:wrap;align-items:center}
#tools{background:#fff;border:1px solid var(--line);border-radius:8px;padding:5px 6px}
.seg{display:inline-flex;border:1px solid #9aa6b5;border-radius:6px;overflow:hidden}
.seg button{border:0;border-radius:0;border-right:1px solid #d0d6df;padding:4px 9px} .seg button:last-child{border-right:0}
.seg button.on{background:var(--accent);color:#fff}
.opt{display:inline-flex;gap:4px;align-items:center;color:var(--muted)} .opt select,.opt input{color:var(--ink)}
#msgbar{min-height:20px;display:flex;gap:10px;align-items:center}
#msg{color:var(--bad);white-space:pre-wrap} #hint{color:var(--muted)}
#stage{flex:1;overflow:hidden;background:#fff;border:1px solid var(--line);border-radius:8px;position:relative}
#canvas{position:relative;display:inline-block;cursor:crosshair;user-select:none}
#canvas img{display:block;max-width:none;transform-origin:0 0} #sel{position:absolute;border:2px dashed var(--accent);background:rgba(37,99,235,.12);display:none;pointer-events:none}
#zoombox{position:absolute;right:10px;bottom:10px;display:flex;gap:4px} #zoombox button{min-width:30px;background:#fffd}
#pos{font-variant-numeric:tabular-nums}
#right{width:430px;display:flex;flex-direction:column;border-left:1px solid var(--line);background:#fff;min-height:0}
#tabs{display:flex;flex-wrap:wrap;gap:2px;padding:6px 8px 0;border-bottom:1px solid var(--line);background:var(--soft)}
#tabs button{border:1px solid transparent;border-bottom:0;border-radius:6px 6px 0 0;background:transparent;padding:5px 10px;color:var(--muted)}
#tabs button.on{background:#fff;border-color:var(--line);color:var(--ink);font-weight:600;margin-bottom:-1px}
.pane{display:none;overflow:auto;padding:10px 12px 20px;flex:1} .pane.on{display:block}
h3{margin:16px 0 6px;font-size:12px;text-transform:uppercase;letter-spacing:.05em;color:var(--muted)} .pane>h3:first-child{margin-top:2px}
.card{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin:8px 0;background:#fff}
#qbar{position:fixed;top:12px;left:50%;transform:translateX(-50%);z-index:61;max-width:min(720px,80vw);background:#eef6ff;border:1px solid #6b9bd1;border-radius:8px;box-shadow:0 4px 18px rgba(0,0,0,.18);padding:8px 12px}
#qbar .row{flex-wrap:wrap}
#apbar{position:fixed;bottom:16px;left:16px;z-index:60;max-width:min(640px,60vw);background:#fff8e6;border:1px solid #e0b44c;border-radius:8px;box-shadow:0 4px 18px rgba(0,0,0,.18);padding:8px 12px}
#apbar code{display:block;max-height:5.5em;overflow:auto;white-space:pre-wrap;word-break:break-all;font-size:11px;margin:4px 0}
.hrow{padding:5px 0;border-bottom:1px solid #eef0f3;overflow-wrap:anywhere} .hrow .muted{font-size:12px}
.pill{display:inline-block;padding:2px 9px;border-radius:10px;font-weight:600}
.ok{background:var(--okbg);color:var(--ok)}.bad{background:var(--badbg);color:var(--bad)}.na{background:#e6e9ee;color:#556}.warn{background:var(--warnbg);color:var(--warn)}
button{font:inherit;padding:3px 10px;border:1px solid #9aa6b5;background:#fff;border-radius:6px;cursor:pointer;color:var(--ink)}
button:hover:not(:disabled){background:#eef2f7} button:disabled{opacity:.45;cursor:default}
button.primary{background:var(--accent);border-color:var(--accent);color:#fff} button.primary:hover:not(:disabled){background:#1d4fd7}
input,select{font:inherit;padding:2px 6px;border:1px solid #9aa6b5;border-radius:6px;background:#fff}
table{border-collapse:collapse;width:100%} td{padding:3px 4px;border-bottom:1px solid #eef0f3;vertical-align:top}
.row{display:flex;gap:6px;align-items:center;flex-wrap:wrap;margin:5px 0}
ol.steps{margin:4px 0 8px;padding-left:20px} ol.steps li{margin:2px 0} #aother code{user-select:all} .lnk{color:var(--accent);cursor:pointer}
code{background:#eef0f3;padding:0 3px;border-radius:3px}
.mpick{display:inline-block;position:relative;vertical-align:middle}
.mpick>summary{list-style:none;cursor:pointer;border:1px solid var(--line);border-radius:4px;background:#fff;padding:2px 22px 2px 8px;min-width:130px;max-width:300px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;position:relative}
.mpick>summary::-webkit-details-marker{display:none} .mpick>summary::after{content:"\25BE";position:absolute;right:7px;color:var(--muted)}
.mpick.off>summary{color:var(--muted);background:var(--soft)}
.mpbox{position:absolute;z-index:30;left:0;top:100%;margin-top:2px;background:#fff;border:1px solid var(--line);border-radius:6px;box-shadow:0 4px 14px rgba(0,0,0,.12);padding:6px 8px;min-width:100%;max-height:280px;overflow:auto;white-space:nowrap}
.mpbox label{display:block;padding:1px 0}
.muted{color:var(--muted)} .out{white-space:pre-wrap;word-break:break-all;background:var(--soft);padding:6px;max-height:300px;overflow:auto;margin:4px 0;border-radius:6px}
.out.okbox{background:var(--okbg);color:var(--ok)} .out.badbox{background:var(--badbg);color:var(--bad)}
textarea{font:12px/1.35 ui-monospace,monospace;width:100%;border:1px solid #9aa6b5;border-radius:6px;padding:5px}
#hl{position:absolute;border:2px solid #e8590c;box-shadow:0 0 0 1px #fff;display:none;pointer-events:none}
#hl .hd{position:absolute;width:10px;height:10px;background:#fff;border:2px solid #e8590c;pointer-events:auto}
#hl .sw{left:-7px;bottom:-7px;cursor:nesw-resize} #hl .se{right:-7px;bottom:-7px;cursor:nwse-resize}
#hl .nw{left:-7px;top:-7px;cursor:nwse-resize} #hl .ne{right:-7px;top:-7px;cursor:nesw-resize}
#histl td{font-size:12px} .redo td{color:#99a}
</style></head><body>
<header><b>rhythmock</b>
 <button id="bws" onclick="openWs()" title="Workspaces and kits: see them, open another workspace, make a new one, add a kit">&#x1F4C1; <span id="wsname">workspace</span> <span class="k" id="wskit"></span> &#x25BE;</button>
 <select id="design" title="design"></select>
 <span class="sep"></span>
 <span id="savebar"><button id="bundo" onclick="doUndo()" disabled>&#x27F2; Undo</button><button id="bredo" onclick="doRedo()" disabled>&#x27F3; Redo</button>
  <span id="savestate" class="pill na">-</span>
  <button id="bsave" onclick="doSave()" title="Save the design as a new version (Ctrl+S)">Save</button>
  <button id="bsaveas" onclick="doSaveAs()" title="Copy the design to a new name and save it there">Save as&hellip;</button>
  <button id="brevert" onclick="doRevert()" title="Go back to the last saved version">Revert&hellip;</button></span>
 <span class="sep"></span>
 <span id="done" class="pill na">-</span><span id="agent" class="pill na" title="">no agent</span>
 <span id="live" class="muted"></span></header>
<div id="wsdlg" onclick="if(event.target===this)closeWs()"><div id="wsbox"></div></div>
<div id="restarting"></div>
<div id="apbar" style="display:none"></div>
<div id="qbar" style="display:none"></div>
<div id="wrap"><div id="layerpanel" title="which layers the picture shows">
 <div id="lphead"><span id="lptitle">Layers</span><button id="lpfold" onclick="foldLayers()" title="fold the layer list away / back">&#x25C0;</button></div>
 <div class="lpbtns"><button onclick="allLayers(true)" title="show every layer">All</button><button onclick="allLayers(false)" title="hide every layer">None</button></div>
 <div id="lpuse" class="lpuse" title="Shapes on each layer (rectangles and other outlines, those inside placed cells included; labels are not counted): how many are in the part of the chip the picture shows now / how many the whole chip has. A greyed layer has none.">in view / chip</div>
 <div id="lplist" class="muted">(open a design)</div></div>
<div id="left">
 <div id="tools" class="bar">
  <span class="seg" id="toolseg">
   <button data-tool="select" class="on" title="Select, move and resize objects; drag on empty space marks a region (V)">Select</button>
   <button data-tool="rect" title="Drag to draw a rectangle on the chosen layer (R)">Rectangle</button>
   <button data-tool="via" title="Click to place a via of the chosen type (A)">Via</button>
   <button data-tool="label" title="Click to place a pin label (T)">Label</button>
   <button data-tool="keepout" title="Drag to mark an area that layout must stay out of (K)">Keep-out</button>
   <button data-tool="keepin" title="Drag to mark an area that layout must stay inside; several keep-in areas together make one allowed area (I)">Keep-in</button>
   <button data-tool="locked" title="Drag to mark an area whose contents must not change (L)">Locked</button>
   <button data-tool="region" title="Drag to mark a region, even over objects (G)">Region</button></span>
  <span class="opt">layer <select id="rlayer"></select></span>
  <span class="opt">net <input id="rnet" size="7" placeholder="(opt.)"></span>
  <span class="opt">via <select id="vdef"></select></span>
  <span class="opt">label <input id="ltext" size="7" placeholder="port name"></span>
  <span class="opt" title="which layers the area applies to: all, or a comma-separated list">area layers <input id="clayers" size="9" value="all"></span>
  <span class="opt" title="notify: edits are allowed with a warning; enforce: edits are refused">mode <select id="cmode"><option>notify</option><option>enforce</option></select></span>
 </div>
 <div class="bar">
  <button onclick="fit()" title="Show the whole design">Fit</button><button onclick="zoomSel()">Zoom to selection</button>
  <label><input type="checkbox" id="drc" onchange="draw()"> DRC markers</label>
  <a id="schlink" target="_blank" class="lnk">schematic</a>
  <span id="pos" class="muted" style="margin-left:auto"></span>
 </div>
 <div id="msgbar"><div id="msg"></div><div id="hint"></div></div>
 <div id="stage"><div id="canvas"><img id="img" draggable="false"><div id="sel"></div>
  <div id="hl"><div class="hd sw" data-corner="sw"></div><div class="hd se" data-corner="se"></div><div class="hd nw" data-corner="nw"></div><div class="hd ne" data-corner="ne"></div></div></div>
  <div id="zoombox"><button onclick="zoomBy(1/1.5)" title="Zoom in (or the mouse wheel over the picture). Drag with the right or middle button (or Space + left button) to move the view; a sideways scroll moves it sideways">+</button><button onclick="zoomBy(1.5)" title="Zoom out (or the mouse wheel over the picture). Drag with the right or middle button (or Space + left button) to move the view; a sideways scroll moves it sideways">&minus;</button></div></div>
</div>
<div id="right">
 <div id="tabs">
  <button data-tab="design">Design</button><button data-tab="layout">Layout</button><button data-tab="check">Check</button>
  <button data-tab="sim">Simulate</button><button data-tab="history">History</button><button data-tab="agent" title="every tool call, by agents and from this page">Activity</button><button data-tab="assist" title="give an AI agent a task; which agents are available">AI agents</button><button data-tab="tools">All tools</button></div>

 <div class="pane" id="pane-design">
 <h3>Verilog of this design</h3>
 <div class="card" id="dvcard">
 <textarea id="dvtext" rows="9" spellcheck="false" oninput="dvNote()" placeholder="(open a design)"></textarea>
 <div class="row"><span class="opt" title="the module the schematic is built from (blank: the first module in the text)">top module <input id="dvtop" size="10" oninput="dvNote()"></span>
  <span class="opt" title="overrides of the top module's parameters, e.g. WIDTH=8">parameters <input id="dvparams" size="16" placeholder="(optional)" oninput="dvNote()"></span></div>
 <div class="row">
  <label title="Ticked: the layout stays as it is when the schematic is rebuilt (cells the new schematic no longer has stay until you remove them). Not ticked: the layout starts over."><input type="checkbox" id="dvkeep"> keep the layout</label></div>
 <div class="row"><button id="dvapply" class="primary" onclick="dvApply()" title="Synthesize this Verilog into the design's schematic and keep the text with the design. Undo brings the old schematic and layout back.">Apply: rebuild the schematic</button>
  <button id="dvdiscard" onclick="dvFill();dvNote()" title="Put back the Verilog that is kept with the design">Discard my edits</button>
  <button id="dvagent" onclick="tab('assist');startFrom('implement')" title="opens the AI agents tab with a request to make this design's Verilog into a layout that passes every check; you can change the request before you press Run">Implement with an AI agent...</button></div>
 <div id="dvnote" class="muted"></div>
 <div class="row" id="dvverrow" style="display:none"><span class="opt" title="every Verilog this design was rebuilt from, oldest first; 1 is the original">earlier versions <select id="dvver"></select></span>
  <button onclick="dvLoadVersion()" title="Put the chosen version in the box above (nothing changes until you press Apply)">Put this version in the box</button></div>
 </div>
 <h3>New design</h3>
 <div class="card">
 <div class="row"><input id="ndname" size="12" placeholder="design name">
  <select id="ndsrc" onchange="ndSrc()"><option value="vtext">Verilog, typed or pasted</option><option value="vfile">Verilog file</option>
   <option value="netlist">netlist file (CDL / SPICE / gate-level Verilog)</option><option value="gds">layout file (GDS / OASIS)</option>
   <option value="empty">empty schematic (draw it by hand)</option></select></div>
 <div class="row" id="ndfilerow" style="display:none"><input id="ndpath" size="44" placeholder="file path, e.g. rhythmock/examples/counter4.v (relative to where rhythmock runs)"></div>
 <textarea id="ndtext" rows="7" placeholder="module inv(input a, output y);&#10;  assign y = ~a;&#10;endmodule"></textarea>
 <div class="row" id="ndparamrow"><input id="ndparams" size="34" placeholder="parameters (optional), e.g. A_WIDTH=4, B_WIDTH=4"></div>
 <div class="row"><span id="ndtoprow"><input id="ndtop" size="12" placeholder="top module"></span><button id="ndcreate" class="primary" onclick="newDesign()">Create</button>
  <span class="muted">Verilog is synthesized into a schematic of library cells.</span></div>
 </div>
 <h3>Schematic</h3>
 <div id="schbox" class="muted">no schematic</div>
 <div class="row"><button onclick="openTool('schematic_edit')">Edit schematic…</button><button onclick="openTool('schematic_get',{part:'nets'})">List nets…</button>
  <button onclick="openTool('schematic_export',{fmt:'spice'})">Export…</button></div>
 <h3>Import / export (Virtuoso exchange)</h3>
 <div class="row"><input id="iopath" size="34" placeholder="file path on this computer (blank = workspace default)"></div>
 <div class="row">import
  <button onclick="imp('layout_import')" title="GDSII / OASIS, e.g. Virtuoso Stream Out">layout GDS/OASIS</button>
  <button onclick="imp('schematic_import')" title="CDL / SPICE / gate-level Verilog netlist">schematic netlist</button>
  <input id="iotop" size="8" placeholder="top (opt.)"></div>
 <div class="row">export
  <button onclick="exp('export_layout',{fmt:'gds'})">GDS</button><button onclick="exp('export_layout',{fmt:'oasis'})">OASIS</button>
  <button onclick="exp('export_layout',{fmt:'skill'})" title="SKILL script that rebuilds the layout natively in Virtuoso">SKILL</button>
  <button onclick="exp('schematic_export',{fmt:'spice'})">CDL netlist</button><button onclick="exp('schematic_export',{fmt:'verilog'})">Verilog netlist</button></div>
 </div>

 <div class="pane" id="pane-layout">
 <h3>Selected object</h3>
 <div id="objpanel" class="muted card"></div>
 <h3>Automatic helpers</h3>
 <div class="row"><button onclick="call('auto_place',{utilization:+$('util').value||0.5})">Auto place</button> utilization <input id="util" size="3" value="0.5">
  <button onclick="call('add_power_straps',{})">Power straps</button></div>
 <div class="row"><button onclick="call('auto_route',{rip_up:$('ripup').checked})">Auto route</button><label><input type="checkbox" id="ripup" checked> rip up old routing</label>
  <button onclick="if(confirm('Remove all drawn shapes, vias and labels? (Undo brings them back.)'))call('layout_clear',{scope:'routing'})">Clear routing</button></div>
 <h3>Region</h3>
 <div class="muted">Mark a region by dragging on empty space with Select, or anywhere with the Region tool; then use the buttons below. Layer, net, via and label come from the tool bar above the picture.</div>
 <div id="selinfo" class="row"></div>
 <div class="row"><button onclick="addRect()">Draw rectangle</button><button onclick="addVia()">Place via at centre</button><button onclick="addLabel()">Add label at centre</button></div>
 <div class="row"><input id="iname" size="7" placeholder="instance"><input id="imaster" size="9" placeholder="cell (if not in schematic)"><select id="iorient"></select><button onclick="placeInst()">Place at lower-left corner</button></div>
 <div class="row"><select id="ckind"><option>keepout</option><option>keepin</option><option>locked</option></select><button onclick="addCons()">Add region constraint</button>
  <button onclick="listSel()">List objects in selection</button></div>
 <div id="objs"></div>
 <div id="pcbox" style="display:none">
 <h3>Parametric cells</h3>
 <div class="muted">Devices that the kit draws itself from these parameters. They are placed, not drawn: afterwards only the parameters can be changed (click the placed cell), never the shapes.</div>
 <div class="row"><select id="pccell" onchange="pcPick()"></select> <span id="pcdev" class="muted"></span></div>
 <div id="pcform" class="row"></div>
 <div class="row"><label>name <input id="pcname" size="6" placeholder="M1"></label> nets
  <label>D <input id="pcd" size="5"></label><label>G <input id="pcg" size="5"></label><label>S <input id="pcs" size="5"></label><label>B <input id="pcb" size="5"></label></div>
 <div class="row"><button id="bpcadd" class="primary" onclick="pcAdd()">Add to schematic and place</button><button id="bpcplace" onclick="pcPlace()" title="without a schematic device">Place only</button>
  <span class="muted">at the lower-left corner of the region, else at 0, 0</span></div>
 </div>
 <h3>Keep-out, keep-in and locked areas</h3>
 <div class="muted">Draw them with the Keep-out, Keep-in and Locked tools above the picture. With keep-in areas, the layout must stay inside them (all of them together make the allowed area). An agent cannot remove the ones you make.</div>
 <div id="cons"></div>
 <h3>Layers</h3>
 <div class="muted">Choose which layers the picture shows in the list on the left (their colours are there too).
  Blue lines are the x = 0 and y = 0 axes; the numbers along the edges are microns.</div>
 </div>

 <div class="pane" id="pane-check">
 <h3>Status</h3><div id="status"></div>
 <h3>Run</h3>
 <div class="row"><button id="bdrc" class="primary" onclick="runDrc()">Run DRC</button><label><input type="checkbox" id="drclib"> also report errors inside library cells</label></div>
 <div class="row"><button id="blvs" class="primary" onclick="runLvs()">Run LVS</button><select id="lvslevel"><option value="cell">cell level</option><option value="transistor">transistor level</option></select></div>
 <div class="row"><button id="bsum" onclick="runSummary()">Summary</button>
  <span class="muted">where every design stands: Verilog sim, schematic sim, DRC, LVS, layout sim, saving</span></div>
 <div id="chkout" class="out" style="display:none"></div>
 <div id="sumout"></div>
 <h3>Layout against Verilog</h3>
 <div class="muted">Does the layout do what the Verilog says? A proof that the schematic does what the Verilog does (Yosys), LVS for the layout, and the layout simulated in SPICE against the Verilog's values as a second opinion.</div>
 <div class="row"><span class="opt" title="blank: the design's own Verilog (its latest version)">Verilog file <input id="vvpath" size="26" placeholder="(the design's own)"></span>
  <span class="opt" title="a version of the design's own Verilog (1 = the original); blank: the latest">version <input id="vvver" size="3"></span>
  <span class="opt" title="blank: the first module in the file">top <input id="vvtop" size="8"></span></div>
 <div class="row"><span class="opt" title="blank: an input called clk or clock">clock <input id="vvclk" size="6"></span>
  <span class="opt" title="a synchronous reset that sets every flip-flop; blank: rst / reset (active 1) or rst_n / reset_n (active 0)">reset <input id="vvrst" size="6"></span>
  <span class="opt" title="the reset's value that resets">active <select id="vvact"><option>1</option><option>0</option></select></span></div>
 <div class="row"><span class="opt" title="with memory: how many clock cycles the proof may use; if it does not close, only that many cycles after reset are checked">cycles <input id="vvcyc" size="3" value="20"></span>
  <span class="opt" title="steps of the SPICE second opinion (0: skip it; it takes about a minute per few dozen steps on a mid-sized layout)">SPICE steps <input id="vvspice" size="3" value="24"></span>
  <span class="opt" title="the random test steps are chosen from this seed, so a check can be repeated exactly">seed <input id="vvseed" size="3" value="1"></span>
  <button id="bverify" class="primary" onclick="runVerify()">Check</button></div>
 <div id="vvout" class="out" style="display:none"></div>
 <h3>DRC findings</h3><div class="muted">"show" zooms the picture to the finding.</div><div id="drcl"></div>
 <h3>LVS findings</h3><div id="lvsl"></div>
 </div>

 <div class="pane" id="pane-sim">
 <h3>Simulate (SPICE, ngspice)</h3>
 <div class="row">netlist from <select id="simsrc"><option>schematic</option><option>layout</option></select>
</div>
 <div class="row" id="simpars" title="what the layout's wiring adds (netlist from layout only)">layout parasitics:
  <label title="resistance of poly and metal wires"><input type="checkbox" class="simpar" value="wire_r" checked> wire R</label>
  <label title="resistance of contacts and vias"><input type="checkbox" class="simpar" value="via_r" checked> via R</label>
  <label title="capacitance of the wiring to the substrate"><input type="checkbox" class="simpar" value="ground_c" checked> C to ground</label>
  <label title="capacitance between different nets (off: it goes to ground)"><input type="checkbox" class="simpar" value="coupling_c" checked> coupling C</label>
  <label title="source/drain junctions of the transistors"><input type="checkbox" class="simpar" value="junction_c" checked> junctions</label></div>
 <div class="row"><button id="bnet" onclick="spiceNet()">SPICE netlist</button>
  <button id="blogic" onclick="logicSim()">Logic check</button><label><input type="checkbox" id="simboth"> schematic and layout side by side</label></div>
 <div class="row">clock <input id="simclk" size="6" placeholder="(none)"> vectors <input id="simvec" size="24" placeholder='all combinations, or [{"a":1},...]'></div>
 <div class="row"><button id="btran" onclick="tranSim()">Transient</button> for <input id="simstop" size="4" value="10"> ns, inputs:</div>
 <textarea id="siminputs" rows="3" placeholder='{"a": {"clock": {"period_ns": 2}}, "b": 1}   (0/1, {"volts":..}, {"clock":..}, {"bits":"0110","period_ns":1}, {"pwl":[[t,v],..]})'></textarea>
 <div id="simout"></div>
 <h3>Verilog testbench (Icarus Verilog)</h3>
 <div class="muted">Runs the Verilog itself, as written, with a testbench that prints with $display and ends with $finish.
  (The SPICE runs above simulate the synthesized gates.)</div>
 <textarea id="vtb" rows="7" placeholder="module tb;&#10;  reg a, b; wire y;&#10;  mydesign dut(.a(a), .b(b), .y(y));&#10;  initial begin a = 0; b = 1; #1 $display(&quot;y = %b&quot;, y); $finish; end&#10;endmodule"></textarea>
 <div class="row"><label><input type="checkbox" id="vincl" checked> together with this design's Verilog</label>
  top <input id="vtop" size="8" placeholder="(auto)"><button id="bvsim" onclick="verilogSim()">Run testbench</button></div>
 <div id="vout"></div>
 </div>

 <div class="pane" id="pane-history">
 <h3>History and saved versions</h3>
 <div class="muted">Every change is written to the design at once (that is how this page and an agent share it) and can be undone.
  <b>Save</b> keeps the current state as a numbered version to come back to.</div>
 <div id="histl"></div>
 </div>

 <div class="pane" id="pane-agent">
 <h3>Activity</h3>
 <div class="muted">An AI agent works on this workspace through the MCP server; this page shows its edits as they happen.
  To give an agent a task, see the <span class="lnk" onclick="tab('assist')">AI agents</span> tab.
  Areas you mark (Keep-out, Locked) belong to you: the agent sees them, but cannot remove them.</div>
 <div class="muted">Your keep-out, keep-in and locked areas are listed in the Layout tab.</div>
 <h3>Activity (tool calls by agents and from this page)</h3>
 <div class="row"><label><input type="checkbox" id="actone" onchange="loadActivity()"> only the open design</label>
  <span class="muted">newest first; the whole log is activity.jsonl in the workspace</span></div>
 <div id="actl" class="muted">-</div>
 </div>

 <div class="pane" id="pane-assist">
 <h3>Give an AI agent a task</h3>
 <ol class="steps"><li>Pick an agent in the list below: it shows which agent programs are installed here and ready.</li>
  <li>Type the task, for example <i>Design a 4-bit adder and take it to a done summary</i>, or <i>Route the open design until DRC is clean</i>.</li>
  <li>Press <b>Run</b>. Its reasoning and steps appear below, its edits appear in the picture as it makes them, and Undo takes them back.</li></ol>
 <div id="anone" class="card" style="display:none"></div>
 <h3>Available agents</h3>
 <div id="ahealth"></div>
 <div class="row"><button id="bacheck" onclick="checkAssistants()" title="is each program installed, does it start, is it connected to rhythmock? (free, a few seconds)">Check again</button>
  <button id="baadd" onclick="addAgentOpen()" title="set up another agent program: its name, the command that starts it and a few details">Add an agent...</button>
  <button id="baedit" onclick="editAgentsOpen()" title="change, remove or add agents in the list itself">Edit the list...</button>
  <button id="bareset" onclick="resetAgents()" style="display:none" title="use the list that comes with rhythmock again (yours is kept as assistants.toml.bak)">Back to the default list</button></div>
 <div class="muted" id="alistnote">The list in use: <code id="aconf">assistants.toml</code></div>
 <div id="aaddbox" class="card" style="display:none">
  <b>Add an agent</b> <span class="muted">(written to your own list; the default list stays as it is)</span>
  <div class="row"><span class="opt" title="shown in the list of agents">name <input id="adname" size="16" placeholder="My agent"></span>
   <span class="opt" title="what its program writes: lets rhythmock show its steps, reasoning and token use. Plain text if unsure.">output <select id="adoutput"></select></span></div>
  <div class="row"><span class="opt" style="flex:1" title="the program and its options, as you would type them. {prompt} is replaced by the task (without it, the task is sent to its input); {mcp_url} by rhythmock's address">command <input id="adcommand" style="width:100%" placeholder="myagent -p {prompt} --output-format json"></span></div>
  <div class="row"><span class="opt" title="the option that chooses a model, e.g. --model (empty: it cannot choose)">model option <input id="admodelopt" size="9" placeholder="--model"></span>
   <span class="opt" title="models to offer in the menu, separated by commas">models <input id="admodels" size="18" placeholder="model-a, model-b"></span></div>
  <div class="row"><span class="opt" title="the option that sets how hard it thinks, e.g. --effort (empty: none)">effort option <input id="adeffortopt" size="9" placeholder="--effort"></span>
   <span class="opt" title="its effort levels, separated by commas">levels <input id="adefforts" size="18" placeholder="low, medium, high"></span></div>
  <div class="row"><span class="opt" style="flex:1" title="shown when it is not connected yet: how to connect it to rhythmock once">how to connect it <input id="adsetup" style="width:100%" placeholder="e.g. myagent mcp add rhythmock {mcp_url}"></span></div>
  <div class="row"><span class="opt" style="flex:1" title="shown when it is not installed: a web page or a command">where to get it <input id="adinstall" style="width:100%" placeholder="https://..."></span></div>
  <div class="row"><button class="primary" onclick="addAgent()">Add</button><button onclick="$('aaddbox').style.display='none'">Cancel</button>
   <span class="muted">Then press Test to see that it reaches rhythmock.</span></div>
 </div>
 <div id="aeditbox" class="card" style="display:none">
  <b>The list of agents</b> <span class="muted" id="aeditwhere"></span>
  <textarea id="aedittext" rows="16" spellcheck="false"></textarea>
  <div class="row"><button class="primary" onclick="saveAgents()">Save</button><button onclick="$('aeditbox').style.display='none'">Cancel</button>
   <span class="muted">It is checked before it is saved; the list before is kept as assistants.toml.bak.</span></div>
 </div>
 <h3>The task</h3>
 <div class="row"><span class="opt">agent <select id="aname" onchange="showChosenUntested()"></select></span>
  <span class="opt" title="the AI model to use, from the ones the agent program offers (its list comes from assistants.toml, or from the program itself); 'other...' for any other name">model <select id="amodel" onchange="modelPicked()"><option value="">(its default)</option></select>
   <input id="amodelother" size="14" placeholder="model name" style="display:none"></span>
  <span class="opt" id="aeffortbox" title="how hard the model thinks, if the agent program lets you choose (the levels its documentation names)">effort <select id="aeffort"><option value="">(its default)</option></select></span>
  <button id="batest" onclick="testAssistant()" title="runs the chosen agent once with a tiny request, to see that it reaches rhythmock and may use its tools (uses its AI briefly)">Test</button>
  <button id="baverify" onclick="verifyAgent()" title="the full test (rhythmock agent verify), the way the agent is used: one small test battery case from start to finish, graded, then a short request with a model and effort level from rhythmock's menus; rhythmock checks that it ran, reached rhythmock, made a design that is proven correct, accepts the menus' choices, and that its output and token use could be read. A pass is recorded. A few minutes; uses its AI allowance">Verify...</button></div>
 <div id="averify"></div>
 <div id="auntested"></div>
 <div class="row"><label title="the design you have open, the selected object, and where the MCP server is"><input type="checkbox" id="actx" checked> tell it what I have open</label>
  <label title="an agent's change (any tool that edits, saves, imports or exports) waits for your Allow or Deny in a box at the top of the page; looking and checking never waits">
  <input type="checkbox" id="apask" onchange="setAsk()"> ask me before it changes designs</label></div>
 <div class="row"><span class="muted">Start from:</span>
  <button id="qsdescribe" onclick="startFrom('describe')" title="describe a module in plain words; the agent writes the Verilog and a testbench, then takes it to a finished layout, and asks you what your words leave open">Describe a module in words</button>
  <button id="qsimplement" onclick="startFrom('implement')" title="the agent makes Verilog (the open design's, or Verilog you paste) into a layout that passes every check">Implement Verilog</button>
  <span class="muted">fills in the request below; change it as you like, then Run. Agents may ask you questions: they appear at the top of the page.</span></div>
 <textarea id="areq" rows="5" placeholder="e.g. Why does DRC flag the metal2 near (3, 4)? Fix it if it is simple.   (Ctrl+Enter runs)"></textarea>
 <div class="row"><button id="bask" class="primary" onclick="askAssistant()">Run</button><button id="bastop" onclick="stopAssistant()" disabled>Stop</button>
  <span id="astat" class="muted"></span></div>
 <div id="arununtested"></div>
 <div id="awarn"></div>
 <pre id="aout" class="out" style="max-height:55vh;min-height:120px"></pre>
 <div id="acalls" class="muted"></div>
 <h3>Test battery</h3>
 <div class="muted">Runs the Verilog test cases (<code>rhythmock/test-battery</code>) with the agent programs, models and
  effort levels you choose, one run after another, each in a workspace of its own, and grades every result against the
  original Verilog. Every run uses the agent program's AI allowance. The same as <code>pixi run test-battery</code> in a
  terminal; it keeps running if you close the page. Results: <code id="tbroot">USER-DATA/test-battery</code>.</div>
 <details id="tbnew"><summary><b>New test battery...</b></summary>
  <div class="row"><span class="opt" title="the cases are grouped by size; tick the groups to run">cases</span> <span id="tbcats"></span></div>
  <div class="row"><span class="opt" style="flex:1" title="cases by name, separated by commas (* matches anything); added to the groups ticked above. Nothing ticked and no names: all cases">or by name <input id="tbnames" style="width:100%" placeholder="e.g. inv, adder4, *counter*"></span></div>
  <div><b>agent programs</b> <span class="muted">tick one or more models and effort levels in each menu; every one ticked makes runs of its own; nothing ticked = the program's own</span></div>
  <div id="tbuses"></div>
  <div class="row"><button id="tbadd" onclick="tbAddUse()">+ another agent program</button></div>
  <div class="row"><span class="opt" title="auto_place, auto_route and add_power_straps: rhythmock's tools that place the cells and draw the wiring automatically. Offered: the test mostly measures whether the agent drives the steps sensibly. Not offered: the agent must place and wire the layout itself, which is far harder. Both: every case is run both ways">automatic layout tools <select id="tbhelpers"><option value="on" selected>offered</option><option value="both">both: offered, and not offered</option><option value="off">not offered (the agent lays out by hand)</option></select></span>
   <span class="opt" title="how many agent runs go at the same time; it starts at what suits this computer (one per three cores and 1.5 GB of free memory, 1 to 8: most of a run is waiting for the AI model, but larger cases keep a core busy). Programs that reach rhythmock only at the fixed address (Antigravity, and programs not yet verified) run one at a time; the grading after each run is one at a time. More at once finishes sooner but uses a 5-hour window faster (not more tokens in all), and the runs share this computer">runs at the same time <input id="tbpar" type="number" min="1" max="16" value="" style="width:4em"></span>
   <span class="opt" title="a run is stopped after this long">minutes per run <input id="tbmin" size="4" value="30"></span>
   <span class="opt" title="a run is stopped when the program reports more tokens than this (empty: no limit)">tokens per run <input id="tbtok" size="8" placeholder="no limit"></span>
   <span class="opt" title="a run is stopped after this many design-tool calls (empty: no limit)">tool calls per run <input id="tbcalls" size="5" placeholder="no limit"></span>
   <span class="opt" title="a word for the results folder">name <input id="tbname" size="10" value="test"></span></div>
  <div class="row"><button id="tblist" onclick="tbPlan()" title="what would run; starts nothing">List the runs</button>
   <button id="tbstart" class="primary" onclick="tbStart()">Start...</button>
   <button id="tbqueueadd" onclick="tbQueueAdd()" title="does not start it: puts it at the end of the queue below, which runs its test batteries one after another, the first first. A usage limit holds the queue until the limit resets; if the allowance runs out, the batteries at the top were run first">Add to the queue</button></div>
  <pre id="tbplan" class="out" style="display:none;max-height:30vh"></pre>
 </details>
 <div id="tbqueue"></div>
 <div id="tball"></div>
 <div id="tbshow"></div>
 <h3>Other ways to use an agent</h3>
 <div id="aother" class="muted"></div>
 <div id="amcp" class="muted"></div>
 </div>

 <div class="pane" id="pane-tools">
 <h3>All tools (same set as the MCP server)</h3>
 <div class="row"><select id="tname" onchange="pickTool()"></select><button id="trun" class="primary" onclick="runTool()">Run</button></div>
 <div id="tdoc" class="muted" style="white-space:pre-wrap"></div>
 <div id="targs"></div>
 <img id="timg" style="max-width:100%;display:none">
 <pre id="tout" style="white-space:pre-wrap;word-break:break-all;background:#f3f5f8;padding:6px;max-height:420px;overflow:auto"></pre>
 </div>
</div></div>
<script>
let D=null, view=null, cur=null, sel=null, rev=null, st=null, busy=false, selObj=null, tool='select', firstInit=true, spaceDown=false;
// Tabs on the right. The choice is remembered in this browser only.
function tab(n){if(n=='assist')loadAssistants();
  for(const b of document.querySelectorAll('#tabs button'))b.classList.toggle('on',b.dataset.tab==n);
  for(const p of document.querySelectorAll('.pane'))p.classList.toggle('on',p.id=='pane-'+n);try{localStorage.setItem('rhythmock-tab',n)}catch(e){}}
document.querySelectorAll('#tabs button').forEach(b=>b.onclick=()=>tab(b.dataset.tab));
// Drawing tools over the picture.
function setTool(t){tool=t;document.querySelectorAll('#toolseg button').forEach(b=>b.classList.toggle('on',b.dataset.tool==t));
  $('hint').textContent={rect:'Drag to draw a rectangle on the chosen layer.',via:'Click to place a via.',label:'Click to place a label.',
    keepout:'Drag to mark a keep-out area.',keepin:'Drag to mark a keep-in area.',locked:'Drag to mark a locked area.',region:'Drag to mark a region.'}[t]||''}
document.querySelectorAll('#toolseg button').forEach(b=>b.onclick=()=>setTool(b.dataset.tool));
const $=id=>document.getElementById(id), esc=s=>String(s).replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
function say(t,ok){$('msg').style.color=ok?'#11602a':'#8f1d1d';$('msg').textContent=t||''}
async function get(u){const r=await fetch(u);const j=await r.json();if(j.error)throw new Error(j.error);return j}
async function call(method,args){say('');try{const r=await fetch('/api/call',{method:'POST',body:JSON.stringify({method,args:{design:D,...args}})});
  const j=await r.json();if(j.error){say(j.error);return null}
  const w=(j.result.added||[j.result]).flatMap(a=>a&&a.constraint_warnings||[]);if(w.length)say('warning: enters '+w.map(x=>x.kind+' '+x.constraint).join(', '));
  await refresh();return j.result}catch(e){say(e.message);return null}}
function agentPill(a){const p=$('agent');p.style.cursor='pointer';p.onclick=()=>tab('assist');
  if(!a||!a.attached){p.className='pill na';p.textContent='no agent attached';p.title='No MCP server is running on this workspace. Click: how to give an AI agent a task.';return}
  const byUrl=a.transport&&a.transport!='stdio',recent=a.seconds_since_agent_call!=null&&a.seconds_since_agent_call<120;
  p.className='pill '+(byUrl&&!recent?'na':'ok');
  p.textContent=(byUrl?(recent?'agent active':'ready for agents'):'agent attached')+(a.freeze_constraints?' · areas frozen':'')+(a.helpers_hidden?' · no helpers':'');
  p.title=`MCP server pid ${a.pid}, started ${a.started}, ${a.transport}${a.address?' at '+a.address+'/mcp':''}`+
    (a.seconds_since_agent_call!=null?`; last agent call ${Math.round(a.seconds_since_agent_call)} s ago`:'')+'. Click: the AI agents tab.'}
// The layer list on the left: which layers the picture shows. Hidden ones are remembered in
// this browser (layers never touched stay visible); nothing is sent to the workspace.
let layerList=null,hiddenLayers=new Set();
try{hiddenLayers=new Set(JSON.parse(localStorage.getItem('rhythmock.hiddenLayers')||'[]'))}catch(e){}
function swatch(l){return `border-color:${l.color};background:${l.look=='solid'?l.color:l.look=='hatched'?`repeating-linear-gradient(135deg,${l.color} 0 2px,transparent 2px 5px)`:'transparent'}`}
// in the order of the chip: its top first, down to the silicon; then the marker layers
function fillLayers(legend){const chip=legend.filter(l=>l.on_chip!==false).reverse(),marks=legend.filter(l=>l.on_chip===false);
  layerList=legend.map(l=>l.layer);$('lplist').classList.remove('muted');
  const row=l=>`<label data-row="${esc(l.layer)}" data-look="${esc(l.look)}"><input type="checkbox" data-layer="${esc(l.layer)}"${hiddenLayers.has(l.layer)?'':' checked'} onchange="layerToggled(this)"><span class="lsw" style="${swatch(l)}"></span><span class="lname">${esc(l.layer)}</span><span class="luse"></span></label>`;
  $('lplist').innerHTML=`<div class="lpsec">&#x2191; top of the chip</div>${chip.map(row).join('')}<div class="lpsec">&#x2193; silicon</div>`+
    (marks.length?`<div class="lpsec lpmark" title="drawing aids: not made on the chip">markers (not on the chip)</div>${marks.map(row).join('')}`:'');showUse()}
// How much of the design is on each layer: {layer: [shapes in the picture now, shapes on the
// whole chip]}, sent with every picture (layers with none are left out).
let layerUse={};
function shortN(n){return n<1000?String(n):n<9950?(n/1000).toFixed(1)+'k':n<999500?Math.round(n/1000)+'k':(n/1e6).toFixed(1)+'M'}
function showUse(){for(const row of $('lplist').querySelectorAll('label[data-row]')){const l=row.dataset.row,u=layerUse[l],n=row.querySelector('.luse');
  row.classList.toggle('unused',!u);row.dataset.inview=u?u[0]:0;row.dataset.chip=u?u[1]:0;
  n.innerHTML=u?`${u[0]?`<b>${shortN(u[0])}</b>`:'0'} / ${shortN(u[1])}`:'&ndash;';
  row.title=`${l} (${row.dataset.look}): `+(u?`${u[0]} of its ${u[1]} shape${u[1]==1?'':'s'} ${u[0]==1&&u[1]==1?'is':'are'} in the picture now`:'not used in this design')}}
function keepHidden(){try{localStorage.setItem('rhythmock.hiddenLayers',JSON.stringify([...hiddenLayers]))}catch(e){}}
function layerToggled(cb){const l=cb.dataset.layer;if(cb.checked)hiddenLayers.delete(l);else hiddenLayers.add(l);keepHidden();draw()}
function allLayers(on){for(const cb of $('lplist').querySelectorAll('input[data-layer]')){cb.checked=on;if(on)hiddenLayers.delete(cb.dataset.layer);else hiddenLayers.add(cb.dataset.layer)}keepHidden();draw()}
function shownLayers(){if(!layerList)return '';const shown=layerList.filter(l=>!hiddenLayers.has(l));
  return shown.length==layerList.length?'':shown.length?shown.join(','):'(none)'}
function foldLayers(){const p=$('layerpanel');p.classList.toggle('folded');$('lpfold').innerHTML=p.classList.contains('folded')?'&#x25B6;':'&#x25C0;';draw()}
// Workspaces and kits (the folder button in the header). Opening another workspace or
// changing the kit restarts rhythmock in that workspace; the page reloads when it is back.
let wsv=null;
async function openWs(){$('wsdlg').classList.add('on');$('wsbox').innerHTML='<div class="muted">loading...</div>';
  try{wsv=await get('/api/workspaces');renderWs()}catch(e){$('wsbox').innerHTML=`<span class="pill bad">error</span> ${esc(e.message)}`}}
function closeWs(){$('wsdlg').classList.remove('on')}
function kitOpts(sel){return wsv.kits.map(k=>`<option value="${esc(k.name)}"${k.ready?'':' disabled'}${k.name==sel?' selected':''}>${esc(k.name)}${k.ready?'':' (not ready)'}</option>`).join('')}
function renderWs(){const v=wsv,c=v.current,sw=v.switch;
  const no=sw.ok?'':`<div class="card"><span class="pill warn">note</span> Switching is not possible here: ${esc(sw.why_not)}</div>`;
  const rows=v.workspaces.map(w=>`<tr><td class="${w.current?'cur':''}">${esc(w.name)}${w.current?' (open now)':''}</td><td>${esc(w.kit||'-')}</td>
    <td>${w.designs} design${w.designs==1?'':'s'}</td><td>${w.runs} AI run${w.runs==1?'':'s'}</td>
    <td>${w.current?'':`<button onclick="openWorkspace('${esc(w.name)}')"${sw.ok?'':' disabled'}>Open</button>`}</td></tr>`).join('');
  const kitRows=v.kits.map(k=>`<tr><td>${esc(k.name)}${k.name==c.kit?' (this workspace)':''}</td>
    <td>${k.ready?'<span class="pill ok">ready</span> '+esc(k.title||''):'<span class="pill warn">not ready</span> <span class="muted">'+esc(k.problem||'')+'</span>'}</td>
    <td><button onclick="checkKit('${esc(k.name)}')" title="what is in the kit, what is missing and how to fix it (rhythmock doctor)">Check</button></td></tr>`).join('');
  const folders=Object.entries(v.folders).map(([f,w])=>`<tr><td>${esc(f)}/</td><td>${esc(w)}</td></tr>`).join('');
  $('wsbox').innerHTML=`<h2>Workspaces and kits<button onclick="closeWs()">Close</button></h2>
  <div class="card">Open now: workspace <b>${esc(c.name||c.path)}</b> with the kit <b>${esc(c.kit)}</b> (${esc(c.kit_title)}),
   ${c.designs.length} design${c.designs.length==1?'':'s'}. <span class="muted">A workspace holds designs, the files given to AI agents,
   their runs and snapshots; each one keeps its kit. All of them are in ${esc(v.root)}.</span></div>${no}
  <h3>AI runs in this workspace</h3>${runsTable(v.runs)}<div id="runview"></div>
  <h3>Snapshots of this workspace</h3>${c.named?snapsHtml(v.snapshots,sw):'<div class="muted">Only a named workspace has snapshots.</div>'}
  <h3>Open a workspace</h3><table>${rows||'<tr><td class="muted">none yet</td></tr>'}</table>
  <div class="muted">Opening another workspace restarts rhythmock there (a few seconds); this page follows.
   An AI agent connected to rhythmock is disconnected briefly and reconnects to the new workspace.</div>
  <h3>New workspace</h3>
  <div class="row"><input id="nwname" size="16" placeholder="name, e.g. Adder8"><span class="opt">kit <select id="nwkit">${kitOpts(c.kit)}</select></span>
   <span class="opt">start <select id="nwfrom"><option value="">empty</option>${v.workspaces.map(w=>`<option value="${esc(w.name)}">as a copy of ${esc(w.name)}</option>`).join('')}</select></span>
   <label><input type="checkbox" id="nwopen" checked${sw.ok?'':' disabled'}> open it</label><button class="primary" onclick="newWs()">Create</button></div>
  <div class="muted">Names: letters, digits, _ - . (no spaces). A copy keeps the kit of the workspace it copies.</div>
  <h3>Kit of this workspace</h3>
  ${c.designs.length?`<div class="muted">It is <b>${esc(c.kit)}</b>. It cannot change while the workspace has designs (a layout made with one kit means nothing in another):
     make a new workspace with the other kit instead.</div>`:
   `<div class="row"><select id="cukit">${kitOpts(c.kit)}</select><button onclick="changeKit()"${sw.ok?'':' disabled'}>Use this kit</button>
     <span class="muted">(possible while the workspace has no designs; rhythmock restarts with it)</span></div>`}
  <h3>Kits</h3><div class="muted">Each kit is one folder in ${esc(v.kits_dir)}. Git never uploads them, except the free freepdk45.</div>
  <table>${kitRows}</table><pre id="kitcheck" class="out" style="display:none"></pre>
  <h3>New kit</h3>
  <div class="row"><input id="nkname" size="16" placeholder="name, e.g. mykit"><button onclick="newKit()">Create kit folder</button></div>
  <div class="muted">Makes the kit's folder with one labeled folder for each kind of file. Copy the kit's files into them
   (that is all: rhythmock reads them from there), then press Check. The folders:</div>
  <table class="folders">${folders}</table><div id="nkout"></div>`}
function runWhen(n){const m=/^(\d{4})(\d{2})(\d{2})-(\d{2})(\d{2})/.exec(n);return m?`${m[1]}-${m[2]}-${m[3]} ${m[4]}:${m[5]}`:n}
function runsTable(rs){if(!rs.length)return '<div class="muted">none yet. Give an AI agent a task in the AI agents tab (or with <code>agent prompt</code>); each run keeps its summary, full log, reasoning and token count here.</div>';
  const n=v=>v==null?'-':Number(v).toLocaleString('en-US');
  const btn=(r,f,l)=>r.files.includes(f)?`<button onclick="showRunFile('${esc(r.run)}','${f}')">${l}</button>`:'';
  return `<table class="runs"><tr class="muted"><td>when</td><td>agent</td><td>from</td><td>min</td><td>calls</td><td>tokens</td><td>done</td><td></td></tr>`+
    rs.slice().reverse().map(r=>`<tr title="${esc(r.run)}"><td>${esc(runWhen(r.run))}</td>
      <td>${r.untested?'<span class="pill bad" title="an agent program not tested with rhythmock: results and token counts are not confirmed">!</span> ':''}${esc(r.assistant||'?')}${r.model?' ('+esc(r.model)+')':''}</td>
      <td>${esc(r.source||'-')}</td><td>${r.minutes??'-'}</td><td>${r.calls??'-'}${r.failed_calls?` (${r.failed_calls} failed)`:''}</td>
      <td title="${r.tokens_in!=null?n(r.tokens_in)+' in, '+n(r.tokens_out)+' out'+(r.cost_usd!=null?', $'+r.cost_usd:''):'not reported by the program'}">${n(r.tokens)}</td>
      <td>${r.unfinished?'<span class="pill warn">running / cut off</span>':r.success?'<span class="pill ok">yes</span>':'<span class="pill bad">no</span>'}</td>
      <td>${btn(r,'summary.txt','Summary')}${btn(r,'report.txt','Full log')}${btn(r,'verbose-log.txt','Reasoning')}</td></tr>`).join('')+'</table>'}
function snapsHtml(ss,sw){
  const rows=ss.slice().reverse().map(s=>`<tr><td>${esc(s.name)}</td><td class="muted">${esc(s.created||'')}</td>
    <td class="muted">${(s.designs||[]).length} design${(s.designs||[]).length==1?'':'s'}${s.note?' · '+esc(s.note):''}</td>
    <td><button onclick="restoreSnap('${esc(s.name)}')"${sw.ok?'':' disabled'} title="put the designs and input files back as they were (the current state is saved as a snapshot first, so this can be undone)">Restore</button>
     <button onclick="divergeSnap('${esc(s.name)}')" title="a new workspace that starts from this snapshot; this one stays as it is">New workspace from it</button></td></tr>`).join('');
  return `<div class="muted">A snapshot is a copy of the designs and input files to go back to. Every AI run from
    <code>agent prompt</code> takes one first. Runs and the activity log are never rolled back.</div>
    <div class="row"><input id="snname" size="22" placeholder="name, e.g. before routing"><button onclick="takeSnap()">Take a snapshot</button></div>
    ${rows?`<table>${rows}</table>`:'<div class="muted">none yet</div>'}`}
async function takeSnap(){try{const r=await post('/api/workspaces/snapshot/new',{name:$('snname').value.trim()});
  say(`Snapshot "${r.snapshot}" taken.`);openWs()}catch(e){say(e.message)}}
async function restoreSnap(n,force){
  if(!force&&!confirm(`Put the designs back as they were in snapshot "${n}"?\n\nThe current state is saved as a snapshot first, so this can be undone. rhythmock restarts in this workspace (a few seconds).`))return;
  try{const r=await post('/api/workspaces/snapshot/restore',{name:n,force:!!force});waitRestart(r.workspace)}
  catch(e){if(/restore anyway/.test(e.message)&&confirm(e.message+'\n\nRestore anyway?'))return restoreSnap(n,true);say(e.message)}}
async function divergeSnap(n){const w=prompt(`Name of the new workspace that starts from snapshot "${n}":`);if(!w)return;
  try{const r=await post('/api/workspaces/snapshot/diverge',{name:n,new_workspace:w.trim(),open:wsv.switch.ok});
    if(r.restarting)return waitRestart(r.workspace);say(`Workspace ${r.created} made from snapshot "${n}".`);openWs()}catch(e){say(e.message)}}
async function showRunFile(run,file){const box=$('runview');box.innerHTML='<div class="muted">loading...</div>';
  try{const r=await get(`/api/runs/file?run=${encodeURIComponent(run)}&file=${encodeURIComponent(file)}`);
    const label={'summary.txt':'Summary','report.txt':'Full log','verbose-log.txt':'Reasoning and steps'}[file]||file;
    box.innerHTML=`<div class="row"><b>${esc(label)}</b> <span class="muted">${esc(run)}</span><button onclick="$('runview').innerHTML=''" style="margin-left:auto">Close</button></div><pre class="out" style="max-height:45vh">${esc(r.text)}</pre>`}
  catch(e){box.innerHTML=`<span class="pill bad">error</span> ${esc(e.message)}`}}
async function post(path,body){const r=await fetch(path,{method:'POST',body:JSON.stringify(body)});const j=await r.json();
  if(j.error)throw new Error(j.error);return j.result}
async function newWs(){try{const r=await post('/api/workspaces/new',{name:$('nwname').value.trim(),kit:$('nwkit').value,
    copy_from:$('nwfrom').value||null,open:$('nwopen').checked});
  if(r.restarting)return waitRestart(r.workspace);say(`Workspace ${r.created} made (kit ${r.kit}).`);openWs()}catch(e){say(e.message)}}
async function openWorkspace(n){try{const r=await post('/api/workspaces/open',{name:n});waitRestart(r.workspace)}catch(e){say(e.message)}}
async function changeKit(){try{const r=await post('/api/workspace/kit',{kit:$('cukit').value});waitRestart(r.workspace)}catch(e){say(e.message)}}
async function newKit(){try{const r=await post('/api/kits/new',{name:$('nkname').value.trim()});
  $('nkout').innerHTML=`<div class="card"><span class="pill ok">made</span> ${esc(r.path)}<br>Now copy the kit's files into its folders
   (${r.folders.map(f=>esc(f)+'/').join(', ')}), then press Check next to <b>${esc(r.kit)}</b> above.</div>`;
  const keep=$('nkout').innerHTML;wsv=await get('/api/workspaces');renderWs();$('nkout').innerHTML=keep}catch(e){say(e.message)}}
async function checkKit(n){const o=$('kitcheck');o.style.display='';o.textContent='checking '+n+'...';
  try{const r=await get('/api/kits/check?name='+encodeURIComponent(n));o.textContent=r.text}catch(e){o.textContent=e.message}}
function waitRestart(name){closeWs();const box=$('restarting');box.style.display='flex';
  box.textContent=`Restarting rhythmock in workspace ${name}...`;const t0=Date.now(),old=SRV_START;
  const poll=async()=>{try{const j=await get('/api/designs');if(j.workspace_name==name&&j.server_started!=old){location.reload();return}}catch(e){}
    if(Date.now()-t0>60000){box.textContent=`rhythmock did not come back in workspace ${name}: see its terminal.`;return}
    setTimeout(poll,500)};setTimeout(poll,700)}
let SRV_START=null;
async function init(){const j=await get('/api/designs');SRV_START=j.server_started;$('wsname').textContent=j.workspace_name;$('wskit').textContent='· kit '+j.kit;
  $('bws').title=`Workspace ${j.workspace} with the kit ${j.kit} (${j.pdk}). Click: workspaces and kits (open another, make a new one, add a kit).`;agentPill(j.agent_server);const s=$('design');const old=s.value;
  s.innerHTML=j.designs.map(d=>`<option>${esc(d)}</option>`).join('');if(j.designs.includes(old))s.value=old;
  $('hint').textContent=j.designs.length?'':'No designs in this workspace yet: start with "New design" in the Design tab on the right (or let an agent create one).';
  if(firstInit){firstInit=false;if(!j.designs.length)tab('design')}
  if(!j.designs.length){D=null;st=null;selObj=null;$('img').removeAttribute('src');saveBar();showObj();return}
  if(D!==s.value){D=s.value;cur=null;sel=null;selObj=null;await refresh()}}
$('design').onchange=()=>{D=$('design').value;cur=null;sel=null;selObj=null;refresh()};
$('img').onload=()=>{$('canvas').style.transform='';showSel();showObj()};
async function refresh(){if(!D||busy)return;busy=true;try{st=await get('/api/state?design='+encodeURIComponent(D));rev=st.rev;panels();await draw()}catch(e){say(e.message)}busy=false}
async function draw(){if(!D||!st){$('img').removeAttribute('src');return}
  if(!st.bbox){view=null;layerUse={};showUse();$('sel').style.display='none';           // no layout yet: show the schematic instead
    if(st.schematic)$('img').src='/schematic.svg?design='+encodeURIComponent(D)+'&r='+encodeURIComponent(st.rev);else $('img').removeAttribute('src');return}
  let u=`/img?design=${encodeURIComponent(D)}&w=${Math.max(400,$('stage').clientWidth-6)}&maxh=${Math.max(300,$('stage').clientHeight-6)}&drc=${$('drc').checked?1:0}&layers=${encodeURIComponent(shownLayers())}`;
  if(cur)u+='&bbox='+cur.join(',');
  const r=await fetch(u);if(!r.ok){say((await r.json()).error);return}
  view=JSON.parse(r.headers.get('X-View'));layerUse=JSON.parse(r.headers.get('X-Layers')||'{}');showUse();$('img').src=URL.createObjectURL(await r.blob());showSel();showObj()}
function fit(){cur=null;draw()} function zoomSel(){if(sel){cur=sel.slice();sel=null;draw()}}
function um(e){const b=$('img').getBoundingClientRect(),v=view.view;return [v[0]+(e.clientX-b.left)/b.width*(v[2]-v[0]), v[3]-(e.clientY-b.top)/b.height*(v[3]-v[1])]}
function snap(x){const g=st.grid;return Math.round(Math.round(x/g)*g*1e6)/1e6}
// Mouse on the picture. A click selects the object under the pointer (clicking the same spot
// again steps through overlapping objects). Dragging the selected object moves it; dragging
// a corner handle of a selected rectangle resizes it; dragging anywhere else marks a region.
let gest=null, pickAt=null, pickI=0;
const inside=(p,b)=>b&&p[0]>=b[0]&&p[0]<=b[2]&&p[1]>=b[1]&&p[1]<=b[3];
function upp(){return (view.view[2]-view.view[0])/Math.max(1,$('img').width)}   // microns per pixel
$('canvas').onmousedown=e=>{if(!view)return;
  // right or middle button, or Space with the left one: drag the view
  if(e.button===1||e.button===2||(e.button===0&&spaceDown)){e.preventDefault();gest={mode:'pan',px:[e.clientX,e.clientY]};return}
  if(e.button!==0)return;e.preventDefault();const p=um(e),c=e.target.dataset&&e.target.dataset.corner;
  const g={start:p,px:[e.clientX,e.clientY]};
  if(tool!='select')gest={...g,mode:(tool=='via'||tool=='label')?'click':'draw'};
  else if(c&&selObj)gest={...g,mode:'resize',corner:c};
  else if(selObj&&inside(p,grow(selObj.bbox_abs,4*upp())))gest={...g,mode:'move'};
  else gest={...g,mode:'pending'}};
$('canvas').onmousemove=e=>{if(!view)return;const p=um(e);$('pos').textContent=`x ${p[0].toFixed(4)}  y ${p[1].toFixed(4)} um`;
  if(!gest){$('canvas').style.cursor=selObj&&inside(p,grow(selObj.bbox_abs,4*upp()))?'move':'crosshair';return}
  if(gest.mode=='pan'){const u=upp(),v=view.view,dx=(e.clientX-gest.px[0])*u,dy=(e.clientY-gest.px[1])*u;
    gest.box=[v[0]-dx,v[1]+dy,v[2]-dx,v[3]+dy];preview(gest.box);return}
  const far=Math.hypot(e.clientX-gest.px[0],e.clientY-gest.px[1])>4;
  if(gest.mode=='pending'&&far){gest.mode='region';selObj=null;showObj()}
  if(gest.mode=='region'||gest.mode=='draw'){const a=gest.start;sel=[Math.min(a[0],p[0]),Math.min(a[1],p[1]),Math.max(a[0],p[0]),Math.max(a[1],p[1])].map(snap);showSel()}
  else if(gest.mode=='move'&&(far||gest.d)){gest.d=[snap(p[0]-gest.start[0]),snap(p[1]-gest.start[1])];showObj(gest.d)}
  else if(gest.mode=='resize'){gest.box=resized(selObj.bbox_abs,gest.corner,p);showObj(null,gest.box)}};
window.onmouseup=async()=>{const g=gest;gest=null;if(!g)return;
  if(g.mode=='pan'){if(g.box){cur=g.box;draw()}return}
  if(g.mode=='click'){await placeAt(tool,g.start.map(snap));return}
  if(g.mode=='draw'){if(!sel||sel[0]==sel[2]||sel[1]==sel[3]){sel=null;showSel();return}
    if(tool=='rect')await addRect();else if(tool=='keepout'||tool=='keepin'||tool=='locked'){$('ckind').value=tool;await addCons()}
    if(tool!='region'){sel=null;showSel()}
    return}
  if(g.mode=='pending'){await pick(g.start);return}
  if(g.mode=='region'){if(sel&&(sel[0]==sel[2]||sel[1]==sel[3])){sel=null;showSel()}return}
  if(g.mode=='move'&&g.d&&(g.d[0]||g.d[1])){await moveSel(g.d[0],g.d[1]);return}
  if(g.mode=='resize'&&g.box&&g.box.join()!=selObj.bbox_abs.join()){await objModify({bbox:g.box});return}
  showObj()};
function grow(b,m){return b&&[b[0]-m,b[1]-m,b[2]+m,b[3]+m]}
// Zoom and pan: the picture is drawn by the server, so while the wheel turns or the view is
// dragged, the current picture is stretched to the new box at once; the sharp one follows.
function preview(nb){const v=view.view,W=$('img').width,H=$('img').height,s=(v[2]-v[0])/(nb[2]-nb[0]);
  $('canvas').style.transform=`translate(${(v[0]-nb[0])/(nb[2]-nb[0])*W}px,${(nb[3]-v[3])/(nb[3]-nb[1])*H}px) scale(${s})`}
let wheelT=null,wheelBox=null;
$('stage').addEventListener('contextmenu',e=>e.preventDefault());       // right-drag moves the view
// The wheel zooms at the pointer; a sideways scroll (touchpad, tilt wheel, Shift+wheel)
// moves the view sideways instead.
$('stage').addEventListener('wheel',e=>{if(!view)return;e.preventDefault();
  const k=e.deltaMode===1?16:e.deltaMode===2?400:1;let dx=e.deltaX*k,dy=e.deltaY*k;
  if(e.shiftKey&&!dx){dx=dy;dy=0}
  const b=wheelBox||view.view;
  if(Math.abs(dx)>Math.abs(dy)){const m=dx*(b[2]-b[0])/Math.max(1,$('img').width);wheelBox=[b[0]+m,b[1],b[2]+m,b[3]]}
  else if(dy){const p=um(e),f=dy>0?1.25:0.8;wheelBox=[p[0]-(p[0]-b[0])*f,p[1]-(p[1]-b[1])*f,p[0]+(b[2]-p[0])*f,p[1]+(b[3]-p[1])*f]}
  else return;
  preview(wheelBox);clearTimeout(wheelT);wheelT=setTimeout(()=>{cur=wheelBox;wheelBox=null;draw()},250)},{passive:false});
function zoomBy(f){if(!view)return;const v=view.view,cx=(v[0]+v[2])/2,cy=(v[1]+v[3])/2;
  cur=[cx-(cx-v[0])*f,cy-(cy-v[1])*f,cx+(v[2]-cx)*f,cy+(v[3]-cy)*f];draw()}
async function placeAt(kind,c){const net=$('rnet').value?{net:$('rnet').value}:{};
  if(kind=='via'){added(await call('layout_add_shapes',{shapes:[{type:'via',viadef:$('vdef').value,x:c[0],y:c[1],...net}]}));return}
  let t=$('ltext').value.trim();if(!t){t=(prompt('Port name for the label:','')||'').trim();if(!t)return;$('ltext').value=t}
  added(await call('layout_add_shapes',{shapes:[{type:'label',layer:$('rlayer').value,x:c[0],y:c[1],text:t}]}))}
function resized(b,c,p){let [x1,y1,x2,y2]=b;const x=snap(p[0]),y=snap(p[1]);
  if(c.includes('w'))x1=x;else x2=x; if(c.includes('s'))y1=y;else y2=y;
  return [Math.min(x1,x2),Math.min(y1,y2),Math.max(x1,x2),Math.max(y1,y2)]}
async function q(method,args){const r=await fetch('/api/call',{method:'POST',body:JSON.stringify({method,args:{design:D,...args}})});
  const j=await r.json();if(j.error){say(j.error);return null}return j.result}
async function pick(p){sel=null;showSel();const t=4*upp(),my=++selSeq;
  const r=await q('layout_query',{bbox:[p[0]-t,p[1]-t,p[0]+t,p[1]+t],limit:60});if(!r||my!==selSeq)return;
  const rank={label:0,via:1,rect:2,path:2,polygon:2,inst:3},area=b=>(b[2]-b[0])*(b[3]-b[1]);
  const c=r.objects.sort((a,b)=>(rank[a.type]-rank[b.type])||(area(a.bbox_abs)-area(b.bbox_abs)));
  if(!c.length){selObj=null;pickAt=null;showObj();return}
  const same=pickAt&&Math.abs(pickAt[0]-p[0])<=t&&Math.abs(pickAt[1]-p[1])<=t;
  pickI=same?(pickI+1)%c.length:0;pickAt=p;selObj=c[pickI];showObj();tab('layout');
  if(c.length>1)$('objhint').textContent=`object ${pickI+1} of ${c.length} under the pointer; click again for the next`}
// a selection answer that arrives after a newer selection was made is dropped
let selSeq=0;
async function reselect(id,bbox){const my=++selSeq,r=bbox&&await q('layout_query',{bbox,limit:400});
  if(my!==selSeq)return;selObj=r&&r.objects.find(o=>o.id==id)||null;showObj()}
function pxBox(b){const v=view.view,W=$('img').width,H=$('img').height;
  return {l:(b[0]-v[0])/(v[2]-v[0])*W,t:(v[3]-b[3])/(v[3]-v[1])*H,w:(b[2]-b[0])/(v[2]-v[0])*W,h:(b[3]-b[1])/(v[3]-v[1])*H}}
function showObj(d,box){const h=$('hl');
  if(!selObj||!view||!st||!st.bbox){h.style.display='none';
    $('objpanel').innerHTML=D?'Click a shape, via, label or cell on the picture to select it.':'';return}
  let b=box||selObj.bbox_abs;if(d)b=[b[0]+d[0],b[1]+d[1],b[2]+d[0],b[3]+d[1]];
  const r=pxBox(b),m=3;h.style.display='block';
  h.style.left=(r.l-m)+'px';h.style.top=(r.t-m)+'px';h.style.width=(r.w+2*m)+'px';h.style.height=(r.h+2*m)+'px';
  h.querySelectorAll('.hd').forEach(x=>x.style.display=selObj.type=='rect'?'block':'none');
  if(d||box){$('pos').textContent=d?`move by ${d[0]}, ${d[1]} um`:`[${b.join(', ')}]`;return}
  objPanel()}
function objPanel(){const o=selObj,f=[];
  const inp=(k,v,sz=7)=>`<label>${k} <input data-f="${k}" size="${sz}" value="${esc(v==null?'':v)}"></label>`;
  if(o.type=='rect')['x1','y1','x2','y2'].forEach((k,i)=>f.push(inp(k,o.bbox[i])));
  if(['via','label','inst'].includes(o.type))f.push(inp('x',o.x),inp('y',o.y));
  if(o.type=='label')f.push(inp('text',o.text,8));
  if(o.type=='path')f.push(inp('width',o.width));
  if(o.layer!=null)f.push(`<label>layer <select data-f="layer">${st.layers.map(l=>`<option${l==o.layer?' selected':''}>${l}</option>`).join('')}</select></label>`);
  if(o.type=='inst')f.push(`<label>orient <select data-f="orient">${st.orients.map(x=>`<option${x==(o.orient||'R0')?' selected':''}>${x}</option>`).join('')}</select></label>`);
  if(o.type!='inst')f.push(inp('net',o.net,8));
  const pc=o.pcell&&PCS[o.pcell.cell],inSch=o.pcell&&st.schematic&&(st.schematic.parametric_cells||{})[o.name];
  const pcf=o.pcell?`<div class="muted">Parametric cell: the kit draws it from these parameters; its shapes cannot be edited.${inSch?' Changing them changes the schematic device '+esc(o.name)+' too.':''}</div><div class="row" id="pcsel">${pc?pcFields(pc,o.pcell.params):'loading parameters...'}</div>`:'';
  if(o.pcell&&!pc)pcLoad(o.pcell.cell).then(()=>{if(selObj===o)objPanel()});
  const what=o.type=='inst'?`${esc(o.name)} (${esc(o.pcell?o.pcell.cell:o.master)})`:esc(o.viadef||o.layer||'');
  const g=st.grid;
  $('objpanel').innerHTML=`<div><b>${o.id}</b> ${o.type} ${what} <span class="muted">[${o.bbox_abs.join(', ')}]${o.by?' &middot; drawn by '+esc(o.by):''}</span></div>
   <div class="row">${f.join(' ')}</div>${pcf}
   <div class="row"><button id="bapply" onclick="applyObj()">Apply</button><button id="bdel" onclick="delObj()">Delete</button>${o.type=='inst'?'<button id="bflat" onclick="flattenObj()" title="turn it into drawn shapes (owner only)">Flatten</button>':''}<button onclick="selObj=null;showObj()">Deselect</button></div>
   <div class="muted">Drag it to move${o.type=='rect'?', drag a corner to resize':''}. Arrow keys move it by ${g} um (with Shift ${+(g*10).toFixed(6)} um); Delete removes it; Esc deselects.</div>
   <div id="objhint" class="muted"></div>`}
async function objModify(ch){const id=selObj.id;const r=await call('layout_modify',{id,changes:ch});if(r)await reselect(id,r.bbox);else showObj()}
async function applyObj(){const o=selObj,ch={},v=k=>{const el=$('objpanel').querySelector(`[data-f="${k}"]`);return el?el.value.trim():null};
  if(o.type=='rect'){const b=['x1','y1','x2','y2'].map(k=>+v(k));if(b.some(isNaN)){say('the corners must be numbers');return}if(b.join()!=o.bbox.join())ch.bbox=b}
  for(const k of ['x','y','width'])if(v(k)!=null&&+v(k)!==o[k])ch[k]=+v(k);
  for(const k of ['text','layer','orient','net'])if(v(k)!=null&&v(k)!==String(o[k]==null?(k=='orient'?'R0':''):o[k]))ch[k]=v(k);
  if(o.pcell&&PCS[o.pcell.cell]){const p=pcValues($('pcsel'),PCS[o.pcell.cell]),d={};for(const k in p)if(p[k]!==o.pcell.params[k])d[k]=p[k];
    if(Object.keys(d).length){if(st.schematic&&(st.schematic.parametric_cells||{})[o.name]&&!await call('schematic_edit',{op:'set_params',instance:o.name,params:d}))return;ch.params=d}}
  if(!Object.keys(ch).length){say('nothing changed');return}
  await objModify(ch)}
async function flattenObj(){const o=selObj;if(!confirm(`Turn ${o.name} into drawn shapes?\n\nThey can be edited then, but it is no longer the kit's cell: its simulation model was not measured on what it becomes. (Undo brings the cell back.)`))return;
  const r=await call('layout_flatten',{ids:[o.id]});if(r){selObj=null;showObj();say(`${o.name} is drawn shapes now (Undo brings the cell back)`,1)}}
// parametric cells: what the kit has, a form for the parameters of one
const PCS={};let pcLoaded=false;
async function ask(method,args){const r=await fetch('/api/call',{method:'POST',body:JSON.stringify({method,args})});const j=await r.json();if(j.error)throw new Error(j.error);return j.result}
async function pcLoad(c){if(!PCS[c])PCS[c]=await ask('pdk_pcells',{cell:c});return PCS[c]}
async function pcInit(){if(pcLoaded)return;pcLoaded=true;try{const r=await ask('pdk_pcells',{}),n=Object.keys(r.cells);if(!n.length)return;
  $('pccell').innerHTML=n.map(x=>`<option>${esc(x)}</option>`).join('');$('pcbox').style.display='';await pcPick()}
  catch(e){$('pcbox').style.display='';$('pcform').innerHTML='<span class="pill bad">error</span> '+esc(e.message)}}
async function pcPick(){try{const d=await pcLoad($('pccell').value);$('pcform').innerHTML=pcFields(d,{});
  $('pcdev').textContent=d.device&&d.device.device=='mos'?'a transistor':d.note||'';$('bpcadd').disabled=!(d.device&&d.device.device=='mos')}catch(e){say(e.message)}}
function pcFields(d,vals){return d.params.filter(p=>!p.readonly&&!['layer','other','none'].includes(p.type)).map(p=>{const v=vals[p.name]!==undefined?vals[p.name]:p.default,a=p.allowed;
  const tip=esc(p.description||p.name)+(a?(Array.isArray(a)?': '+a.join(', '):`: ${a.min??''} to ${a.max??''}`):'');
  let el;if(p.type=='boolean')el=`<input type="checkbox" data-p="${esc(p.name)}"${v?' checked':''}>`;
  else if(p.choices&&p.choices.length)el=`<select data-p="${esc(p.name)}">${p.choices.map((c,i)=>`<option value="${i}"${c.value===v?' selected':''}>${esc(c.text||c.value)}</option>`).join('')}</select>`;
  else el=`<input data-p="${esc(p.name)}" size="6" value="${esc(v==null?'':v)}">`;
  return `<label title="${tip}">${esc(p.name)} ${el}${p.unit?` <span class="muted">${esc(p.unit)}</span>`:''}</label>`}).join(' ')}
function pcValues(box,d){const out={};for(const p of d.params){const el=box.querySelector(`[data-p="${CSS.escape(p.name)}"]`);if(!el)continue;
  if(p.type=='boolean')out[p.name]=el.checked;else if(p.choices&&p.choices.length){if(el.value!=='')out[p.name]=p.choices[+el.value].value}
  else if(el.value.trim()!=='')out[p.name]=p.type=='number'||p.type=='integer'?+el.value:el.value.trim()}return out}
async function pcWhere(params){const n=$('pcname').value.trim();if(!n){say('Give the device a name, like M1.');return null}
  const r=await call('layout_place',{instance:n,x:sel?sel[0]:0,y:sel?sel[1]:0,...(params?{master:$('pccell').value,params}:{})});
  if(r)await reselect(r.id,r.bbox);return r}
async function pcPlace(){await pcWhere(pcValues($('pcform'),await pcLoad($('pccell').value)))}
async function pcAdd(){const n=$('pcname').value.trim(),c={d:$('pcd').value.trim(),g:$('pcg').value.trim(),s:$('pcs').value.trim(),b:$('pcb').value.trim()};
  if(!n||Object.values(c).some(x=>!x)){say('Give the device a name and the nets of D, G, S and B.');return}
  const p=pcValues($('pcform'),await pcLoad($('pccell').value));
  if(await call('schematic_edit',{op:'add_pcell',instance:n,master:$('pccell').value,params:p,connections:c}))await pcWhere(null)}
async function moveSel(dx,dy){if(!selObj)return;const id=selObj.id;
  const r=await call('layout_move',{ids:[id],dx:+dx.toFixed(6),dy:+dy.toFixed(6)});if(r)await reselect(id,r.bbox[id]);else showObj()}
async function delObj(){if(!selObj)return;const id=selObj.id;if(await call('layout_delete',{ids:[id]})){selObj=null;showObj();say(`deleted ${id} (Undo brings it back)`,1)}}
// Undo/redo and saving. The header always says whether the design has unsaved changes.
async function doUndo(){if(!D)return;const r=await call('undo',{});if(r)say(r.undone.length?'undone: '+r.undone.map(s=>`${s.what} (${s.by})`).join(', '):'nothing to undo',1);selObj=null;showObj()}
async function doRedo(){if(!D)return;const r=await call('redo',{});if(r)say(r.redone.length?'redone: '+r.redone.map(s=>`${s.what} (${s.by})`).join(', '):'nothing to redo',1);selObj=null;showObj()}
async function doSave(){if(!D)return;const l=prompt(`Save "${D}" as a new version. Label (optional):`,'');if(l===null)return;
  const r=await call('design_save',{label:l});if(r)say(`saved as version ${r.saved.version}`,1)}
async function doSaveAs(){if(!D)return;const n=prompt(`Copy "${D}" to a new design named:`,D+'_copy');if(!n||!n.trim())return;
  const r=await call('design_save_as',{new_design:n.trim()});if(!r)return;
  await init();$('design').value=r.design;D=r.design;cur=null;sel=null;selObj=null;await refresh();say(`now editing "${r.design}", a saved copy of "${r.copied_from}"`,1)}
async function doRevert(v){const h=st&&st.history;if(!h||h.never_saved)return;const ver=v||h.last_saved.version,n=h.changes_since_save;
  if(!confirm(`Go back to saved version ${ver}, discarding the changes since${!v&&n?` (${n})`:''}?\nUndo can bring them back.`))return;
  const r=await call('design_revert',v?{version:v}:{});if(r){selObj=null;showObj();say(`back at version ${r.reverted_to.version}`,1)}}
async function undoTo(n){const r=await call('undo',{steps:n});if(r)say('undone: '+r.undone.map(s=>s.what).join(', '),1)}
async function redoTo(n){const r=await call('redo',{steps:n});if(r)say('redone: '+r.redone.map(s=>s.what).join(', '),1)}
function saveBar(){const h=st&&st.history,p=$('savestate');
  for(const b of ['bundo','bredo','bsave','bsaveas','brevert'])$(b).disabled=!h;
  if(!h){p.className='pill na';p.textContent='-';p.title='';$('histl').innerHTML='';return}
  const ls=h.last_saved,n=h.changes_since_save;
  if(h.never_saved){p.className='pill warn';p.textContent='● not saved yet';p.title='No saved version yet. Save keeps the current state as version 1.'}
  else if(h.unsaved_changes){p.className='pill warn';p.textContent=`● ${n!=null?n+' ':''}unsaved change${n==1?'':'s'} since version ${ls.version}`;
    p.title=`Version ${ls.version}${ls.label?' "'+ls.label+'"':''} was saved ${ls.time} by the ${ls.by}. Revert goes back to it; Save keeps the current state.`}
  else{p.className='pill ok';p.textContent=`saved · version ${ls.version}`;p.title=`${ls.label?'"'+ls.label+'", ':''}saved ${ls.time} by the ${ls.by}`}
  const u=h.undo[0],r=h.redo[0];
  $('bundo').disabled=!h.can_undo;$('bundo').title=u?`Undo ${u.what} (${u.by}, ${u.time.slice(11)})   Ctrl+Z`:'Nothing to undo';
  $('bredo').disabled=!h.can_redo;$('bredo').title=r?`Redo ${r.what} (${r.by}, ${r.time.slice(11)})   Ctrl+Y`:'Nothing to redo';
  $('brevert').disabled=h.never_saved||!h.unsaved_changes;
  const row=(s,link)=>`<td>${esc(s.time.slice(11))}</td><td>${esc(s.by)}</td><td>${esc(s.what)}</td><td>${link}</td>`;
  $('histl').innerHTML='<table>'+h.redo.slice().reverse().map((s,i,a)=>`<tr class="redo">${row(s,`<span class="lnk" onclick="redoTo(${a.length-i})">redo to here</span>`)}</tr>`).join('')+
    (h.undo.length||h.redo.length?`<tr><td colspan="4"><b>now</b></td></tr>`:'')+
    h.undo.map((s,i)=>`<tr>${row(s,`<span class="lnk" onclick="undoTo(${i+1})">undo</span>`)}</tr>`).join('')+'</table>'+
    (h.undo.length?'':'<div class="muted">no changes to undo</div>')+
    '<div style="margin-top:6px"><b>Saved versions</b></div>'+(h.saved.length?'<table>'+h.saved.map(v=>`<tr><td>v${v.version}</td><td>${esc(v.label)}</td><td>${esc(v.time)}</td><td>${esc(v.by)}</td><td><span class="lnk" onclick="doRevert(${v.version})">restore</span></td></tr>`).join('')+'</table>':'<div class="muted">none yet</div>')}
document.addEventListener('keyup',e=>{if(e.key==' '){spaceDown=false;$('canvas').style.cursor=''}});
document.addEventListener('keydown',e=>{const tag=(e.target.tagName||'').toLowerCase();if(['input','textarea','select'].includes(tag))return;
  const k=e.key,mod=e.ctrlKey||e.metaKey,kl=k.toLowerCase();
  if(mod&&kl=='z'){e.preventDefault();e.shiftKey?doRedo():doUndo();return}
  if(mod&&kl=='y'){e.preventDefault();doRedo();return}
  if(mod&&kl=='s'){e.preventDefault();doSave();return}
  if(k==' '){e.preventDefault();spaceDown=true;$('canvas').style.cursor='grab';return}
  const tk={v:'select',r:'rect',a:'via',t:'label',k:'keepout',i:'keepin',l:'locked',g:'region'}[kl];
  if(tk&&!mod&&!e.altKey){setTool(tk);return}
  if(k=='Escape'&&tool!='select'){setTool('select');return}
  if(!selObj||mod)return;
  if(k=='Delete'||k=='Backspace'){e.preventDefault();delObj();return}
  if(k=='Escape'){selObj=null;showObj();return}
  const g=st.grid*(e.shiftKey?10:1),d={ArrowLeft:[-g,0],ArrowRight:[g,0],ArrowUp:[0,g],ArrowDown:[0,-g]}[k];
  if(d){e.preventDefault();moveSel(d[0],d[1])}});
function showSel(){const s=$('sel');if(!sel||!view){s.style.display='none';$('selinfo').textContent='';return}
  const b=$('img'),v=view.view,W=b.width,H=b.height;s.style.display='block';
  s.style.left=(sel[0]-v[0])/(v[2]-v[0])*W+'px';s.style.width=(sel[2]-sel[0])/(v[2]-v[0])*W+'px';
  s.style.top=(v[3]-sel[3])/(v[3]-v[1])*H+'px';s.style.height=(sel[3]-sel[1])/(v[3]-v[1])*H+'px';
  $('selinfo').innerHTML=`<code>[${sel.join(', ')}]</code> &nbsp; ${(sel[2]-sel[0]).toFixed(4)} x ${(sel[3]-sel[1]).toFixed(4)} um`}
function need(){if(!sel){say('Drag a region on the picture first.');return false}return true}
// the new object becomes the selection; the region stays, to draw more into it
async function added(r){if(r&&r.added&&r.added.length)await reselect(r.added[0].id,r.added[0].bbox)}
async function addRect(){if(need())added(await call('layout_add_shapes',{shapes:[{type:'rect',layer:$('rlayer').value,bbox:sel,...($('rnet').value?{net:$('rnet').value}:{})}]}))}
function ctr(){return [snap((sel[0]+sel[2])/2),snap((sel[1]+sel[3])/2)]}
async function addVia(){if(!need())return;const c=ctr();added(await call('layout_add_shapes',{shapes:[{type:'via',viadef:$('vdef').value,x:c[0],y:c[1],...($('rnet').value?{net:$('rnet').value}:{})}]}))}
async function addLabel(){if(!need())return;const t=$('ltext').value.trim();if(!t){say('Give the port name for the label.');return}
  const c=ctr();added(await call('layout_add_shapes',{shapes:[{type:'label',layer:$('rlayer').value,x:c[0],y:c[1],text:t}]}))}
function placeInst(){if(!need())return;const n=$('iname').value.trim();if(!n){say('Give the instance name.');return}
  const a={instance:n,x:sel[0],y:sel[1],orient:$('iorient').value};if($('imaster').value.trim())a.master=$('imaster').value.trim();call('layout_place',a)}
function addCons(){if(!need())return;const l=$('clayers').value.trim();call('constraint_add',{kind:$('ckind').value,bbox:sel,layers:(!l||l=='all')?'all':l.split(',').map(s=>s.trim()),mode:$('cmode').value})}
async function listSel(){if(!need())return;const r=await fetch('/api/call',{method:'POST',body:JSON.stringify({method:'layout_query',args:{design:D,bbox:sel,limit:80}})});
  const j=await r.json();if(j.error){say(j.error);return}
  $('objs').innerHTML='<table>'+j.result.objects.map(o=>`<tr><td>${o.id}</td><td>${o.type}</td><td>${esc(o.layer||o.viadef||o.master||'')}</td><td>${esc(o.net||o.name||o.text||'')}</td><td><span class="lnk" onclick="reselect('${o.id}',[${o.bbox_abs}])">select</span> <span class="lnk" onclick="call('layout_delete',{ids:['${o.id}']}).then(listSel)">delete</span></td></tr>`).join('')+'</table>'+(j.result.truncated?'<div class="muted">more not shown</div>':'')}
function imp(m){const p=$('iopath').value.trim();if(!p){say('Give the path of the file to import.');return}
  const a={path:p};if($('iotop').value.trim())a.top=$('iotop').value.trim();
  call(m,a).then(r=>{if(r){cur=null;say('imported: '+JSON.stringify(r.imported||r.cell_counts||r),1)}})}
function exp(m,a){const p=$('iopath').value.trim();call(m,p?{...a,path:p}:a).then(r=>r&&say('written: '+r.path,1))}
let TOOLS=[];
async function loadTools(){TOOLS=(await get('/api/tools')).tools;$('tname').innerHTML=TOOLS.map(t=>`<option>${t.name}</option>`).join('');pickTool()}
function pickTool(){const t=TOOLS.find(x=>x.name==$('tname').value);if(!t)return;$('tdoc').textContent=t.doc;$('tout').textContent='';$('timg').style.display='none';
  $('targs').innerHTML=t.params.map(p=>`<div class="row"><label style="width:110px">${p.name}${p.required?' *':''}</label><input data-arg="${p.name}" size="30" value="${p.name=='design'&&D?esc(D):''}" placeholder="${esc(p.type)}${p.default!=null?' = '+esc(JSON.stringify(p.default)):''}"></div>`).join('')}
async function runTool(){const t=TOOLS.find(x=>x.name==$('tname').value);const args={};
  for(const el of $('targs').querySelectorAll('input')){const v=el.value.trim();if(v==='')continue;let x=v;try{x=JSON.parse(v)}catch(e){}
    const p=t.params.find(q=>q.name==el.dataset.arg);if(typeof x=='number'&&/^str/.test(p.type))x=v;args[el.dataset.arg]=x}
  $('tout').textContent='running...';$('timg').style.display='none';
  try{const r=await fetch('/api/call',{method:'POST',body:JSON.stringify({method:t.name,args})});const j=await r.json();
    if(j.error){$('tout').textContent='error: '+j.error;return}
    if(j.result&&j.result.image_png_base64){$('timg').src='data:image/png;base64,'+j.result.image_png_base64;$('timg').style.display='block';$('tout').textContent=j.result.path}
    else $('tout').textContent=JSON.stringify(j.result,null,1);
    await init();if(args.design&&args.design!=D){const o=[...$('design').options].map(o=>o.value);if(o.includes(args.design)){$('design').value=args.design;D=args.design;cur=null}}
    refresh()}catch(e){$('tout').textContent='error: '+e.message}}
async function loadActivity(){const one=$('actone').checked;if(one&&!D){$('actl').textContent='-';return}
  try{const a=await get('/api/activity?limit=30'+(one?'&design='+encodeURIComponent(D):''));
  $('actl').innerHTML=`<div>${a.n_calls} calls, ${a.n_errors} errors${one?' on '+esc(D):' in this workspace'}</div><table>`+
    a.recent.slice().reverse().map(r=>`<tr><td>${esc(r.t.slice(11))}</td><td>${r.source=='mcp'?'agent':'page'}</td><td>${esc(r.design||'')}</td><td>${esc(r.tool)}</td>`+
      `<td>${r.ok?'':'<span class="pill bad">error</span> <span class="muted">'+esc((r.error||'').slice(0,140))+'</span>'}</td><td>${Math.round(r.ms)} ms</td></tr>`).join('')+'</table>'}catch(e){}}
async function runSummary(){$('sumout').innerHTML='<div class="muted">checking every design...</div>';
  const r=await call('design_summary',{design:null});if(!r){$('sumout').innerHTML='';return}
  const cls={pass:'ok',fail:'bad',none:'na',info:''};
  $('sumout').innerHTML=(r.designs.length?'':'<div class="muted">no designs yet</div>')+r.designs.map(d=>`<div class="card"><b>${esc(d.design)}</b> `+
    `<span class="pill ${d.done?'ok':'bad'}">${d.done?'done':'not done'}</span><table>`+
    d.items.filter(i=>i.stage!='Done').map(i=>`<tr><td style="white-space:nowrap">${esc(i.stage)}</td><td><span class="pill ${cls[i.status]}">${{pass:'pass',fail:'fail',none:'-',info:'info'}[i.status]}</span></td><td>${esc(i.text)}</td></tr>`).join('')+'</table></div>').join('')}
function ndSrc(){const v=$('ndsrc').value;$('ndtext').style.display=v=='vtext'?'':'none';
  $('ndfilerow').style.display=(v=='vtext'||v=='empty')?'none':'';$('ndtoprow').style.display=v=='empty'?'none':'';
  $('ndparamrow').style.display=(v=='vtext'||v=='vfile')?'':'none'}
// "A=4, NAME=fast" -> {A:4, NAME:"fast"}; null when the box is empty
function ndParams(){return parseParams($('ndparams').value)}
function parseParams(text){const s=text.trim();if(!s)return null;const o={};
  for(const part of s.split(/[,;\n]+/)){const m=/^\s*([A-Za-z_]\w*)\s*=\s*(.+?)\s*$/.exec(part);if(!m)throw new Error(`parameters: "${part.trim()}" is not NAME=value`);
    o[m[1]]=/^-?\d+$/.test(m[2])?+m[2]:m[2]}return o}
async function newDesign(){const n=$('ndname').value.trim(),v=$('ndsrc').value,top=$('ndtop').value.trim(),path=$('ndpath').value.trim();
  if(!n){say('Give the new design a name.');return}
  if([...$('design').options].some(o=>o.value==n)&&!confirm(`Design "${n}" exists. Replace its schematic (and reset its layout)?`))return;
  let r=null,params=null;
  try{params=ndParams()}catch(e){say(e.message);return}
  const pa=params?{parameters:params}:{};
  if(v=='vtext'){const src=$('ndtext').value;const m=/\bmodule\s+(\w+)/.exec(src);
    if(!src.trim()){say('Type or paste the Verilog first.');return}
    r=await call('synthesize',{design:n,top:top||(m&&m[1])||n,verilog_source:src,...pa})}
  else if(v=='vfile'){if(!path){say('Give the path of the Verilog file.');return}
    r=await call('synthesize',{design:n,top:top||n,verilog_path:path,...pa})}
  else if(v=='netlist'){if(!path){say('Give the path of the netlist.');return}
    r=await call('schematic_import',{design:n,path,...(top?{top}:{})})}
  else if(v=='gds'){if(!path){say('Give the path of the layout file.');return}
    r=await call('layout_import',{design:n,path,...(top?{top}:{})})}
  else r=await call('schematic_new',{design:n});
  if(!r)return;await init();$('design').value=n;D=n;cur=null;sel=null;await refresh();
  say(`created "${n}"`+(r.cell_counts?': '+Object.entries(r.cell_counts).map(([c,k])=>k+' '+c).join(', '):''),1)}
// The open design's Verilog (Design tab). `dv` is what the workspace keeps, as last received
// with the state; the boxes are refilled from it only while they hold no edits of the
// owner's, so typing is never overwritten by a refresh.
let dv=null,dvFor=null,dvMoved=false;
function dvParamText(p){return Object.entries(p||{}).map(([k,v])=>k+'='+v).join(', ')}
function dvDirty(){return !!dv&&($('dvtext').value!==(dv.source||'')||$('dvtop').value.trim()!==(dv.top||'')||$('dvparams').value.trim()!==dvParamText(dv.parameters))}
function dvFill(){if(!dv)return;$('dvtext').value=dv.source||'';$('dvtop').value=dv.top||'';$('dvparams').value=dvParamText(dv.parameters);dvMoved=false}
function dvShow(v){const mine=dvFor===D&&dvDirty();if(mine&&dv.source!==v.source)dvMoved=true;
  dv=v;dvFor=D;dvVersions(v.versions||[],v.version);$('dvtext').placeholder='module '+D+'(...);\n  ...\nendmodule';if(!mine)dvFill();dvNote()}
function dvNote(){if(!dv){$('dvnote').textContent='';return}
  const dirty=dvDirty();$('dvdiscard').disabled=!dirty;$('dvcard').dataset.state=dirty?'edited':dv.kept?'kept':'none';
  $('dvnote').textContent=dirty?'Edited, not applied yet.'+(dvMoved?' The Verilog kept with the design was changed meanwhile (by an agent, or in another window): Apply replaces it with yours, Discard shows it.':'')
    :!dv.kept?'No Verilog is kept with this design (it was made from a netlist or a layout, drawn by hand, or before designs kept their Verilog). Type or paste it here and press Apply to rebuild the schematic from it.'
    :dv.schematic_built_from_it===false?'Kept with the design, but the schematic is not the one built from this text (an Undo went back past it, or the schematic was imported since). Apply rebuilds it.'
    :dv.schematic_built_from_it?'Kept with the design; the schematic was built from this text.':'Kept with the design.'}
// The versions list: the newest first in the menu, the original marked; the one kept now too.
function dvVersions(vs,now){const keep=$('dvver').value;$('dvverrow').style.display=vs.length>1?'':'none';
  $('dvver').innerHTML=vs.slice().reverse().map(x=>`<option value="${x.n}">${x.n}${x.n==1?' – original':''} · ${esc(x.time)}${x.by?' · by '+esc(x.by):''}${x.n==now?' (kept now)':''}</option>`).join('');
  if(keep&&vs.some(x=>String(x.n)==keep))$('dvver').value=keep;else if(vs.length)$('dvver').value=String(vs[0].n)}
async function dvLoadVersion(){if(!D)return;const n=+$('dvver').value;
  const r=await call('verilog_get',{version:n});if(!r)return;
  $('dvtext').value=r.source;$('dvtop').value=r.top||'';$('dvparams').value=dvParamText(r.parameters);dvNote();
  say(`version ${n} is in the box; press Apply to rebuild the schematic from it, or Discard my edits`,1)}
async function dvApply(){if(!D||!dv)return;const src=$('dvtext').value;if(!src.trim()){say('Type or paste the Verilog first.');return}
  let params=null;try{params=parseParams($('dvparams').value)}catch(e){say(e.message);return}
  const m=/\bmodule\s+(\w+)/.exec(src),top=$('dvtop').value.trim()||(m&&m[1])||D,keep=$('dvkeep').checked;
  if(!confirm(`Rebuild the schematic of "${D}" from this Verilog?\n\n`+(keep?'The layout is kept as it is.':'Its layout starts over, empty.')+'\n\nUndo brings the schematic and the layout back.'))return;
  const before=dv;dv=null;                      // so that the refresh after the call fills the boxes with what is now kept
  const r=await call('synthesize',{top,verilog_source:src,reset_layout:!keep,...(params?{parameters:params}:{})});
  if(!r){dv=before;dvNote();return}             // refused (an error in the Verilog): the text stays to be corrected
  cur=null;await draw();
  say(`rebuilt "${D}" from its Verilog`+(r.cell_counts?': '+Object.entries(r.cell_counts).map(([c,k])=>k+' '+c).join(', '):''),1)}
async function runVerify(){if(!D)return;const v=id=>$(id).value.trim(),a={};
  if(v('vvpath'))a.verilog_path=v('vvpath');if(v('vvver'))a.verilog_version=+v('vvver');if(v('vvtop'))a.top=v('vvtop');
  if(v('vvclk'))a.clock=v('vvclk');if(v('vvrst')){a.reset=v('vvrst');a.reset_active=+$('vvact').value}
  a.max_cycles=+(v('vvcyc')||20);a.spice_vectors=+(v('vvspice')||0);a.seed=+(v('vvseed')||1);
  const o=$('vvout');o.style.display='';o.textContent='checking... (the SPICE part can take a minute or more)';$('bverify').disabled=true;
  const r=await call('verify_against_verilog',a);$('bverify').disabled=false;
  if(!r){o.textContent='(refused: see the message above the picture)';return}
  o.textContent=r.text+(r.proof&&r.proof.counterexample&&r.proof.counterexample.length?'\n\nInputs that show the difference:\n'+r.proof.counterexample.join('\n'):'')
    +(r.spice&&r.spice.mismatches&&r.spice.mismatches.length?'\n\nSPICE values that differ (first ones):\n'+r.spice.mismatches.map(m=>`step ${m.step} ${m.port}: expected ${m.expected}, got ${m.got}`).join('\n'):'');
  o.className='out '+(r.matches===true?'okbox':r.matches===false?'badbox':'')}
function openTool(name,preset){tab('tools');$('tname').value=name;pickTool();
  for(const [k,val] of Object.entries(preset||{})){const el=$('targs').querySelector(`[data-arg="${k}"]`);if(el)el.value=typeof val=='string'?val:JSON.stringify(val)}
  $('tname').scrollIntoView({behavior:'smooth',block:'center'})}
function showOut(html){const o=$('chkout');o.style.display='';o.innerHTML=html}
async function runDrc(){const r=await call('run_drc',{include_library:$('drclib').checked});if(!r)return;
  showOut(`<span class="pill ${r.clean?'ok':'bad'}">${r.clean?'clean':'not clean'}</span> ${r.n_violations} rule violation(s), ${r.n_constraint_violations} region violation(s)<br>`+
    Object.entries(r.summary).map(([k,v])=>`${esc(k)}: ${v}`).join('<br>'))}
async function runLvs(){const r=await call('run_lvs',{level:$('lvslevel').value});if(!r)return;
  showOut(`<span class="pill ${r.match?'ok':'bad'}">${r.match?'match':'mismatch'}</span> ${esc(r.level||'')} level, ${r.n_errors!=null?r.n_errors:(r.errors||[]).length} error(s)`+
    (r.layout_devices?`<br>devices: layout ${esc(JSON.stringify(r.layout_devices))}, schematic ${esc(JSON.stringify(r.schematic_devices))}`:'')+
    (r.errors||[]).slice(0,12).map(e=>'<br>'+esc(JSON.stringify(e))).join(''))}
async function verilogSim(){const a={include_design:$('vincl').checked};
  if($('vtb').value.trim())a.testbench_source=$('vtb').value;if($('vtop').value.trim())a.top=$('vtop').value.trim();
  $('vout').innerHTML='<div class="muted">simulating...</div>';const r=await call('verilog_simulate',a);if(!r){$('vout').innerHTML='';return}
  const lines=r.output||r.log||[];
  $('vout').innerHTML=`<span class="pill ${r.ok&&!r.flagged_lines.length?'ok':'bad'}">${r.ok?(r.finished?'finished':'ran'):esc(r.error||'failed')}</span> `+
    (r.flagged_lines&&r.flagged_lines.length?`${r.flagged_lines.length} line(s) with FAIL / ERROR / MISMATCH `:'')+
    (r.waveforms&&r.waveforms.length?`<span class="muted">waveforms: ${r.waveforms.map(esc).join(', ')}</span>`:'')+
    `<pre class="out">${esc(lines.join('\n'))}</pre>`}
// The Assistant tab: any agent program listed in assistants.toml (the page only sends the request)
let aSince=0,aTimer=null,aHealth=null;
let aUntested={};
function aLabel(a){const h=aHealth&&aHealth[a.name];
  return esc(a.name)+((aUntested[a.name]||[]).length?' (untested)':'')+(h?(!h.installed?' (not installed)':h.connected===false?' (not connected)':!h.ready?' (problem)':''):a.found?'':' (not installed)')}
function untestedCards(ws){return (ws||[]).map(x=>`<div class="card untested"><span class="pill ${x.startsWith('WARNING')?'bad':'warn'}">${x.startsWith('WARNING')?'untested':'note'}</span> ${esc(x)}</div>`).join('')}
function showChosenUntested(){const n=$('aname').value;$('auntested').innerHTML=untestedCards(aUntested[n]);loadModels(n)}
// The model menu: the models the chosen agent program offers (GET /api/assistant/models, the same
// list as `rhythmock agent models`), its default, and "other..." for a name typed in.
let modelsFor=null;
async function loadModels(name){if(!name||modelsFor===name)return;modelsFor=name;const s=$('amodel'),keep=modelChoice();
  let m={models:[],choosable:true,note:null};try{m=await get('/api/assistant/models?name='+encodeURIComponent(name))}catch(e){}
  if(modelsFor!==name)return;                     // another agent was chosen meanwhile
  s.innerHTML='<option value="">(its default)</option>'+m.models.map(x=>`<option>${esc(x)}</option>`).join('')
    +(m.choosable?'<option value="__other">other...</option>':'');
  s.disabled=!m.choosable;s.title=m.note||'';
  const e=$('aeffort'),keepE=e.value;e.innerHTML='<option value="">(its default)</option>'+(m.efforts||[]).map(x=>`<option>${esc(x)}</option>`).join('');
  e.disabled=!m.effort_choosable;$('aeffortbox').title=m.effort_note||'how hard the model thinks (the levels its documentation names)';
  if((m.efforts||[]).includes(keepE))e.value=keepE;
  if(keep&&m.models.includes(keep))s.value=keep;else if(keep&&m.choosable){s.value='__other';$('amodelother').value=keep}
  modelPicked()}
function modelPicked(){const other=$('amodel').value==='__other';$('amodelother').style.display=other?'':'none';if(other)$('amodelother').focus()}
function modelChoice(){const v=$('amodel').value;return (v==='__other'?$('amodelother').value:v).trim()}
let aList=[];
function otherWays(j){const url=j.mcp_url||'http://127.0.0.1:8765/mcp',ws=j.workspace_name||'NAME';
  const ready=aList.filter(a=>aHealth&&aHealth[a.name]&&aHealth[a.name].ready).map(a=>a.name);const ex=ready[0]||(aList[0]||{}).name||'claude';
  $('aother').innerHTML=`<ul><li><b>Unattended, with a summary, the full log, the agent's reasoning and its token count</b> (in runs/ of the workspace):
   in a terminal in the Rhythmock folder,<br><code>pixi run rhythmock -w ${esc(ws)} agent prompt "your task" -a "${esc(ex)}"</code>
   <br>(<code>pixi run rhythmock -w ${esc(ws)} report --all</code> lists the runs.)</li>
   <li><b>An agent program you run yourself</b> (in its own window) can use rhythmock while this program runs: connect it once to
   <code>${esc(url)}</code>. ${aList.filter(a=>a.setup).map(a=>`${esc(a.name)}: ${esc(a.setup)}`).join('; ')||''}</li>
   <li><b>More agent programs</b>: <b>Add an agent...</b> above, or <code>pixi run rhythmock assistants add --help</code> in a terminal.</li></ul>`}
async function loadAssistants(){try{const j=await get('/api/assistants');$('aconf').textContent=j.config;aList=j.assistants;otherWays(j);
  $('alistnote').innerHTML=(j.own?'The list in use: your own, ':'The list in use: the default list that comes with rhythmock, ')+`<code id="aconf">${esc(j.config)}</code>`;
  $('bareset').style.display=j.own?'':'none';
  const s=$('aname'),old=s.value;
  aUntested={};for(const a of j.assistants)aUntested[a.name]=a.untested||[];
  s.innerHTML=j.assistants.map(a=>`<option value="${esc(a.name)}">${aLabel(a)}</option>`).join('');
  if(j.assistants.length&&!aHealth)checkAssistants();
  if(old&&j.assistants.some(a=>a.name==old))s.value=old;
  showChosenUntested();
  const none=!j.assistants.length;$('anone').style.display=(none||j.error)?'':'none';
  $('anone').innerHTML=j.error?`<span class="pill bad">error</span> ${esc(j.error)}`:none?
    `The list of agents (<code>${esc(j.config)}</code>) has none. Press <b>Add an agent...</b> below`+(j.own?', or <b>Back to the default list</b>':'')
     +`; then Check shows which programs are installed here and how to connect each one to rhythmock${j.mcp_url?' (at <code>'+esc(j.mcp_url)+'</code>)':''}.`:'';
  $('amcp').textContent=j.mcp_url?`Assistants reach the design tools at ${j.mcp_url}.`:
    'No MCP server reachable by address: start rhythmock with "pixi run ui" so that assistants can use the design tools.';
  if(!(j.running&&j.running.running)){$('bask').disabled=none;$('batest').disabled=none}$('bacheck').disabled=none;
  if(j.running&&j.running.running&&!aTimer)pollAssistant();loadTestBattery();if(!vTimer)pollVerify()}catch(e){}}
// The test battery (= pixi run test-battery): the cases, the agent programs with their models and
// effort levels, the limits; started in the background by the server; progress read from its folder.
let tbShown=null,tbTimer=null;
async function loadTestBattery(){let j;try{j=await get('/api/testbattery')}catch(e){return}
  $('tbroot').textContent=j.folder;
  if(!$('tbpar').value){$('tbpar').value=j.parallel;$('tbpar').title+=` (here: ${j.parallel}, for ${j.computer})`}
  if(!$('tbcats').dataset.done){$('tbcats').dataset.done=1;
    $('tbcats').innerHTML=j.categories.map((c,i)=>{const n=j.cases.filter(x=>x.category==c).length;
      return `<label title="${esc(j.cases.filter(x=>x.category==c).map(x=>x.name).join(', '))}"><input type="checkbox" value="${esc(c)}"${i==0?' checked':''}> ${esc(c)} (${n})</label>`}).join(' ')}
  if(!document.querySelector('#tbuses .tbuse'))tbAddUse();
  for(const d of document.querySelectorAll('#tbuses .tbuse'))tbNames(d);
  tbList(j.batteries)}
function tbNames(d){const s=d.querySelector('select'),keep=s.value;
  s.innerHTML=aList.map(a=>`<option value="${esc(a.name)}">${esc(a.name)}${a.found?'':' (not installed)'}</option>`).join('');
  if(aList.some(a=>a.name==keep))s.value=keep;else{const r=aList.find(a=>a.found);if(r)s.value=r.name}}
// A dropdown with ticks, for several choices at once: the models, or the effort levels, of one
// program ("" = the program's own). Each choice ticked makes runs of its own.
function multiPick(cls,title){const d=document.createElement('details');d.className='mpick '+cls;
  d.innerHTML=`<summary title="${esc(title)}">(its own)</summary><div class="mpbox"></div>`;return d}
function mpFill(d,items,offNote){const keep=mpValues(d),box=d.querySelector('.mpbox');d.classList.toggle('off',!!offNote);
  box.innerHTML=offNote?`<div class="muted">${esc(offNote)}</div>`:`<label><input type="checkbox" value=""> (its own)</label>`
    +items.map(x=>`<label><input type="checkbox" value="${esc(x)}"> ${esc(x)}</label>`).join('')
    +`<label class="mpother"><input type="checkbox" value="__other"> other: <input class="mpname" size="16" placeholder="a name; several with commas"></label>`;
  for(const c of box.querySelectorAll('input[type=checkbox]')){if(keep.includes(c.value))c.checked=true;c.onchange=()=>mpShow(d)}
  const o=box.querySelector('.mpname');if(o)o.oninput=()=>{box.querySelector('input[value=__other]').checked=!!o.value.trim();mpShow(d)};
  mpShow(d)}
function mpValues(d){const out=[];for(const c of d.querySelectorAll('.mpbox input[type=checkbox]:checked'))
  if(c.value==='__other')out.push(...d.querySelector('.mpname').value.split(',').map(x=>x.trim()).filter(x=>x));else out.push(c.value);
  return out}
function mpShow(d){const v=mpValues(d);d.querySelector('summary').textContent=v.length?v.map(x=>x||'(its own)').join(', '):'(its own)'}
function mpText(d){return mpValues(d).map(x=>x||'default').join(', ')}
document.addEventListener('click',e=>{for(const d of document.querySelectorAll('details.mpick[open]'))if(!d.contains(e.target))d.open=false});
function tbAddUse(){const d=document.createElement('div');d.className='row tbuse';
  d.innerHTML=`<select class="tba" title="the agent program"></select> <span class="opt">models <span class="tbmslot"></span></span>
   <span class="opt">effort <span class="tbeslot"></span></span> <button class="tbx" title="leave this program out">&times;</button>`;
  d.querySelector('.tbmslot').appendChild(multiPick('tbm','the models to try: tick one or more; each makes runs of its own'));
  d.querySelector('.tbeslot').appendChild(multiPick('tbe','the effort levels to try: tick one or more; each makes runs of its own'));
  d.querySelector('.tbx').onclick=()=>d.remove();const s=d.querySelector('select');s.onchange=()=>tbChoices(d);
  $('tbuses').appendChild(d);tbNames(d);tbChoices(d)}
// The menus' entries: what the chosen program offers (the same list as the task's model menu).
async function tbChoices(d){const n=d.querySelector('select').value;let m={models:[],choosable:true,efforts:[]};
  try{m=await get('/api/assistant/models?name='+encodeURIComponent(n))}catch(e){}
  if(d.querySelector('select').value!==n)return;                  // another program was chosen meanwhile
  mpFill(d.querySelector('.tbm'),m.models||[],m.choosable===false?(m.note||'this program has no choice of model'):null);
  mpFill(d.querySelector('.tbe'),m.efforts||[],m.effort_choosable===false?(m.effort_note||'this program has no choice of effort level'):null)}
function tbForm(){return {cases:[...[...document.querySelectorAll('#tbcats input:checked')].map(x=>x.value),
    ...$('tbnames').value.split(',').map(x=>x.trim()).filter(x=>x)],
  use:[...document.querySelectorAll('#tbuses .tbuse')].map(d=>({assistant:d.querySelector('.tba').value,models:mpText(d.querySelector('.tbm')),efforts:mpText(d.querySelector('.tbe'))})),
  helpers:$('tbhelpers').value,parallel:$('tbpar').value,minutes:$('tbmin').value,max_tokens:$('tbtok').value,max_calls:$('tbcalls').value,name:$('tbname').value}}
async function tbPlan(){const o=$('tbplan');o.style.display='';
  try{const r=await post('/api/testbattery/plan',tbForm());
    o.textContent=(r.problems.length?'These cannot run now:\n  '+r.problems.join('\n  ')+'\n\n':'')+`${r.runs.length} run(s), one after another:\n  `+r.runs.join('\n  ');return r}
  catch(e){o.textContent=String(e.message||e);return null}}
async function tbStart(){const r=await tbPlan();if(!r)return;if(r.problems.length){say('not started: see the list below the buttons');return}
  const f=tbForm();if(!confirm(`Start ${r.runs.length} agent run(s), ${(+f.parallel||1)>1?(+f.parallel)+' at the same time':'one after another'}, up to ${f.minutes||30} minutes each?\n\nEvery run uses the agent program's AI allowance (tokens, money). You can stop it here at any time.`))return;
  try{const s=await post('/api/testbattery/start',f);say(`test battery ${s.name} started: ${s.runs} run(s)`,1);$('tbnew').open=false;tbShown=s.name;await loadTestBattery();tbShow(s.name)}
  catch(e){say(String(e.message||e))}}
async function tbQueueAdd(){const r=await tbPlan();if(!r)return;if(r.problems.length){say('not queued: see the list below the buttons');return}
  try{const q=await post('/api/testbattery/queue/add',tbForm());say(`${q.name} queued as number ${q.position} of ${q.queued} (${q.runs} run(s))`,1);
   $('tbnew').open=false;await loadTestBattery()}catch(e){say(String(e.message||e))}}
async function tbQueue(){let q;try{q=await get('/api/testbattery/queue')}catch(e){return}const box=$('tbqueue');
  if(!q.batteries.length){box.innerHTML='';return}
  box.innerHTML=`<div class="card"><b>The queue</b> <span class="muted">(one after another, the first first; a usage limit holds it until the limit resets)</span>
   ${q.running?'<span class="pill warn">running</span>':''}
   <table class="runs">${q.batteries.map((b,i)=>`<tr><td>${i+1}.</td><td>${esc(b.name)}</td><td>${esc(b.state)}</td><td>${b.done} of ${b.runs}</td>
    <td><button data-q="up" data-name="${esc(b.name)}" title="earlier">&uarr;</button><button data-q="down" data-name="${esc(b.name)}" title="later">&darr;</button>
    <button data-q="remove" data-name="${esc(b.name)}" title="out of the queue (its folder and results stay)">&times;</button></td></tr>`).join('')}</table>
   <div class="row">${q.running?'<button id="tbqpause" title="the runs in progress stop now and are kept as paused; nothing new starts; Start the queue continues them later, each in the conversation it was having">Pause the queue</button> <button id="tbqstop" title="stops the agents working now (their runs are done again when the queue carries on)">Stop the queue now</button>':'<button id="tbqstart" class="primary">Start the queue...</button>'}
    <span class="muted">its log: <code>tail -f "${esc(q.log)}"</code></span></div></div>`;
  for(const b of box.querySelectorAll('[data-q]'))b.onclick=async()=>{try{await post('/api/testbattery/queue/move',{name:b.dataset.name,where:b.dataset.q})}catch(e){say(String(e.message||e))}tbQueue()};
  if($('tbqstart'))$('tbqstart').onclick=async()=>{if(!confirm('Start the queue: its test batteries run one after another, each with its own settings. Every run uses the agent program\'s AI allowance; at a usage limit the queue waits until the limit resets.'))return;
   try{await post('/api/testbattery/queue/start',{});say('the queue started',1)}catch(e){say(String(e.message||e))}loadTestBattery()};
  if($('tbqstop'))$('tbqstop').onclick=async()=>{try{const r=await post('/api/testbattery/queue/stop',{});say(r.stopped?'stopping the queue '+r.how:r.why,1)}catch(e){say(String(e.message||e))}loadTestBattery()};
  if($('tbqpause'))$('tbqpause').onclick=async()=>{try{const r=await post('/api/testbattery/queue/pause',{});say(r.pausing?'pausing the queue: '+r.how:r.why,1)}catch(e){say(String(e.message||e))}loadTestBattery()}}
function tbList(all){tbQueue();$('tball').innerHTML=!all.length?'':`<table class="runs"><tr><th>test battery</th><th>state</th><th>runs done</th><th></th></tr>`+all.map(b=>
  `<tr><td>${esc(b.name)}</td><td>${b.state=='running'?'<span class="pill warn">running</span>':b.state=='finished'?'<span class="pill ok">finished</span>':b.state=='stopped'?'<span class="pill">stopped</span>':`<span class="pill warn">${esc(b.state)}</span>`}</td>
   <td>${b.done} of ${b.runs}</td><td><button data-tb="show" data-name="${esc(b.name)}">Show</button>
   ${b.running&&b.state!='pausing'?`<button data-tb="pause" data-name="${esc(b.name)}" title="the runs in progress stop now and are kept as paused; nothing new starts; Carry on continues them, each in its agent's own conversation">Pause</button>`:''}
   ${b.running?`<button data-tb="stop" data-name="${esc(b.name)}" title="stops the agents working now (their runs are done again when you carry on) and starts nothing more">Stop now</button>`:''}
   ${!b.running&&(b.state=='stopped'||b.state=='paused')?`<button data-tb="resume" data-name="${esc(b.name)}" title="runs what it has not finished, with the same settings">Carry on</button>`:''}</td></tr>`).join('')+'</table>';
  for(const b of document.querySelectorAll('#tball button'))b.onclick=()=>({show:tbShow,stop:tbStop,pause:tbPause,resume:tbResume})[b.dataset.tb](b.dataset.name)}
async function tbPause(name){try{const r=await post('/api/testbattery/pause',{name});say(r.pausing?`pausing ${name}: ${r.how}`:r.why,1)}catch(e){say(String(e.message||e))}loadTestBattery()}
async function tbStop(name){if(!confirm(`Stop the test battery ${name}? The agent working now is stopped; what is finished is kept, and Carry on runs the rest later.`))return;
  try{const r=await post('/api/testbattery/stop',{name});say(r.stopped?`stopping ${name} ${r.how}`:r.why,1)}catch(e){say(String(e.message||e))}tbShow(name)}
async function tbResume(name){if(!confirm(`Carry on with ${name}: run what it has not finished, with the same settings? Every run uses the agent program's AI allowance.`))return;
  try{await post('/api/testbattery/resume',{name});say(`${name}: carrying on`,1)}catch(e){say(String(e.message||e))}tbShow(name)}
async function tbShow(name){tbShown=name;clearTimeout(tbTimer);let p;try{p=await get('/api/testbattery/runs?name='+encodeURIComponent(name))}catch(e){$('tbshow').textContent=String(e.message||e);return}
  if(tbShown!==name)return;const done=p.runs.filter(r=>r.state=='done').length;
  const pill=o=>!o?'':o.startsWith('correct')?`<span class="pill ok">${esc(o)}</span>`:o=='wrong'?`<span class="pill bad">wrong</span>`:`<span class="pill warn">${esc(o)}</span>`;
  $('tbshow').innerHTML=`<div class="card"><b>${esc(name)}</b>: ${p.running?'running':'not running'}, ${done} of ${p.runs.length} run(s) done.
   ${p.waiting?`<div class="pill warn" style="display:inline-block;margin:4px 0">${esc(p.waiting.text)}</div><br>`:''}
   ${p.computer?`Computer: ${esc(p.computer)}.<br>`:''}Follow it in a terminal: <code>${esc(p.follow)}</code>${p.results_page?`<br>Results page: <code>${esc(p.results_page)}</code>`:''}
   <table class="runs">${p.runs.map(r=>`<tr><td>${esc(r.key)}</td><td>${r.state=='done'?pill(r.outcome):r.state=='running'?'<span class="pill warn">running</span>':r.state=='paused'?'<span class="pill">paused</span>':'<span class="muted">waiting</span>'}</td>
    <td>${r.picture?`<img class="tbpic" alt="layout" title="the layout as the run left it" style="max-width:120px;max-height:70px;border:1px solid #dde3ea" src="/api/testbattery/picture?name=${encodeURIComponent(name)}&key=${encodeURIComponent(r.key)}">`:''}
    ${r.state=='done'&&r.workspace?`<br><button data-tbopen="${esc(r.key)}" title="copies this run's workspace into your workspaces and opens it here; the test battery's own copy stays as it was graded">Open in the page</button>`:''}</td>
    <td class="muted">${esc(r.gist||(r.log?'its log: tail -f "'+r.log+'"':''))}</td></tr>`).join('')}</table>
   ${p.charts.length?`<div class="tbcharts">${p.charts.map(c=>`<img alt="${esc(c)}" title="${esc(c)}" style="max-width:100%;display:block;margin:6px 0" src="/api/testbattery/chart?name=${encodeURIComponent(name)}&file=${encodeURIComponent(c)}&t=${done}">`).join('')}</div>`:''}
   ${p.where?`<pre class="out" id="tbwhere">${esc(p.where)}</pre>`:''}
   <details><summary>what the runner printed</summary><pre class="out" style="max-height:25vh">${esc(p.log_tail)}</pre></details>${p.results?`<details><summary>RESULTS.md</summary><pre class="out" style="max-height:50vh">${esc(p.results)}</pre></details>`:''}</div>`;
  for(const b of document.querySelectorAll('#tbshow [data-tbopen]'))b.onclick=()=>tbOpen(name,b.dataset.tbopen);
  try{tbList((await get('/api/testbattery')).batteries)}catch(e){}
  if(p.running&&$('pane-assist').classList.contains('on'))tbTimer=setTimeout(()=>tbShow(name),3000)}
async function tbOpen(name,key){try{const r=await post('/api/testbattery/open',{name,key});
  say(`opening ${r.copied_as} (a copy of the run's workspace)`,1);waitRestart(r.workspace)}catch(e){say(String(e.message||e))}}
// Setting up agents on the page: a form for one more, the whole list to edit, or back to the
// default list. Everything is checked by the server before it is saved (to the owner's own list).
async function post(u,body){const r=await fetch(u,{method:'POST',body:JSON.stringify(body||{})});const j=await r.json();if(j.error)throw new Error(j.error);return j.result}
async function addAgentOpen(){$('aeditbox').style.display='none';const j=await get('/api/assistants/list');
  if(!$('adoutput').options.length)$('adoutput').innerHTML=j.formats.map(f=>`<option${f=='text'?' selected':''}>${esc(f)}</option>`).join('');
  $('aaddbox').style.display='';$('adname').focus()}
async function addAgent(){const v=id=>$(id).value.trim();
  try{const r=await post('/api/assistants/add',{fields:{name:v('adname'),command:v('adcommand'),output:$('adoutput').value,
      model_option:v('admodelopt'),models:v('admodels'),effort_option:v('adeffortopt'),efforts:v('adefforts'),setup:v('adsetup'),install:v('adinstall')}});
    $('aaddbox').style.display='none';for(const id of ['adname','adcommand','admodelopt','admodels','adeffortopt','adefforts','adsetup','adinstall'])$(id).value='';
    say(`added "${r.added}" to your list (${r.saved})`,1);aHealth=null;await loadAssistants();$('aname').value=r.added;showChosenUntested()}
  catch(e){say(e.message)}}
async function editAgentsOpen(){$('aaddbox').style.display='none';const j=await get('/api/assistants/list');
  $('aedittext').value=j.text;$('aeditwhere').textContent=j.own?`(yours: ${j.path})`:`(the default list; saving makes it yours: ${j.save_to})`;
  $('aeditbox').style.display=''}
async function saveAgents(){try{const r=await post('/api/assistants/list',{text:$('aedittext').value});
    $('aeditbox').style.display='none';say(`saved your list (${r.agents.length} agents): ${r.saved}`,1);aHealth=null;await loadAssistants()}
  catch(e){say(e.message)}}
async function resetAgents(){if(!confirm('Use the default list of agents again? Your own list is kept as assistants.toml.bak.'))return;
  try{const r=await post('/api/assistants/reset');say('back to the default list'+(r.kept_as?`; yours is kept as ${r.kept_as}`:''),1);aHealth=null;await loadAssistants()}
  catch(e){say(e.message)}}
// health check: free (no AI is asked); Test asks the chosen assistant one tiny question
async function checkAssistants(){$('ahealth').innerHTML='<div class="muted">checking the assistant programs...</div>';$('bacheck').disabled=true;
  try{const j=await get('/api/assistants/check');if(j.error){$('ahealth').innerHTML=`<span class="pill bad">error</span> ${esc(j.error)}`;return}
    aHealth={};for(const h of j.results)aHealth[h.name]=h;
    const verdict=h=>!h.installed?'<span class="pill na">not installed</span>':h.starts===false?'<span class="pill bad">does not start</span>':
      h.connected===false?'<span class="pill bad">not connected</span>':h.connected?'<span class="pill ok">ready</span>':'<span class="pill warn">installed; press Test</span>';
    const tested=h=>(h.untested||[]).some(x=>x.startsWith('WARNING'))?'<span class="pill bad">untested</span>':'<span class="pill ok">tested</span>';
    const info=n=>aList.find(a=>a.name==n)||{};
    $('ahealth').innerHTML=j.results.map(h=>`<div class="hrow" data-agent="${esc(h.name)}"><b>${esc(h.name)}</b> ${verdict(h)} ${tested(h)} <span class="muted">${esc(h.version||'')}</span>`+
      (h.ready?` <button onclick="useAgent('${esc(h.name)}')">Use</button>`:'')+
      (!h.installed&&info(h.name).install?`<div class="muted">to install it: ${esc(info(h.name).install)}</div>`:h.hint?`<div class="muted">${esc(h.hint)}</div>`:'')+
      (h.installed&&h.connection?`<div class="muted">connection: ${esc(h.connection)}</div>`:'')+
      (h.installed&&(h.untested||[]).length?`<div class="muted" title="${esc(h.untested.join(' '))}">${(h.untested||[]).some(x=>x.startsWith('WARNING'))?
        'not yet tested with rhythmock: its results and token counts are not confirmed (hover for details; how to test it: rhythmock/docs/TESTING_AGENTS.md)':
        esc(h.untested.join(' '))}</div>`:'')+'</div>').join('');
    otherWays({config:$('aconf').textContent,workspace_name:$('wsname').textContent});
    const s=$('aname'),old=s.value;for(const o of s.options){const h=aHealth[o.value];if(h)o.innerHTML=aLabel({name:o.value,found:h.installed})}
    const first=j.results.find(h=>h.ready);if(first&&!(aHealth[old]||{}).ready)s.value=first.name;showChosenUntested()}
  catch(e){$('ahealth').innerHTML='<span class="pill bad">the check failed</span>'}finally{$('bacheck').disabled=false}}
function useAgent(n){$('aname').value=n;showChosenUntested();$('areq').focus()}
// Verify (= rhythmock agent verify --record, started by the server): progress and result.
let vTimer=null,vRunning=false;
async function verifyAgent(){const n=$('aname').value;if(!n)return;const m=modelChoice();
  if(!confirm(`Verify "${n}"${m?' with '+m:''} with rhythmock?\n\nIt runs one small test battery case (an AND-OR) from start to finish, graded like any test battery run, then one short request with a model and effort level from rhythmock's menus (usually a few minutes in all). rhythmock checks that the program ran, reached rhythmock and used its tools, that the design is proven correct, that it accepts the menus' choices, and that its output and token use could be read. It uses the program's AI allowance.\n\nWhile it runs, agent tool calls that arrive at this page are turned away, so the test cannot change your open workspace. A pass is recorded: the program then runs from this page and at the same time as others in a test battery.`))return;
  try{await post('/api/assistants/verify',{name:n,model:m||null});say(`verifying ${n}...`,1)}catch(e){say(String(e.message||e));return}
  pollVerify()}
async function stopVerify(){if(!confirm('Stop the verify? The program is stopped and nothing is recorded.'))return;
  try{await post('/api/assistants/verify/stop')}catch(e){say(String(e.message||e))}pollVerify()}
async function pollVerify(){clearTimeout(vTimer);let j;try{j=await get('/api/assistants/verify')}catch(e){return}const v=j.job;
  if(!v){$('averify').innerHTML='';return}
  const state=v.running?'<span class="pill warn">verifying</span>':v.code===0?'<span class="pill ok">verified</span>':'<span class="pill bad">not verified</span>';
  const turned=!v.paused?'':`<div class="muted">${v.running?'Agent tool calls at this page are turned away until it ends':'Agent tool calls at this page were turned away during it'}: ${v.refused} so far${v.refused?` (${esc(v.refused_tools.join(', '))}). If no other agent program of yours was working meanwhile, the program under test ignored its run's own address`:''}.</div>`;
  $('averify').innerHTML=`<div class="card">${state} <b>${esc(v.name)}</b>${v.model?' ('+esc(v.model)+')':''}
   ${v.running?'<button id="bavstop" onclick="stopVerify()">Stop</button>':v.code===0?' recorded: it now runs from this page and at the same time as others.':' see the checks below; what to do next: rhythmock/docs/TESTING_AGENTS.md'}
   ${turned}<div class="muted">Follow it in a terminal: <code>${esc(v.follow)}</code></div>
   <pre class="out" id="averifylog" style="max-height:40vh">${esc(v.tail)}</pre></div>`;
  if(v.running){vRunning=true;vTimer=setTimeout(pollVerify,2000)}
  else if(vRunning){vRunning=false;aHealth=null;loadAssistants()}}
async function testAssistant(){const r=await fetch('/api/assistant/ask',{method:'POST',body:JSON.stringify({name:$('aname').value,test:true,model:modelChoice()||null,effort:$('aeffort').value||null})});
  const j=await r.json();if(j.error){say(j.error);return}say('');$('aout').textContent='';$('awarn').innerHTML='';aSince=0;pollAssistant()}
// Quick starts: a request filled in, to change before Run (the agent does the work; rhythmock has no AI)
const STARTS={
 describe:()=>`Design a module from my description below. Name the design: NAME

What it should do (in plain words: its inputs and outputs, what it computes, any clock or reset):
DESCRIBE IT HERE

Write the Verilog and a self-checking testbench for it, then take it all the way: simulate the Verilog (verilog_simulate), synthesize it, check the schematic with simulate_logic, place, route and fix the layout until design_status says done, compare the layout with the schematic (simulate_logic with source "both"), and save it. If my description leaves something important open (bit widths, reset behaviour, whether to favour speed, area or power), ask me with ask_owner before you choose.`,
 implement:()=>D?`Implement the Verilog of the design "${D}" (it is kept with the design) as a layout that passes every check: synthesize it if the schematic is not up to date, check the schematic with simulate_logic, place, route and fix the layout until design_status says done, compare the layout with the schematic (simulate_logic with source "both"), prove it with verify_against_verilog, and save it. Do not change what the Verilog does; if something important is open (for example whether to favour speed, area or power), ask me with ask_owner.`
 :`Implement this Verilog as a layout that passes every check. Name the design: NAME

\`\`\`verilog
PASTE THE VERILOG HERE
\`\`\`

Synthesize it (synthesize with verilog_source), check the schematic with simulate_logic, place, route and fix the layout until design_status says done, compare the layout with the schematic (simulate_logic with source "both"), prove it with verify_against_verilog, and save it. Do not change what the Verilog does; if something important is open (for example whether to favour speed, area or power), ask me with ask_owner.`};
function startFrom(kind){const t=$('areq');t.value=STARTS[kind]();t.focus();
  const at=['DESCRIBE IT HERE','PASTE THE VERILOG HERE','NAME'].map(w=>t.value.indexOf(w)).filter(i=>i>=0);
  if(at.length){const i=Math.min(...at);const w=['DESCRIBE IT HERE','PASTE THE VERILOG HERE','NAME'].find(w=>t.value.indexOf(w)==i);t.setSelectionRange(i,i+w.length)}}
async function askAssistant(){const req=$('areq').value.trim();if(!req){say('Type a request first.');return}
  const ctx=$('actx').checked,o=selObj;
  const sel=ctx&&o?{id:o.id,type:o.type,layer:o.layer,viadef:o.viadef,name:o.name,master:o.master,text:o.text,net:o.net,bbox_abs:o.bbox_abs}:null;
  const r=await fetch('/api/assistant/ask',{method:'POST',body:JSON.stringify({name:$('aname').value,request:req,design:ctx?D:null,selected:sel,context:ctx,model:modelChoice()||null,effort:$('aeffort').value||null})});
  const j=await r.json();if(j.error){say(j.error);return}
  say('');$('aout').textContent='';$('awarn').innerHTML='';aSince=0;pollAssistant()}
async function pollAssistant(){clearTimeout(aTimer);aTimer=null;
  try{const j=await get('/api/assistant/run?since='+aSince);if(!j.run)return;
    if(j.lines.length){const o=$('aout'),atEnd=o.scrollTop+o.clientHeight>=o.scrollHeight-4;
      o.textContent+=(o.textContent?'\n':'')+j.lines.join('\n');aSince=j.n_lines;if(atEnd)o.scrollTop=o.scrollHeight}
    const t=Math.round(j.seconds);
    $('astat').textContent=j.run.running?`${j.run.name} is working... ${t} s`:`${j.run.name}: ${j.run.stopped?'stopped':'finished (exit code '+j.run.exit_code+')'} after ${t} s`;
    $('bastop').disabled=!j.run.running;$('bask').disabled=$('batest').disabled=j.run.running;
    const c=j.calls||{n:0,failed:0,recent:[]};
    $('acalls').innerHTML=`rhythmock calls by agents during this run: <b>${c.n}</b>`+(c.failed?` (${c.failed} failed)`:'')+
      (c.recent.length?': '+c.recent.map(x=>`<span class="pill ${x.ok?'ok':'bad'}" title="${esc(x.error||'')}">${esc(x.tool)}</span>`).join(' '):'');
    $('arununtested').innerHTML=untestedCards(j.trust);
    if(!j.run.running){const w=(j.warnings||[]).map(x=>`<div class="card"><span class="pill warn">note</span> ${esc(x)}</div>`);
      if(j.tokens_text)w.push(`<div class="card" id="atokens"><span class="pill">tokens</span> ${esc(j.tokens_text.replace(/^tokens: /,''))}</div>`);
      if(j.test_result)w.unshift(`<div class="card"><span class="pill ${j.test_result.passed?'ok':'bad'}">test ${j.test_result.passed?'passed':'failed'}</span> ${esc(j.run.name)}: ${esc(j.test_result.verdict)}</div>`);
      $('awarn').innerHTML=w.join('')}
    if(j.run.running)aTimer=setTimeout(pollAssistant,700)}catch(e){aTimer=setTimeout(pollAssistant,2000)}}
async function stopAssistant(){await fetch('/api/assistant/stop',{method:'POST',body:'{}'});pollAssistant()}
$('areq').addEventListener('keydown',e=>{if(e.key=='Enter'&&(e.ctrlKey||e.metaKey)){e.preventDefault();askAssistant()}});
// Approval of agent changes (approvals.py): answered only here, never by an agent
async function setAsk(){await fetch('/api/approvals/settings',{method:'POST',body:JSON.stringify({ask:$('apask').checked})});pollApprovals()}
async function answerApproval(id,allow){await fetch('/api/approvals/answer',{method:'POST',body:JSON.stringify({id,allow})});pollApprovals()}
async function stopAsking(){$('apask').checked=false;await setAsk()}
async function pollApprovals(){try{const j=await get('/api/approvals');$('apask').checked=j.ask;const b=$('apbar'),p=j.pending;
  if(!p.length){b.style.display='none';b.dataset.ids='';return}
  const ids=p.map(x=>x.id).join();if(b.dataset.ids==ids&&b.style.display!='none')return;b.dataset.ids=ids;
  const x=p[0];b.innerHTML=`<b>An agent wants to run ${esc(x.tool)}</b>${x.design?' on <b>'+esc(x.design)+'</b>':''}`+
    (p.length>1?` <span class="muted">(+${p.length-1} more waiting)</span>`:'')+`<code>${esc(x.args)}</code>`+
    `<div class="row"><button id="apallow" class="primary" onclick="answerApproval('${x.id}',true)">Allow</button>`+
    `<button id="apdeny" onclick="answerApproval('${x.id}',false)">Deny</button>`+
    `<button onclick="stopAsking()" title="allow this and everything after it, and stop asking">Allow all, stop asking</button></div>`;
  b.style.display=''}catch(e){}}
setInterval(pollApprovals,1000);pollApprovals();
// An agent's question (questions.py, the tool ask_owner): the answer goes back to it
async function pollQuestions(){try{const j=await get('/api/questions');const b=$('qbar'),p=j.pending;
  if(!p.length){b.style.display='none';b.dataset.ids='';return}
  const ids=p.map(x=>x.id).join();if(b.dataset.ids==ids&&b.style.display!='none')return;b.dataset.ids=ids;
  const x=p[0];b.innerHTML=`<b>The agent asks:</b> ${esc(x.question)}`+(p.length>1?` <span class="muted">(+${p.length-1} more)</span>`:'')+
    `<div class="row">${(x.options||[]).map((o,i)=>`<button class="qopt" data-i="${i}">${esc(o)}</button>`).join('')}</div>`+
    `<div class="row"><input id="qtext" style="flex:1" placeholder="or answer in your own words"><button id="qsend" class="primary">Send</button></div>`;
  for(const btn of b.querySelectorAll('.qopt'))btn.onclick=()=>answerQuestion(x.id,x.options[+btn.dataset.i]);
  $('qsend').onclick=()=>{const t=$('qtext').value.trim();if(t)answerQuestion(x.id,t)};
  $('qtext').onkeydown=e=>{if(e.key=='Enter'){const t=$('qtext').value.trim();if(t)answerQuestion(x.id,t)}};
  b.style.display=''}catch(e){}}
async function answerQuestion(id,answer){await fetch('/api/questions/answer',{method:'POST',body:JSON.stringify({id,answer})});
  $('qbar').dataset.ids='';pollQuestions()}
setInterval(pollQuestions,2000);pollQuestions();
function simArgs(){const a={source:$('simsrc').value};return a}
function simPars(){return [...document.querySelectorAll('.simpar')].filter(x=>x.checked).map(x=>x.value)}
function parNote(p){if(!p||!p.kinds)return'';return `<div class="muted">parasitics: ${p.kinds.length?esc(p.kinds.join(', ')):'none'}; `+
  `${p.resistors} resistors, ${p.coupling_total_ff} fF between nets</div>`}
async function spiceNet(){const r=await call('spice_netlist',{source:$('simsrc').value,parasitics:simPars()});if(!r)return;
  $('simout').innerHTML=`<div class="muted">${r.n_devices} devices, written to ${esc(r.path)}</div>`+parNote(r.parasitics)+`<pre class="out">${esc(r.preview)}</pre>`}
async function logicSim(){const a={source:$('simboth').checked?'both':$('simsrc').value,parasitics:simPars()};
  if($('simclk').value.trim())a.clock=$('simclk').value.trim();
  if($('simvec').value.trim()){try{a.vectors=JSON.parse($('simvec').value)}catch(e){say('vectors must be JSON, e.g. [{"a":1,"b":0}]');return}}
  $('simout').innerHTML='<div class="muted">simulating...</div>';const r=await call('simulate_logic',a);if(!r){$('simout').innerHTML='';return}
  const rows=r.table||[],srcs=rows.length?Object.keys(rows[0]).filter(k=>k!='step'&&k!='in'):[];
  const fmt=o=>esc(Object.entries(o||{}).map(([k,v])=>k+'='+v).join(' '));
  $('simout').innerHTML=(r.mismatches&&r.mismatches.length?`<div class="pill bad">${r.mismatches.length} step(s) where layout and schematic differ</div>`:'')+
    '<table><tr><td>step</td><td>inputs</td>'+srcs.map(s=>`<td>${esc(s)}</td>`).join('')+'</tr>'+
    rows.map(x=>`<tr><td>${x.step}</td><td>${fmt(x.in)}</td>`+srcs.map(s=>`<td>${fmt(x[s])}</td>`).join('')+'</tr>').join('')+'</table>'}
async function tranSim(){let inputs;try{inputs=JSON.parse($('siminputs').value||'{}')}catch(e){say('inputs must be JSON, see the example in the box');return}
  $('simout').innerHTML='<div class="muted">simulating...</div>';
  const r=await call('simulate',{inputs,tstop_ns:+$('simstop').value||10,source:$('simsrc').value,parasitics:simPars()});
  if(!r){$('simout').innerHTML='';return}
  $('simout').innerHTML=plotWaves(r.waveforms,r.vdd)+'<div class="muted">'+Object.entries(r.signals).map(([k,v])=>`${esc(k)}: ${v.min_v}..${v.max_v} V, ${v.n_edges} edge(s)`).join('<br>')+
    `<br>average supply power ${(r.avg_supply_power_w*1e6).toFixed(2)} uW</div>`+parNote(r.parasitics)}
function plotWaves(wf,vdd){const t=wf.time_ns,sig=Object.keys(wf).filter(k=>k!='time_ns'),W=380,H=46,L=46;if(!t||!t.length)return'';
  const T=t[t.length-1]||1,V=Math.max(vdd||1,...sig.flatMap(s=>wf[s]));
  let svg=`<svg width="${W}" height="${sig.length*(H+8)+18}" style="font:11px sans-serif;background:#fff">`;
  sig.forEach((s,i)=>{const y0=i*(H+8)+4;const pts=wf[s].map((v,k)=>`${(L+(t[k]/T)*(W-L-4)).toFixed(1)},${(y0+H-(v/V)*H).toFixed(1)}`).join(' ');
    svg+=`<text x="2" y="${y0+H/2+4}">${esc(s)}</text><rect x="${L}" y="${y0}" width="${W-L-4}" height="${H}" fill="none" stroke="#dde3ea"/>`+
      `<polyline fill="none" stroke="#1f77b4" stroke-width="1.5" points="${pts}"/>`});
  return svg+`<text x="${L}" y="${sig.length*(H+8)+14}">0</text><text x="${W-60}" y="${sig.length*(H+8)+14}">${T} ns</text></svg>`}
function zoomTo(b){const m=Math.max(0.3,(b[2]-b[0]),(b[3]-b[1]));cur=[b[0]-m,b[1]-m,b[2]+m,b[3]+m];$('drc').checked=true;draw()}
function panels(){const s=st;pcInit();dvShow(s.verilog);
  $('schbox').innerHTML=s.schematic?`<a href="/schematic.svg?design=${encodeURIComponent(D)}" target="_blank"><img src="/schematic.svg?design=${encodeURIComponent(D)}&r=${encodeURIComponent(s.rev)}" style="max-width:100%;max-height:260px;border:1px solid #dde3ea"></a><div class="muted">${s.schematic.n_instances} cells, ${s.schematic.n_nets} nets. Click to open full size.</div>`:'<span class="muted">no schematic yet</span>';
  $('schlink').href='/schematic.svg?design='+encodeURIComponent(D);$('schlink').style.display=s.schematic?'':'none';
  $('done').className='pill '+(s.done?'ok':'bad');$('done').textContent=s.done?'done: DRC clean, LVS match':'not finished';
  if(!$('vdef').options.length){$('vdef').innerHTML=s.via_defs.map(v=>`<option>${esc(v)}</option>`).join('');
    const lowest=s.via_defs.find(v=>/^M2_M1/.test(v))||s.via_defs.find(v=>/via1/i.test(v));if(lowest)$('vdef').value=lowest;$('iorient').innerHTML=s.orients.map(o=>`<option>${o}</option>`).join('')}
  if(!layerList)fillLayers(s.legend);
  if(!$('rlayer').options.length)$('rlayer').innerHTML=s.layers.map(l=>`<option${l=='metal1'?' selected':''}>${l}</option>`).join('');
  const c=s.counts,sc=s.schematic;
  $('status').innerHTML=`<table>
   <tr><td>schematic</td><td>${sc?`${sc.n_instances} cells, ${sc.n_primitive_devices} primitive devices, ${sc.n_nets} nets`:'none'}</td></tr>
   <tr><td>layout objects</td><td>${Object.entries(c).map(([k,v])=>v+' '+k).join(', ')||'empty'}</td></tr>
   <tr><td>unplaced cells</td><td>${s.unplaced.length?esc(s.unplaced.slice(0,30).join(', ')):'none'}</td></tr>
   <tr><td>DRC</td><td><span class="pill ${s.drc.clean?'ok':'bad'}">${s.drc.n_violations} rule, ${s.drc.n_constraint_violations} region</span> <span class="muted">${s.library_internal} inside library cells, not counted</span>${s.drc.decks.map(k=>`<div class="muted">deck ${esc(k.name)}: ${k.available?k.n_violations+' violation(s)':'not run ('+esc(k.reason)+')'}</div>`).join('')}</td></tr>
   <tr><td>LVS</td><td>${s.lvs?`<span class="pill ${s.lvs.match?'ok':'bad'}">${s.lvs.match?'match':'mismatch'}</span> ${s.lvs.level=='cell'?s.lvs.nets_ok+'/'+s.lvs.nets_total+' nets ok':'transistor level'}`:'<span class="pill na">not run</span>'}</td></tr></table>`;
  $('cons').innerHTML=(s.constraints.length?'<table>'+s.constraints.map(k=>`<tr><td>${k.id}</td><td>${k.kind}</td><td>${esc(k.layers=='all'?'all layers':k.layers.join(','))}</td><td class="lnk" onclick="zoomTo([${k.bbox}])">[${k.bbox.join(', ')}]</td><td>${k.mode}</td><td title="owner: an agent cannot remove it">${esc(k.by||'owner')}</td><td><span class="lnk" onclick="call('constraint_remove',{id:'${k.id}'})">remove</span></td></tr>`).join('')+'</table>':'<span class="muted">none</span>')+(s.frozen?'<div class="muted">frozen for agents</div>':'');
  const vs=s.drc.constraint_violations.concat(s.drc.violations);
  $('drcl').innerHTML=vs.length?'<table>'+vs.map(v=>`<tr><td>${esc(v.rule)}</td><td>${v.measured!=null?v.measured+' / '+v.required:''}</td><td class="lnk" onclick="zoomTo([${v.bbox}])">show</td></tr>`).join('')+'</table>':'<span class="muted">no violations</span>';
  saveBar();
  $('lvsl').innerHTML=s.lvs&&s.lvs.errors.length?'<table>'+s.lvs.errors.map(e=>`<tr><td>${e.type}</td><td>${esc(e.net||(e.nets||[]).join(' + ')||e.port||e.instance||(e.instances||[]).join(', ')||e.label||[e.layout,e.schematic].filter(x=>x).join(' / ')||e.detail||'')}</td><td>${e.pieces?esc(e.pieces.map(p=>p.join(' ')).join('  |  ')):''}${e.bbox?`<span class="lnk" onclick="zoomTo([${e.bbox}])">show</span>`:''}</td></tr>`).join('')+'</table>':'<span class="muted">'+(s.lvs?'no errors':'-')+'</span>'}
setInterval(async()=>{try{await init();loadActivity();if(!D)return;const r=await get('/api/rev?design='+encodeURIComponent(D));
  $('live').textContent='live';if(r.rev!==rev)refresh()}catch(e){$('live').textContent='server not reachable'}},1500);
ndSrc();tab((()=>{try{return localStorage.getItem('rhythmock-tab')}catch(e){return null}})()||'layout');init();loadTools();
</script></body></html>
"""
