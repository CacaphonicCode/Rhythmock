"""Turning away agent tool calls for a while, in this process's MCP server.

Used while the page verifies an agent program (`rhythmock agent verify` started from the
AI agents tab). The program under test is given its run's own address; if it ignored that
and fell back to the fixed address it was connected to once, it would reach the page's
server, which `pixi run ui` runs in this same process, and could change the page's open
workspace. While paused, every tool call that arrives here is refused with the reason,
and counted: a call during the test is evidence that the program ignored its address.
"""
from __future__ import annotations

import threading
import time

_lock = threading.Lock()
_state: dict = {"why": None, "refused": []}
serving_port: int | None = None        # the port this process's MCP server listens on (server.main)


def start(why: str):
    with _lock:
        if _state["why"]:
            raise RuntimeError("agent calls are already being turned away")
        _state.update(why=why, refused=[])


def stop() -> list[dict]:
    """End the pause; the calls that were turned away during it."""
    with _lock:
        refused = _state["refused"]
        _state.update(why=None, refused=[])
        return refused


def refusing() -> str | None:
    """The reason, while calls are turned away; else None."""
    return _state["why"]


def note(tool: str):
    with _lock:
        _state["refused"].append({"tool": tool, "time": time.time()})


def refused() -> list[dict]:
    with _lock:
        return list(_state["refused"])


# ------------------------------------------------------------------ relaying the fixed address
# A program connected to rhythmock once (Antigravity) always reaches the fixed address, which
# the page holds. So that such a program can still be tested from the page (a test battery,
# Verify), the page lends its address to the test: it gives the job it starts a token (in the
# environment, RELAY_ENV), the job's agent run starts its own server on a free port and writes
# a relay file naming that port and the token, and while that file is there and its writer
# lives, the page passes every MCP request at its address on to that port (server._relaying_app).
# The run's own server answers, so its log, limits and counts are as for any run. The page
# honours only tokens it gave out itself, so a file left behind, or one from another page,
# relays nothing.
import json as _json
import os as _os
import secrets as _secrets

RELAY_ENV = "RHYTHMOCK_PAGE_RELAY"
_tokens: set[str] = set()
_written: list = []                    # the relay file this process wrote (an agent run)


def relay_env() -> dict:
    """For a job the page starts: the token that lets its runs borrow the page's address.
    Empty when this process serves no MCP address."""
    if serving_port is None:
        return {}
    token = _secrets.token_hex(12)
    _tokens.add(token)
    return {RELAY_ENV: f"{serving_port}:{token}"}


def relay_offered(port: int) -> bool:
    """In a job the page started: may its runs borrow the page's address `port`?"""
    v = _os.environ.get(RELAY_ENV, "")
    return v.split(":", 1)[0] == str(port) and ":" in v


def relay_file(port: int):
    from .userdata import user_data
    return user_data() / "agents" / f"relay-{port}.json"


def start_relay(port: int, to: int, why: str):
    """In an agent run: ask the page holding `port` to pass its requests on to `to`."""
    token = _os.environ.get(RELAY_ENV, "").split(":", 1)[-1]
    f = relay_file(port)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"{f.name}.tmp{_os.getpid()}")
    tmp.write_text(_json.dumps({"token": token, "to": to, "pid": _os.getpid(), "why": why, "since": time.time()}))
    _os.replace(tmp, f)
    _written.append(f)


def end_relay():
    """In an agent run: stop borrowing (the file is removed only if this process wrote it)."""
    while _written:
        f = _written.pop()
        try:
            if _json.loads(f.read_text()).get("pid") == _os.getpid():
                f.unlink()
        except (OSError, ValueError):
            pass


def _alive(pid) -> bool:
    try:
        _os.kill(int(pid), 0)
        return True
    except (OSError, ValueError, TypeError):
        return False


def relay_target() -> int | None:
    """In the page: the port its MCP requests are passed on to now, or None."""
    if serving_port is None or not _tokens:
        return None
    try:
        r = _json.loads(relay_file(serving_port).read_text())
    except (OSError, ValueError):
        return None
    if r.get("token") in _tokens and _alive(r.get("pid")) and isinstance(r.get("to"), int):
        return r["to"]
    return None


def relaying() -> str | None:
    """In the page: why its address is lent out now (for refusing the page's own agent tasks)."""
    if relay_target() is None:
        return None
    try:
        return _json.loads(relay_file(serving_port).read_text()).get("why") or "a test"
    except (OSError, ValueError):
        return "a test"
