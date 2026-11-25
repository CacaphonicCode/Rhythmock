"""Exchange of layouts with Cadence Virtuoso (and other tools).

Virtuoso's own database is OpenAccess, a binary format that can only be
read or written through the OpenAccess libraries.  rhythmock therefore uses
the interchange routes Virtuoso itself provides:

  into rhythmock    GDSII / OASIS written by Virtuoso (File > Export > Stream)
  out of rhythmock  GDSII / OASIS for File > Import > Stream, or a SKILL
                   script that rebuilds the layout as a native cellview with
                   real instances of the PDK cells (load it in the CIW)

Schematics travel as CDL / Verilog netlists (see netlist_import.py and
Schematic.to_spice / to_verilog).
"""
from __future__ import annotations

from collections import Counter, defaultdict
from pathlib import Path

import klayout.db as kdb

from .layout import ORIENTS, Layout, LayoutError
from .schematic import Schematic

NAME_PROP = 1          # GDS property attribute that carries the instance name
_ORIENT_OF = {v: k for k, v in ORIENTS.items()}


def export_stream(layout: Layout, path: str | Path) -> str:
    """GDSII or OASIS (by file extension), instance names stored as property 1."""
    src, top = layout.build()
    lay = src.dup()
    top = lay.cell(top.name)
    by_pos = {}
    for o in layout.instances():
        t = layout.trans(o)
        by_pos[(o["master"], t.disp.x, t.disp.y, t.rot, t.is_mirror())] = o["name"]
    for inst in top.each_inst():
        t = inst.trans
        name = by_pos.get((inst.cell.name, t.disp.x, t.disp.y, t.rot, t.is_mirror()))
        if name:
            inst.set_property(NAME_PROP, name)
    lay.write(str(path))
    return str(path)


def _differs(pdk, src: kdb.Layout, name: str) -> bool:
    """Whether a cell of a stream file has other mask geometry than the kit's cell of that name."""
    scale = kdb.ICplxTrans(src.dbu / pdk.dbu)

    def mask(lay, tr):
        out: dict = {}
        for li in lay.layer_indexes():
            info = lay.get_info(li)
            lpp = pdk.gds_to_lpp.get((info.layer, info.datatype))
            if lpp and lpp[1] in pdk.geometry_purposes:
                r = kdb.Region(lay.cell(name).begin_shapes_rec(li))
                out.setdefault(lpp, kdb.Region()).insert(r.transformed(tr) if tr else r)
        return out
    a, b = mask(src, scale), mask(pdk.lib_layout, None)
    return any(not (a.get(k, kdb.Region()) ^ b.get(k, kdb.Region())).is_empty() for k in set(a) | set(b))


