"""Command-line client for a running virtmock MCP server.

    virtmock tools --url http://127.0.0.1:8765/mcp            # the server's usage notes, tool names, one-line descriptions
    virtmock tools run_drc --url ...                          # full description and parameters of one tool
    virtmock call design_status '{"design": "d"}' --url ...   # call a tool, print its answer
    virtmock call layout_add_shapes @shapes.json --url ...    # arguments from a file ('-' = standard input)

Why it exists: (1) shell scripts and agents that cannot attach an MCP server
natively can still use exactly the tools an MCP agent sees, and their calls
land in the same activity log (source "mcp"); (2) it is a quick way to check a
server by hand.

The URL can also be given in the environment variable VIRTMOCK_URL.
Exit status: 0 = the tool answered, 1 = the tool reported an error (its text is
printed on standard error), 2 = bad usage or the server could not be reached.
Pictures returned by a tool are written to --out-dir (default: the current
directory) and their path is printed.
"""
from __future__ import annotations

import argparse
import asyncio
import base64
import json
import os
import sys
from pathlib import Path
from typing import Any

DEFAULT_URL = "http://127.0.0.1:8765/mcp"


def _transport():
    try:                                        # mcp >= 2
        from mcp.client.streamable_http import streamable_http_client as f
    except ImportError:                         # mcp 1.x
        from mcp.client.streamable_http import streamablehttp_client as f
    return f


async def _with_session(url: str, fn):
    from mcp import ClientSession
    async with _transport()(url) as streams:
        async with ClientSession(streams[0], streams[1]) as s:
            await s.initialize()
            return await fn(s)


def server_instructions(url: str) -> str:
    """The usage notes the server sends to every MCP client when it connects."""
    from mcp import ClientSession

    async def go():
        async with _transport()(url) as streams:
            async with ClientSession(streams[0], streams[1]) as s:
                return getattr(await s.initialize(), "instructions", None) or ""
    return asyncio.run(go())


def list_tools(url: str) -> list[dict]:
    """[{name, description, parameters (JSON schema)}] of the server at `url`."""
    async def go(s):
        res = await s.list_tools()
        return [{"name": t.name, "description": t.description or "",
                 "parameters": getattr(t, "inputSchema", None) or getattr(t, "input_schema", None) or {}}
                for t in res.tools]
    return asyncio.run(_with_session(url, go))


def call_tool(url: str, name: str, arguments: dict | None = None) -> dict:
    """Call one tool. Returns {"error": bool, "text": str, "images": [(mime, bytes)]}."""
    async def go(s):
        res = await s.call_tool(name, arguments or {})
        err = getattr(res, "isError", None)
        err = getattr(res, "is_error", False) if err is None else err
        text, images = [], []
        for c in res.content:
            if c.type == "text":
                text.append(c.text)
            elif c.type == "image":
                mime = getattr(c, "mimeType", None) or getattr(c, "mime_type", None) or "image/png"
                images.append((mime, base64.b64decode(c.data)))
        return {"error": bool(err), "text": "\n".join(text), "images": images}
    return asyncio.run(_with_session(url, go))


def _read_args(spec: str | None) -> dict:
    if not spec:
        return {}
    if spec == "-":
        spec = sys.stdin.read()
    elif spec.startswith("@"):
        spec = Path(spec[1:]).read_text()
    try:
        val = json.loads(spec)
    except json.JSONDecodeError as e:
        raise SystemExit(f"error: the arguments are not valid JSON ({e}). "
                         "Give one JSON object, e.g. '{\"design\": \"d\"}', or @file.json, or - for standard input.")
    if not isinstance(val, dict):
        raise SystemExit("error: the arguments must be a JSON object, e.g. '{\"design\": \"d\"}'")
    return val


def _signature(t: dict) -> str:
    """name(required, optional=default) from the tool's parameter schema."""
    props, req = t["parameters"].get("properties", {}), set(t["parameters"].get("required", []))
    return t["name"] + "(" + ", ".join(k if k in req else f"{k}={json.dumps(v.get('default'))}"
                                       for k, v in props.items()) + ")"


def _describe(t: dict) -> str:
    props = t["parameters"].get("properties", {})
    req = set(t["parameters"].get("required", []))
    lines = [_signature(t), "", t["description"].strip(), "", "parameters:"]
    for k, v in props.items():
        typ = v.get("type") or "/".join(x.get("type", "?") for x in v.get("anyOf", [])) or "any"
        extra = "required" if k in req else f"default {json.dumps(v.get('default'))}"
        lines.append(f"  {k}: {typ} ({extra})")
    if not props:
        lines.append("  (none)")
    return "\n".join(lines)


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(prog="virtmock", description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    t = sub.add_parser("tools", help="list the tools of a running server, or describe one")
    t.add_argument("tool", nargs="?")
    t.add_argument("--json", action="store_true", help="print the raw list with parameter schemas")
    c = sub.add_parser("call", help="call a tool of a running server")
    c.add_argument("tool")
    c.add_argument("arguments", nargs="?", help="JSON object, @file.json or - (standard input)")
    c.add_argument("--out-dir", default=".", help="where returned pictures are written")
    for p in (t, c):
        p.add_argument("--url", default=os.environ.get("VIRTMOCK_URL", DEFAULT_URL))
    a = ap.parse_args(argv)
    try:
        if a.cmd == "tools":
            tools = list_tools(a.url)
            if a.json:
                print(json.dumps(tools, indent=1))
            elif a.tool:
                hit = [x for x in tools if x["name"] == a.tool]
                if not hit:
                    print(f"error: no tool named {a.tool!r}; tools: {', '.join(x['name'] for x in tools)}", file=sys.stderr)
                    return 2
                print(_describe(hit[0]))
            else:
                # a native MCP client is shown these notes on connecting; print them for the same effect
                note = server_instructions(a.url).strip()
                if note:
                    print(note + "\n\nTools ('virtmock tools NAME' shows the full description and parameters):\n")
                for x in tools:
                    first = (x["description"].strip().splitlines() or [""])[0]
                    print(f"{_signature(x)}\n    {first}")
            return 0
        res = call_tool(a.url, a.tool, _read_args(a.arguments))
    except SystemExit:
        raise
    except BaseException as e:                  # connection problems arrive wrapped in exception groups
        msg = _root_message(e)
        print(f"error: could not talk to the server at {a.url}: {msg}\n"
              "Is it running?  virtmock-mcp --transport streamable-http --port 8765", file=sys.stderr)
        return 2
    for i, (mime, data) in enumerate(res["images"]):
        ext = mime.split("/")[-1].replace("svg+xml", "svg")
        out = Path(a.out_dir) / f"{a.tool}{'' if i == 0 else '_' + str(i)}.{ext}"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(data)
        print(f"picture written to {out}")
    if res["error"]:
        print(res["text"], file=sys.stderr)
        return 1
    if res["text"]:
        print(res["text"])
    return 0


def _root_message(e: BaseException) -> str:
    while getattr(e, "exceptions", None):
        e = e.exceptions[0]
    return f"{type(e).__name__}: {e}"
