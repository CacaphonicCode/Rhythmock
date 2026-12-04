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