def import_stream(layout: Layout, path: str | Path, top: str | None = None, merge: bool = False) -> dict:
    """Read a GDSII/OASIS file into the layout.  Instances of cells that exist
    in the PDK library become instances; every other cell is flattened into
    polygons; text becomes labels.  Layers are mapped through the PDK layer map."""
    from . import celldevices
    pdk = layout.pdk
    path = Path(path)
    if not path.exists():
        raise LayoutError(f"file not found: {path}")
    src = kdb.Layout()
    src.read(str(path))
    tops = [c for c in src.top_cells()]
    if top:
        cell = src.cell(top)
        if cell is None:
            raise LayoutError(f"cell '{top}' not in file; top cells: {[c.name for c in tops]}")
    else:
        cands = [c for c in tops if not pdk.has_cell(c.name)]
        if len(cands) != 1:
            raise LayoutError(f"cannot pick the top cell, pass top=; top cells: {[c.name for c in tops]}")
        cell = cands[0]
    um = lambda v: round(v * src.dbu, 6)
    objs: list[dict] = []
    skipped: Counter = Counter()
    used = {o["name"] for o in layout.instances()} if merge else set()
    counter = [0]
    lib = pdk.lib_layout
    replaced: set[str] = set()

    def inst_name(given):
        if given and str(given) not in used:
            used.add(str(given))
            return str(given)
        while True:
            counter[0] += 1
            n = f"I{counter[0]}"
            if n not in used:
                used.add(n)
                return n

    def walk(c: kdb.Cell, tr: kdb.ICplxTrans, depth: int):
        for li in src.layer_indexes():
            info = src.get_info(li)
            lpp = pdk.gds_to_lpp.get((info.layer, info.datatype))
            shapes = c.shapes(li)
            if lpp is None:
                if not shapes.is_empty():
                    skipped[f"{info.layer}/{info.datatype}"] += shapes.size()
                continue
            extra = {} if lpp[1] == "drawing" else {"purpose": lpp[1]}
            for s in shapes.each():
                if s.is_text():
                    d0 = s.text.trans.disp
                    p = tr * kdb.Point(d0.x, d0.y)
                    objs.append({"type": "label", "layer": lpp[0], "x": um(p.x), "y": um(p.y), "text": s.text.string})
                    continue
                poly = s.polygon
                if poly is None:
                    continue
                poly = poly.transformed(tr)
                if poly.is_box():
                    b = poly.bbox()
                    objs.append({"type": "rect", "layer": lpp[0], **extra,
                                 "bbox": [um(b.left), um(b.bottom), um(b.right), um(b.top)]})
                else:
                    for part in ([poly] if poly.holes() == 0 else kdb.Region(poly).decompose_trapezoids_to_region().each()):
                        objs.append({"type": "polygon", "layer": lpp[0], **extra,
                                     "points": [[um(q.x), um(q.y)] for q in part.each_point_hull()]})
        for inst in c.each_inst():
            child = inst.cell
            arr = inst.cell_inst
            for ct in arr.each_cplx_trans():
                t = tr * ct
                simple = abs(t.mag - 1) < 1e-9 and t.is_ortho()
                if simple and lib.cell(child.name) is not None and pdk.has_cell(child.name):
                    d = t.disp
                    replaced.add(child.name)
                    objs.append({"type": "inst", "name": inst_name(inst.property(NAME_PROP) if depth == 0 else None),
                                 "master": child.name, "x": um(d.x), "y": um(d.y),
                                 "orient": _ORIENT_OF[(int(round(t.angle / 90.0)) % 4, t.is_mirror())]})
                else:
                    walk(child, t, depth + 1)

    walk(cell, kdb.ICplxTrans(), 0)
    if not merge:
        ids = list(layout.objects)
        if ids:
            layout.delete(ids)
    res = layout.add_many(objs, check_devices=False)        # what it changes is reported, not refused
    kinds = Counter(o["type"] for o in objs)
    return {"file": str(path), "top": cell.name, "imported": dict(kinds),
            "skipped_unmapped_layers": dict(skipped),
            "constraint_warnings": [w for r in res for w in r.get("constraint_warnings", [])],
            "cells_replaced_that_differed": sorted(n for n in replaced if _differs(pdk, src, n)),
            "cell_devices_changed": [e for e in celldevices.changes(layout) if e["kind"] != "joined"],
            "note": "cells with the name of a PDK library cell were replaced by the PDK's own copy"}


