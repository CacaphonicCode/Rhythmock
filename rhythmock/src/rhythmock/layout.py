"""Layout cellview: an editable object list that is compiled to a klayout
Layout for geometry operations (DRC, LVS, GDS export, rendering).

All public coordinates are microns.  Objects are plain dicts so that the
whole cellview serialises to JSON.

Object types
------------
inst     {name, master, x, y, orient}         a cell of the kit
         {..., pcell: {cell, params, shape}}  a parametric cell: the kit's program makes its
                                              shapes from the parameters (pcells.py); they are
                                              not stored and only the parameters can change
rect     {layer, purpose, bbox:[x1,y1,x2,y2], net}
polygon  {layer, purpose, points:[[x,y],...], net}
path     {layer, purpose, points:[[x,y],...], width, net}   (square ends extended by width/2)
via      {viadef, x, y, rows, cols, net, enc1:[ex,ey], enc2:[ex,ey]}
label    {layer, x, y, text}             (top-level pin / net label)

Region constraints (user obstacles)
-----------------------------------
keepout  no geometry on the listed layers may overlap the region
keepin   geometry on the listed layers must stay inside the region; several keep-in
         regions together make one allowed area (a shape built from rectangles)
locked   geometry on the listed layers inside the region must not change
"""
from __future__ import annotations

import json
import math
from pathlib import Path

import klayout.db as kdb

from .designfiles import verifying
from .pdk import Pdk

ORIENTS = {
    "R0": (0, False), "R90": (1, False), "R180": (2, False), "R270": (3, False),
    "MX": (0, True), "MXR90": (1, True), "MY": (2, True), "MYR90": (3, True),
}

# what can be changed on an object of each type
_ANY = {"net", "by"}
FIELDS = {
    "inst": _ANY | {"name", "master", "x", "y", "orient", "params"},
    "rect": _ANY | {"layer", "purpose", "bbox"},
    "polygon": _ANY | {"layer", "purpose", "points"},
    "path": _ANY | {"layer", "purpose", "points", "width"},
    "via": _ANY | {"viadef", "x", "y", "rows", "cols", "enc1", "enc2", "orient"},
    "label": _ANY | {"layer", "purpose", "x", "y", "text"},
}


class LayoutError(Exception):
    pass


class _Objects(dict):
    """A layout's objects by id, which also keeps

    * the ids of its placed cells, in order. Placed cells are looked up for every edit
      (celldevices.guard, unique instance names); finding them by going through all
      objects made adding N shapes take N * N steps;
    * what changed since the layout was last written (`changes`: id -> the object as it
      was then, None for an id that did not exist), so that a large layout's file
      gets only those (designfiles.py) and an undo step stores only them (history.py).

    * how many objects of each type there are (`type_counts`);
    * for whoever asked (`watch()`): a set that collects the ids changed since that
      watcher last emptied it, so that the geometry kept up to date per edit (the
      layout's live build and area index) changes only those.

    All of it follows every change made through the dictionary, whoever makes it. An
    object is never changed in place: a change puts a new dict under its id."""

    def __init__(self, *args, **kw):
        super().__init__()
        self.inst_ids: dict[str, None] = {}
        self.changes: dict[str, dict | None] = {}
        self.type_counts: dict[str, int] = {}
        self._watchers: list[set] = []
        self.update(*args, **kw)

    def watch(self) -> set:
        s: set = set()
        self._watchers.append(s)
        return s

    def unwatch(self, s: set):
        self._watchers = [w for w in self._watchers if w is not s]

    def _note(self, k):
        if k not in self.changes:
            self.changes[k] = super().get(k)
        for w in self._watchers:
            w.add(k)
        old = super().get(k)
        if old is not None:
            t = old.get("type")
            self.type_counts[t] -= 1
            if not self.type_counts[t]:
                del self.type_counts[t]

    def take_changes(self) -> dict:
        ch, self.changes = self.changes, {}
        return ch

    def __setitem__(self, k, v):
        self._note(k)
        super().__setitem__(k, v)
        self.type_counts[v.get("type")] = self.type_counts.get(v.get("type"), 0) + 1
        if v.get("type") == "inst":
            self.inst_ids[k] = None
        else:
            self.inst_ids.pop(k, None)

    def __delitem__(self, k):
        self._note(k)
        super().__delitem__(k)
        self.inst_ids.pop(k, None)

    def pop(self, k, *default):
        if k in self:
            self._note(k)
        self.inst_ids.pop(k, None)
        return super().pop(k, *default)

    def popitem(self):
        k = next(reversed(self))
        return k, self.pop(k)

    def clear(self):
        for k in list(self):
            del self[k]

    def update(self, *args, **kw):
        for k, v in dict(*args, **kw).items():
            self[k] = v

    def setdefault(self, k, default=None):
        if k not in self:
            self[k] = default
        return self[k]

    def __ior__(self, other):
        self.update(other)
        return self


