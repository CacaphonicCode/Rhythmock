"""Devices inside placed cells stay as the kit made them.

A library cell (or any cell of the kit) is placed by reference, so its own
rectangles cannot be edited; but shapes drawn over it can change its
transistors all the same: more `active` beside a gate makes it wider, `poly`
across `active` makes a new one, a well or implant changes its type. The cell's
published behaviour (its timing file, its simulation model) is then no longer
true, and cell-level LVS, which takes a cell as a verified black box, would not
notice. This module is that check.

For every placed cell, the device regions (gates, sources and drains by type,
taps) are computed twice: from the cell alone, and from the cell with the
drawn shapes near it. Any difference that touches the cell's devices is a
change. Wiring over a cell is never a change: only the layer roles that make
devices count (pdk.toml [lvs.devices]: active, poly, contact, nplus, pplus,
nwell), so a kit without those roles cannot be checked, and says so.

Kinds of change: gate | source/drain | doping | contact | joined | overlap, and
hand_drawn: with pdk.toml [pcells] only = true, a transistor that is in no cell of
the kit (its model was measured on the kit's cells, not on drawn shapes).
"doping" includes the marker regions that tell transistor types apart
([[lvs.devices.mos]] on).
"joined" (poly, or a contact on poly, that connects to the cell's poly) leaves
the devices alone but makes a connection cell-level LVS cannot follow; it is
reported there only, because transistor-level LVS does follow it. "overlap" is
two placed cells whose devices overlap.
"""
from __future__ import annotations

import klayout.db as kdb

from .layout import Layout, LayoutError
from .pdk import Pdk

_T = "type:"                # prefix of the layers that tell transistor types apart
ROLES = ("active", "poly", "contact", "nplus", "pplus", "nwell")

WHAT = {
    "gate": "gate (the width or length of a transistor, or a transistor added)",
    "source/drain": "source/drain (the diffusion of a transistor)",
    "doping": "doping (the well or implant that decides what kind of device it is)",
    "contact": "contact (a contact added on a transistor's diffusion)",
    "joined": "joined (poly or a contact connected to the cell's poly)",
    "hand_drawn": "hand_drawn (a transistor drawn by hand; in this kit they come as parametric cells only)",
    "overlap": "overlap (the devices of two placed cells overlap)",
}
HINT = ("devices inside a placed cell cannot be changed: move or delete the shape, or place a cell "
        "that has the device you want. Wires on the metal layers may cross a cell")


def _type_exprs(pdk: Pdk) -> list[tuple[str, str]]:
    """(type, region expression) of the transistor types besides the default ones."""
    from .lvs_devices import mos_types
    return [(s["type"], s["on"]) for s in mos_types((pdk.lvs_cfg or {}).get("devices") or {})]


def _type_layers(pdk: Pdk) -> set[str]:
    import re
    known = set(pdk.layer_names())
    return {t for _k, e in _type_exprs(pdk) for t in re.findall(r"[^\s&|~!\-]+", e) if t in known}


def role_layers(pdk: Pdk) -> dict[str, list[str]]:
    cfg = (pdk.lvs_cfg or {}).get("devices") or {}
    out = {}
    for r in ROLES:
        v = cfg.get(r) or []
        out[r] = [v] if isinstance(v, str) else list(v)
    return out


def not_checked(pdk: Pdk) -> str | None:
    """Why devices inside cells cannot be checked with this kit, or None."""
    r = role_layers(pdk)
    if not r["active"] or not r["poly"]:
        return "the kit's pdk.toml names no active and poly layers in [lvs.devices]"
    return None


def _by_role(pdk: Pdk, regs: dict[str, kdb.Region]) -> dict[str, kdb.Region]:
    out = {}
    for role, layers in role_layers(pdk).items():
        r = kdb.Region()
        for l in layers:
            if l in regs:
                r.insert(regs[l])
        out[role] = r.merged()
    for l in _type_layers(pdk):
        out[_T + l] = regs.get(l, kdb.Region()).merged()
    return out


def _master(pdk: Pdk, master: str) -> dict[str, kdb.Region]:
    """The device layers of a cell by role, in the cell's own coordinates."""
    cache = pdk.__dict__.setdefault("_cell_device_cache", {})
    if master not in cache:
        tmp = Layout(pdk, "_m")
        inst = {"id": "I1", "type": "inst", "name": "m", "master": master, "x": 0.0, "y": 0.0, "orient": "R0"}
        cache[master] = _by_role(pdk, tmp.object_regions(inst))
    return cache[master]


def _placed(layout: Layout, o: dict) -> dict[str, kdb.Region]:
    tr = layout.trans(o)
    return {k: r.transformed(tr) for k, r in _master(layout.pdk, o["master"]).items()}


def _bbox(roles: dict[str, kdb.Region]) -> kdb.Box:
    b = kdb.Box()
    for r in roles.values():
        b += r.bbox()
    return b


