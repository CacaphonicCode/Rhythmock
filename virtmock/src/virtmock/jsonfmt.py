"""Compact but readable JSON for tool answers.

`json.dumps(indent=...)` puts every number of a bounding box on its own line;
an agent pays for each of those lines. `compact()` keeps any list or object
that fits into `width` characters on one line and only breaks the larger ones,
so a list of rules or shapes becomes one line per rule or shape. The output is
ordinary JSON.
"""
from __future__ import annotations

import json
from typing import Any


def compact(obj: Any, width: int = 200) -> str:
    def one(o) -> str:
        return json.dumps(o, separators=(", ", ": "), default=str)

    def fmt(o, level: int) -> str:
        if not isinstance(o, (dict, list)) or not o:
            return one(o)
        flat = one(o)
        if len(flat) + level <= width:
            return flat
        pad, end = " " * (level + 1), " " * level
        if isinstance(o, dict):
            items = [f"{pad}{json.dumps(str(k))}: {fmt(v, level + 1)}" for k, v in o.items()]
            return "{\n" + ",\n".join(items) + "\n" + end + "}"
        return "[\n" + ",\n".join(pad + fmt(v, level + 1) for v in o) + "\n" + end + "]"

    return fmt(obj, 0)