class Layout:
    def __init__(self, pdk: Pdk, name: str = "top"):
        self.pdk = pdk
        self.name = name
        self.objects = {}
        self.constraints: list[dict] = []
        self._next = 1
        self._rev = 0
        self._cache: dict = {}
        self.constraints_frozen = False     # set by the harness to stop agents editing constraints
        # what the files hold, when this layout was read from them or written (api.Session):
        # their stamp and the meta part (designfiles.py). None: never read or written.
        self._disk_stamp = None
        self._meta_saved: dict | None = None
        self._journal_off = 0
        self._live: dict | None = None      # the geometry, kept up to date per edit (build)
        self._grid: dict | None = None      # outlines and an area index of the objects (ids_in)

    @property
    def objects(self) -> _Objects:
        return self._objects

    @objects.setter
    def objects(self, value: dict):
        self._objects = value if isinstance(value, _Objects) else _Objects(value)

    # ------------------------------------------------------------ helpers
    def _d(self, v: float) -> int:
        return int(round(float(v) / self.pdk.dbu))

    def _u(self, v: int) -> float:
        return round(v * self.pdk.dbu, 6)

    def _changed(self):
        """Every edit through the layout's own methods: cached results are recomputed;
        the geometry kept up to date per edit takes only the changed objects."""
        self._rev += 1
        self._cache.clear()

    def _touch(self):
        """Something changed that the layout was not told about (an object changed in
        place, e.g. by a test or an edited file): everything derived is made again."""
        self._changed()
        states = [self._live, self._grid, self.__dict__.pop("_offgrid", None),
                  *self.__dict__.pop("_deck_state", {}).values()]       # (drc.py, deck.py)
        for d in states:
            if d is not None and d.get("dirty") is not None:
                self.objects.unwatch(d["dirty"])
        self._live = self._grid = None

    # Undo/redo is the design's history on disk (history.py, Session._save). These two only let
    # one call roll back its own half-done work, e.g. a batch of shapes where one is invalid.
    def checkpoint(self) -> str:
        return json.dumps({"o": self.objects, "n": self._next})

    def restore(self, cp: str):
        """Back to a checkpoint, changing only what differs (so `objects.changes` stays right)."""
        s = json.loads(cp)
        want = s["o"]
        for i in [i for i in self.objects if i not in want]:
            del self.objects[i]
        for i, o in want.items():
            if self.objects.get(i) != o:
                self.objects[i] = o
        self._next = s["n"]
        self._changed()

    def trans(self, inst: dict) -> kdb.Trans:
        rot, mir = ORIENTS[inst.get("orient", "R0")]
        return kdb.Trans(rot, mir, self._d(inst["x"]), self._d(inst["y"]))

    # ----------------------------------------------------- object geometry
    def object_polygons(self, o: dict) -> list[tuple[str, str, kdb.Polygon]]:
        """(layer, purpose, polygon in dbu) for a drawn (non-instance) object."""
        t = o["type"]
        d = self._d
        pur = o.get("purpose", "drawing")
        if t == "rect":
            x1, y1, x2, y2 = o["bbox"]
            return [(o["layer"], pur, kdb.Polygon(kdb.Box(d(x1), d(y1), d(x2), d(y2))))]
        if t == "polygon":
            return [(o["layer"], pur, kdb.Polygon([kdb.Point(d(x), d(y)) for x, y in o["points"]]))]
        if t == "path":
            w = d(o["width"])
            p = kdb.Path([kdb.Point(d(x), d(y)) for x, y in o["points"]], w, w // 2, w // 2)
            return [(o["layer"], pur, p.polygon())]
        if t == "via" and o["viadef"] not in self.pdk.tech.via_defs:
            # custom via: fixed geometry taken from the PDK, placed at (x, y)
            rot, mir = ORIENTS[o.get("orient", "R0")]
            tr = kdb.Trans(rot, mir, d(o["x"]), d(o["y"]))
            return [(lay, purp, poly.transformed(tr)) for lay, purp, poly in self.pdk.custom_via_shapes(o["viadef"])]
        if t == "via":
            vd = self.pdk.tech.via_defs[o["viadef"]]
            rows, cols = int(o.get("rows", 1)), int(o.get("cols", 1))
            cw, ch = d(vd.cut_w), d(vd.cut_h)
            px, py = cw + d(vd.cut_space[0]), ch + d(vd.cut_space[1])
            tw, th = (cols - 1) * px + cw, (rows - 1) * py + ch
            x0, y0 = d(o["x"]) - tw // 2, d(o["y"]) - th // 2
            out = []
            for r in range(rows):
                for c in range(cols):
                    bx, by = x0 + c * px, y0 + r * py
                    out.append((vd.cut_layer, "drawing", kdb.Polygon(kdb.Box(bx, by, bx + cw, by + ch))))
            box = kdb.Box(x0, y0, x0 + tw, y0 + th)
            e1 = o.get("enc1") or vd.enc1
            e2 = o.get("enc2") or vd.enc2
            b1 = box.enlarged(d(e1[0]), d(e1[1]))
            out.append((vd.layer1, "drawing", kdb.Polygon(b1)))
            out.append((vd.layer2, "drawing", kdb.Polygon(box.enlarged(d(e2[0]), d(e2[1])))))
            for lay, enc in vd.implants:
                b = b1.enlarged(d(enc[0]), d(enc[1]))
                if not b.empty():
                    out.append((lay, "drawing", kdb.Polygon(b)))
            return out
        return []

    def object_regions(self, o: dict) -> dict[str, kdb.Region]:
        """Mask geometry of any object by layer (instances: full cell geometry)."""
        out: dict[str, kdb.Region] = {}
        if o["type"] == "inst":
            lib = self.pdk.lib_layout
            cell = lib.cell(o["master"])
            if cell is None:
                return out
            tr = self.trans(o)
            for li in lib.layer_indexes():
                info = lib.get_info(li)
                lpp = self.pdk.gds_to_lpp.get((info.layer, info.datatype))
                if lpp and lpp[1] in self.pdk.geometry_purposes:
                    r = kdb.Region(cell.begin_shapes_rec(li))
                    if not r.is_empty():
                        out.setdefault(lpp[0], kdb.Region()).insert(r.transformed(tr))
        else:
            for lay, pur, poly in self.object_polygons(o):
                if pur in self.pdk.geometry_purposes:
                    out.setdefault(lay, kdb.Region()).insert(poly)
        return out

    def object_bbox(self, o: dict) -> list[float] | None:
        if o["type"] == "label":
            return [o["x"], o["y"], o["x"], o["y"]]
        if o["type"] == "rect":                         # the same numbers as through its polygon
            x1, y1, x2, y2 = (self._d(v) for v in o["bbox"])
            return [self._u(min(x1, x2)), self._u(min(y1, y2)), self._u(max(x1, x2)), self._u(max(y1, y2))]
        if o["type"] == "inst":
            m = self.pdk.lef.macros.get(o["master"])
            if m:
                b = kdb.Box(0, 0, self._d(m.width), self._d(m.height)).transformed(self.trans(o))
            else:
                b = self.pdk.lib_layout.cell(o["master"]).bbox().transformed(self.trans(o))
        else:
            b = kdb.Box()
            for _, _, p in self.object_polygons(o):
                b += p.bbox()
        return [self._u(b.left), self._u(b.bottom), self._u(b.right), self._u(b.top)]

    # ---------------------------------------------------------- validation
    def _validate(self, o: dict):
        t = o.get("type")
        layers = self.pdk.layer_names()
        if t == "inst":
            self._resolve_pcell(o)
            if not self.pdk.has_cell(o["master"]):
                raise LayoutError(f"unknown library cell '{o['master']}'")
            if o.get("orient", "R0") not in ORIENTS:
                raise LayoutError(f"orient must be one of {list(ORIENTS)}")
            for other in self.instances():
                if other["name"] == o["name"] and other.get("id") != o.get("id"):
                    raise LayoutError(f"instance name '{o['name']}' already placed (id {other['id']})")
        elif t in ("rect", "polygon", "path", "label"):
            if o["layer"] not in layers:
                raise LayoutError(f"unknown layer '{o['layer']}'. Drawable layers: {layers}")
            if t == "rect":
                x1, y1, x2, y2 = o["bbox"]
                o["bbox"] = [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]
                if o["bbox"][0] == o["bbox"][2] or o["bbox"][1] == o["bbox"][3]:
                    raise LayoutError("rect has zero area")
            if t == "polygon" and len(o["points"]) < 3:
                raise LayoutError("polygon needs >= 3 points")
            if t == "path" and (len(o["points"]) < 2 or o["width"] <= 0):
                raise LayoutError("path needs >= 2 points and width > 0")
        elif t == "via":
            tech = self.pdk.tech
            fixed = self.pdk.fixed_vias()
            if o["viadef"] in fixed:
                if not fixed[o["viadef"]]["placeable"]:
                    c = tech.custom_via_defs[o["viadef"]]
                    raise LayoutError(
                        f"custom via '{o['viadef']}' is defined by the Virtuoso cellview "
                        f"{c['lib']}/{c['cell']}/{c['view']}, whose shapes are not in the tech file. "
                        f"Stream that cell out of Virtuoso and add the GDS to [files].gds, or describe it "
                        f"under [custom_vias.{o['viadef']}] in pdk.toml")
                if o.get("orient", "R0") not in ORIENTS:
                    raise LayoutError(f"orient must be one of {list(ORIENTS)}")
                for k in ("rows", "cols", "enc1", "enc2"):
                    if o.get(k) not in (None, 1):
                        raise LayoutError(f"'{k}' does not apply to fixed-geometry via '{o['viadef']}'")
            elif o["viadef"] not in tech.via_defs:
                raise LayoutError(f"unknown viaDef '{o['viadef']}'. Standard: {sorted(tech.via_defs)}; "
                                  f"fixed geometry: {sorted(fixed)}")
        else:
            raise LayoutError(f"unknown object type '{t}'")

    def _resolve_pcell(self, o: dict):
        """Make a parametric cell's shapes from its parameters. An instance becomes one when its
        master is the name of a parametric cell (with `params`), or it already is one."""
        from . import pcells
        given = o.pop("params", None)
        pc = o.get("pcell")
        if pc is None:
            if self.pdk.has_cell(o["master"]):
                if "$" in o["master"] and any(v["name"] == o["master"] for v in pcells.variants(self.pdk)):
                    raise LayoutError(f"'{o['master']}' is a parametric cell with its parameters already filled in: "
                                      f"place '{o['master'].split('$')[0]}' with params instead")
                if given is not None:
                    raise LayoutError(f"'{o['master']}' is a fixed library cell: it has no parameters")
                return
            P = pcells.of(self.pdk)
            try:
                known = P is not None and P.has(o["master"])
            except pcells.PcellError as e:
                raise LayoutError(str(e)) from None
            if not known:
                if given is not None:
                    raise LayoutError(f"'{o['master']}' is not a parametric cell of this kit")
                return
            pc = {"cell": o["master"], "params": {}}
        params = {**pc["params"], **(given or {})}
        try:
            v = pcells.require(self.pdk).variant(pc["cell"], params)
        except pcells.PcellError as e:
            raise LayoutError(str(e)) from None
        o["master"] = v["name"]
        o["pcell"] = {"cell": v["cell"], "params": dict(v["params"]), "shape": v["shape"]}
        if given is None and pc.get("shape_when_placed"):
            o["pcell"]["shape_when_placed"] = pc["shape_when_placed"]

    # --------------------------------------------------- constraint checks
    def keepin_area(self) -> dict[str, "kdb.Region"]:
        """Per layer, the area the keep-in regions allow (all of them together). A layer no
        keep-in region names is free: it is not in the result."""
        out: dict[str, kdb.Region] = {}
        for c in self.constraints:
            if c["kind"] != "keepin":
                continue
            names = self.pdk.layer_names() if c["layers"] == "all" else c["layers"]
            for n in names:
                out.setdefault(n, kdb.Region()).insert(kdb.Box(*[self._d(v) for v in c["bbox"]]))
        return {n: r.merged() for n, r in out.items()}

    def _keepin_ids(self, layer: str) -> str:
        return ",".join(c["id"] for c in self.constraints
                        if c["kind"] == "keepin" and (c["layers"] == "all" or layer in c["layers"]))

    def _constraint_hits(self, o: dict, kinds: tuple[str, ...]) -> list[dict]:
        cons = [c for c in self.constraints if c["kind"] in kinds and c["kind"] != "keepin"]
        keepin = self.keepin_area() if "keepin" in kinds else {}
        if (not cons and not keepin) or o["type"] == "label":
            return []
        regs = self.object_regions(o)
        hits = []
        for lay, r in regs.items():
            if lay in keepin and not (r - keepin[lay]).is_empty():
                mode = "enforce" if any(c["kind"] == "keepin" and c.get("mode") == "enforce" and
                                        (c["layers"] == "all" or lay in c["layers"]) for c in self.constraints) \
                    else "notify"
                hits.append({"constraint": self._keepin_ids(lay), "kind": "keepin", "layer": lay,
                             "mode": mode, "note": "outside the keep-in area"})
        for c in cons:
            box = kdb.Region(kdb.Box(*[self._d(v) for v in c["bbox"]]))
            for lay, r in regs.items():
                if (c["layers"] == "all" or lay in c["layers"]) and not (r & box).is_empty():
                    hits.append({"constraint": c["id"], "kind": c["kind"], "layer": lay,
                                 "mode": c.get("mode", "notify"), "note": c.get("note", "")})
        return hits

    def _guard(self, objs: list[dict]) -> list[dict]:
        """Raise on locked-region / enforced keep-out hits; return notify-mode warnings."""
        warnings = []
        for o in objs:
            for h in self._constraint_hits(o, ("locked", "keepout", "keepin")):
                if h["kind"] == "locked":
                    raise LayoutError(f"edit rejected: touches locked region {h['constraint']} on layer {h['layer']}")
                if h["mode"] == "enforce" and h["kind"] == "keepin":
                    raise LayoutError(f"edit rejected: leaves the keep-in area ({h['constraint']}) on layer {h['layer']}")
                if h["mode"] == "enforce":
                    raise LayoutError(f"edit rejected: enters keep-out region {h['constraint']} on layer {h['layer']}")
                warnings.append(h)
        return warnings

    # ------------------------------------------------------------- editing
    def _guard_devices(self, olds: list[dict], news: list[dict]):
        """Raise when the edit would change a device inside a placed cell (celldevices.py)."""
        from .celldevices import guard
        guard(self, olds, news)

    def add(self, obj: dict, _batch: bool = False, check_devices: bool = True) -> dict:
        o = dict(obj)
        prefix = {"inst": "I", "label": "L", "via": "V"}.get(o.get("type"), "S")
        o["id"] = f"{prefix}{self._next}"
        self._validate(o)
        warnings = self._guard([o])
        if check_devices:
            self._guard_devices([], [o])
        self._next += 1
        self.objects[o["id"]] = o
        self._changed()
        res = {"id": o["id"], "bbox": self.object_bbox(o)}
        if warnings:
            res["constraint_warnings"] = warnings
        return res

    def add_many(self, objs: list[dict], check_devices: bool = True) -> list[dict]:
        """All or nothing: if one object is refused, none is added. check_devices=False (an
        import) takes a layout that changes devices of placed cells; LVS reports it.
        Adding changes nothing else, so undoing a failed batch removes what it added (a
        copy of the whole layout to go back to cost as much as the layout is large)."""
        first, out = self._next, []
        try:
            for o in objs:
                out.append(self.add(o, _batch=True, check_devices=check_devices))
            return out
        except Exception:
            for r in out:
                del self.objects[r["id"]]
            self._next = first
            self._changed()
            raise

    def delete(self, ids: list[str]) -> int:
        objs = [self.objects[i] for i in ids if i in self.objects]
        missing = [i for i in ids if i not in self.objects]
        if missing:
            raise LayoutError(f"no such object id(s): {missing}")
        for o in objs:
            if any(h["kind"] == "locked" for h in self._constraint_hits(o, ("locked",))):
                raise LayoutError(f"edit rejected: object {o['id']} lies in a locked region")
        for o in objs:
            del self.objects[o["id"]]
        self._changed()
        return len(objs)

    def modify(self, oid: str, **changes) -> dict:
        if oid not in self.objects:
            raise LayoutError(f"no such object id: {oid}")
        old = self.objects[oid]
        unknown = sorted(set(changes) - FIELDS[old["type"]])
        if unknown:
            raise LayoutError(f"{', '.join(unknown)} cannot be changed on {oid}, which is of type {old['type']}; "
                              f"it has: {', '.join(sorted(FIELDS[old['type']]))}")
        new = {**old, **{k: v for k, v in changes.items() if v is not None}}
        if old.get("pcell") and changes.get("master") not in (None, old["master"], old["pcell"]["cell"]):
            raise LayoutError(f"{oid} is the parametric cell {old['pcell']['cell']}; delete it and place another")
        if old.get("pcell"):
            new["master"] = old["master"]
        elif changes.get("params") is not None:
            raise LayoutError(f"{oid} ({old.get('master', old['type'])}) is not a parametric cell: it has no parameters")
        self._validate(new)
        if any(h["kind"] == "locked" for h in self._constraint_hits(old, ("locked",))):
            raise LayoutError(f"edit rejected: object {oid} lies in a locked region")
        warnings = self._guard([new])
        self._guard_devices([old], [new])
        self.objects[oid] = new
        self._changed()
        res = {"id": oid, "bbox": self.object_bbox(new)}
        if warnings:
            res["constraint_warnings"] = warnings
        return res

    def move(self, ids: list[str], dx: float, dy: float) -> dict:
        """Shift objects by (dx, dy) microns, all or none. Objects in a locked region stay,
        and so does everything if one would land in a locked or enforced keep-out region."""
        missing = [i for i in ids if i not in self.objects]
        if missing:
            raise LayoutError(f"no such object id(s): {missing}")
        if not ids:
            raise LayoutError("no object ids given")
        olds = [self.objects[i] for i in dict.fromkeys(ids)]
        for o in olds:
            if any(h["kind"] == "locked" for h in self._constraint_hits(o, ("locked",))):
                raise LayoutError(f"edit rejected: object {o['id']} lies in a locked region")
        news = [_shifted(o, float(dx), float(dy)) for o in olds]
        for n in news:
            self._validate(n)
        warnings = self._guard(news)
        self._guard_devices(olds, news)
        for n in news:
            self.objects[n["id"]] = n
        self._changed()
        res = {"moved": [n["id"] for n in news], "dx": dx, "dy": dy,
               "bbox": {n["id"]: self.object_bbox(n) for n in news}}
        if warnings:
            res["constraint_warnings"] = warnings
        return res

    def flatten(self, ids: list[str]) -> dict:
        """Replace instances by their shapes, drawn and editable. A parametric or library cell
        is then no longer the kit's device. All or none."""
        missing = [i for i in ids if i not in self.objects]
        if missing:
            raise LayoutError(f"no such object id(s): {missing}")
        insts = [self.objects[i] for i in dict.fromkeys(ids)]
        bad = [o["id"] for o in insts if o["type"] != "inst"]
        if bad or not insts:
            raise LayoutError(f"only placed cells can be flattened; not: {bad}" if bad else "no object ids given")
        for o in insts:
            if self._constraint_hits(o, ("locked",)):
                raise LayoutError(f"edit rejected: object {o['id']} lies in a locked region")
        cp = self.checkpoint()
        out = {}
        try:
            for o in insts:
                lib, tr = self.pdk.lib_layout, self.trans(o)
                cell = lib.cell(o["master"])
                del self.objects[o["id"]]
                made = []
                for li in lib.layer_indexes():
                    info = lib.get_info(li)
                    lpp = self.pdk.gds_to_lpp.get((info.layer, info.datatype))
                    if not lpp:
                        continue
                    extra = {} if lpp[1] == "drawing" else {"purpose": lpp[1]}
                    for p in kdb.Region(cell.begin_shapes_rec(li)).merged().transformed(tr).each():
                        for q in ([p] if p.holes() == 0 else kdb.Region(p).decompose_trapezoids_to_region().each()):
                            if q.is_box():
                                b = q.bbox()
                                n = {"type": "rect", "layer": lpp[0], **extra,
                                     "bbox": [self._u(b.left), self._u(b.bottom), self._u(b.right), self._u(b.top)]}
                            else:
                                n = {"type": "polygon", "layer": lpp[0], **extra,
                                     "points": [[self._u(t.x), self._u(t.y)] for t in q.each_point_hull()]}
                            made.append(self.add(n, _batch=True, check_devices=False)["id"])
                out[o["name"]] = made
        except Exception:
            self.restore(cp)
            raise
        self._changed()
        return out

    def instance(self, name: str) -> dict | None:
        for o in self.instances():
            if o["name"] == name:
                return o
        return None

    def instances(self) -> list[dict]:
        objs = self.objects
        return [objs[i] for i in objs.inst_ids]

    # --------------------------------------------------------- constraints
    def add_constraint(self, kind: str, bbox: list[float], layers="all", mode: str = "notify",
                       note: str = "", by: str = "owner") -> dict:
        """by = owner (a person, a task or a --constraints file) | agent (made
        through the MCP tools). Agents cannot remove the owner's constraints."""
        if self.constraints_frozen:
            raise LayoutError("constraints are frozen for this session")
        if kind not in ("keepout", "keepin", "locked"):
            raise LayoutError("kind must be 'keepout', 'keepin' or 'locked'")
        if mode not in ("notify", "enforce"):
            raise LayoutError("mode must be 'notify' or 'enforce'")
        x1, y1, x2, y2 = bbox
        bbox = [min(x1, x2), min(y1, y2), max(x1, x2), max(y1, y2)]
        if layers != "all":
            layers = [layers] if isinstance(layers, str) else list(layers)
            if layers in (["all"], ["*"]):
                layers = "all"
            else:
                bad = [l for l in layers if l not in self.pdk.layer_names()]
                if bad:
                    raise LayoutError(f"unknown layer(s) {bad}")
        if by not in ("owner", "agent"):
            raise LayoutError("by must be 'owner' or 'agent'")
        c = {"id": f"C{len(self.constraints) + 1}", "kind": kind, "bbox": bbox, "layers": layers,
             "mode": mode, "note": note, "by": by}
        while any(x["id"] == c["id"] for x in self.constraints):
            c["id"] += "_"
        if kind == "locked":
            # snapshot of the geometry that must stay unchanged
            box = kdb.Region(kdb.Box(*[self._d(v) for v in bbox]))
            snap = {}
            for lay, reg in self.regions().items():
                if layers == "all" or lay in layers:
                    snap[lay] = _region_to_pts(reg & box)
            c["snapshot"] = snap
        self.constraints.append(c)
        self._cache.clear()
        return {k: v for k, v in c.items() if k != "snapshot"}

    def remove_constraint(self, cid: str):
        if self.constraints_frozen:
            raise LayoutError("constraints are frozen for this session")
        n = len(self.constraints)
        self.constraints = [c for c in self.constraints if c["id"] != cid]
        if len(self.constraints) == n:
            raise LayoutError(f"no such constraint: {cid}")
        self._cache.clear()

    def constraint_violations(self) -> list[dict]:
        out = []
        regs = self.regions()
        for lay, allowed in sorted(self.keepin_area().items()):
            for p in (regs.get(lay, kdb.Region()) - allowed).merged().each():
                b = p.bbox()
                ids = self._keepin_ids(lay)
                out.append({"rule": f"KEEPIN({ids})", "layers": [lay], "constraint": ids,
                            "note": "outside the keep-in area",
                            "bbox": [self._u(b.left), self._u(b.bottom), self._u(b.right), self._u(b.top)],
                            "area_um2": round(p.area() * self.pdk.dbu ** 2, 6)})
        for c in self.constraints:
            if c["kind"] == "keepin":
                continue
            box = kdb.Region(kdb.Box(*[self._d(v) for v in c["bbox"]]))
            lays = sorted(regs) if c["layers"] == "all" else c["layers"]
            for lay in lays:
                cur = regs.get(lay, kdb.Region()) & box
                if c["kind"] == "keepout":
                    bad = cur
                else:
                    bad = cur ^ _pts_to_region(c.get("snapshot", {}).get(lay, []))
                for p in bad.merged().each():
                    b = p.bbox()
                    out.append({"rule": f"{c['kind'].upper()}({c['id']})", "layers": [lay],
                                "constraint": c["id"], "note": c.get("note", ""),
                                "bbox": [self._u(b.left), self._u(b.bottom), self._u(b.right), self._u(b.top)],
                                "area_um2": round(p.area() * self.pdk.dbu ** 2, 6)})
        return out

    # ------------------------------------------------------- klayout build
    def build(self, only_instances: bool = False) -> tuple[kdb.Layout, kdb.Cell]:
        """The geometry in KLayout. The whole layout's is kept and brought up to date per
        edit (only the shapes of the objects that changed are replaced), so whoever asks
        for it must not change it: copy it (`dup()`) to add to it."""
        if only_instances:
            key = ("build", True)
            if key not in self._cache:
                lay = kdb.Layout()
                lay.dbu = self.pdk.dbu
                top = lay.create_cell(self.name)
                masters: dict[str, int] = {}
                for i in self.objects.inst_ids:
                    self._insert(lay, top, masters, self.objects[i])
                self._cache[key] = (lay, top)
            return self._cache[key]
        return self._live_build()

    def _insert(self, lay: kdb.Layout, top: kdb.Cell, masters: dict, o: dict):
        """Put one object's shapes (or its cell instance) into `top`; returns what to
        erase to take them out again: a Shape, an Instance, or a list of Shapes."""
        pdk = self.pdk
        t = o["type"]
        if t == "inst":
            m = masters.get(o["master"])
            if m is None:
                src = pdk.lib_layout.cell(o["master"])
                if src is None:
                    raise LayoutError(f"cell '{o['master']}' has no layout in the PDK GDS")
                c = lay.create_cell(o["master"])
                c.copy_tree(src)
                m = masters[o["master"]] = c.cell_index()
            return top.insert(kdb.CellInstArray(m, self.trans(o)))
        if t == "label":
            g = pdk.gds_of(o["layer"], "label" if (o["layer"], "label") in pdk.layermap else "drawing")
            return top.shapes(lay.layer(*g)).insert(kdb.Text(o["text"], self._d(o["x"]), self._d(o["y"])))
        shapes = masters.setdefault("", {})              # the shape container of each layer-purpose pair
        if t == "rect":                                   # a box: the same geometry as its polygon, less work
            key = (o["layer"], o.get("purpose", "drawing"))
            s = shapes.get(key)
            if s is None:
                s = shapes[key] = top.shapes(lay.layer(*pdk.gds_of(*key)))
            d = self._d
            x1, y1, x2, y2 = o["bbox"]
            return s.insert(kdb.Box(d(x1), d(y1), d(x2), d(y2)))
        made = []
        for l, pur, poly in self.object_polygons(o):
            s = shapes.get((l, pur))
            if s is None:
                s = shapes[(l, pur)] = top.shapes(lay.layer(*pdk.gds_of(l, pur)))
            made.append(s.insert(poly))
        return made[0] if len(made) == 1 else made

    @staticmethod
    def _erase(top: kdb.Cell, made):
        for x in (made if isinstance(made, list) else [made]):
            if isinstance(x, kdb.Instance):
                top.erase(x)
            else:
                x.shapes().erase(x)

    def _live_build(self) -> tuple[kdb.Layout, kdb.Cell]:
        live = self._live
        if live is None or live["objs"] is not self.objects:
            self._live = None
            lay = kdb.Layout(True)
            lay.dbu = self.pdk.dbu
            top = lay.create_cell(self.name)
            live = {"objs": self.objects, "lay": lay, "top": top, "masters": {}, "made": {}}
            for o in self.objects.values():
                live["made"][o["id"]] = self._insert(lay, top, live["masters"], o)
            live["dirty"] = self.objects.watch()
            self._live = live
        elif live["dirty"]:
            top = live["top"]
            ids = list(live["dirty"])
            live["dirty"].clear()
            try:
                for i in ids:
                    made = live["made"].pop(i, None)
                    if made is not None:
                        self._erase(top, made)
                    o = self.objects.get(i)
                    if o is not None:
                        live["made"][i] = self._insert(live["lay"], top, live["masters"], o)
            except Exception:
                self.objects.unwatch(live["dirty"])
                self._live = None
                raise
        if live["top"].name != self.name:
            live["lay"].rename_cell(live["top"].cell_index(), self.name)
        if verifying():
            self._verify_live(live)
        return live["lay"], live["top"]

    def _verify_live(self, live: dict):
        """(RHYTHMOCK_VERIFY_STORE) The geometry kept up to date equals one made afresh."""
        lay = kdb.Layout()
        lay.dbu = self.pdk.dbu
        top = lay.create_cell(self.name)
        masters: dict = {}
        for o in self.objects.values():
            self._insert(lay, top, masters, o)
        got, want = live["top"], top
        assert got.child_instances() == want.child_instances(), "live build: instances differ"
        infos = {(i.layer, i.datatype) for L in (lay, live["lay"]) for i in (L.get_info(x) for x in L.layer_indexes())}
        for ld in infos:
            a = kdb.Region(got.begin_shapes_rec(live["lay"].layer(*ld)))
            b = kdb.Region(want.begin_shapes_rec(lay.layer(*ld)))
            assert (a ^ b).is_empty(), f"live build: layer {ld} differs"
            ta = sorted((x.text.string, x.text.x, x.text.y) for x in got.shapes(live["lay"].layer(*ld)).each() if x.is_text())
            tb = sorted((x.text.string, x.text.x, x.text.y) for x in want.shapes(lay.layer(*ld)).each() if x.is_text())
            assert ta == tb, f"live build: labels on {ld} differ"

    # ------------------------------------------------ outlines and the area index
    GRID_UM = 2.0           # side of a cell of the area index
    GRID_BIG = 64           # an object over more cells than this is kept in a list of its own

    def _area_index(self) -> dict:
        g = self._grid
        if g is None or g["objs"] is not self.objects:
            g = {"objs": self.objects, "box": {}, "cells": {}, "big": set()}
            for i in self.objects:
                self._grid_add(g, i)
            g["dirty"] = self.objects.watch()
            self._grid = g
        elif g["dirty"]:
            ids = list(g["dirty"])
            g["dirty"].clear()
            for i in ids:
                self._grid_remove(g, i)
                if i in self.objects:
                    self._grid_add(g, i)
        return g

    def _cells_of(self, bb) -> tuple[int, int, int, int]:
        s = self.GRID_UM
        return math.floor(bb[0] / s), math.floor(bb[1] / s), math.floor(bb[2] / s), math.floor(bb[3] / s)

    def _grid_add(self, g: dict, i: str):
        bb = self.object_bbox(self.objects[i])
        g["box"][i] = bb
        x1, y1, x2, y2 = self._cells_of(bb)
        if (x2 - x1 + 1) * (y2 - y1 + 1) > self.GRID_BIG:
            g["big"].add(i)
            return
        cells = g["cells"]
        for cx in range(x1, x2 + 1):
            for cy in range(y1, y2 + 1):
                cells.setdefault((cx, cy), set()).add(i)

    def _grid_remove(self, g: dict, i: str):
        bb = g["box"].pop(i, None)
        if bb is None:
            return
        if i in g["big"]:
            g["big"].discard(i)
            return
        x1, y1, x2, y2 = self._cells_of(bb)
        cells = g["cells"]
        for cx in range(x1, x2 + 1):
            for cy in range(y1, y2 + 1):
                s = cells.get((cx, cy))
                if s is not None:
                    s.discard(i)
                    if not s:
                        del cells[(cx, cy)]

    def bbox_of(self, oid: str) -> list[float]:
        """An object's bounding box (as object_bbox), remembered until the object changes."""
        return self._area_index()["box"][oid]

    def ids_in(self, bbox: list[float]) -> list[str]:
        """Ids of the objects whose bounding box reaches into `bbox` (touching counts), in
        the order they were made."""
        g = self._area_index()
        x1, y1, x2, y2 = self._cells_of(bbox)
        if (x2 - x1 + 1) * (y2 - y1 + 1) > max(64, len(g["cells"])):
            cand = g["box"].keys()
        else:
            cand = set(g["big"])
            cells = g["cells"]
            for cx in range(x1, x2 + 1):
                for cy in range(y1, y2 + 1):
                    s = cells.get((cx, cy))
                    if s:
                        cand |= s
        box = g["box"]
        hit = [i for i in cand if not (box[i][2] < bbox[0] or box[i][0] > bbox[2] or box[i][3] < bbox[1]
                                       or box[i][1] > bbox[3])]
        if verifying():                                  # (RHYTHMOCK_VERIFY_STORE) the same as looking at all
            want = {i for i, o in self.objects.items() if not (lambda b: b[2] < bbox[0] or b[0] > bbox[2]
                    or b[3] < bbox[1] or b[1] > bbox[3])(self.object_bbox(o))}
            assert set(hit) == want, f"area index: {sorted(set(hit) ^ want)[:5]}"
            assert all(box[i] == self.object_bbox(self.objects[i]) for i in self.objects), "area index: stale outline"
        return sorted(hit, key=_made_order)

    def regions_lpp(self, only_instances: bool = False, top_only: bool = False) -> dict[tuple[str, str], kdb.Region]:
        """Merged geometry per (layer, purpose) for every mapped layer-purpose pair (flattened)."""
        key = ("regions_lpp", only_instances, top_only)
        if key in self._cache:
            return self._cache[key]
        lay, top = self.build(only_instances)
        out: dict[tuple[str, str], kdb.Region] = {}
        for li in lay.layer_indexes():
            info = lay.get_info(li)
            lpp = self.pdk.gds_to_lpp.get((info.layer, info.datatype))
            if not lpp:
                continue
            r = kdb.Region(top.shapes(li)) if top_only else kdb.Region(top.begin_shapes_rec(li))
            if not r.is_empty():
                if lpp in out:
                    out[lpp].insert(r)
                else:
                    out[lpp] = r                       # (no copy into an empty region first)
        out = {k: v.merged() for k, v in out.items()}
        self._cache[key] = out
        return out

    def regions(self, only_instances: bool = False, top_only: bool = False) -> dict[str, kdb.Region]:
        """Merged mask geometry per tech layer name (flattened; geometry purposes only)."""
        key = ("regions", only_instances, top_only)
        if key in self._cache:
            return self._cache[key]
        parts: dict[str, list[kdb.Region]] = {}
        for (layer, purpose), r in self.regions_lpp(only_instances, top_only).items():
            if purpose in self.pdk.geometry_purposes:
                parts.setdefault(layer, []).append(r)
        out: dict[str, kdb.Region] = {}
        for layer, rs in parts.items():
            if len(rs) == 1:
                out[layer] = rs[0].dup()               # merged already (regions_lpp); its own copy
            else:
                m = kdb.Region()
                for r in rs:
                    m.insert(r)
                out[layer] = m.merged()
        self._cache[key] = out
        return out

    def shape_counts(self, bbox: list[float] | None = None) -> dict[str, int]:
        """How many shapes are drawn on each layer: rectangles, polygons and paths as
        drawn (two that overlap count as two), those inside placed cells and vias
        included, all purposes of a layer together; labels are not counted. With
        `bbox` [x1, y1, x2, y2]: only the shapes whose bounding box reaches into it.
        Layers with none are left out."""
        key = ("shape_counts",)
        if bbox is None and key in self._cache:
            return self._cache[key]
        lay, top = self.build()
        out: dict[str, int] = {}
        for li in lay.layer_indexes():
            info = lay.get_info(li)
            lpp = self.pdk.gds_to_lpp.get((info.layer, info.datatype))
            if not lpp:
                continue
            shapes = top.begin_shapes_rec(li) if bbox is None else top.begin_shapes_rec_overlapping(li, kdb.DBox(*bbox))
            shapes.shape_flags = kdb.Shapes.SRegions            # boxes, polygons, paths
            n = kdb.Region(shapes).count()
            if n:
                out[lpp[0]] = out.get(lpp[0], 0) + n
        if bbox is None:
            self._cache[key] = out
        return out

    def region_of(self, layer: str, purpose: str | None = None) -> kdb.Region:
        """Geometry a rule refers to: one layer-purpose pair, or (purpose None) all geometry purposes."""
        if purpose is None:
            return self.regions().get(layer, kdb.Region())
        return self.regions_lpp().get((layer, purpose), kdb.Region())

    def bbox(self) -> list[float] | None:
        lay, top = self.build()
        b = top.bbox()
        if b.empty():
            return None
        return [self._u(b.left), self._u(b.bottom), self._u(b.right), self._u(b.top)]

    # ------------------------------------------------------ pins of instances
    def instance_pins(self, inst: dict) -> dict[str, list[dict]]:
        """Absolute pin shapes: pin -> [{layer, anchor, bbox, points, rects?}].
        `bbox` is only the bounding box; a pin that is not a rectangle (L, U, T shape)
        also gets `rects`, rectangles that together cover exactly the pin."""
        m = self.pdk.lef.macros.get(inst["master"])
        if not m and not inst.get("pcell"):
            return {}
        tr = self.trans(inst)
        out: dict[str, list[dict]] = {}
        if m:
            pins = [(p.name, layer, kdb.Polygon([kdb.Point(self._d(x), self._d(y)) for x, y in pts]))
                    for p in m.pins.values() for layer, pts in p.shapes]
        else:                                           # a parametric cell: its transistors' terminals
            pins = [(t, layer, poly) for t, pieces in self._pcell_terminals(inst["master"]).items()
                    for layer, r in pieces for poly in r.each() if layer]
        for name, layer, poly in pins:
            poly = poly.transformed(tr)
            b = poly.bbox()
            pieces = [t.bbox() for t in kdb.Region(poly).decompose_trapezoids_to_region().each()]
            c = pieces[0].center()
            entry = {
                "layer": layer,
                "anchor": [self._u(c.x), self._u(c.y)],     # a point guaranteed to lie on the shape
                "bbox": [self._u(b.left), self._u(b.bottom), self._u(b.right), self._u(b.top)],
                "points": [[self._u(q.x), self._u(q.y)] for q in poly.each_point_hull()],
            }
            if not poly.is_box() and poly.is_rectilinear():
                entry["rects"] = [[self._u(t.left), self._u(t.bottom), self._u(t.right), self._u(t.top)]
                                  for t in pieces]
            out.setdefault(name, []).append(entry)
        return out

    def _pcell_terminals(self, master: str) -> dict:
        cache = self.pdk.__dict__.setdefault("_pcell_terminal_cache", {})
        if master not in cache:
            from .lvs_devices import DeviceLvsError, cell_terminals
            try:
                cache[master] = cell_terminals(self.pdk, master)
            except DeviceLvsError:                      # the kit describes no device extraction
                cache[master] = {}
        return cache[master]

    def pin_region(self, inst: dict, pin: str) -> dict[str, kdb.Region]:
        m = self.pdk.lef.macros[inst["master"]]
        tr = self.trans(inst)
        out: dict[str, kdb.Region] = {}
        for layer, pts in m.pins[pin].shapes:
            poly = kdb.Polygon([kdb.Point(self._d(x), self._d(y)) for x, y in pts]).transformed(tr)
            out.setdefault(layer, kdb.Region()).insert(poly)
        return {k: v.merged() for k, v in out.items()}

    # --------------------------------------------------------------- I/O
    def meta(self) -> dict:
        """Everything of `to_json` but the objects."""
        return {"format": "rhythmock-layout-1", "name": self.name, "next": self._next,
                "constraints": self.constraints, "constraints_frozen": self.constraints_frozen}

    def set_meta(self, meta: dict):
        self.name = meta.get("name", self.name)
        self._next = meta.get("next", self._next)
        self.constraints = json.loads(json.dumps(meta.get("constraints", [])))   # its own copy: changed in place
        self.constraints_frozen = meta.get("constraints_frozen", False)
        self._changed()

    def to_json(self) -> dict:
        return {**self.meta(), "objects": list(self.objects.values())}

    @classmethod
    def from_json(cls, pdk: Pdk, data: dict) -> "Layout":
        l = cls(pdk, data.get("name", "top"))
        l.objects = {o["id"]: o for o in data.get("objects", [])}
        l.objects.take_changes()                        # this is what the file holds
        for i in list(l.objects.inst_ids):              # parametric cells are made again by the kit's program
            o = l.objects[i]
            if o.get("pcell"):
                n = json.loads(json.dumps(o))
                was = n["pcell"].get("shape")
                l._resolve_pcell(n)
                if was and was != n["pcell"]["shape"] and "shape_when_placed" not in n["pcell"]:  # LVS reports it; setting its parameters accepts the new shapes
                    n["pcell"]["shape_when_placed"] = was
                if n != o:
                    l.objects[i] = n                    # differs from the file: written with the next edit
        l.constraints = data.get("constraints", [])
        l.constraints_frozen = data.get("constraints_frozen", False)
        l._next = data.get("next", len(l.objects) + 1)
        l._meta_saved = json.loads(json.dumps({k: v for k, v in data.items() if k != "objects"}))   # a copy: constraints change in place
        return l

    def save(self, path: str | Path):
        Path(path).write_text(json.dumps(self.to_json(), indent=1), encoding="utf-8")

    def export_gds(self, path: str | Path) -> str:
        lay, _ = self.build()
        lay.write(str(path))
        return str(path)


def _made_order(oid: str):
    """Objects are numbered as they are made (S12, I13, ...): sort by that number."""
    n = oid.lstrip("SILVX")
    return (int(n), oid) if n.isdigit() else (1 << 62, oid)


def _region_to_pts(r: kdb.Region) -> list[list[list[int]]]:
    if r.is_empty():
        return []
    # trapezoid decomposition so that polygons with holes survive the round trip
    return [[[p.x, p.y] for p in poly.each_point_hull()]
            for poly in r.merged().decompose_trapezoids_to_region().each()]


def _pts_to_region(pts) -> kdb.Region:
    r = kdb.Region()
    for poly in pts:
        r.insert(kdb.Polygon([kdb.Point(x, y) for x, y in poly]))
    return r.merged()


def _shifted(o: dict, dx: float, dy: float) -> dict:
    """A copy of a layout object moved by (dx, dy)."""
    r = lambda v: round(v, 6)
    n = dict(o)
    if o["type"] == "rect":
        x1, y1, x2, y2 = o["bbox"]
        n["bbox"] = [r(x1 + dx), r(y1 + dy), r(x2 + dx), r(y2 + dy)]
    elif o["type"] in ("polygon", "path"):
        n["points"] = [[r(x + dx), r(y + dy)] for x, y in o["points"]]
    else:                                               # inst, via, label: an origin point
        n["x"], n["y"] = r(o["x"] + dx), r(o["y"] + dy)
    return n