def _kinds(A, P, NI, PI, NW) -> dict[str, kdb.Region]:
    """Which parts of the active area are what (as the device extraction sees it)."""
    gate, sd = A & P, A - P
    return {"ngate": gate - NW, "pgate": gate & NW, "nsd": (sd & NI) - NW, "psd": (sd & PI) & NW,
            "ntap": (A & NI) & NW, "ptap": (A & PI) - NW}


def _typed(pdk, gate: kdb.Region, roles: dict[str, kdb.Region]) -> list[kdb.Region]:
    from .lvs_devices import region_expr
    names = {l: kdb.Region() for l in pdk.layer_names()}
    names.update({k[len(_T):]: r for k, r in roles.items() if k.startswith(_T)})
    names.update({k: roles[k] for k in ROLES}, gate=gate)
    return [gate & region_expr(e, names) for _t, e in _type_exprs(pdk)]


def _one(pdk, cell: dict[str, kdb.Region], drawn: dict[str, kdb.Region]) -> list[tuple[str, kdb.Region]]:
    """What the drawn shapes change in one placed cell: [(kind, region)]."""
    A, P = cell["active"], cell["poly"]
    if A.is_empty() and P.is_empty():
        return []
    Ad, Pd, Cd = drawn["active"], drawn["poly"], drawn["contact"]
    devices = (A + P).merged()
    out: list[tuple[str, kdb.Region]] = []

    def add(kind, region):
        region = region.merged()
        if not region.is_empty():
            out.append((kind, region))

    A2, P2 = (A + Ad).merged(), (P + Pd).merged()
    add("gate", ((A2 & P2) ^ (A & P)).interacting(devices))
    # diffusion that grows out of, or onto, the cell's own
    add("source/drain", ((Ad - A) - P2).interacting(A))
    before = _kinds(A, P, cell["nplus"], cell["pplus"], cell["nwell"])
    after = _kinds(A, P, *((cell[k] + drawn[k]).merged() for k in ("nplus", "pplus", "nwell")))
    doping = kdb.Region()
    for k in before:
        doping += before[k] ^ after[k]
    g = A & P
    both = {k: (cell[k] + drawn[k]).merged() for k in cell if k.startswith(_T)}
    for x, y in zip(_typed(pdk, g, cell), _typed(pdk, g, {**cell, **both})):
        doping += x ^ y
    add("doping", doping)
    new_contacts = Cd - cell["contact"]
    add("contact", new_contacts & A)
    joined = (new_contacts & P) + (Pd - P).interacting(P)
    add("joined", joined)
    return out


def _is_drawn(o: dict) -> bool:
    return o["type"] not in ("inst", "label")


def _drawn_boxes(layout: Layout, objs: list[dict]) -> list[tuple[kdb.Box, dict[str, kdb.Region]]]:
    """The drawn objects that have shapes on a device layer, with their box."""
    role_of = {l for ls in role_layers(layout.pdk).values() for l in ls} | _type_layers(layout.pdk)
    out = []
    for o in objs:
        if not _is_drawn(o) or (o["type"] != "via" and o.get("layer") not in role_of):
            continue
        regs = {l: r for l, r in layout.object_regions(o).items() if l in role_of}
        if regs:
            roles = _by_role(layout.pdk, regs)
            out.append((_bbox(roles), roles))
    return out


def _near(drawn: list, box: kdb.Box) -> dict[str, kdb.Region] | None:
    hit = [r for b, r in drawn if b.touches(box)]
    if not hit:
        return None
    return {k: sum((r[k] for r in hit), kdb.Region()).merged() for k in hit[0]}


def _inst_changes(layout: Layout, o: dict, drawn: list) -> list[tuple[str, kdb.Region]]:
    cell = _placed(layout, o)
    box = _bbox(cell)
    if box.empty():
        return []
    near = _near(drawn, box)
    return _one(layout.pdk, cell, near) if near else []


def _entry(layout: Layout, name: str, master: str, kind: str, region: kdb.Region) -> dict:
    b = region.bbox()
    return {"type": "cell_device_changed", "instance": name, "master": master, "change": WHAT[kind], "kind": kind,
            "bbox": [layout._u(v) for v in (b.left, b.bottom, b.right, b.top)], "hint": HINT}


def cells_only(pdk: Pdk) -> bool:
    return bool((pdk.cfg.get("pcells") or {}).get("only"))


def _drawn_gates(drawn: list) -> kdb.Region:
    a = sum((r["active"] for _b, r in drawn), kdb.Region())
    p = sum((r["poly"] for _b, r in drawn), kdb.Region())
    return a.merged() & p.merged()


