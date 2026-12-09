"""Session API: everything the MCP server and the CLI expose, as plain
Python methods returning JSON-serialisable dicts.

A workspace directory holds one folder per design:
    <workspace>/<design>/schematic.json   schematic cellview
    <workspace>/<design>/layout.json      layout cellview (objects + constraints)
    <workspace>/<design>/*.gds|*.png|...  exports
    <workspace>/<design>/history/         undo/redo steps and saved versions (history.py)

The two JSON files are the design's working copy: every change is written to them
at once, so that several front ends (web UI, MCP server, CLI) can share a design.
Every change is also recorded as a step for undo/redo. Saving is explicit:
design_save records a numbered version; the working copy has unsaved changes
whenever it differs from the last saved version.
"""
from __future__ import annotations

import fnmatch
import hashlib
import itertools
import json
import math
import os
import re
import sys
import time
from pathlib import Path

from . import designfiles as F
from . import drc as _drc
from . import lvs as _lvs
from . import place as _place
from . import route as _route
from .history import History, HistoryError
from .layout import ORIENTS, Layout, LayoutError
from .pdk import Pdk
from .render import render_png
from .schematic import Schematic, SchematicError
from .synth import synthesize


class ApiError(Exception):
    pass


class Session:
    def __init__(self, pdk: Pdk | str | Path, workspace: str | Path = "workspace",
                 preset_constraints: list[dict] | None = None, freeze_constraints: bool = False,
                 allow_auto: bool = True, role: str = "owner"):
        # role = owner (CLI, web UI, tasks) | agent (the MCP server). It decides who made a
        # region constraint and which constraints a call may remove.
        if role not in ("owner", "agent"):
            raise ApiError("role must be 'owner' or 'agent'")
        self.role = role
        self.pdk = pdk if isinstance(pdk, Pdk) else Pdk(pdk)
        self.ws = Path(workspace).resolve()
        self.ws.mkdir(parents=True, exist_ok=True)
        self.preset = preset_constraints or []
        self.freeze = freeze_constraints
        self.allow_auto = allow_auto
        self._sch: dict[str, Schematic] = {}
        self._lay: dict[str, Layout] = {}
        self._mtime: dict[tuple[str, str], object] = {}
        self._sch_saved: dict[str, str | None] = {}     # the schematic as last read or written (sorted JSON)

    # ------------------------------------------------------------ storage
    def _dir(self, design: str) -> Path:
        if not design or not re.fullmatch(r"[\w\-.\[\]]+", design) or ".." in design:
            raise ApiError(f"bad design name '{design}' (use letters, digits, _ - .)")
        from .workspaces import RESERVED
        if design in RESERVED:
            raise ApiError(f"'{design}' is the name of a workspace folder ({', '.join(sorted(RESERVED))}); "
                           "choose another design name")
        d = self.ws / design
        d.mkdir(parents=True, exist_ok=True)
        return d

    # Cellviews are re-read when another process (the MCP server, the web UI,
    # the CLI) has written them, so several front ends can share one workspace.
    # A file is known by its size and modification time (designfiles.stamp); a
    # layout whose only change is a longer journal gets just the new lines.
    def _stale(self, design: str, which: str) -> bool:
        d = self.ws / design
        if which == "layout":
            return (d / "layout.json").exists() and self._mtime.get((design, which)) != F.layout_stamp(d)
        f = d / f"{which}.json"
        return f.exists() and self._mtime.get((design, which)) != F.stamp(d)[which]

    def has_schematic(self, design: str) -> bool:
        return design in self._sch or (self.ws / design / "schematic.json").exists()

    def sch(self, design: str) -> Schematic:
        f = self.ws / design / "schematic.json"
        if design not in self._sch or self._stale(design, "schematic"):
            if not f.exists():
                if design in self._sch:
                    return self._sch[design]
                raise ApiError(f"design '{design}' has no schematic. Run synthesize, schematic_import or "
                               f"schematic_new first. Existing designs: {self.list_designs()['designs']}")
            data = json.loads(f.read_text(encoding="utf-8"))
            self._sch[design] = Schematic.from_json(self.pdk, data)
            self._sch_saved[design] = json.dumps(data, sort_keys=True)
            self._mtime[(design, "schematic")] = F.stamp(self.ws / design)["schematic"]
        return self._sch[design]

    def lay(self, design: str, create: bool = False) -> Layout:
        """Layout of a design. A design that has a schematic gets an empty layout on first
        use. A name that is entirely unknown is an error unless `create` is set (the calls
        that draw or import do that) - otherwise a misspelt design name would be answered
        with an empty layout, e.g. 'DRC clean'."""
        d = self.ws / design
        f = d / "layout.json"
        if not create and not f.exists() and not self.has_schematic(design):
            self._lay.pop(design, None)      # left over from a failed first edit
            raise ApiError(f"unknown design '{design}'. Existing designs: {self.list_designs()['designs']}. "
                           "A design is created by synthesize, schematic_import, schematic_new, "
                           "layout_import or by drawing into it with layout_add_shapes.")
        if design not in self._lay or self._stale(design, "layout"):
            if f.exists():
                try:
                    self._lay[design] = self._read_layout(design, self._lay.get(design))
                except LayoutError as e:        # a parametric cell the kit can no longer make
                    raise ApiError(f"the layout of '{design}' cannot be opened: {e}") from e
            elif design not in self._lay:
                self._lay[design] = self._new_layout(design)
        return self._lay[design]

    def _read_layout(self, design: str, cached: Layout | None) -> Layout:
        """The layout from its files. A cached one that was read from the same layout.json
        and whose journal only grew takes the new journal lines; otherwise it is read whole."""
        d = self.ws / design
        now = F.layout_stamp(d)
        old = cached._disk_stamp if cached is not None else None
        if (old is not None and not cached.objects.changes and old[0] == now[0] and now[1] is not None
                and (old[1] is None or now[1][1] >= old[1][1])):
            ops, off = F.read_journal(d, cached._journal_off if old[1] is not None else 0)
            for op in ops:
                for o in op.get("put", ()):
                    cached.objects[o["id"]] = o
                for i in op.get("del", ()):
                    cached.objects.pop(i, None)
                if op.get("meta") is not None:
                    cached.set_meta(op["meta"])
                    cached._meta_saved = json.loads(json.dumps(op["meta"]))
            cached.objects.take_changes()
            cached._changed()
            cached._journal_off = off
            lay = cached
        else:
            base = json.loads((d / "layout.json").read_text(encoding="utf-8"))
            ops, off = F.read_journal(d)
            lay = Layout.from_json(self.pdk, F.apply_ops(base, ops) if ops else base)
            lay._journal_off = off
        lay._disk_stamp = now
        self._mtime[(design, "layout")] = now
        return lay

    def _new_layout(self, design: str) -> Layout:
        l = Layout(self.pdk, design)
        for c in self.preset:
            l.add_constraint(c.get("kind", "keepout"), _bbox_of(c), c.get("layers", "all"),
                             c.get("mode", "notify"), c.get("note", ""))
        l.constraints_frozen = self.freeze
        return l

    def _save(self, design: str, what: str | None = None):
        """Write the working copy and record the change as an undo step. `what` names the
        step; by default it is the name of the outermost public Session method on the call
        stack, which is the tool that was called (synthesize, not its helper).

        What is written: the schematic when it changed; of the layout, when it was read
        from the files (or last written) by this session and nobody has written them
        since, only the objects it changed (layout._Objects.changes): appended to the
        journal for a large layout (designfiles.py), and given to the history as the
        step. Otherwise (a new or replaced layout, or files written meanwhile by another
        process) the whole layout, and the history reads the whole state."""
        if not what:
            f, what = sys._getframe(1), "edit"
            while f is not None:
                if f.f_locals.get("self") is self and not f.f_code.co_name.startswith("_"):
                    what = f.f_code.co_name
                f = f.f_back
        d = self._dir(design)
        h = History(d)
        try:
            h.before_change()
        except HistoryError as e:
            raise ApiError(str(e)) from e
        changes: dict | None = {"schematic": None, "layout": None}
        if design in self._sch:
            new = self._sch[design].to_json()
            text = json.dumps(new, sort_keys=True)
            if design not in self._sch_saved:
                old = F.read_schematic(d)
                self._sch_saved[design] = None if old is None else json.dumps(old, sort_keys=True)
            if text != self._sch_saved[design]:
                old = self._sch_saved[design]
                F.write_schematic(d, new)
                changes["schematic"] = {"old": None if old is None else json.loads(old), "new": json.loads(text)}
                self._sch_saved[design] = text
            self._mtime[(design, "schematic")] = F.stamp(d)["schematic"]
        if design in self._lay:
            lay = self._lay[design]
            ch = lay.objects.take_changes()
            meta = lay.meta()
            if lay._disk_stamp is not None and lay._disk_stamp == F.layout_stamp(d):
                objs = lay.objects
                put = [objs[i] for i, old in ch.items() if i in objs and objs[i] != old]
                dels = [i for i, old in ch.items() if i not in objs and old is not None]
                if put or dels or json.dumps(meta, sort_keys=True) != json.dumps(lay._meta_saved, sort_keys=True):
                    if F.journal_mode(d, len(objs)):
                        F.append_layout(d, put, dels, meta)
                        if F.journal_too_long(d):
                            F.write_layout(d, lay.to_json())
                    else:
                        F.write_layout(d, lay.to_json())
                    changes["layout"] = {"put": put, "del": dels,
                                         "old": {**{o["id"]: ch[o["id"]] for o in put}, **{i: ch[i] for i in dels}},
                                         "meta": meta, "meta_old": lay._meta_saved}
            else:
                F.write_layout(d, lay.to_json())
                changes = None
            lay._meta_saved = json.loads(json.dumps(meta))
            lay._disk_stamp = F.layout_stamp(d)
            lay._journal_off = (lay._disk_stamp[1] or [0, 0])[1]
            self._mtime[(design, "layout")] = lay._disk_stamp
            if F.verifying():
                disk = F.read_layout(d)
                assert F.same_layout(disk, json.loads(json.dumps(lay.to_json()))), f"{design}: the files differ from memory"
        try:
            h.record(self.role, what, changes)
        except HistoryError as e:
            raise ApiError(str(e)) from e

    def _forget(self, design: str):
        """Drop the cached cellviews, so the next call reads the files again."""
        self._sch.pop(design, None)
        self._lay.pop(design, None)
        self._sch_saved.pop(design, None)
        self._mtime.pop((design, "schematic"), None)
        self._mtime.pop((design, "layout"), None)

    def _existing(self, design: str) -> History:
        d = self._dir(design)
        if not ((d / "schematic.json").exists() or (d / "layout.json").exists() or (d / "history").exists()):
            raise ApiError(f"unknown design '{design}'. Existing designs: {self.list_designs()['designs']}")
        return History(d)

    def revision(self, design: str) -> str:
        """Changes whenever the design or its history does: size and modification time of
        each file (a time alone can stay the same for two quick writes)."""
        d = self.ws / design
        out = []
        for n in ("schematic.json", "layout.json", F.JOURNAL, "history/index.json"):
            try:
                st = (d / n).stat()
                out.append(f"{st.st_mtime_ns}.{st.st_size}")
            except OSError:
                out.append("0")
        return "-".join(out)

    # ------------------------------------------------ history and saving
    def _history_brief(self, h: History) -> dict:
        s = h.summary(limit=1)
        return {k: s[k] for k in ("unsaved_changes", "changes_since_save", "last_saved", "can_undo", "can_redo")} | {
            "next_undo": s["undo"][0] if s["undo"] else None, "next_redo": s["redo"][0] if s["redo"] else None}

    def undo(self, design: str, steps: int = 1) -> dict:
        h = self._existing(design)
        try:
            moved = h.undo(self.role, max(1, int(steps)))
        except HistoryError as e:
            raise ApiError(str(e)) from e
        out = {"undone": moved, **self._history_brief(h)}
        if not moved:
            out["note"] = "nothing to undo"
        return out

    def redo(self, design: str, steps: int = 1) -> dict:
        h = self._existing(design)
        try:
            moved = h.redo(self.role, max(1, int(steps)))
        except HistoryError as e:
            raise ApiError(str(e)) from e
        out = {"redone": moved, **self._history_brief(h)}
        if not moved:
            out["note"] = "nothing to redo"
        return out

    def design_history(self, design: str, limit: int = 10) -> dict:
        h = self._existing(design)
        return {"design": design, **h.summary(limit)}

    def design_save(self, design: str, label: str = "") -> dict:
        h = self._existing(design)
        try:
            v = h.save(self.role, label)
        except HistoryError as e:
            raise ApiError(str(e)) from e
        return {"saved": v, **self._history_brief(h)}

    def design_revert(self, design: str, version: int | None = None) -> dict:
        h = self._existing(design)
        try:
            state, entry = h.saved_state(version)
            h.before_change()
            h.write_state(state)
            h.record(self.role, f"design_revert to version {entry['version']}")
        except HistoryError as e:
            raise ApiError(str(e)) from e
        self._forget(design)
        return {"reverted_to": {k: entry[k] for k in ("version", "label", "by", "time")}, **self._history_brief(h)}

    def design_save_as(self, design: str, new_design: str, label: str = "") -> dict:
        h = self._existing(design)
        d = self._dir(new_design)
        if (d / "schematic.json").exists() or (d / "layout.json").exists():
            raise ApiError(f"design '{new_design}' already exists; choose another name")
        state = h.read_state()
        if state.get("layout") is not None:
            state["layout"] = {**state["layout"], "name": new_design}
        n = History(d)
        try:
            n.write_state(state)
            n.record(self.role, f"design_save_as from {design}")
            v = n.save(self.role, label or f"copy of {design}")
        except HistoryError as e:
            raise ApiError(str(e)) from e
        return {"design": new_design, "copied_from": design, "saved": v}

    def list_designs(self) -> dict:
        out = []
        for d in sorted(self.ws.iterdir()):
            if d.is_dir() and ((d / "schematic.json").exists() or (d / "layout.json").exists()):
                out.append(d.name)
        return {"workspace": str(self.ws), "designs": out, "agent_server": self.agent_server()}

    # ------------------------------------------------- agent server presence
    # A running MCP server keeps <workspace>/agent_server.json fresh (heartbeat
    # every few seconds) and deletes it on exit, so the web UI and the CLI can
    # tell whether an agent is attached to this workspace and how it is set up.
    AGENT_FILE = "agent_server.json"
    AGENT_STALE_S = 15.0

    def announce_agent_server(self, info: dict):
        data = {**info, "pid": os.getpid(), "heartbeat": time.time()}
        f = self.ws / self.AGENT_FILE
        tmp = f.with_suffix(f".json.tmp{os.getpid()}")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, f)

    def withdraw_agent_server(self):
        f = self.ws / self.AGENT_FILE
        try:
            if json.loads(f.read_text(encoding="utf-8")).get("pid") == os.getpid():
                f.unlink()
        except (OSError, ValueError):
            pass

    def agent_server(self) -> dict:
        """Whether an MCP server is attached to this workspace, and its settings."""
        try:
            data = json.loads((self.ws / self.AGENT_FILE).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {"attached": False}
        age = time.time() - float(data.get("heartbeat", 0))
        out = {**{k: v for k, v in data.items() if k != "heartbeat"},
               "attached": age < self.AGENT_STALE_S, "seconds_since_heartbeat": round(age, 1)}
        last = self._last_agent_call()
        # a server reached by URL runs whether or not an agent is connected; its last call tells
        if last is not None:
            out["seconds_since_agent_call"] = round(time.time() - last, 1)
        return out

    def _last_agent_call(self) -> float | None:
        """Time of the newest agent (MCP) call in the activity log; reads only its end."""
        f = self.ws / "activity.jsonl"
        try:
            with open(f, "rb") as fh:
                fh.seek(0, 2)
                fh.seek(max(0, fh.tell() - 65536))
                lines = fh.read().decode("utf-8", "replace").splitlines()
        except OSError:
            return None
        for line in reversed(lines):
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if rec.get("source") == "mcp":
                return float(rec.get("ts", 0))
        return None

    # ---------------------------------------------------------------- PDK
    def pdk_info(self) -> dict:
        info = self.pdk.info()
        info["devices"] = self.device_recognition()
        from .parasitics import describe
        info["parasitics"] = describe(self.pdk)          # which kinds the kit has values for, and from where
        return info

    def device_recognition(self) -> dict:
        """How hand-drawn devices are recognised by transistor-level LVS (from pdk.toml [lvs.devices])."""
        c = self.pdk.cfg.get("lvs", {}).get("devices", {})
        if not c.get("active") or not c.get("poly"):
            return {"note": "this PDK configures no device extraction; only library cells can be compared"}
        a, po = c["active"], c["poly"]
        out = {
            "mos": {
                "gate": f"where {po} crosses {a}",
                "L": f"width of the {po} over the {a} (along the current)", "W": f"extent of the {a} under the {po}",
                "source_drain": f"{a} on either side of the gate, contacted through {c.get('contact', 'the contact layer')}",
                "n_channel": (f"gate outside {c['nwell']}" if c.get("nwell") else "gate") +
                             f"; the {a} of its source and drain must be inside {c.get('nplus')} -> model {c.get('nmos')}",
                "p_channel": (f"gate inside {c['nwell']}" if c.get("nwell") else "gate") +
                             f"; the {a} of its source and drain must be inside {c.get('pplus')} -> model {c.get('pmos')}",
                "bulk": ("taken as tied to the supply nets; no well taps or well labels are needed for LVS"
                         if c.get("bulk", "assume_supply") == "assume_supply"
                         else "extracted from the drawn wells and substrate: draw well taps"),
            },
            "note": "LVS compares model, W and L of each device and the nets; run_lvs level='transistor'. Layers that "
                    "only mark device flavours are not needed unless listed here. DRC still applies to everything "
                    "drawn (well and implant enclosures, gate extension, contact coverage).",
        }
        from .devicelimits import limits
        names = [n for n in (c.get("nmos"), c.get("pmos"), *(self.pdk.cfg.get("devices") or {})) if n]
        out["limits"] = {n: {k: v for k, v in limits(self.pdk, n).items() if k != "bins"} for n in dict.fromkeys(names)}
        for kind in ("resistor", "diode", "capacitor"):
            devs = c.get(kind) or []
            if devs:
                out[kind] = [{k: v for k, v in d.items()} for d in devs]
        return out

    def pdk_rules(self, layer: str | None = None, detail: bool = False) -> dict:
        from .deck import deck_rules
        if layer is not None and layer not in self.pdk.layer_names():
            raise ApiError(f"unknown layer '{layer}'. Layers: {self.pdk.layer_names()}")
        active, _ = _drc.effective_rules(self.pdk)
        in_force = {id(r) for r in active}
        rules = []
        for r in self.pdk.tech.rules_for(self.pdk.drc_groups):
            if layer is None or layer in r.layers:
                d = r.to_dict()
                if id(r) not in in_force:       # an earlier identical constraint wins (group precedence)
                    d["shadowed"] = True
                rules.append(d)
        decks = [r for r in deck_rules(self.pdk) if layer is None or layer in r["layers"]]
        out = {"groups": self.pdk.drc_groups, "mfg_grid_um": self.pdk.mfg_grid, "n": len(rules)}
        if detail:
            out.update(rules=rules, semantics=_drc.__doc__)
        else:       # id says name and layers; value (and parameters, if any) is what an agent needs
            out["rules"] = [{k: v for k, v in r.items() if k in ("id", "value", "purposes", "params", "shadowed")}
                            for r in rules]
        if decks and (layer is not None or detail):
            out["deck_rules"] = [{"id": r["id"], "text": r["text"]} for r in decks]
        elif decks:                 # about 150 lines for the open kit: only on request
            out["deck_rules"] = {"n": len(decks), "note": "listed by pdk_rules(layer=...) for one layer, or with detail=true"}
        out["note"] = ("values in microns. `rules` are the tech-file constraints (a `shadowed` one is overridden by an "
                       "earlier rule of the same kind and not checked). `deck_rules` are the rules of the PDK's rule "
                       "deck, checked in addition; the value is in the text. A layout must pass both, so where the two give "
                       "different values design to the stricter one. Also checked: every cut must be covered "
                       "by the layers it connects (cutNotCovered) and all coordinates must be on the manufacturing "
                       "grid. pdk_rules(layer=...) filters" + ("" if detail else "; detail=true adds groups, sections "
                                                                "and how each rule kind is checked"))
        return out

    def _pad_hints(self, pads: dict[str, list[float]], vd=None, brief: bool = False) -> list[str]:
        """Metal pads of a via ({layer: [w, h]}) that are below the layer's minWidth: faithful
        to the kit (a real via looks the same), but a DRC violation wherever the pad is not
        covered by a wider wire, which an agent cannot know unless it is told."""
        hints = []
        for lay, (w, h) in pads.items():
            mw = self.pdk.rule_value("minWidth", lay)
            if mw is None or min(w, h) >= mw - 1e-9:
                continue
            fix = ""
            if vd is not None and lay in (vd.layer1, vd.layer2):
                g, key = self.pdk.mfg_grid, "enc1" if lay == vd.layer1 else "enc2"
                enc = list(vd.enc1 if lay == vd.layer1 else vd.enc2)
                for i, (size, cut) in enumerate(((w, vd.cut_w), (h, vd.cut_h))):
                    if size < mw - 1e-9:
                        enc[i] = round(math.ceil((mw - cut) / 2 / g - 1e-9) * g, 6)
                fix = f", or give the via {key}={enc}"
            if brief:
                hints.append(f"{lay} pad {w:g} x {h:g} is below minWidth({lay}) = {mw:g}: cover it with wider "
                             f"{lay}{fix}")
            else:
                hints.append(f"the {lay} pad is {w:g} x {h:g}, below minWidth({lay}) = {mw:g}: wherever the pad "
                             f"is not covered by {lay} at least {mw:g} wide, DRC reports minWidth. Cover the whole "
                             f"pad with such a wire or rectangle (a path only reaches width/2 beyond its end point, "
                             f"the pad of a via placed there reaches further){fix}")
        return hints

    def _via_pads(self, vd, rows: int = 1, cols: int = 1, enc1=None, enc2=None) -> dict[str, list[float]]:
        tw = (cols - 1) * (vd.cut_w + vd.cut_space[0]) + vd.cut_w
        th = (rows - 1) * (vd.cut_h + vd.cut_space[1]) + vd.cut_h
        return {lay: [round(tw + 2 * e[0], 6), round(th + 2 * e[1], 6)]
                for lay, e in ((vd.layer1, enc1 or vd.enc1), (vd.layer2, enc2 or vd.enc2))}

    def pdk_via_defs(self, layer: str | None = None) -> dict:
        if layer is not None and layer not in self.pdk.layer_names():
            raise ApiError(f"unknown layer '{layer}'. Layers: {self.pdk.layer_names()}")
        standard = []
        for v in self.pdk.tech.via_defs.values():
            if layer is not None and layer not in (v.layer1, v.layer2, v.cut_layer):
                continue
            d = {"name": v.name, "layer1": v.layer1, "layer2": v.layer2, "cut_layer": v.cut_layer,
                 "cut": [v.cut_w, v.cut_h], "cut_space": list(v.cut_space),
                 "enc1": list(v.enc1), "enc2": list(v.enc2), "pads": self._via_pads(v)}
            if v.implants:
                d["implants"] = v.implants
            hints = self._pad_hints(d["pads"], v, brief=True)
            if hints:
                d["hint"] = "; ".join(hints)
            standard.append(d)
        fixed, missing = [], []
        for name, c in self.pdk.fixed_vias().items():
            shapes = self.pdk.custom_via_shapes(name)
            if not shapes:
                missing.append(name)
                continue
            by_layer: dict[str, list] = {}
            for lay, pur, p in shapes:
                b = p.bbox()
                by_layer.setdefault(lay if pur == "drawing" else f"{lay}:{pur}", []).append(
                    [round(v * self.pdk.dbu, 6) for v in (b.left, b.bottom, b.right, b.top)])
            if layer is not None and layer not in {k.split(":")[0] for k in by_layer}:
                continue
            entry = {"name": name, "source": c.get("source"), "shapes": by_layer}
            hints = self._pad_hints({lay: [round(max(b[2] for b in bs) - min(b[0] for b in bs), 6),
                                           round(max(b[3] for b in bs) - min(b[1] for b in bs), 6)]
                                     for lay, bs in by_layer.items()
                                     if self.pdk.tech.functions.get(lay) != "cut"}, brief=True)
            if hints:
                entry["hint"] = "; ".join(hints)
            fixed.append(entry)
        out = {"note": "place a via with layout_add_shapes: {\"type\":\"via\",\"viadef\":NAME,\"x\":X,\"y\":Y}; "
                       "(x, y) is the centre. Standard vias (via_defs: cut size [w, h], enclosures enc = [x, y] per "
                       "side, pads = [w, h] of the metal of a 1x1 via) also take rows, cols, enc1, enc2. Fixed vias "
                       "(fixed_via_defs: shapes = layer -> boxes relative to the centre) take orient. A `hint` "
                       "marks a pad narrower than the minimum width of its layer. A via is nothing but "
                       "rectangles on these layers: drawing the cut and the metal yourself is equivalent.",
               "via_defs": standard, "fixed_via_defs": fixed}
        if missing and layer is None:
            out["not_placeable"] = {"names": missing,
                                    "why": "the tech file only names a Virtuoso cellview for these; their geometry is "
                                           "not in the PDK files (add its GDS or a [custom_vias] table to pdk.toml)"}
        return out

    def pdk_pcells(self, cell: str | None = None) -> dict:
        """The kit's parametric cells, or everything about one."""
        from . import pcells
        P = pcells.of(self.pdk)
        if P is None:
            return {"cells": {}, "note": "this kit has no parametric cells"}
        try:
            if cell:
                return P.describe(cell)
            return {"cells": {n: {"params": [p["name"] for p in c["params"] if not p["readonly"] and not p["hidden"]],
                                  "device": (P.mapping(n) or {}).get("device"),
                                  "model": (P.mapping(n) or {}).get("model")}
                              for n, c in P.cells().items()},
                    "transistors_only_as_cells": bool(P.cfg.get("only"))}
        except pcells.PcellError as e:
            raise ApiError(str(e)) from e

    def pdk_list_cells(self, pattern: str = "*") -> dict:
        cells = []
        for name, m in sorted(self.pdk.lef.macros.items()):
            if fnmatch.fnmatch(name, pattern):
                cells.append({"name": name, "width": m.width, "height": m.height,
                              "pins": {p.name: p.direction.lower() for p in m.pins.values() if p.use == "SIGNAL"}})
        return {"n": len(cells), "cells": cells}

    def pdk_cell_info(self, cell: str) -> dict:
        m = self.pdk.lef.macros.get(cell)
        if not m:
            raise ApiError(f"unknown cell '{cell}'")
        sub = self.pdk.cdl.get(cell)
        return {"name": cell, "width": m.width, "height": m.height, "site": m.site, "class": m.cls,
                "pins": {p.name: {"direction": p.direction.lower(), "use": p.use.lower(),
                                  "shapes": [{"layer": l, "points": pts} for l, pts in p.shapes]}
                         for p in m.pins.values()},
                "obstructions": [{"layer": l, "points": pts} for l, pts in m.obs],
                "transistors": [{"name": d.name, "nodes": d.nodes, "model": d.model, **d.params}
                                for d in sub.devices] if sub else None,
                "note": "pin shapes are relative to the cell origin (R0)"}

    # ---------------------------------------------------------- schematic
    def synthesize(self, design: str, top: str, verilog_path: str | None = None,
                   verilog_source: str | None = None, reset_layout: bool = True,
                   parameters: dict | None = None) -> dict:
        if not verilog_path and not verilog_source:
            raise ApiError("give verilog_path or verilog_source")
        from .synth import SynthError
        earlier = self._verilog_versions(design) if design in self.list_designs()["designs"] else []
        try:
            text = verilog_source if verilog_source else Path(verilog_path).read_text(encoding="utf-8", errors="replace")
        except OSError as e:
            raise ApiError(f"cannot read {verilog_path}: {e}") from e
        try:
            sch = synthesize(self.pdk, text, top, is_source_text=True, parameters=parameters)
        except SynthError as e:
            raise ApiError(str(e)) from e
        if verilog_path:
            sch.source["verilog"] = str(verilog_path)
        # which text this schematic was built from: travels with the schematic, so after an
        # undo or an import, verilog_get can say that the kept Verilog is not its source
        sch.source["verilog_sha256"] = _text_hash(text)
        self._adopt_schematic(design, sch, reset_layout)
        # the Verilog, kept with the design: verilog_simulate can compile it with a testbench;
        # every version given is kept too, so an edit can always be taken back
        self._keep_verilog_version(design, text, top, parameters, earlier)
        (self._dir(design) / "source.v").write_text(text, encoding="utf-8")
        out = {"design": design, **sch.summary(), "transistors": sch.transistor_count(),
               "next": "inspect with schematic_get, then place cells (layout_place / auto_place)"}
        if parameters:
            out["parameters"] = dict(parameters)
        self._record_check(design, "synthesis", {"top": top, "parameters": dict(parameters or {}),
                                                 "verilog": str(verilog_path) if verilog_path else None})
        return out

    def _verilog_versions(self, design: str) -> list[dict]:
        """Every Verilog text `synthesize` was given for a design, oldest first: {n, time,
        by, top, parameters, sha256, file}. A design whose Verilog was kept before versions
        were recorded shows that text as version 1 (`file` None: it is source.v itself)."""
        folder = self.ws / design / "verilog_versions"
        try:
            return json.loads((folder / "index.json").read_text())["versions"]
        except (OSError, ValueError, KeyError):
            pass
        src = self.ws / design / "source.v"
        if not src.exists():
            return []
        made_from = dict(self.sch(design).source or {}) if self.has_schematic(design) else {}
        recorded = self._checks(design).get("synthesis") or {}
        top = next((m.group(1) for line in made_from.get("script", []) if (m := re.search(r"-top (\S+)", line))),
                   recorded.get("top"))
        return [{"n": 1, "time": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(src.stat().st_mtime)), "by": None,
                 "top": top, "parameters": dict(made_from.get("parameters") or recorded.get("parameters") or {}),
                 "sha256": _text_hash(src.read_text(encoding="utf-8", errors="replace")), "file": None,
                 "note": "kept before versions were recorded"}]

    def _keep_verilog_version(self, design: str, text: str, top: str, parameters: dict | None, earlier: list[dict]):
        folder = self._dir(design) / "verilog_versions"
        versions = [dict(v) for v in earlier]
        src = self.ws / design / "source.v"
        try:
            for v in versions:
                if v["file"] is None:                       # the text kept before versions: give it its file
                    v["file"] = f"{v['n']:03d}.v"
                    folder.mkdir(exist_ok=True)
                    (folder / v["file"]).write_text(src.read_text(encoding="utf-8", errors="replace"), encoding="utf-8")
            last = versions[-1] if versions else None
            if last and last["sha256"] == _text_hash(text) and last["top"] == top \
                    and last["parameters"] == dict(parameters or {}):
                if not (folder / "index.json").exists() and versions:
                    (folder / "index.json").write_text(json.dumps({"versions": versions}, indent=1))
                return
            n = (last["n"] if last else 0) + 1
            folder.mkdir(exist_ok=True)
            (folder / f"{n:03d}.v").write_text(text, encoding="utf-8")
            versions.append({"n": n, "time": time.strftime("%Y-%m-%d %H:%M:%S"), "by": self.role, "top": top,
                             "parameters": dict(parameters or {}), "sha256": _text_hash(text), "file": f"{n:03d}.v"})
            (folder / "index.json").write_text(json.dumps({"versions": versions}, indent=1))
        except OSError as e:
            raise ApiError(f"cannot keep the Verilog's version: {e}") from e

    def verilog_get(self, design: str, version: int | None = None) -> dict:
        """The Verilog kept with a design (what `synthesize` was last given for it), or
        an earlier version of it, with the list of versions."""
        if design not in self.list_designs()["designs"]:
            raise ApiError(f"no design '{design}'")
        versions = self._verilog_versions(design)
        listed = [{k: v[k] for k in ("n", "time", "by", "top", "parameters")} | ({"note": v["note"]} if "note" in v else {})
                  for v in versions]
        if version is not None:
            chosen = next((v for v in versions if v["n"] == int(version)), None)
            if chosen is None:
                raise ApiError(f"design '{design}' has no Verilog version {version}; it has "
                               + (f"1 to {versions[-1]['n']}" if versions else "none"))
            f = self.ws / design / (f"verilog_versions/{chosen['file']}" if chosen["file"] else "source.v")
            text = f.read_text(encoding="utf-8", errors="replace")
            made_from = dict(self.sch(design).source or {}) if self.has_schematic(design) else {}
            built = (made_from["verilog_sha256"] == _text_hash(text)) if "verilog_sha256" in made_from else None
            return {"design": design, "version": chosen["n"], "time": chosen["time"], "by": chosen["by"],
                    "source": text, "top": chosen["top"], "parameters": dict(chosen["parameters"]),
                    "schematic_built_from_it": built, "versions": listed,
                    "next": "to use it, call synthesize with this text as verilog_source (and its top and parameters)"}
        out = self._verilog_now(design)
        out["versions"] = listed
        if listed:
            current = _text_hash(out["source"] or "")
            out["version"] = next((v["n"] for v in reversed(versions) if v["sha256"] == current), None)
        return out

    def _verilog_now(self, design: str) -> dict:
        made_from = dict(self.sch(design).source or {}) if self.has_schematic(design) else {}
        recorded = self._checks(design).get("synthesis") or {}
        top = next((m.group(1) for line in made_from.get("script", []) if (m := re.search(r"-top (\S+)", line))),
                   recorded.get("top"))
        out = {"design": design, "kept": False, "source": None, "top": top,
               "parameters": dict(made_from.get("parameters") or recorded.get("parameters") or {}),
               "schematic_built_from_it": None}
        src = self.ws / design / "source.v"
        if not src.exists():
            out["note"] = ("no Verilog is kept with this design (it was made from a netlist or a layout, by hand, or "
                           "before designs kept their Verilog); synthesize with verilog_source gives it one")
            return out
        text = src.read_text(encoding="utf-8", errors="replace")
        if "verilog_sha256" in made_from:
            built = made_from["verilog_sha256"] == _text_hash(text)
        else:                          # an older schematic has no record; an imported or hand-made one is not from it
            built = None if "script" in made_from else False
        out.update(kept=True, source=text, schematic_built_from_it=built)
        if built is False:
            out["note"] = ("the schematic is not the one built from this text (an undo went back past it, or the "
                           "schematic was imported or made by hand since); synthesize rebuilds it")
        return out

    def verilog_simulate(self, design: str | None = None, testbench_source: str | None = None,
                         testbench_path: str | None = None, include_design: bool = True,
                         extra_paths: list[str] | None = None, top: str | None = None,
                         parameters: dict | None = None, timeout_s: float = 60.0) -> dict:
        from .verilog_sim import VerilogSimError, simulate
        files = []
        if design and include_design:
            src = self.ws / design / "source.v"
            if not src.exists():
                raise ApiError(f"design '{design}' has no Verilog kept with it (it is saved when the design is "
                               "synthesized from Verilog); pass the files instead, or include_design=false")
            files.append(src)
        work = self._dir(design) / "sim" if design else self.ws / "_verilog_sim"
        work.mkdir(parents=True, exist_ok=True)
        if testbench_source:
            (work / "testbench.v").write_text(testbench_source, encoding="utf-8")
            files.append(work / "testbench.v")
        for p in ([testbench_path] if testbench_path else []) + list(extra_paths or []):
            f = Path(p).expanduser().resolve()
            if not f.is_file():
                raise ApiError(f"file not found: {p}")
            files.append(f)
        if not files:
            raise ApiError("nothing to simulate: give testbench_source, testbench_path or a design with Verilog")
        try:
            r = simulate(files, work, top, parameters, float(timeout_s))
        except VerilogSimError as e:
            raise ApiError(str(e)) from e
        if design and include_design:
            self._record_check(design, "verilog_sim", {
                "ok": r["ok"], "stage": r.get("stage"), "finished": r.get("finished"),
                "finish_time": r.get("finish_time"), "n_flagged": len(r.get("flagged_lines") or []),
                "first_flagged": (r.get("flagged_lines") or [None])[0], "error": r.get("error"),
                "first_log": next((l for l in r.get("log") or [] if "error" in l.lower()), (r.get("log") or [None])[0]),
                "testbench": "testbench.v" if testbench_source else testbench_path,
                "parameters": dict(parameters or {})})
        return r

    def _adopt_schematic(self, design: str, sch: Schematic, reset_layout: bool):
        sch.name = design
        self._sch[design] = sch
        old = self.lay(design) if (self.ws / design / "layout.json").exists() or design in self._lay else None
        if reset_layout or old is None:
            self._lay[design] = self._new_layout(design)
            if old is not None:      # constraints survive
                self._lay[design].constraints = old.constraints
                self._lay[design].constraints_frozen = old.constraints_frozen
        self._save(design)

    def schematic_import(self, design: str, path: str, fmt: str = "auto", top: str | None = None,
                         reset_layout: bool = True) -> dict:
        """Use an existing netlist as the schematic (SPICE/CDL, gate-level Verilog, or rhythmock JSON)."""
        from .netlist_import import import_schematic
        from .synth import SynthError
        try:
            sch = import_schematic(self.pdk, path, fmt, top, design)
        except (SchematicError, SynthError) as e:
            raise ApiError(str(e)) from e
        self._adopt_schematic(design, sch, reset_layout)
        return {"design": design, **sch.summary(), "transistors": sch.transistor_count()}

    def schematic_new(self, design: str) -> dict:
        self._sch[design] = Schematic(self.pdk, design)
        self._save(design)
        return {"design": design}

    def schematic_get(self, design: str, part: str = "summary") -> dict:
        s = self.sch(design)
        if part == "summary":
            return s.summary()
        if part == "instances":
            return {"instances": s.instances}
        if part == "nets":
            ports = s.port_nets()
            return {"nets": {n: {"pins": [f"{i}.{p}" for i, p in pins], "ports": ports.get(n, [])}
                             for n, pins in sorted(s.nets().items())}, "supply_nets": sorted(s.supply_nets())}
        if part == "all":
            return s.to_json()
        raise ApiError("part must be summary | instances | nets | all")

    def schematic_export(self, design: str, fmt: str = "spice", path: str | None = None) -> dict:
        s = self.sch(design)
        gen = {"spice": (lambda: s.to_spice(False), ".sp"), "spice_transistor": (lambda: s.to_spice(True), ".flat.sp"),
               "verilog": (s.to_verilog, ".vg"), "svg": (s.to_svg, ".sch.svg"),
               "json": (lambda: json.dumps(s.to_json(), indent=1), ".sch.json")}
        if fmt not in gen:
            raise ApiError(f"fmt must be one of {list(gen)}")
        text = gen[fmt][0]()
        out = Path(path) if path else self._dir(design) / f"{design}{gen[fmt][1]}"
        out.write_text(text)
        return {"path": str(out), "bytes": len(text), "preview": text[:1500] if fmt != "svg" else None}

    def schematic_edit(self, design: str, op: str, instance: str | None = None, master: str | None = None,
                       connections: dict | None = None, pin: str | None = None, net: str | None = None,
                       port: str | None = None, direction: str | None = None, params: dict | None = None) -> dict:
        s = self.sch(design)
        try:
            if op == "add_instance":
                s.add_instance(instance, master, connections or {})
            elif op == "remove_instance":
                s.remove_instance(instance)
            elif op == "connect":
                s.connect(instance, pin, net)
            elif op == "add_device":
                c = connections or {}
                if "nodes" in c:            # two-terminal element
                    s.add_element(instance, c.get("kind", "R"), master or "", c["nodes"], c.get("value"))
                else:
                    s.add_device(instance, master, c["d"], c["g"], c["s"], c["b"], c["w"], c["l"])
            elif op == "add_pcell":
                c = connections or {}
                s.add_pcell(instance, master, params, c["d"], c["g"], c["s"], c["b"])
            elif op == "set_params":
                s.set_pcell_params(instance, params or {})
            elif op == "remove_device":
                del s.devices[instance]
            elif op == "add_port":
                s.add_port(port, direction or "input", net)
            elif op == "remove_port":
                s.ports.pop(port, None)
            else:
                raise ApiError("op must be add_instance | remove_instance | connect | add_device | add_pcell | "
                               "set_params | remove_device | add_port | remove_port")
        except (SchematicError, KeyError, TypeError, ValueError) as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return s.summary()

    # ------------------------------------------------------------- layout
    def layout_place(self, design: str, instance: str, x: float, y: float, orient: str = "R0",
                     master: str | None = None, params: dict | None = None) -> dict:
        """Place (or move) an instance. Schematic instances and parametric cells take their
        master and parameters from the schematic."""
        l = self.lay(design, create=bool(master))
        sch = self.sch(design) if self.has_schematic(design) else None
        pc = sch.pcells().get(instance) if sch else None
        cur = l.instance(instance)
        if sch and instance in sch.instances:
            master = sch.instances[instance]["master"]
        elif pc:
            if params and {**pc["pcell"]["params"], **params} != pc["pcell"]["params"]:
                raise ApiError(f"{instance}'s parameters come from the schematic; change them there first "
                               f"(schematic_edit op=set_params), then place it again")
            master, params = pc["pcell"]["cell"], pc["pcell"]["params"]
        elif not master and not cur:
            raise ApiError(f"'{instance}' is not in the schematic; give master= to place a physical-only or parametric cell")
        try:
            if cur and cur.get("pcell"):
                if master and master != cur["pcell"]["cell"]:
                    l.delete([cur["id"]])
                    cur = None
            if cur:
                ch = {"x": x, "y": y, "orient": orient}
                if cur.get("pcell"):
                    res = l.modify(cur["id"], **ch, **({"params": params} if params else {}))
                else:
                    res = l.modify(cur["id"], **ch, **({"master": master} if master else {}),
                                   **({"params": params} if params else {}))
            else:
                o = {"type": "inst", "name": instance, "master": master, "x": x, "y": y, "orient": orient}
                res = l.add({**o, "params": params} if params is not None else o)
        except LayoutError as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return res

    def layout_add_shapes(self, design: str, shapes: list[dict]) -> dict:
        l = self.lay(design, create=True)
        norm = []
        for s in shapes:
            s = dict(s)
            t = s.get("type")
            if t not in ("rect", "polygon", "path", "via", "label", "inst"):
                raise ApiError(f"shape type must be rect|polygon|path|via|label|inst, got {t!r}")
            s.pop("id", None)
            norm.append(s)
        try:
            res = l.add_many(norm)                      # all or nothing
        except (LayoutError, KeyError, TypeError, ValueError) as e:
            raise ApiError(f"nothing added - {type(e).__name__}: {e}") from e
        self._save(design)
        out, hints = {"added": res}, []
        for i, r in enumerate(res):                     # say what each id is; vias: what metal they bring along
            o = l.objects[r["id"]]
            what = {"type": o["type"], **{k: o[k] for k in ("layer", "viadef", "text", "name") if o.get(k) is not None}}
            res[i] = r = {"id": r["id"], **what, **{k: v for k, v in r.items() if k != "id"}}
            if o["type"] != "via":
                continue
            pads = {}
            for lay, _pur, poly in l.object_polygons(o):
                if self.pdk.tech.functions.get(lay) == "cut":
                    continue
                b = poly.bbox()
                pads[lay] = [round(v * self.pdk.dbu, 6) for v in (b.left, b.bottom, b.right, b.top)]
            r["pads"] = pads
            vd = self.pdk.tech.via_defs.get(o["viadef"])
            for h in self._pad_hints({k: [round(b[2] - b[0], 6), round(b[3] - b[1], 6)] for k, b in pads.items()}, vd):
                h = f"via {o['viadef']}: {h}"
                if h not in hints:
                    hints.append(h)
        if hints:
            out["hints"] = hints
        return out

    def layout_delete(self, design: str, ids: list[str]) -> dict:
        l = self.lay(design)
        try:
            n = l.delete(ids)
        except LayoutError as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return {"deleted": n}

    def layout_modify(self, design: str, id: str, changes: dict) -> dict:
        l = self.lay(design)
        try:
            res = l.modify(id, **{k: v for k, v in changes.items() if k not in ("id", "type")})
        except (LayoutError, KeyError, TypeError) as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return res

    def layout_move(self, design: str, ids: list[str], dx: float, dy: float) -> dict:
        l = self.lay(design)
        try:
            res = l.move(list(ids), dx, dy)
        except (LayoutError, KeyError, TypeError, ValueError) as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return res

    def layout_flatten(self, design: str, ids: list[str]) -> dict:
        if self.role != "owner":
            raise ApiError("only the owner can flatten cells (the web UI or the command line): a flattened cell is no "
                           "longer the kit's device, so what is simulated is no longer what was measured")
        l = self.lay(design)
        names = [l.objects[i]["name"] for i in ids if i in l.objects and l.objects[i].get("pcell")]
        try:
            made = l.flatten(list(ids))
        except LayoutError as e:
            raise ApiError(str(e)) from e
        plain = []
        if names and self.has_schematic(design):        # they are ordinary drawn devices from now on
            for n in names:
                d = self.sch(design).devices.get(n)
                if d and d.pop("pcell", None):
                    plain.append(n)
        self._save(design)
        return {"flattened": made, "now_drawn_devices": plain,
                "note": "these shapes can be edited now; they are no longer the kit's cells, so their simulation model "
                        "was not measured on them"}

    def layout_clear(self, design: str, scope: str = "routing") -> dict:
        """scope: routing (drawn shapes, vias, labels) | all (also instances)"""
        l = self.lay(design)
        ids = [o["id"] for o in l.objects.values() if scope == "all" or o["type"] != "inst"]
        try:
            n = l.delete(ids) if ids else 0
        except LayoutError as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return {"deleted": n}

    def layout_query(self, design: str, bbox: list[float] | None = None, layer: str | None = None,
                     type: str | None = None, net: str | None = None, limit: int = 200) -> dict:
        l = self.lay(design)
        out = []
        counts = dict(l.objects.type_counts)
        n = 0
        if not (bbox or type or net or layer):          # everything: no need to look at each object
            n = len(l.objects)
            for o in itertools.islice(l.objects.values(), limit + 1):
                out.append({**o, "bbox_abs": l.object_bbox(o)})
        else:
            # an area is looked up in the layout's area index, not by going through every object
            for o in (l.objects[i] for i in l.ids_in(bbox)) if bbox else l.objects.values():
                if type and o["type"] != type:
                    continue
                if net and o.get("net") != net and o.get("text") != net:
                    continue
                if layer and o.get("layer") != layer:
                    if o["type"] != "via" or layer not in _via_layers(self.pdk, o):
                        continue
                n += 1
                if len(out) <= limit:
                    out.append({**o, "bbox_abs": l.bbox_of(o["id"]) if bbox else l.object_bbox(o)})
        used = {"shapes_per_layer": l.shape_counts()}
        if bbox:
            used["shapes_per_layer_in_bbox"] = l.shape_counts(bbox)
        return {"design_bbox": l.bbox(), "object_counts": counts, **used, "n_matching": n,
                "objects": out[:limit], "truncated": n > limit}

    def layer_use(self, design: str, bbox: list[float] | None = None) -> dict[str, list[int]]:
        """For the page's layer list: {layer: [shapes in `bbox`, shapes in the whole
        design]} for the layers that have any (Layout.shape_counts says what counts)."""
        l = self.lay(design)
        whole = l.shape_counts()
        inside = l.shape_counts(bbox) if bbox else whole
        return {layer: [inside.get(layer, 0), n] for layer, n in whole.items()}

    def layout_instance_pins(self, design: str, instance: str) -> dict:
        l = self.lay(design)
        o = l.instance(instance)
        if not o:
            raise ApiError(f"instance '{instance}' is not placed")
        conns = {}
        if self.has_schematic(design):
            conns = self.sch(design).instances.get(instance, {}).get("conns", {})
            dev = self.sch(design).devices.get(instance)
            if dev and o.get("pcell"):
                conns = {t.upper(): dev[t] for t in "dgsb"}
        pins = l.instance_pins(o)
        return {"instance": instance, "master": o["master"], "origin": [o["x"], o["y"]], "orient": o["orient"],
                "bbox": l.object_bbox(o),
                **({"pcell": {k: o["pcell"][k] for k in ("cell", "params")},
                    "note": "every piece listed under a terminal must be wired to its net; S and D may be exchanged"}
                   if o.get("pcell") else {}),
                "pins": {p: {"net": conns.get(p), "shapes": shapes}
                         for p, shapes in pins.items()}}

    def layout_net(self, design: str, net: str) -> dict:
        """Everything needed to route one net: its terminals with absolute pin
        geometry, existing shapes tagged with the net, and connectivity status."""
        l, s = self.lay(design), self.sch(design)
        nets = s.nets()
        if net not in nets:
            raise ApiError(f"unknown net '{net}'")
        terms = []
        for iname, pin in nets[net]:
            o = l.instance(iname)
            terms.append({"instance": iname, "pin": pin, "placed": bool(o),
                          "shapes": l.instance_pins(o).get(pin, []) if o else []})
        res = _lvs.run_lvs(l, s)
        mine = [e for e in res["errors"] if e.get("net") == net or net in e.get("nets", [])]
        return {"net": net, "ports": s.port_nets().get(net, []), "terminals": terms,
                "tagged_objects": [o["id"] for o in l.objects.values() if o.get("net") == net],
                "status": "connected" if not mine else "incomplete", "issues": mine}

    # ------------------------------------------------------------ helpers
    def _auto(self):
        if not self.allow_auto:
            raise ApiError("automatic place/route helpers are disabled in this session (--no-auto)")

    def auto_place(self, design: str, utilization: float = 0.5, aspect: float = 1.0,
                   origin_x: float = 0.0, origin_y: float = 0.0, n_rows: int | None = None) -> dict:
        self._auto()
        try:
            res = _place.auto_place(self.lay(design), self.sch(design), utilization, aspect,
                                    (origin_x, origin_y), n_rows)
        except LayoutError as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return res

    def add_power_straps(self, design: str, strap_width: float = 0.3, strap_gap: float = 0.3) -> dict:
        self._auto()
        try:
            res = _place.add_power_straps(self.lay(design), strap_width, strap_gap)
        except LayoutError as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return res

    def auto_route(self, design: str, nets: list[str] | None = None, rip_up: bool = False) -> dict:
        self._auto()
        try:
            res = _route.auto_route(self.lay(design), self.sch(design), nets, rip_up)
        except LayoutError as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return res

    # ------------------------------------------------------- verification
    def run_drc(self, design: str, bbox: list[float] | None = None, limit: int = 100,
                include_library: bool = False) -> dict:
        res = _drc.run_drc(self.lay(design), bbox, limit, include_library)
        (self._dir(design) / "drc_report.json").write_text(json.dumps(res, indent=1))
        return res

    def run_lvs(self, design: str, level: str = "cell") -> dict:
        """level = cell (pin connectivity of library cells) | transistor (device extraction)."""
        if level == "transistor":
            from .lvs_devices import DeviceLvsError, run_device_lvs
            try:
                res = run_device_lvs(self.lay(design), self.sch(design))
            except DeviceLvsError as e:
                raise ApiError(str(e)) from e
            (self._dir(design) / "lvs_transistor_report.json").write_text(json.dumps(res, indent=1))
            return res
        if level != "cell":
            raise ApiError("level must be 'cell' or 'transistor'")
        res = _lvs.run_lvs(self.lay(design), self.sch(design))
        if self.sch(design).devices:
            res["note"] = "schematic has primitive devices: they are only checked by run_lvs level='transistor'"
        (self._dir(design) / "lvs_report.json").write_text(json.dumps(res, indent=1))
        return res

    def lvs_summary(self, design: str, n_errors: int = 0) -> dict | None:
        """The LVS verdict that decides `done`. Schematics with primitive devices
        (transistors, resistors, ... drawn by hand) are compared at transistor
        level; pure cell schematics at cell level. None while there is nothing to compare."""
        l = self.lay(design)
        if not self.has_schematic(design) or not l.objects:
            return None
        s = self.sch(design)
        if s.devices:
            try:
                v = self.run_lvs(design, level="transistor")
            except ApiError as e:
                return {"level": "transistor", "match": False, "summary": {"error": 1},
                        "errors": [{"type": "error", "detail": str(e)}][:n_errors or 1]}
            summary: dict[str, int] = {}
            for e in v.get("errors", []):
                summary[e["type"]] = summary.get(e["type"], 0) + 1
            if v.get("unlabelled_ports"):
                summary["unlabelled_port"] = len(v["unlabelled_ports"])
            return {"level": "transistor", "match": v["match"], "summary": summary,
                    "layout_devices": v.get("layout_devices"),
                    "schematic_devices": v.get("schematic_devices"),
                    "unlabelled_ports": v.get("unlabelled_ports", []), "errors": v.get("errors", [])[:n_errors]}
        if not l.instances():
            return None
        v = _lvs.run_lvs(l, s)
        return {"level": "cell", "match": v["match"], "summary": v["summary"], "nets_ok": v["nets_ok"],
                "nets_total": v["nets_total"], "errors": v["errors"][:n_errors]}

    # ------------------------------------------------------------ check results
    # The last result of each kind of check is kept in <design>/checks.json, with
    # the design's revision at the time, so design_summary can say what passed and
    # whether the design changed since. Writing it is not a design change.
    def _content(self, design: str) -> str:
        """Fingerprint of the schematic and layout contents (saving or undo history
        do not change it; any edit does). The design history's hash of the working copy:
        known without reading the files while they are as the history last recorded them."""
        return History(self.ws / design).working_hash()

    def _record_check(self, design: str, kind: str, rec: dict):
        try:
            f = self._dir(design) / "checks.json"
            data = json.loads(f.read_text()) if f.exists() else {}
            data[kind] = {**rec, "t": time.strftime("%Y-%m-%d %H:%M:%S"), "ts": time.time(),
                          "rev": self._content(design)}
            f.write_text(json.dumps(data, indent=1))
        except (OSError, ValueError):
            pass                        # a record must never break the check itself

    def _checks(self, design: str) -> dict:
        try:
            return json.loads((self.ws / design / "checks.json").read_text())
        except (OSError, ValueError):
            return {}

    def design_summary(self, design: str | None = None) -> dict:
        """Where each design stands, one line per stage: Verilog and its simulation,
        synthesis, schematic and layout simulations, placement, DRC, LVS, saving.
        DRC and LVS are run now; simulations are reported from their last run, marked
        when the design (or its Verilog) changed after that."""
        names = [design] if design else self.list_designs()["designs"]
        if design and design not in self.list_designs()["designs"]:
            raise ApiError(f"no design '{design}'")
        out = []
        for d in names:
            out.append(self._summary_one(d))
        text = "\n\n".join(r["text"] for r in out) if out else "no designs in this workspace"
        failed = [f"{r['design']}: {i['stage']}" for r in out for i in r["items"] if i["status"] == "fail"]
        return {"workspace": str(self.ws), "designs": out, "all_done": bool(out) and all(r["done"] for r in out),
                "failed": failed, "text": text}

    def _summary_one(self, d: str) -> dict:
        ck, rev = self._checks(d), self._content(d)
        items: list[tuple[str, str, str]] = []          # (stage, status, text); status: pass fail none info

        def stale(rec):
            return " (before later changes to the design)" if rec.get("rev") != rev else ""
        src = self.ws / d / "source.v"
        syn = ck.get("synthesis")
        if src.exists():
            params = ", ".join(f"{k}={v}" for k, v in (syn or {}).get("parameters", {}).items())
            items.append(("Verilog", "info", f"kept with the design" + (f"; top {syn['top']}" if syn else "")
                          + (f"; parameters {params}" if params else "")))
            vs = ck.get("verilog_sim")
            if not vs:
                items.append(("Verilog sim (Icarus)", "none", "not run"))
            else:
                old = " (the Verilog changed after it)" if src.stat().st_mtime > vs["ts"] else ""
                if vs["ok"] and vs.get("finished") and not vs["n_flagged"]:
                    items.append(("Verilog sim (Icarus)", "pass", f"passes: testbench ran to $finish at "
                                  f"t={vs['finish_time']}, no FAIL/ERROR lines{old}"))
                elif vs["ok"] and vs["n_flagged"]:
                    items.append(("Verilog sim (Icarus)", "fail", f"fails: {vs['n_flagged']} FAIL/ERROR line(s), "
                                  f"first: {vs['first_flagged']}{old}"))
                elif vs["ok"]:
                    items.append(("Verilog sim (Icarus)", "info", f"ran, but the testbench did not reach $finish{old}"))
                else:
                    items.append(("Verilog sim (Icarus)", "fail", f"fails at {vs.get('stage')}: {vs.get('error')}"
                                  + (f" ({vs['first_log']})" if vs.get("first_log") else "") + old))
        else:
            items.append(("Verilog", "info", "none kept (schematic imported or drawn)"))
        has_sch = self.has_schematic(d)
        st = self.design_status(d)
        if has_sch:
            sm = st["schematic"]
            items.append(("Schematic", "info", f"{sm['n_instances']} cells" +
                          (f", {sm['n_primitive_devices']} devices" if sm["n_primitive_devices"] else "") +
                          f", {len(sm['ports'])} ports"))
            sch_sims = [ck[k] for k in ("logic_sim:schematic", "logic_sim:both") if k in ck]
            ls = max(sch_sims, key=lambda r: r["ts"]) if sch_sims else None
            if not ls:
                items.append(("Schematic sim (SPICE)", "none", "not run"))
            elif ls.get("matches_expected") is True:
                items.append(("Schematic sim (SPICE)", "pass", f"passes: matches the expected values on "
                              f"{ls['n_steps']} steps{stale(ls)}"))
            elif ls.get("matches_expected") is False:
                items.append(("Schematic sim (SPICE)", "fail", f"fails: {ls['n_expected_mismatches']} value(s) differ "
                              f"from the expected ones{stale(ls)}"))
            else:
                items.append(("Schematic sim (SPICE)", "info", f"ran on {ls['n_steps']} steps, without expected "
                              f"values to compare with{stale(ls)}"))
        else:
            items.append(("Schematic", "none", "none"))
        l = self.lay(d)
        unplaced = st.get("unplaced_instances", [])
        if not l.objects:
            items.append(("Layout", "none", "empty"))
        else:
            n = st["schematic"]["n_instances"] if has_sch else None
            items.append(("Layout", "fail" if unplaced else "info", (f"{len(unplaced)} of {n} cells not placed"
                          if unplaced else (f"all {n} cells placed" if n else "drawn")) + f"; {len(l.objects)} objects"))
            drc = st["drc"]
            items.append(("DRC", "pass" if drc["clean"] else "fail", "passes (clean)" if drc["clean"] else
                          f"fails: {drc['n_violations']} violation(s)" +
                          (f", {drc['n_constraint_violations']} in your keep-out/locked areas"
                           if drc["n_constraint_violations"] else "")))
        lvs = st.get("lvs")
        if lvs and l.objects:
            if lvs.get("match"):
                items.append(("LVS", "pass", f"passes ({lvs.get('level', 'cell')} level)"))
            else:
                first = (lvs.get("first_errors") or [{}])[0]
                why = lvs.get("note") or ", ".join(f"{k} {v}" for k, v in first.items())
                items.append(("LVS", "fail", f"fails ({lvs.get('nets_ok', '?')} of {lvs.get('nets_total', '?')} nets "
                              f"right)" + (f"; first problem: {why}" if why else "")))
        if l.objects and has_sch:
            both = ck.get("logic_sim:both")
            lay = ck.get("logic_sim:layout")
            if both:
                items.append(("Layout sim (SPICE)", "pass" if both["layout_matches_schematic"] else "fail",
                              (f"matches the schematic on {both['n_steps']} steps" if both["layout_matches_schematic"]
                               else f"differs from the schematic in {both['n_mismatches']} value(s)") + stale(both)))
            elif lay and lay.get("matches_expected") is not None:
                items.append(("Layout sim (SPICE)", "pass" if lay["matches_expected"] else "fail",
                              ("matches" if lay["matches_expected"] else "differs from") +
                              f" the expected values on {lay['n_steps']} steps{stale(lay)}"))
            elif lay:
                items.append(("Layout sim (SPICE)", "info", f"ran on {lay['n_steps']} steps{stale(lay)}"))
            else:
                items.append(("Layout sim (SPICE)", "none", "not run"))
        vc = ck.get("verilog_check")
        if vc:
            items.append(("Layout vs Verilog", "pass" if vc["matches"] else "fail" if vc["matches"] is False else "info",
                          vc["verdict"] + stale(vc)))
        h = self._history_brief(History(self.ws / d))
        last = h.get("last_saved")
        items.append(("Saved", "info" if last and not h["unsaved_changes"] else "none",
                      (f"version {last['version']}" + (f" (\"{last['label']}\")" if last.get("label") else "") +
                       (f", {h['changes_since_save']} unsaved change(s) since" if h["unsaved_changes"] else
                        ", no unsaved changes")) if last else "never saved"))
        done = bool(st["done"])
        items.append(("Done", "pass" if done else "fail", "yes: DRC clean and LVS match" if done else
                      "no: needs a clean DRC and a matching LVS"))
        w = max(len(k) for k, _, _ in items)
        text = f"Design {d}\n" + "\n".join(f"  {k:<{w}} : {t}" for k, _, t in items)
        return {"design": d, "done": done, "items": [{"stage": k, "status": s_, "text": t} for k, s_, t in items],
                "text": text}

    def design_status(self, design: str) -> dict:
        l = self.lay(design)
        out: dict = {"design": design, "layout_bbox": l.bbox(), "n_objects": len(l.objects),
                     "constraints": [{k: v for k, v in c.items() if k != "snapshot"} for c in l.constraints]}
        has_sch = self.has_schematic(design)
        if has_sch:
            s = self.sch(design)
            placed = {o["name"] for o in l.instances()}
            out["schematic"] = s.summary()
            out["unplaced_instances"] = sorted((set(s.instances) | set(s.pcells())) - placed)
        d = _drc.run_drc(l, limit=0)
        out["drc"] = {"clean": d["clean"], "n_violations": d["n_violations"], "n_by_source": d["n_by_source"],
                      "summary": d["summary"],
                      "decks": d["decks"],
                      "n_constraint_violations": d["n_constraint_violations"]}
        v = self.lvs_summary(design, n_errors=200)     # once: the verdict and its first problems
        if v is not None:
            errors = v.pop("errors", None) or []
            if not v["match"]:          # name the first problems; run_lvs has the full list
                per_type, first = {}, []
                for e in errors:                        # up to two of each kind, so one kind cannot hide another
                    per_type[e.get("type")] = per_type.get(e.get("type"), 0) + 1
                    if per_type[e.get("type")] <= 2 and len(first) < 8:
                        first.append({k: e[k] for k in ("type", "net", "port", "instance", "pin", "detail", "nets", "pieces")
                                      if e.get(k) is not None})
                v["first_errors"] = first
            out["lvs"] = v
        elif has_sch:                   # say why there is no verdict instead of leaving the key out
            s = self.sch(design)
            out["lvs"] = {"level": "transistor" if s.devices else "cell", "match": False,
                          "note": "nothing to compare yet: " + ("the layout is empty" if not l.objects else
                                                                "no schematic instance is placed")}
        out["done"] = bool(out["drc"]["clean"] and out.get("lvs", {}).get("match"))
        return out

    # ------------------------------------------------------ activity log
    # Every tool call made through the MCP server or the web UI is appended to
    # <workspace>/activity.jsonl, so a person can follow what an agent does and
    # a run can be scored afterwards.
    def log_call(self, source: str, tool: str, args: dict, ok: bool, error: str | None = None,
                 ms: float = 0.0):
        try:
            brief = json.dumps(args, default=str)
            rec = {"t": time.strftime("%Y-%m-%dT%H:%M:%S"), "ts": round(time.time(), 3), "source": source,
                   "tool": tool, "design": args.get("design") if isinstance(args, dict) else None,
                   "ok": ok, "ms": round(ms, 1), "args": brief if len(brief) <= 2000 else brief[:2000] + "...",
                   **({"error": str(error)[:1000]} if error else {})}
            with open(self.ws / "activity.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps(rec) + "\n")
        except OSError:
            pass                        # logging must never break a tool call

    def _activity(self, design: str | None = None) -> list[dict]:
        f = self.ws / "activity.jsonl"
        if not f.exists():
            return []
        out = []
        for line in f.read_text(encoding="utf-8").splitlines():
            try:
                rec = json.loads(line)
            except ValueError:
                continue
            if design is None or rec.get("design") == design:
                out.append(rec)
        return out

    def activity(self, design: str | None = None, limit: int = 50, source: str | None = None) -> dict:
        recs = [r for r in self._activity(design) if source is None or r.get("source") == source]
        by_tool: dict[str, int] = {}
        for r in recs:
            by_tool[r["tool"]] = by_tool.get(r["tool"], 0) + 1
        return {"n_calls": len(recs), "n_errors": sum(not r["ok"] for r in recs),
                "calls_by_tool": dict(sorted(by_tool.items(), key=lambda kv: -kv[1])),
                "recent": recs[-limit:] if limit else []}

    def score(self, design: str, source: str = "mcp") -> dict:
        """Outcome and effort of a run on one design: the result as design_status
        sees it, plus what the activity log says about the calls made by `source`
        (mcp = agents, ui = a person at the web page, any = both)."""
        st = self.design_status(design)
        recs = [r for r in self._activity(design) if source == "any" or r.get("source") == source]
        edits = {"layout_add_shapes", "layout_place", "layout_modify", "layout_move", "layout_delete", "layout_clear"}
        helpers = {"auto_place", "auto_route", "add_power_straps"}
        checks = {"run_drc", "run_lvs", "design_status", "simulate", "simulate_logic"}
        count = lambda names: sum(r["tool"] in names for r in recs)
        lvs = st.get("lvs", {})
        return {"design": design, "done": st["done"],
                "drc_clean": st["drc"]["clean"], "drc_violations": st["drc"]["n_violations"],
                "constraint_violations": st["drc"]["n_constraint_violations"],
                "lvs_match": lvs.get("match"), "nets_ok": lvs.get("nets_ok"), "nets_total": lvs.get("nets_total"),
                "unplaced_instances": len(st.get("unplaced_instances", [])),
                "calls": {"source": source, "total": len(recs), "errors": sum(not r["ok"] for r in recs),
                          "edits": count(edits), "checks": count(checks), "helpers": count(helpers),
                          "undo": count({"undo"}), "redo": count({"redo"}),
                          "wall_time_s": round(recs[-1]["ts"] - recs[0]["ts"], 1) if len(recs) > 1 else 0.0,
                          "tool_time_s": round(sum(r.get("ms", 0) for r in recs) / 1000, 1)}}

    # --------------------------------------------------------- simulation
    def _bench(self, design: str, source: str, parasitics=True):
        from . import spice
        from .parasitics import ParasiticsError, chosen
        try:
            chosen(parasitics)
        except ParasiticsError as e:
            raise ApiError(str(e)) from e
        try:
            return spice.Bench(self.pdk, self.sch(design), self.lay(design) if source == "layout" else None,
                               source, parasitics)
        except spice.SpiceError as e:
            raise ApiError(str(e)) from e

    def spice_netlist(self, design: str, source: str = "schematic", parasitics=True) -> dict:
        b = self._bench(design, source, parasitics)
        out = self._dir(design) / f"{design}.{source}.sim.sp"
        out.write_text(b.subckt + "\n")
        return {"path": str(out), "source": source, "n_devices": len(b.devices),
                "ports": b.port_nets + [b.power, b.ground], "unlabelled_ports": b.unlabelled,
                "wire_capacitance_ff": self._cap_summary(b), "parasitics": self._par_summary(b),
                "node_names": {k: v for k, v in b.names.map.items() if ":" not in k and k != v},
                "preview": b.subckt[:1200]}

    def _outside(self, b) -> list[str]:
        from .devicelimits import simulated_outside
        return simulated_outside(self.pdk, b.devices)[:50]

    @staticmethod
    def _par_summary(b) -> dict:
        p = b.parasitics
        if not p:
            return {}
        coup = p.get("coupling_ff", {})
        return {"kinds": p["kinds"], "resistors": p["resistors"],
                "coupling_total_ff": round(sum(coup.values()), 4),
                "largest_coupling_ff": dict(sorted(coup.items(), key=lambda kv: -kv[1])[:5])}

    @staticmethod
    def _cap_summary(b) -> dict:
        caps = b.wire_caps_ff
        if not caps:
            return {}
        ports = {p: round(caps[p], 4) for p in b.port_nets if p in caps}
        return {"total": round(sum(caps.values()), 4), "n_nets": len(caps), "port_nets": ports,
                "largest": dict(sorted(((k, round(v, 4)) for k, v in caps.items()), key=lambda kv: -kv[1])[:5])}

    def _driven(self, sch, inputs: dict) -> list[str]:
        nets = {sch.ports[p]["net"] for p in inputs if p in sch.ports}
        return [p for p, d in sch.ports.items() if d["net"] not in nets]

    def _sim_file(self, design: str, name: str) -> Path:
        """Where a SPICE run keeps its circuit, waveform data and log: <design>/sim/spice/."""
        d = self._dir(design) / "sim" / "spice"
        d.mkdir(parents=True, exist_ok=True)
        return d / name

    def simulate(self, design: str, inputs: dict, tstop_ns: float, source: str = "schematic",
                 outputs: list[str] | None = None, tstep_ns: float | None = None,
                 measures: dict | None = None, load_ff: float = 1.0, max_points: int = 100,
                 parasitics=True) -> dict:
        from . import spice
        b = self._bench(design, source, parasitics)
        sch = self.sch(design)
        record = list(inputs) + [p for p in (outputs or self._driven(sch, inputs)) if p not in inputs]
        try:
            r = b.run(inputs, record, float(tstop_ns), tstep_ns, load_ff, measures,
                      keep=self._sim_file(design, f"{source}.deck.cir"))
        except spice.SpiceError as e:
            raise ApiError(str(e)) from e
        t = r["time_ns"]
        n = len(t)
        avg_i = sum(r["supply_current_a"]) / max(n, 1)
        self._record_check(design, f"spice_sim:{source}", {"tstop_ns": tstop_ns, "n_signals": len(r["signals"])})
        return {"design": design, "source": source, "vdd": b.vdd, "tstop_ns": tstop_ns, "n_devices": len(b.devices),
                "unlabelled_ports": b.unlabelled,
                "signals": {p: spice.summarise(b.vdd, t, v) for p, v in r["signals"].items()},
                "waveforms": {"time_ns": [round(x, 4) for x in spice.decimate(t, max_points)],
                              **{p: [round(x, 4) for x in spice.decimate(v, max_points)]
                                 for p, v in r["signals"].items()}},
                "measures": r["measures"], "avg_supply_power_w": avg_i * b.vdd,
                "deck": str(self._sim_file(design, f"{source}.deck.cir")),
                "wire_capacitance_ff": self._cap_summary(b), "parasitics": self._par_summary(b),
                "outside_model_range": self._outside(b),
                "note": (f"layout source, parasitics: {', '.join(b.parasitics['kinds']) or 'none'}"
                         if source == "layout" else "timing reflects devices and the load capacitors only")}

    def simulate_logic(self, design: str, source: str = "both", vectors: list[dict] | None = None,
                       clock: str | None = None, period_ns: float = 2.0, outputs: list[str] | None = None,
                       expected: list[dict] | None = None, parasitics=True) -> dict:
        from . import spice
        sch = self.sch(design)
        if source not in ("schematic", "layout", "both"):
            raise ApiError("source must be schematic | layout | both")
        ins = [p for p, d in sch.ports.items() if d["direction"] == "input"]
        if vectors:
            for vec in vectors:
                ins += [p for p in vec if p not in ins]
        if clock and clock not in ins:
            ins.append(clock)
        if not ins:
            raise ApiError("the schematic has no input ports (imported netlists have only 'inout' ports): "
                           "pass vectors so the driven ports are known")
        bad = [p for p in ins if p not in sch.ports]
        if bad:
            raise ApiError(f"not ports of the design: {bad}; ports: {sorted(sch.ports)}")
        outs = outputs or [p for p in sch.ports if p not in ins]
        try:
            vecs = spice.logic_vectors(sch, ins, vectors, clock)
            runs = {}
            for src in (["schematic", "layout"] if source == "both" else [source]):
                b = self._bench(design, src, parasitics)
                stim = spice.logic_stimuli(b.vdd, ins, vecs, clock, period_ns)
                r = b.run(stim, outs, len(vecs) * period_ns, period_ns / 100.0, 1.0, None,
                          keep=self._sim_file(design, f"{src}.logic.cir"))
                t = r["time_ns"]
                runs[src] = {"unlabelled_ports": b.unlabelled, "outside": self._outside(b),
                             "steps": [{p: spice.logic_at(b.vdd, t, r["signals"][p], (k + 0.98) * period_ns)
                                        for p in outs} for k in range(len(vecs))]}
        except spice.SpiceError as e:
            raise ApiError(str(e)) from e
        applied, state = [], {p: 0 for p in ins if p != clock}
        for vec in vecs:
            state.update({k: v for k, v in vec.items() if k in state})
            applied.append(dict(state))
        res = {"design": design, "inputs": [p for p in ins if p != clock], "clock": clock, "outputs": outs,
               "period_ns": period_ns, "n_steps": len(vecs),
               "table": [{"step": k, "in": applied[k], **{src: runs[src]["steps"][k] for src in runs}}
                         for k in range(len(vecs))]}
        for src in runs:
            if runs[src]["unlabelled_ports"]:
                res.setdefault("unlabelled_ports", {})[src] = runs[src]["unlabelled_ports"]
            if runs[src]["outside"]:
                res.setdefault("outside_model_range", {})[src] = runs[src]["outside"]
        if source == "both":
            mism = [{"step": k, "port": p, "schematic": runs["schematic"]["steps"][k][p],
                     "layout": runs["layout"]["steps"][k][p]}
                    for k in range(len(vecs)) for p in outs
                    if runs["schematic"]["steps"][k][p] != runs["layout"]["steps"][k][p]]
            res["layout_matches_schematic"] = not mism
            res["mismatches"] = mism[:100]
        if expected:
            bad_exp = []
            for src in runs:
                for k, exp in enumerate(expected[:len(vecs)]):
                    for p, want in exp.items():
                        got = runs[src]["steps"][k].get(p)
                        if got != want:
                            bad_exp.append({"step": k, "port": p, "source": src, "expected": want, "got": got})
            res["matches_expected"] = not bad_exp
            res["expected_mismatches"] = bad_exp[:100]
        self._record_check(design, f"logic_sim:{source}", {
            "n_steps": len(vecs), "layout_matches_schematic": res.get("layout_matches_schematic"),
            "n_mismatches": len(res.get("mismatches", [])), "matches_expected": res.get("matches_expected"),
            "n_expected_mismatches": len(res.get("expected_mismatches", []))})
        return res

    # -------------------------------------------- layout against a Verilog file
    def verify_against_verilog(self, design: str, verilog_path: str | None = None, verilog_version: int | None = None,
                               top: str | None = None, clock: str | None = None, reset: str | None = None,
                               reset_active: int = 1, max_cycles: int = 20, spice_vectors: int = 24, seed: int = 1,
                               timeout_s: float = 300) -> dict:
        """Does the layout do what the Verilog says? See tools.verify_against_verilog."""
        import random
        from . import equivalence
        from .synth import SynthError
        if design not in self.list_designs()["designs"]:
            raise ApiError(f"no design '{design}'")
        # the reference
        if verilog_path:
            try:
                gold = Path(verilog_path).expanduser().read_text(encoding="utf-8", errors="replace")
            except OSError as e:
                raise ApiError(f"cannot read {verilog_path}: {e}") from e
            ref = {"from": "file", "path": str(verilog_path)}
            kept = {}
        else:
            kept = self.verilog_get(design, verilog_version) if verilog_version else self.verilog_get(design)
            if not kept.get("source"):
                raise ApiError(f"design '{design}' has no Verilog kept with it: give verilog_path")
            gold = kept["source"]
            ref = {"from": "the design's Verilog", "version": kept.get("version")}
        m = re.search(r"\bmodule\s+([A-Za-z_]\w*)", gold)
        top = top or kept.get("top") or (m.group(1) if m else None)
        if not top:
            raise ApiError("no module found in the Verilog")
        ref["top"] = top
        if not self.has_schematic(design):
            raise ApiError(f"design '{design}' has no schematic yet")
        sch = self.sch(design)
        work = self._dir(design) / "verify"
        work.mkdir(exist_ok=True)
        try:
            ports = equivalence.gold_ports(gold, top, work / "ports", timeout_s)
        except SynthError as e:
            raise ApiError(str(e)) from e
        # clock and reset: as given, else the usual names
        assumed = []
        if clock is None:
            clock = next((c for c in ("clk", "clock") if ports.get(c) == "input"), None)
            if clock:
                assumed.append(f"clock {clock}")
        if reset is None:
            for name, active in (("rst", 1), ("reset", 1), ("rst_n", 0), ("reset_n", 0), ("rstn", 0)):
                if ports.get(name) == "input":
                    reset, reset_active = name, active
                    assumed.append(f"reset {name} (active when {active})")
                    break
        for name, what in ((clock, "clock"), (reset, "reset")):
            if name and ports.get(name) != "input":
                raise ApiError(f"{what} {name!r} is not an input of {top}; inputs: "
                               + ", ".join(p for p, d in ports.items() if d == "input"))
        settings = {"clock": clock, "reset": reset, "reset_active": int(reset_active) if reset else None,
                    "max_cycles": int(max_cycles), "spice_vectors": int(spice_vectors), "seed": int(seed),
                    "assumed": assumed}
        out = {"design": design, "reference": ref, "settings": settings}
        # 1. the ports
        theirs = {p: d["direction"] for p, d in sch.ports.items()}
        port_problems = sorted(f"{p}: {ports.get(p, 'missing')} in the Verilog, {theirs.get(p, 'missing')} in the schematic"
                               for p in set(ports) | set(theirs) if ports.get(p) != theirs.get(p))
        out["ports"] = {"match": not port_problems, "problems": port_problems[:40]}
        # 2. the proof (Yosys): schematic against the Verilog
        cells_only = sch.summary().get("n_primitive_devices", 0) == 0
        if port_problems:
            out["proof"] = {"verdict": "not proven", "how": "the ports differ"}
        elif self.pdk.liberty is None or not cells_only:
            out["proof"] = {"verdict": "not proven", "how": "a proof needs a schematic of library cells only and the "
                            "kit's Liberty file (their logic); this one has " +
                            ("hand-placed devices" if not cells_only else "no Liberty file")}
        else:
            try:
                out["proof"] = equivalence.prove(gold, sch.to_verilog(), self.pdk.liberty, top, clock=clock,
                                                 reset=reset, reset_active=int(reset_active), max_steps=int(max_cycles),
                                                 timeout_s=timeout_s, work=work / "proof", gate_top=sch.name)
            except SynthError as e:
                out["proof"] = {"verdict": "not proven", "how": str(e)[:500]}
            out["proof"]["files"] = str(work / "proof")
        # 3. LVS: layout against the schematic
        lay = self.lay(design)
        lvs = self.lvs_summary(design) if lay.objects else None
        out["lvs"] = {"match": bool(lvs and lvs.get("match")), "level": (lvs or {}).get("level"),
                      "note": None if lvs else "no layout yet"}
        # 4. second opinion: the layout in SPICE on test vectors, expected values from the Verilog
        out["spice"] = {"run": False}
        if int(spice_vectors) > 0 and lay.objects and not port_problems:
            ins = [p for p, d in ports.items() if d == "input" and p != clock]
            outs = [p for p, d in ports.items() if d == "output"]
            rng = random.Random(int(seed))
            exhaustive = not clock and 2 ** len(ins) <= int(spice_vectors)
            if exhaustive:
                vectors = [{p: (k >> i) & 1 for i, p in enumerate(ins)} for k in range(2 ** len(ins))]
            else:
                vectors = [{p: rng.randint(0, 1) for p in ins} for _ in range(int(spice_vectors))]
            if reset:
                for k, v in enumerate(vectors):
                    v[reset] = int(reset_active) if k == 0 else 1 - int(reset_active)
            try:
                expected = equivalence.expected_outputs(gold, top, vectors, outs, clock, work / "spice", timeout_s)
                r = self.simulate_logic(design, "layout", vectors, clock=clock, outputs=outs, expected=expected)
                out["spice"] = {"run": True, "steps": len(vectors), "how": "every input combination" if exhaustive else
                                f"{len(vectors)} random steps (seed {seed})" + (" after a reset step" if reset else ""),
                                "matches": bool(r.get("matches_expected")),
                                "mismatches": r.get("expected_mismatches", [])[:10]}
            except (ApiError, SynthError) as e:
                out["spice"] = {"run": False, "error": str(e)[:500]}
        elif int(spice_vectors) > 0:
            out["spice"]["note"] = "no layout yet" if not lay.objects else "the ports differ"
        # the verdict
        proof, spice = out["proof"]["verdict"], out["spice"]
        if proof == "different" or port_problems or (lvs and not out["lvs"]["match"]) or \
                (spice.get("run") and not spice["matches"]):
            matches, verdict = False, "does not match the Verilog"
        elif proof in ("proven", "bounded") and out["lvs"]["match"]:
            matches = True if proof == "proven" else None
            verdict = ("matches the Verilog: proven" if proof == "proven" else
                       f"matches the Verilog for {max_cycles} clock cycles after reset; not proven beyond")
        else:
            matches, verdict = None, "not decided"
        out.update(matches=matches, verdict=verdict)
        why = []
        why.append(f"ports: {'the same' if not port_problems else 'differ: ' + '; '.join(port_problems[:3])}")
        why.append(f"schematic against the Verilog (Yosys proof): {proof}: {out['proof']['how']}")
        why.append("layout against the schematic (LVS): " + ("no layout yet" if not lvs else
                                                           "match" if out["lvs"]["match"] else "does not match"))
        why.append("layout in SPICE against the Verilog's values: " + (
            ("matches" if spice["matches"] else f"differs ({len(spice['mismatches'])}+ values)") + f" on {spice['how']}"
            if spice.get("run") else spice.get("error") or spice.get("note") or "not run"))
        out["text"] = f"{design}: the layout {verdict}\n" + "\n".join("  " + w for w in why) + \
            (f"\n  (assumed: {', '.join(assumed)})" if assumed else "")
        self._record_check(design, "verilog_check", {"verdict": verdict, "matches": matches, "proof": proof,
                                                     "lvs": out["lvs"]["match"], "spice": spice.get("matches"),
                                                     "reference": ref})
        return out

    # -------------------------------------------------------- constraints
    def constraint_add(self, design: str, kind: str, bbox: list[float] | None = None, layers="all",
                       mode: str = "notify", note: str = "", x_range: list[float] | None = None,
                       y_range: list[float] | None = None) -> dict:
        l = self.lay(design, create=True)
        if bbox is None:
            if not (x_range and y_range):
                raise ApiError("give bbox=[x1,y1,x2,y2] or x_range=[x1,x2] and y_range=[y1,y2]")
            bbox = [x_range[0], y_range[0], x_range[1], y_range[1]]
        try:
            res = l.add_constraint(kind, bbox, layers, mode, note, by=self.role)
        except LayoutError as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return res

    def constraint_list(self, design: str) -> dict:
        l = self.lay(design)
        return {"frozen": l.constraints_frozen,
                "constraints": [{k: v for k, v in c.items() if k != "snapshot"} for c in l.constraints],
                "violations": l.constraint_violations(),
                "legend": {"keepout": "no geometry on the listed layers may overlap the region (touching its edge is allowed)",
                           "keepin": "geometry on the listed layers must stay inside the region; several keep-in regions "
                                     "together make one allowed area (auto_place and auto_route keep to it)",
                           "locked": "geometry on the listed layers inside the region must stay exactly as it was",
                           "mode notify": "an offending edit is accepted but listed under violations (here and in "
                                          "run_drc); the design is not done while any remains",
                           "mode enforce": "an offending edit is rejected with an error",
                           "frozen": "true = constraints cannot be added or removed through the tools",
                           "by owner": "set by a person, a task or the harness; agents cannot remove it",
                           "by agent": "added through the tools; can be removed again through them"}}

    def constraint_remove(self, design: str, id: str) -> dict:
        l = self.lay(design)
        c = next((c for c in l.constraints if c["id"] == id), None)
        if c is not None and self.role == "agent" and c.get("by", "owner") != "agent":
            raise ApiError(f"constraint {id} belongs to the owner (made in the web UI, by a task or by the "
                           "harness); agents can only remove constraints they added themselves")
        try:
            l.remove_constraint(id)
        except LayoutError as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return {"removed": id}

    # ------------------------------------------------------------- output
    def export_gds(self, design: str, path: str | None = None) -> dict:
        return self.export_layout(design, "gds", path)

    def export_layout(self, design: str, fmt: str = "gds", path: str | None = None,
                      cell_lib: str = "") -> dict:
        """fmt = gds | oasis (stream files, also read by Virtuoso's Stream In)
        | skill (script that rebuilds the layout as a native Virtuoso cellview)."""
        from . import interop
        ext = {"gds": ".gds", "oasis": ".oas", "skill": ".il"}.get(fmt)
        if ext is None:
            raise ApiError("fmt must be gds | oasis | skill")
        out = Path(path) if path else self._dir(design) / f"{design}{ext}"
        l = self.lay(design)
        if l.bbox() is None and not l.objects:
            raise ApiError("layout is empty")
        if fmt == "skill":
            interop.export_skill(l, out, cell_lib or self.pdk.cfg.get("virtuoso", {}).get("cell_library", ""))
        else:
            interop.export_stream(l, out)
        return {"path": str(out), "bytes": out.stat().st_size, "format": fmt}

    def layout_import(self, design: str, path: str, top: str | None = None, merge: bool = False,
                      match_names: bool = True) -> dict:
        """Read a GDSII/OASIS file (e.g. Virtuoso Stream Out) into the layout of `design`."""
        from . import interop
        l = self.lay(design, create=True)
        try:
            res = interop.import_stream(l, path, top, merge)
            if match_names and self.has_schematic(design):
                names = {o["name"] for o in l.instances()}
                if not set(self.sch(design).instances) <= names:
                    res["instance_name_matching"] = interop.match_instance_names(l, self.sch(design))
        except LayoutError as e:
            raise ApiError(str(e)) from e
        self._save(design)
        return res

    def render(self, design: str, bbox: list[float] | None = None, layers: list[str] | None = None,
               width: int = 1200, show_drc: bool = False, path: str | None = None) -> str:
        l = self.lay(design)
        if l.bbox() is None:
            raise ApiError("layout is empty")
        markers = None
        if show_drc:
            d = _drc.run_drc(l, limit=2000)
            markers = d["violations"] + d["constraint_violations"]
        out = Path(path) if path else self._dir(design) / f"{design}.png"
        self.last_view = {}
        return render_png(l, str(out), bbox, layers, width, drc_markers=markers, info=self.last_view)


def _text_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _via_layers(pdk: Pdk, o: dict) -> set[str]:
    if o.get("viadef") in pdk.fixed_vias():
        return {lay for lay, _, _ in pdk.custom_via_shapes(o["viadef"]) or []}
    vd = pdk.tech.via_defs.get(o.get("viadef", ""))
    return {vd.layer1, vd.layer2, vd.cut_layer} if vd else set()


def _bbox_of(c: dict) -> list[float]:
    if "bbox" in c:
        return list(c["bbox"])
    if "x" in c and "y" in c:
        return [c["x"][0], c["y"][0], c["x"][1], c["y"][1]]
    if "x_range" in c and "y_range" in c:
        return [c["x_range"][0], c["y_range"][0], c["x_range"][1], c["y_range"][1]]
    raise ApiError(f"constraint needs bbox or x/y ranges: {c}")


def load_constraint_file(path: str | Path) -> list[dict]:
    data = json.loads(Path(path).read_text())
    return data["constraints"] if isinstance(data, dict) else data


__all__ = ["Session", "ApiError", "ORIENTS", "load_constraint_file"]
