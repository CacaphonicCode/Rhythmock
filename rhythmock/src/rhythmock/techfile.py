"""Parser for Cadence Virtuoso ASCII technology files (.tf).

The file is a SKILL-style s-expression dump.  We parse it generically into a
tree of `Node` lists and then extract the pieces the rest of the tool needs:
layers, layer functions, routing directions, standard via definitions,
routing grids and every rule inside `constraintGroups` (IC6 style) or
`physicalRules` (IC5/CDB style).

Nothing here is specific to one PDK.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_TOKEN = re.compile(
    r"""(?P<comment>;[^\n]*)
      | (?P<string>"(?:[^"\\]|\\.)*")
      | (?P<call>[A-Za-z_][\w.]*\()
      | (?P<open>\()
      | (?P<close>\))
      | (?P<atom>[^\s()";]+)""",
    re.X,
)


class Node(list):
    """A parenthesised list. `head` is set for `name( ... )` forms."""

    head: str | None = None

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"{self.head or ''}{list.__repr__(self)}"


class Sym(str):
    """An unquoted atom (so it can be told apart from a quoted string)."""


def _atom(text: str) -> Any:
    if text == "nil":
        return None
    if text == "t":
        return True
    try:
        return float(text)
    except ValueError:
        return Sym(text)


def parse_sexpr(text: str) -> Node:
    root = Node()
    stack = [root]
    for m in _TOKEN.finditer(text):
        kind = m.lastgroup
        tok = m.group()
        if kind == "comment":
            continue
        if kind == "string":
            stack[-1].append(tok[1:-1])
        elif kind in ("call", "open"):
            n = Node()
            if kind == "call":
                n.head = tok[:-1]
            stack[-1].append(n)
            stack.append(n)
        elif kind == "close":
            if len(stack) == 1:
                raise ValueError(f"unbalanced ')' at offset {m.start()}")
            stack.pop()
        else:
            stack[-1].append(_atom(tok))
    if len(stack) != 1:
        raise ValueError("unbalanced '(' in technology file")
    return root


def _find(node: Node, head: str) -> list[Node]:
    """All descendants whose head == `head` (depth-first)."""
    out = []
    for c in node:
        if isinstance(c, Node):
            if c.head == head:
                out.append(c)
            out.extend(_find(c, head))
    return out


@dataclass
class Rule:
    """One constraint from the technology file."""

    name: str                 # e.g. minSpacing
    layers: list[str]         # 0, 1 or 2 layer names (order matters for ordered rules)
    value: Any                # number, list, table (list of rows) or dict (antenna models)
    group: str = ""           # constraint group, e.g. "foundry"
    section: str = ""         # spacings / orderedSpacings / spacingTables / ...
    params: dict = field(default_factory=dict)   # 'key value pairs & table header
    purposes: list = field(default_factory=list)  # per layer: purpose name, or None = any geometry purpose
    operator: str = "precedence"                   # operator of the constraint group

    def __post_init__(self):
        if len(self.purposes) != len(self.layers):
            self.purposes = [None] * len(self.layers)

    @property
    def lpps(self) -> list[tuple[str, str | None]]:
        return list(zip(self.layers, self.purposes))

    @property
    def id(self) -> str:
        if not self.layers and self.params.get("model"):
            return f"{self.name}({self.params['model']})"
        return f"{self.name}({','.join(l if p is None else f'{l}:{p}' for l, p in self.lpps)})"

    def to_dict(self) -> dict:
        d = {"id": self.id, "name": self.name, "layers": self.layers,
             "value": self.value, "group": self.group, "section": self.section}
        if any(self.purposes):
            d["purposes"] = self.purposes
        if self.params:
            d["params"] = self.params
        return d


@dataclass
class ViaDef:
    name: str
    layer1: str
    layer2: str
    cut_layer: str
    cut_w: float
    cut_h: float
    rows: int = 1
    cols: int = 1
    cut_space: tuple[float, float] = (0.0, 0.0)
    enc1: tuple[float, float] = (0.0, 0.0)
    enc2: tuple[float, float] = (0.0, 0.0)
    implants: list[tuple[str, tuple[float, float]]] = field(default_factory=list)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class TechFile:
    path: str = ""
    layers: dict[str, int | None] = field(default_factory=dict)   # name -> tech number
    purposes: list[str] = field(default_factory=list)
    lpps: list[tuple[str, str]] = field(default_factory=list)      # priority order
    functions: dict[str, str] = field(default_factory=dict)        # layer -> poly/cut/metal/..
    function_order: list[str] = field(default_factory=list)        # stack order as listed
    routing_dirs: dict[str, str] = field(default_factory=dict)
    via_defs: dict[str, ViaDef] = field(default_factory=dict)
    rules: list[Rule] = field(default_factory=list)
    routing_grids: dict[str, dict[str, float]] = field(default_factory=dict)
    stream_layers: list[tuple[str, str, int, int]] = field(default_factory=list)
    mfg_grid: float | None = None
    groups: list[str] = field(default_factory=list)
    group_operators: dict[str, str] = field(default_factory=dict)
    custom_via_defs: dict[str, dict] = field(default_factory=dict)   # name -> {lib, cell, view, layer1, layer2}
    tech_params: dict[str, Any] = field(default_factory=dict)
    # techLayerProperties: (property, layer, other layer or None, value), e.g.
    # ("sheetResistance", "metal1", None, 0.38), ("areaCap", "metal1", "metal2", 34.0)
    layer_properties: list[tuple[str, str, str | None, float]] = field(default_factory=list)

    def rules_for(self, groups: list[str] | None) -> list[Rule]:
        if not groups:
            return list(self.rules)
        return [r for r in self.rules if r.group in groups]


def _pair(x, default=(0.0, 0.0)) -> tuple[float, float]:
    if isinstance(x, Node) and len(x) >= 2:
        return (float(x[0]), float(x[1]))
    if isinstance(x, Node) and len(x) == 1:
        return (float(x[0]), float(x[0]))
    return default


def _layer_ref(x) -> tuple[str, str | None] | None:
    """Layer reference: "metal1", metal1 or ("metal1" "drawing") -> (layer, purpose|None)."""
    if isinstance(x, str):
        return (str(x), None)
    if isinstance(x, Node) and x.head is None and 1 <= len(x) <= 2 and all(isinstance(i, str) for i in x):
        return (str(x[0]), str(x[1]) if len(x) == 2 else None)
    return None


_RULE_SECTIONS = {
    # IC6 constraint group sections
    "spacings", "orderedSpacings", "spacingTables", "orderedSpacingTables",
    "electrical", "memberConstraintGroups", "placementGrid",
    # IC5 physicalRules sections
    "spacingRules", "orderedSpacingRules", "tableSpacingRules",
}

# constraint parameters that are flags (take no value)
_FLAGS = {
    "coincidentAllowed", "horizontal", "vertical", "centerToCenter", "manhattan", "soft", "hard",
    "sameNet", "sameMetal", "sameVia", "sameMask", "diffMask", "anyCut", "exceptSameMetalOverlap",
    "endSide", "noSharedEdge", "eolOnly", "shortEdgeOnEol", "widthHorizontal", "widthVertical",
    "alignedHorizontal", "alignedVertical", "side", "any", "exceptEolWidth", "noPrl", "sameNeighborCuts",
    "above", "below", "bothAboveBelow", "exactAligned", "paraOverlap", "exceptExactAligned",
}


def _split_params(items: list) -> tuple[dict, list]:
    """Separate 'key [value] parameters from positional values."""
    params: dict = {}
    values = []
    j = 0
    while j < len(items):
        r = items[j]
        if isinstance(r, Sym) and r.startswith("'"):
            key = r[1:]
            nxt = items[j + 1] if j + 1 < len(items) else None
            if key in _FLAGS or nxt is None and j + 1 >= len(items) or (isinstance(nxt, Sym) and nxt.startswith("'")):
                params[key] = True
                j += 1
            else:
                params[key] = list(nxt) if isinstance(nxt, Node) else nxt
                j += 2
            continue
        values.append(r)
        j += 1
    return params, values


def _parse_rule_entry(entry: Node, group: str, section: str) -> Rule | None:
    if not entry or not isinstance(entry[0], str):
        return None
    name = str(entry[0])
    layers: list[str] = []
    purposes: list[str | None] = []
    i = 1
    while i < len(entry):
        if isinstance(entry[i], Sym) and entry[i].startswith("'"):
            break
        ref = _layer_ref(entry[i])
        if ref is None:
            break
        layers.append(ref[0])
        purposes.append(ref[1])
        i += 1
    params, values = _split_params(list(entry[i:]))
    if not layers and not values:
        return None
    if "Table" in section:
        # ( name layers (( "width" nil nil ["length"|"distance" nil nil] ) ['key v ...] [default]) ( table... ) )
        header = values[0] if values else None
        table = values[1] if len(values) > 1 else Node()
        idx = []
        default = None
        if isinstance(header, Node):
            h0 = header[0] if header and isinstance(header[0], Node) else header
            idx = [str(x) for x in h0 if isinstance(x, str)]
            hp, hv = _split_params(list(header[1:]) if h0 is not header else [])
            params.update(hp)
            nums = [x for x in hv if isinstance(x, float)]
            if nums:
                default = nums[0]
        rows = []
        t = list(table) if isinstance(table, Node) else []
        for k in range(0, len(t) - 1, 2):
            key, val = t[k], t[k + 1]
            key = tuple(float(x) for x in key) if isinstance(key, Node) else (float(key),)
            if isinstance(val, (int, float)):
                rows.append([list(key), float(val)])
            elif isinstance(val, Node) and all(isinstance(x, float) for x in val):
                rows.append([list(key), [float(x) for x in val]])
        params.update({"index": idx, "default": default})
        return Rule(name, layers, rows, group, section, params, purposes)
    value: Any = None
    if len(values) == 1:
        v = values[0]
        value = list(v) if isinstance(v, Node) else v
    elif values:
        value = [list(v) if isinstance(v, Node) else v for v in values]
    return Rule(name, layers, value, group, section, params, purposes)


def _parse_antenna_models(sec: Node, group: str) -> list[Rule]:
    """antennaModels( ( "default" antenna( (areaRatio L v ['side]) (diffAreaRatio L v|pwl) ) ... ) )"""
    out = []
    for model in sec:
        if not (isinstance(model, Node) and model and isinstance(model[0], str)):
            continue
        data: dict = {"model": str(model[0]), "layers": {}, "cumulativeMetal": {}, "cumulativeVia": {}, "other": []}
        for blk in model[1:]:
            if not isinstance(blk, Node) or blk.head is None:
                continue
            for e in blk:
                if not (isinstance(e, Node) and e and isinstance(e[0], str)):
                    continue
                kind = str(e[0])
                rest = list(e[1:])
                side = any(isinstance(x, Sym) and x == "'side" for x in rest)
                rest = [x for x in rest if not (isinstance(x, Sym) and x.startswith("'"))]
                layer = None
                if blk.head == "antenna":
                    if not rest or not isinstance(rest[0], str):
                        continue
                    layer, rest = str(rest[0]), rest[1:]
                val = rest[0] if rest else None
                if isinstance(val, Node):
                    val = [[float(a), float(b)] for a, b in val if isinstance(a, float)]
                item = {"value": val, "side": side}
                if blk.head == "antenna":
                    data["layers"].setdefault(layer, {})[kind] = item
                elif blk.head == "cumulativeMetalAntenna":
                    data["cumulativeMetal"][kind] = item
                elif blk.head == "cumulativeViaAntenna":
                    data["cumulativeVia"][kind] = item
                else:
                    data["other"].append(blk.head)
        out.append(Rule("antennaModel", [], data, group, "antennaModels", {"model": data["model"]}))
    return out


def load_techfile(path: str | Path) -> TechFile:
    text = Path(path).read_text(errors="replace")
    root = parse_sexpr(text)
    tf = TechFile(path=str(path))

    for n in _find(root, "techLayers"):
        for e in n:
            if isinstance(e, Node) and e and isinstance(e[0], str):
                num = int(e[1]) if len(e) > 1 and isinstance(e[1], float) else None
                tf.layers[str(e[0])] = num
    for n in _find(root, "techPurposes"):
        for e in n:
            if isinstance(e, Node) and e and isinstance(e[0], str):
                tf.purposes.append(str(e[0]))
    for n in _find(root, "techLayerPurposePriorities"):
        for e in n:
            if isinstance(e, Node) and len(e) >= 2:
                tf.lpps.append((str(e[0]), str(e[1])))
                tf.layers.setdefault(str(e[0]), None)
    for n in _find(root, "functions"):
        for e in n:
            if isinstance(e, Node) and len(e) >= 2:
                tf.functions[str(e[0])] = str(e[1])
                tf.function_order.append(str(e[0]))
    for n in _find(root, "routingDirections"):
        for e in n:
            if isinstance(e, Node) and len(e) >= 2:
                tf.routing_dirs[str(e[0])] = str(e[1])
    for n in _find(root, "streamLayers"):
        for e in n:
            if isinstance(e, Node) and len(e) >= 3 and isinstance(e[0], Node):
                lp = e[0]
                tf.stream_layers.append((str(lp[0]), str(lp[1]) if len(lp) > 1 else "drawing",
                                         int(e[1]), int(e[2])))
    for n in _find(root, "mfgGridResolution"):
        for e in n:
            v = e[0] if isinstance(e, Node) and e else e
            if isinstance(v, float):
                tf.mfg_grid = v
    for n in _find(root, "techLayerProperties"):
        for e in n:
            if isinstance(e, Node) and len(e) >= 3 and isinstance(e[0], str) and isinstance(e[-1], float):
                names = [str(x) for x in e[1:-1]]
                if 1 <= len(names) <= 2:
                    tf.layer_properties.append((str(e[0]), names[0], names[1] if len(names) > 1 else None, e[-1]))
    for n in _find(root, "techParams"):
        for e in n:
            if isinstance(e, Node) and len(e) >= 2 and isinstance(e[0], str):
                tf.tech_params[str(e[0])] = list(e[1]) if isinstance(e[1], Node) else e[1]

    def resolve(node):
        """Replace techParam("name") calls by their value, in place."""
        for k, c in enumerate(node):
            if isinstance(c, Node):
                if c.head == "techParam" and c and str(c[0]) in tf.tech_params:
                    node[k] = tf.tech_params[str(c[0])]
                else:
                    resolve(c)

    if tf.tech_params:
        resolve(root)
    for n in _find(root, "customViaDefs"):
        for e in n:
            if isinstance(e, Node) and len(e) >= 6 and all(isinstance(x, str) for x in e[:6]):
                tf.custom_via_defs[str(e[0])] = {"lib": str(e[1]), "cell": str(e[2]), "view": str(e[3]),
                                                 "layer1": str(e[4]), "layer2": str(e[5])}
    for n in _find(root, "standardViaDefs"):
        for e in n:
            if not (isinstance(e, Node) and len(e) >= 5 and isinstance(e[3], Node)):
                continue
            cut = e[3]
            rc = e[4] if isinstance(e[4], Node) else Node()
            vd = ViaDef(str(e[0]), str(e[1]), str(e[2]), str(cut[0]), float(cut[1]), float(cut[2]))
            if len(rc) >= 2:
                vd.rows, vd.cols = int(rc[0]), int(rc[1])
            if len(rc) >= 3:
                vd.cut_space = _pair(rc[2])
            if len(e) > 5:
                vd.enc1 = _pair(e[5])
            if len(e) > 6:
                vd.enc2 = _pair(e[6])
            k = 10
            while k + 1 < len(e) and isinstance(e[k], str):
                vd.implants.append((str(e[k]), _pair(e[k + 1])))
                k += 2
            tf.via_defs[vd.name] = vd

    def take_sections(container: Node, group: str, operator: str = "precedence"):
        first = len(tf.rules)
        for sec in container:
            if not isinstance(sec, Node) or sec.head is None:
                continue
            if sec.head == "antennaModels":
                tf.rules.extend(_parse_antenna_models(sec, group))
            elif sec.head == "routingGrids":
                for e in sec:
                    if isinstance(e, Node) and len(e) >= 3:
                        tf.routing_grids.setdefault(str(e[1]), {})[str(e[0])] = float(e[2])
            elif sec.head in _RULE_SECTIONS or sec.head.endswith(("Spacings", "Rules", "Tables")):
                for e in sec:
                    if isinstance(e, Node) and e.head is None:
                        r = _parse_rule_entry(e, group, sec.head)
                        if r:
                            tf.rules.append(r)
        for r in tf.rules[first:]:
            r.operator = operator

    for cg in _find(root, "constraintGroups"):
        for g in cg:
            if isinstance(g, Node) and g and isinstance(g[0], str):
                op = next((str(x)[1:] for x in g[1:5] if isinstance(x, Sym) and x in ("'and", "'or", "'precedence")),
                          "precedence")
                tf.groups.append(str(g[0]))
                tf.group_operators[str(g[0])] = op
                take_sections(g, str(g[0]), op)
    for pr in _find(root, "physicalRules"):
        tf.groups.append("physicalRules")
        take_sections(pr, "physicalRules")
    return tf


def load_layermap(path: str | Path) -> list[tuple[str, str, int, int]]:
    """Virtuoso stream layer map: `layer purpose gdsLayer gdsDatatype` per line."""
    out = []
    for line in Path(path).read_text(errors="replace").splitlines():
        line = line.split("#")[0].split(";")[0].strip()
        p = line.split()
        if len(p) >= 4 and p[2].lstrip("-").isdigit() and p[3].lstrip("-").isdigit():
            out.append((p[0], p[1], int(p[2]), int(p[3])))
    return out