def _overlaps(layout: Layout) -> list[dict]:
    """Pairs of placed cells whose devices overlap."""
    cells = [(o, _placed(layout, o)) for o in layout.instances()]
    cells = [(o, c, _bbox({k: c[k] for k in ("active", "poly")})) for o, c in cells]
    cells = sorted((x for x in cells if not x[2].empty()), key=lambda x: x[2].left)
    out = []
    for i, (o, c, b) in enumerate(cells):
        for o2, c2, b2 in cells[i + 1:]:
            if b2.left > b.right:
                break
            if not b.overlaps(b2):
                continue
            gates = (c["active"] & c["poly"]) + (c2["active"] & c2["poly"])
            bad = (c["active"] & c2["active"]) + (
                (((c["active"] & c2["poly"]) + (c2["active"] & c["poly"])).merged()) - gates.merged())
            if not bad.merged().is_empty():
                for x, y in ((o, o2), (o2, o)):
                    e = _entry(layout, x["name"], x["master"], "overlap", bad.merged())
                    out.append({**e, "with": y["name"]})
    return out


def changes(layout: Layout, joined: bool = True) -> list[dict]:
    """Every change to a device of a placed cell. joined=False leaves out the connections
    to a cell's poly (for transistor-level LVS, which compares those itself)."""
    if not_checked(layout.pdk):
        return []
    key = ("cell_device_changes",)
    if key not in layout._cache:
        drawn = _drawn_boxes(layout, list(layout.objects.values()))
        out = []
        if drawn:
            for o in layout.instances():
                out += [_entry(layout, o["name"], o["master"], k, r) for k, r in _inst_changes(layout, o, drawn)]
        if cells_only(layout.pdk):
            out += [_entry(layout, "", "", "hand_drawn", kdb.Region(p)) for p in _drawn_gates(drawn).each()]
        layout._cache[key] = out + _overlaps(layout)
    return [dict(e) for e in layout._cache[key] if joined or e["kind"] != "joined"]


def guard(layout: Layout, olds: list[dict], news: list[dict]):
    """Refuse an edit (objects `olds` become `news`) that changes a device of a placed
    cell. Changes that are there already (an imported layout) do not block other edits."""
    if not_checked(layout.pdk):
        return
    if cells_only(layout.pdk):
        _refuse_drawn_transistors(layout, olds, news)
    _refuse_cell_changes(layout, olds, news)


def _refuse_drawn_transistors(layout: Layout, olds: list[dict], news: list[dict]):
    """In a kit whose transistors come only as parametric cells ([pcells] only = true)."""
    new = _drawn_boxes(layout, news)
    if new:
        gone = {o["id"] for o in olds}
        was = _drawn_boxes(layout, list(layout.objects.values()))
        rest = _drawn_boxes(layout, [o for o in layout.objects.values() if o["id"] not in gone])
        added = _drawn_gates(rest + new) - _drawn_gates(was)
        if not added.is_empty():
            b = added.bbox()
            raise LayoutError("edit rejected: it draws a transistor at "
                              f"{[layout._u(v) for v in (b.left, b.bottom, b.right, b.top)]}. In this kit transistors "
                              "are placed as parametric cells (pdk_pcells), never drawn: their models were measured "
                              "on the kit's own shapes")


def _refuse_cell_changes(layout: Layout, olds: list[dict], news: list[dict]):
    """A drawn shape (or a newly placed cell) that changes the devices of a placed cell;
    a change that was there before the edit (an imported layout) does not count."""
    if not (layout.instances() or any(n["type"] == "inst" for n in news)):
        return
    gone = {o["id"] for o in olds}
    new_drawn = _drawn_boxes(layout, news)
    new_insts = [n for n in news if n["type"] == "inst"]
    if not new_drawn and not new_insts:
        return
    touched = list(new_insts)
    if new_drawn:
        for o in layout.instances():
            if o["id"] not in gone:
                box = _bbox(_placed(layout, o))
                if not box.empty() and any(b.touches(box) for b, _ in new_drawn):
                    touched.append(o)
    if not touched:
        return
    kept = [o for o in layout.objects.values() if o["id"] not in gone]
    after = _drawn_boxes(layout, kept) + new_drawn
    if not after:
        return
    before_objs = None
    for o in touched:
        now = [(k, r) for k, r in _inst_changes(layout, o, after) if k != "joined"]
        if not now:
            continue
        old = next((x for x in olds if x["id"] == o["id"]), layout.objects.get(o["id"]))
        was = {}
        if old is not None and old["type"] == "inst" and old["master"] == o["master"]:
            if before_objs is None:
                before_objs = _drawn_boxes(layout, list(layout.objects.values()))
            was = {k: r.area() for k, r in _inst_changes(layout, old, before_objs)}
        for k, r in now:
            if r.area() > was.get(k, 0):
                b = r.bbox()
                at = [layout._u(v) for v in (b.left, b.bottom, b.right, b.top)]
                raise LayoutError(f"edit rejected: it changes a device inside the placed cell {o['name']} "
                                  f"({o['master']}) at {at}: {WHAT[k]}. {HINT[0].upper() + HINT[1:]}")