def match_instance_names(layout: Layout, sch: Schematic) -> dict:
    """Give layout instances the names of the schematic instances they
    correspond to (stream files written by other tools carry no instance
    names).  Matching is by cell type and connectivity, refined iteratively."""
    from .lvs import Extracted
    pdk = layout.pdk
    ex = Extracted(layout)
    insts = [o for o in layout.instances() if pdk.signal_pins(o["master"])]
    lnet: dict[tuple[str, str], object] = {}
    for o in insts:
        for pin in pdk.lef.macros[o["master"]].pins:
            ids = set()
            for lay, reg in layout.pin_region(o, pin).items():
                ids |= ex.probe_region(lay, reg)
            lnet[(o["id"], pin)] = min(ids) if ids else ("float", o["id"], pin)
    L = {o["id"]: (o["master"], {p: lnet[(o["id"], p)] for p in pdk.lef.macros[o["master"]].pins}) for o in insts}
    S = {n: (i["master"], dict(i["conns"])) for n, i in sch.instances.items()}

    def refine(nodes):
        color = {k: hash(m) for k, (m, _) in nodes.items()}
        for _ in range(12):
            netsig = defaultdict(list)
            for k, (m, conns) in nodes.items():
                for pin, net in conns.items():
                    netsig[net].append((color[k], pin))
            nh = {net: hash(tuple(sorted(v))) for net, v in netsig.items()}
            color = {k: hash((m, tuple(sorted((pin, nh[net]) for pin, net in conns.items()))))
                     for k, (m, conns) in nodes.items()}
        return color

    lc, sc = refine(L), refine(S)
    by_l, by_s = defaultdict(list), defaultdict(list)
    for k, c in lc.items():
        by_l[c].append(k)
    for k, c in sc.items():
        by_s[c].append(k)
    mapping = {}
    for c, lids in by_l.items():
        names = by_s.get(c, [])
        if len(names) == len(lids):          # equal classes are interchangeable
            for lid, name in zip(sorted(lids), sorted(names)):
                mapping[lid] = name
    if mapping:
        taken = set(mapping.values())
        for o in layout.instances():         # move unmatched names out of the way first
            if o["id"] not in mapping and o["name"] in taken:
                o["name"] = "_unmatched_" + o["id"]
        for lid, name in mapping.items():
            layout.objects[lid]["name"] = name
        layout._touch()
    return {"matched": len(mapping), "layout_instances": len(insts), "schematic_instances": len(S),
            "unmatched_layout": len(insts) - len(mapping)}


def export_skill(layout: Layout, path: str | Path, cell_lib: str = "", lib: str = "rhythmock",
                 cell: str | None = None) -> str:
    """SKILL script that recreates the layout in Virtuoso as a native
    cellview: PDK cells as instances, everything else as shapes."""
    cell = cell or layout.name
    f = lambda v: f"{v:.6f}".rstrip("0").rstrip(".") or "0"
    q = lambda s: '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'
    fn = "rhythmockBuild_" + "".join(ch if ch.isalnum() else "_" for ch in cell)
    out = [
        "; Generated by rhythmock. In the Virtuoso CIW:",
        f";   load(\"{Path(path).name}\")",
        f";   {fn}(\"myLib\" \"{cell}\" \"cellLibraryName\")",
        "; myLib must exist and be attached to the PDK technology library.",
        "; cellLibraryName is the Virtuoso library that holds the standard cells.",
        f"procedure( {fn}(libName cellName @optional (cellLib {q(cell_lib)}))",
        "  let( (cv master (missing nil))",
        '    cv = dbOpenCellViewByType(libName cellName "layout" "maskLayout" "w")',
        '    unless(cv error("rhythmock: cannot create %s/%s/layout" libName cellName))',
    ]
    for o in layout.objects.values():
        t = o["type"]
        if t == "inst":
            out.append(f'    master = dbOpenCellViewByType(cellLib {q(o["master"])} "layout")')
            out.append(f'    if(master dbCreateInst(cv master {q(o["name"])} list({f(o["x"])} {f(o["y"])}) {q(o.get("orient", "R0"))})')
            out.append(f'       missing = cons({q(o["master"])} missing))')
        elif t == "label":
            out.append(f'    dbCreateLabel(cv list({q(o["layer"])} "drawing") list({f(o["x"])} {f(o["y"])}) {q(o["text"])} '
                       f'"centerCenter" "R0" "roman" 0.05)')
        else:
            for lay, pur, poly in layout.object_polygons(o):
                lpp = f'list({q(lay)} {q(pur)})'
                if poly.is_box():
                    b = poly.bbox()
                    out.append(f"    dbCreateRect(cv {lpp} list({f(layout._u(b.left))}:{f(layout._u(b.bottom))} "
                               f"{f(layout._u(b.right))}:{f(layout._u(b.top))}))")
                else:
                    pts = " ".join(f"{f(layout._u(p.x))}:{f(layout._u(p.y))}" for p in poly.each_point_hull())
                    out.append(f"    dbCreatePolygon(cv {lpp} list({pts}))")
    out += [
        "    dbSave(cv)",
        "    dbClose(cv)",
        '    when(missing warn("rhythmock: cells not found in %s: %L" cellLib missing))',
        "    t",
        "  )",
        ")",
        "",
    ]
    Path(path).write_text("\n".join(out))
    return str(path)
