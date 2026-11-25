"""The process that runs a kit's parametric-cell program (started by pcells.py).

    python pcell_worker.py <parametric_cells folder> [module ...]

It imports the kit's KLayout Python cells, then answers one JSON request per line
on stdin with one JSON line on stdout. It is a process of its own so that a crash,
a hang or a print in a kit's program cannot disturb rhythmock, and so that a kit
can name another Python (pdk.toml [pcells] python) that has the packages its
cells need. It uses nothing of rhythmock but this file. It is not a security
sandbox: a kit's program runs with the rights of the user who started rhythmock.
"""
import importlib
import json
import os
import sys
import traceback


def _modules(folder, named):
    if named:
        return list(named)
    out = []
    for n in sorted(os.listdir(folder)):
        p = os.path.join(folder, n)
        if n.startswith((".", "_")):
            continue
        if n.endswith(".py"):
            out.append(n[:-3])
        elif os.path.isdir(p) and os.path.exists(os.path.join(p, "__init__.py")):
            out.append(n)
    return out


class Kit:
    def __init__(self, folder, named):
        import pya
        self.pya = pya
        sys.path.insert(0, folder)
        before = set(pya.Library.library_names())
        kept = self.kept = []                   # libraries must stay referenced
        for m in _modules(folder, named):
            mod = importlib.import_module(m)
            for c in list(vars(mod).values()):
                if isinstance(c, type) and issubclass(c, pya.Library) and c is not pya.Library \
                        and not any(type(k) is c for k in kept):
                    if not (set(pya.Library.library_names()) - before):
                        kept.append(c())
        names = sorted(set(pya.Library.library_names()) - before)
        self.libs = [pya.Library.library_by_name(n) for n in names]
        self.where = {}
        for lib in self.libs:
            for p in lib.layout().pcell_names():
                self.where.setdefault(p, lib)

    def _type(self, p):
        P = self.pya.PCellParameterDeclaration
        names = {P.TypeDouble: "number", P.TypeInt: "integer", P.TypeBoolean: "boolean", P.TypeString: "text",
                 P.TypeList: "list", P.TypeLayer: "layer", P.TypeNone: "none"}
        return names.get(p.type, "other")

    def params(self, cell):
        lib = self.where[cell]
        out = []
        for p in lib.layout().pcell_declaration(cell).get_parameters():
            values, texts = list(p.choice_values()), list(p.choice_descriptions())
            default = p.default
            if default is None and values:
                default = values[0]
            kind = self._type(p)
            if kind in ("layer", "other"):
                default = None if default is None else str(default)
            out.append({"name": p.name, "type": kind, "description": p.description or "", "unit": p.unit or "",
                        "default": default, "readonly": bool(p.readonly), "hidden": bool(p.hidden),
                        "choices": [{"value": v, "text": t} for v, t in zip(values, texts)]})
        return out

    def list(self):
        return {"cells": {n: {"library": lib.name(), "params": self.params(n)} for n, lib in sorted(self.where.items())}}

    def make(self, cell, params, dbu):
        lib = self.where[cell]
        decl = self.params(cell)
        fill = {p["name"]: p["default"] for p in decl
                if p["default"] is not None and p["type"] not in ("layer", "other") and not p["readonly"]}
        lay = self.pya.Layout()
        lay.dbu = dbu
        wanted = {**fill, **params}
        # KLayout reports the parameters as they were asked for even when the cell corrects them
        # while drawing, so its correction is run here and its result is what counts.
        d = lib.layout().pcell_declaration(cell)
        order = [p.name for p in d.get_parameters()]
        coerced = d.coerce_parameters(lay, [wanted.get(p.name, p.default) for p in d.get_parameters()])
        got = dict(zip(order, coerced))
        c = lay.create_cell(cell, lib.name(), {k: v for k, v in got.items() if v is not None})
        if c is None:
            raise RuntimeError("KLayout made no cell")
        errors = self._errors(lay, c)
        if errors:
            raise RuntimeError("; ".join(errors[:3]))
        skip = {lay.guiding_shape_layer(), lay.error_layer()}
        shapes, texts = {}, []
        for li in lay.layer_indexes():
            if li in skip:
                continue
            info = lay.get_info(li)
            key = f"{info.layer}/{info.datatype}"
            r = self.pya.Region(c.begin_shapes_rec(li)).merged()
            if not r.is_empty():
                shapes[key] = [[[p.x, p.y] for p in t.each_point_hull()]
                               for t in r.decompose_trapezoids_to_region().each()]
        return {"effective": {k: got.get(k) for k in got if isinstance(got.get(k), (int, float, str, bool))},
                "shapes": shapes, "texts": texts, "library": lib.name()}

    def _errors(self, lay, c):
        out = []
        it = c.begin_shapes_rec(lay.error_layer())
        while not it.at_end():
            s = it.shape()
            out.append(s.text.string if s.is_text() else "the cell's program failed")
            it.next()
        return out

    def read(self, path):
        """The parametric cells of a layout file that KLayout itself recorded as such."""
        lay = self.pya.Layout()
        lay.read(path)
        out = {}
        for c in lay.each_cell():
            if c.is_pcell_variant() and c.library() is not None and c.pcell_declaration() is not None:
                name = c.pcell_declaration().name()
                if name in self.where:
                    got = c.pcell_parameters_by_name()
                    out[c.name] = {"cell": name, "params": {k: v for k, v in got.items()
                                                            if isinstance(v, (int, float, str, bool))}}
        return {"found": out}


def main():
    out = os.fdopen(os.dup(1), "w", encoding="utf-8")
    os.dup2(2, 1)                               # anything a kit prints goes to stderr, not into the answers
    sys.stdout = sys.stderr

    def answer(obj):
        out.write(json.dumps(obj) + "\n")
        out.flush()

    try:
        kit = Kit(sys.argv[1], sys.argv[2:])
        answer({"ok": True, **kit.list()})
    except BaseException as e:
        traceback.print_exc()
        answer({"ok": False, "error": f"{type(e).__name__}: {e}"})
        return
    for line in sys.stdin:
        try:
            req = json.loads(line)
            cmd = req["cmd"]
            if cmd == "make":
                res = kit.make(req["cell"], req["params"], req["dbu"])
            elif cmd == "read":
                res = kit.read(req["path"])
            else:
                raise RuntimeError(f"unknown command {cmd}")
            answer({"ok": True, **res})
        except BaseException as e:
            answer({"ok": False, "error": f"{type(e).__name__}: {e}"})


if __name__ == "__main__":
    main()
