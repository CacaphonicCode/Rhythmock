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
    layers: list[str]         # 1 or 2 layer names (order matters for ordered rules)
    value: Any                # number, or table (list) for spacingTables
    group: str = ""           # constraint group, e.g. "foundry"
    section: str = ""         # spacings / orderedSpacings / spacingTables / ...
    params: dict = field(default_factory=dict)   # 'key value pairs & table header

    @property
    def id(self) -> str:
        return f"{self.name}({','.join(self.layers)})"

    def to_dict(self) -> dict:
        return {"id": self.id, "name": self.name, "layers": self.layers,
                "value": self.value, "group": self.group, "section": self.section,
                **({"params": self.params} if self.params else {})}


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


def _layer_name(x) -> str | None:
    """Layer reference: "metal1", metal1 or ("metal1" "drawing")."""
    if isinstance(x, str):
        return str(x)
    if isinstance(x, Node) and x and all(isinstance(i, str) for i in x) and len(x) <= 2:
        return str(x[0])
    return None


_RULE_SECTIONS = {
    # IC6 constraint group sections
    "spacings", "orderedSpacings", "spacingTables", "orderedSpacingTables",
    "antennaModels", "electrical", "memberConstraintGroups", "placementGrid",
    # IC5 physicalRules sections
    "spacingRules", "orderedSpacingRules", "tableSpacingRules",
}


def _parse_rule_entry(entry: Node, group: str, section: str) -> Rule | None:
    if not entry or not isinstance(entry[0], str):
        return None
    name = str(entry[0])
    layers: list[str] = []
    i = 1
    while i < len(entry):
        ln = _layer_name(entry[i])
        if ln is None or (isinstance(entry[i], Sym) and entry[i].startswith("'")):
            break
        layers.append(ln)
        i += 1
    rest = list(entry[i:])
    params: dict = {}
    values = []
    j = 0
    while j < len(rest):
        r = rest[j]
        if isinstance(r, Sym) and r.startswith("'"):
            params[r[1:]] = rest[j + 1] if j + 1 < len(rest) else True
            j += 2
            continue
        values.append(r)
        j += 1
    if not layers and not values:
        return None
    if "Table" in section:
        # ( name layers (( "width" nil nil ["length" nil nil] ) [default]) ( table... ) )
        header = values[0] if values else None
        table = values[1] if len(values) > 1 else Node()
        idx = []
        default = None
        if isinstance(header, Node):
            h0 = header[0] if header and isinstance(header[0], Node) else header
            idx = [str(x) for x in h0 if isinstance(x, str)]
            if len(header) > 1 and isinstance(header[1], float):
                default = header[1]
        rows = []
        t = list(table) if isinstance(table, Node) else []
        for k in range(0, len(t) - 1, 2):
            key, val = t[k], t[k + 1]
            key = tuple(float(x) for x in key) if isinstance(key, Node) else (float(key),)
            if isinstance(val, (int, float)):
                rows.append([list(key), float(val)])
        params.update({"index": idx, "default": default})
        return Rule(name, layers, rows, group, section, params)
    value: Any = None
    if len(values) == 1:
        v = values[0]
        value = list(v) if isinstance(v, Node) else v
    elif values:
        value = [list(v) if isinstance(v, Node) else v for v in values]
    return Rule(name, layers, value, group, section, params)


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

    def take_sections(container: Node, group: str):
        for sec in container:
            if not isinstance(sec, Node) or sec.head is None:
                continue
            if sec.head == "routingGrids":
                for e in sec:
                    if isinstance(e, Node) and len(e) >= 3:
                        tf.routing_grids.setdefault(str(e[1]), {})[str(e[0])] = float(e[2])
            elif sec.head in _RULE_SECTIONS or sec.head.endswith(("Spacings", "Rules", "Tables")):
                for e in sec:
                    if isinstance(e, Node) and e.head is None:
                        r = _parse_rule_entry(e, group, sec.head)
                        if r:
                            tf.rules.append(r)

    for cg in _find(root, "constraintGroups"):
        for g in cg:
            if isinstance(g, Node) and g and isinstance(g[0], str):
                tf.groups.append(str(g[0]))
                take_sections(g, str(g[0]))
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
