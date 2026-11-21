"""`rhythmock tool NAME key=value ...`: every tool an agent has over MCP, from the
command line, so a script can do anything an agent can (a whole design from
scratch, or one step of it).

The tools come from the same table as the MCP server and the web UI
(tools.build_tools), with the same argument checks, so the three never differ.
The person at the command line is the owner: the helper tools (auto_place,
add_power_straps, auto_route) are always there, and the owner's obstacles can
be changed even when they are frozen for agents. Every call is written to the
workspace's activity log with source "cli".

Arguments are key=value. A value is read as JSON when it is valid JSON
(numbers, true/false/null, [lists], {objects}, "strings"), else as plain text;
for a text argument the text is always kept as written (design=007 stays
"007"). key=@file.json reads the value from a JSON file. --args '{...}' (or
--args @file.json) gives them all at once.
"""
from __future__ import annotations

import inspect
import json
import time
from pathlib import Path

from .api import ApiError
from .tools import check_arguments, usage


class ToolUsageError(Exception):
    pass


def _text_param(par: inspect.Parameter) -> bool:
    ann = par.annotation if isinstance(par.annotation, str) else getattr(par.annotation, "__name__", "")
    return ann.replace(" ", "") in ("str", "str|None", "Optional[str]")


def _load_json(text: str, what: str):
    try:
        if text.startswith("@"):
            return json.loads(Path(text[1:]).expanduser().read_text(encoding="utf-8"))
        return json.loads(text)
    except (OSError, ValueError) as e:
        raise ToolUsageError(f"{what}: {e}") from None


def parse_arguments(fn, items: list[str], args_json: str | None = None) -> dict:
    params = inspect.signature(fn).parameters
    out = dict(_load_json(args_json, "--args") if args_json else {})
    for item in items:
        if "=" not in item:
            raise ToolUsageError(f'"{item}" is not key=value. Usage: {usage(fn)}')
        key, text = item.split("=", 1)
        par = params.get(key)
        if text.startswith("@"):
            out[key] = _load_json(text, key)
        elif par is not None and _text_param(par):
            out[key] = text
        else:
            try:
                out[key] = json.loads(text)
            except ValueError:
                out[key] = text
    return out


def describe(tools: dict, name: str) -> str:
    fn = tools[name]
    return f"{usage(fn)}\n\n{inspect.getdoc(fn) or ''}"


def listing(tools: dict) -> list[dict]:
    return [{"name": n, "usage": usage(fn), "summary": (inspect.getdoc(fn) or "").split("\n")[0]}
            for n, fn in tools.items()]


def call(S, tools: dict, name: str, arguments: dict):
    """Run one tool as the owner; logs it like the MCP server and the web UI do."""
    if name not in tools:
        near = [n for n in tools if name.split("_")[0] in n] or list(tools)
        raise ToolUsageError(f'no tool "{name}"; e.g. {", ".join(near[:8])} (rhythmock tool --list shows all)')
    fn = tools[name]
    problem = check_arguments(fn, arguments)
    if problem:
        S.log_call("cli", name, arguments, False, problem, 0.0)
        raise ToolUsageError(problem)
    t0 = time.perf_counter()
    try:
        if name in ("constraint_add", "constraint_remove"):
            lay = S.lay(arguments["design"], create=name == "constraint_add")
            frozen, lay.constraints_frozen = lay.constraints_frozen, False
            try:
                res = fn(**arguments)
            finally:
                lay.constraints_frozen = frozen
                S._save(arguments["design"])
        else:
            allow, S.allow_auto = S.allow_auto, True
            try:
                res = fn(**arguments)
            finally:
                S.allow_auto = allow
        if getattr(fn, "returns_image", False):
            res = {"image": str(res)}
    except (ApiError, KeyError, TypeError, ValueError) as e:
        S.log_call("cli", name, arguments, False, str(e), (time.perf_counter() - t0) * 1000)
        raise
    S.log_call("cli", name, arguments, True, None, (time.perf_counter() - t0) * 1000)
    return res
