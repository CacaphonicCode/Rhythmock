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


def relay_dir(port: int):
    from .userdata import user_data
    return user_data() / "agents" / f"relay-{port}"


def relay_file(port: int, pid: int | None = None):
    """One run's request to borrow the page's address `port`: several runs may borrow it at
    once (a test battery runs a program connected once side by side); the page tells their
    calls apart (route)."""
    return relay_dir(port) / f"{pid or _os.getpid()}.json"


def start_relay(port: int, to: int, why: str):
    """In an agent run: ask the page holding `port` to pass this run's requests on to `to`."""
    token = _os.environ.get(RELAY_ENV, "").split(":", 1)[-1]
    f = relay_file(port)
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"{f.name}.tmp")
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


def offer_relay():
    """In the page: offer its address to test batteries started from a terminal too (they
    read the token from the page's relay folder, which only its owner's processes can), so
    that they run a program connected once side by side as the page's own batteries do."""
    if serving_port is None:
        return
    token = _secrets.token_hex(12)
    _tokens.add(token)
    d = relay_dir(serving_port)
    d.mkdir(parents=True, exist_ok=True)
    f = d / "offer.txt"
    f.write_text(_json.dumps({"token": token, "pid": _os.getpid()}))
    try:
        f.chmod(0o600)
    except OSError:
        pass


def borrow_offer(port: int) -> bool:
    """In a test battery started from a terminal while the page holds `port`: take the page's
    offer, so this battery's runs borrow its address as if the page had started it."""
    if relay_offered(port):
        return True
    try:
        r = _json.loads((relay_dir(port) / "offer.txt").read_text())
    except (OSError, ValueError):
        return False
    if not (r.get("token") and _alive(r.get("pid"))):
        return False
    _os.environ[RELAY_ENV] = f"{port}:{r['token']}"
    return True


def relay_targets() -> dict[int, dict]:
    """In the page: the runs borrowing its address now, {the run's process id: its request}."""
    if serving_port is None or not _tokens:
        return {}
    out = {}
    for f in sorted(relay_dir(serving_port).glob("*.json")) if relay_dir(serving_port).is_dir() else []:
        try:
            r = _json.loads(f.read_text())
        except (OSError, ValueError):
            continue
        if r.get("token") in _tokens and _alive(r.get("pid")) and isinstance(r.get("to"), int):
            out[int(r["pid"])] = r
    return out


def relay_target() -> int | None:
    """In the page: the port its MCP requests go to when one run borrows its address."""
    t = relay_targets()
    return next(iter(t.values()))["to"] if len(t) == 1 else None


_sessions: dict[str, int] = {}       # MCP session id -> the port of the run whose server made it


def remember_session(session: str, to: int):
    _sessions[session] = to


def route(client: tuple | None, session: str | None) -> int | None:
    """In the page: where one request at its address goes while runs borrow it. A request
    in an MCP session goes to the run whose server made the session; a first request (no
    session yet) to the run that started the calling program: the process that opened the
    connection, followed up through its parents to a run that borrows the address
    (Linux: /proc). One run borrowing: that one. None: it cannot be told."""
    targets = relay_targets()
    if not targets:
        return None
    ports = {r["to"] for r in targets.values()}
    if session and _sessions.get(session) in ports:
        return _sessions[session]
    if len(targets) == 1:
        return next(iter(ports))
    pid = caller_pid(client[1], serving_port) if client and client[1] else None
    for _ in range(64):
        if not pid or pid <= 1:
            return None
        if pid in targets:
            return targets[pid]["to"]
        pid = _parent(pid)
    return None


def routes_by_caller() -> bool:
    """Can the page tell which process made a request (so runs of a program connected once
    can go side by side)? Linux and WSL: yes, from /proc."""
    return _os.path.exists("/proc/net/tcp")


def caller_pid(client_port: int, server_port: int) -> int | None:
    """The process that holds the connection from `client_port` to `server_port` (Linux)."""
    inode = None
    for table in ("/proc/net/tcp", "/proc/net/tcp6"):
        try:
            lines = open(table).read().splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            try:
                local, remote = int(parts[1].rsplit(":", 1)[1], 16), int(parts[2].rsplit(":", 1)[1], 16)
            except (IndexError, ValueError):
                continue
            if local == client_port and remote == server_port:
                inode = parts[9]
                break
        if inode:
            break
    if not inode or inode == "0":
        return None
    target = f"socket:[{inode}]"
    for pid in _os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            for fd in _os.listdir(f"/proc/{pid}/fd"):
                if _os.readlink(f"/proc/{pid}/fd/{fd}") == target:
                    return int(pid)
        except OSError:
            continue
    return None


def _parent(pid: int) -> int | None:
    try:
        stat = open(f"/proc/{pid}/stat").read()
        return int(stat.rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return None


def relaying() -> str | None:
    """In the page: why its address is lent out now (for refusing the page's own agent tasks)."""
    t = relay_targets()
    if not t:
        return None
    whys = [r.get("why") or "a test" for r in t.values()]
    return whys[0] if len(whys) == 1 else f"{len(whys)} test runs ({whys[0]}, ...)"
