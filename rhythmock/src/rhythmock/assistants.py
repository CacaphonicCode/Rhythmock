"""Assistants: AI agent programs the web UI can start on request, from any provider.

rhythmock knows nothing about providers. `assistants.toml` lists programs by name
and command line; `{prompt}` marks where the request goes (as one argument, never
through a shell). Without `{prompt}` the request is written to the program's
standard input. The program is expected to be connected to rhythmock's MCP server
(its own configuration), so it reads and changes designs through the same tools as
any agent: its edits appear live, count as an agent's, and can be undone.

    [[assistant]]
    name = "My agent"
    command = ["my-agent", "--print", "{prompt}"]
    # cwd = "/some/folder"      working folder (default: where rhythmock runs)
    # timeout_s = 1800          stopped after this long
    # context = true            prepend what the owner has open (design, selection, MCP URL)
    # check = ["my-agent", "mcp", "list"]   health check: is it connected to rhythmock?
    # setup = "my-agent mcp add rhythmock {mcp_url}"   shown when that check fails
    # install = "https://example.com/my-agent"         shown when the program is missing
    # files = { ".my-agent/mcp.json" = '{"rhythmock": {"url": "{mcp_url}"}}' }
    #                           written into the program's working folder before each run
    # env = { MY_AGENT_FLAG = "1" }                     set for the program

Placeholders in `command` (and `check`, `setup`): {prompt}, {design}, {mcp_url}; in
`files` and `env`: {mcp_url}. The same
values are in the environment as RHYTHMOCK_PROMPT, RHYTHMOCK_DESIGN, RHYTHMOCK_MCP_URL.

Health check (`health`): is the program on PATH, does it start (`--version`), and is it
connected to rhythmock (the `check` command exits 0 and mentions "rhythmock"; a command
that contains {mcp_url} passes the connection itself). Only a test run shows whether the
agent may really use the tools, so `Runner.start(..., test=True)` asks it to call
`list_designs` once, and the run's `calls` (from the activity log) give the answer. Every
run reports the agent calls made while it ran, and warns when there were none: an agent
program that is not connected, or not allowed to use the tools, usually still exits 0.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path

try:
    import tomllib
except ModuleNotFoundError:                     # Python 3.10
    import tomli as tomllib

MAX_LINES = 5000
CHECK_TIMEOUT_S = 20

TEST_REQUEST = ("This is a connection test from rhythmock's Assistant tab. Call the rhythmock tool "
                "list_designs exactly once, change nothing, and reply with one line: the number of designs.")

NO_CALLS = ("The assistant made no rhythmock calls. If you expected it to look at or change a design: "
            "it may not be connected to rhythmock, or its program may have refused it the rhythmock tools "
            "(permission). Such refusals usually do not show as an error; press Check and Test.")


class AssistantError(Exception):
    pass


def load(path: Path) -> list[dict]:
    """The assistants listed in `path`; [] when the file does not exist."""
    if not path.exists():
        return []
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise AssistantError(f"{path}: {e}") from e
    out, names = [], set()
    for i, a in enumerate(data.get("assistant", []), 1):
        name, cmd = a.get("name"), a.get("command")
        if not isinstance(name, str) or not name.strip():
            raise AssistantError(f"{path}: assistant {i} has no name")
        if not (isinstance(cmd, list) and cmd and all(isinstance(c, str) for c in cmd)):
            raise AssistantError(f'{path}: assistant "{name}": command must be a list of strings, '
                                 'e.g. ["my-agent", "--print", "{prompt}"]')
        if name in names:
            raise AssistantError(f'{path}: two assistants are called "{name}"')
        names.add(name)
        check = a.get("check")
        if check is not None and not (isinstance(check, list) and check and all(isinstance(c, str) for c in check)):
            raise AssistantError(f'{path}: assistant "{name}": check must be a list of strings, '
                                 'e.g. ["my-agent", "mcp", "list"]')
        from .agentlog import FORMATS
        fmt = a.get("output", "text")
        if fmt not in FORMATS:
            raise AssistantError(f'{path}: assistant "{name}": output must be one of {", ".join(FORMATS)} '
                                 f'(the format its command writes; "text" when unsure)')
        margs = a.get("model_args")
        if margs is not None and not (isinstance(margs, list) and all(isinstance(c, str) for c in margs)):
            raise AssistantError(f'{path}: assistant "{name}": model_args must be a list of strings, '
                                 'e.g. ["--model", "{model}"]')
        listed = a.get("models")
        if listed is not None and not (isinstance(listed, list) and all(isinstance(c, str) for c in listed)):
            raise AssistantError(f'{path}: assistant "{name}": models must be a list of strings, e.g. ["opus", "sonnet"]')
        mcmd = a.get("models_command")
        if mcmd is not None and not (isinstance(mcmd, list) and mcmd and all(isinstance(c, str) for c in mcmd)):
            raise AssistantError(f'{path}: assistant "{name}": models_command must be a command as a list, '
                                 'e.g. ["opencode", "models"]')
        levels = a.get("efforts")
        if levels is not None and not (isinstance(levels, list) and all(isinstance(c, str) for c in levels)):
            raise AssistantError(f'{path}: assistant "{name}": efforts must be a list of strings, e.g. ["low", "high"]')
        in_model = a.get("effort_in_model")
        if in_model is not None and not (isinstance(in_model, str) and "{effort}" in in_model):
            raise AssistantError(f'{path}: assistant "{name}": effort_in_model must be a text with {{effort}} in it, '
                                 'e.g. "#{effort}"')
        eargs = a.get("effort_args")
        if eargs is not None and not (isinstance(eargs, list) and all(isinstance(c, str) for c in eargs)):
            raise AssistantError(f'{path}: assistant "{name}": effort_args must be a list of strings, '
                                 'e.g. ["--effort", "{effort}"]')
        rargs = a.get("resume_args")
        if rargs is not None and not (isinstance(rargs, list) and all(isinstance(c, str) for c in rargs)
                                      and any("{session}" in c for c in rargs)):
            raise AssistantError(f'{path}: assistant "{name}": resume_args must be a list of strings with '
                                 '{{session}} in one, e.g. ["--resume", "{{session}}"]')
        files, env = a.get("files") or {}, a.get("env") or {}
        if not (isinstance(files, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in files.items())):
            raise AssistantError(f'{path}: assistant "{name}": files must name each file and its text, '
                                 'e.g. files = {{ "opencode.json" = \'{{...}}\' }}')
        for f in files:
            if Path(f).is_absolute() or ".." in Path(f).parts:
                raise AssistantError(f'{path}: assistant "{name}": files: {f!r} must be a path inside the working '
                                     'folder, e.g. ".gemini/settings.json"')
        if not (isinstance(env, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in env.items())):
            raise AssistantError(f'{path}: assistant "{name}": env must name each setting and its text, '
                                 'e.g. env = {{ MY_FLAG = "1" }}')
        verified = a.get("verified")
        if verified is not None and not isinstance(verified, str):
            raise AssistantError(f'{path}: assistant "{name}": verified must be a string, e.g. '
                                 '"2.1.330 (Claude Code), 2026-11-21"')
        out.append({"name": name, "command": cmd, "cwd": a.get("cwd"), "timeout_s": float(a.get("timeout_s", 1800)),
                    "output": fmt, "verified": verified or recorded_verifications().get(name),
                    "context": bool(a.get("context", True)), "check": check, "model_args": margs, "effort_args": eargs,
                    "resume_args": rargs, "model_names_carry_effort": bool(a.get("model_names_carry_effort")),
                    "models": list(listed or []), "models_command": mcmd, "efforts": list(levels or []),
                    "effort_in_model": in_model, "files": dict(files), "env": dict(env),
                    "setup": str(a.get("setup", "")), "install": str(a.get("install", "")),
                    "found": bool(shutil.which(cmd[0]) or Path(cmd[0]).is_file())})
    return out


def verified_file() -> Path:
    """Where `rhythmock agent verify --record` (and Verify on the page) keeps what passed:
    read with whichever agent list is in use, so a result survives going back to the
    default list and updates of it."""
    from .userdata import user_data
    return user_data() / "agents" / "verified.toml"


def _verified_tables() -> dict:
    try:
        data = tomllib.loads(verified_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return {t: {k: v for k, v in (data.get(t) or {}).items() if isinstance(v, str)} for t in ("verified", "resume")}


def recorded_verifications() -> dict:
    return _verified_tables().get("verified", {})


def resume_checks() -> dict:
    """{program: "works: <version>, <date>" | "fails: <why>, <date>"}: what `agent verify`
    found when it resumed a program's session (its resume step)."""
    return _verified_tables().get("resume", {})


def resume_works(a: dict) -> bool | None:
    """Whether a paused run of this program can be continued in its own session: True when
    verify saw it work, False when verify saw it fail (or the entry has no resume_args),
    None when it has resume_args but was never checked."""
    if not a.get("resume_args"):
        return False
    seen = resume_checks().get(a["name"])
    return None if seen is None else seen.startswith("works")


def _write_verified(tables: dict) -> Path:
    f = verified_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    lines = ["# Agent programs that passed `rhythmock agent verify` (or Verify on the page), and when.",
             "# Read with whichever agent list is in use; an entry's own `verified` line comes first.",
             "# [resume]: whether verify could continue the program's session (a paused test-battery run).",
             "[verified]"] + [f"{json.dumps(k)} = {json.dumps(v)}" for k, v in sorted(tables.get("verified", {}).items())]
    if tables.get("resume"):
        lines += ["", "[resume]"] + [f"{json.dumps(k)} = {json.dumps(v)}" for k, v in sorted(tables["resume"].items())]
    text = "\n".join(lines) + "\n"
    tomllib.loads(text)                                   # never write a file that does not read
    f.write_text(text, encoding="utf-8")
    return f


def record_verification(name: str, stamp: str) -> Path:
    tables = _verified_tables() or {"verified": {}, "resume": {}}
    tables["verified"] = {**tables.get("verified", {}), name: stamp}
    return _write_verified(tables)


def record_resume(name: str, result: str) -> Path:
    tables = _verified_tables() or {"verified": {}, "resume": {}}
    tables["resume"] = {**tables.get("resume", {}), name: result}
    return _write_verified(tables)


def _fill(text: str, values: dict) -> str:
    for k, v in values.items():
        text = text.replace("{" + k + "}", v)
    return text


def _run_quietly(argv: list[str], cwd) -> tuple[int | None, str]:
    try:
        r = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                           timeout=CHECK_TIMEOUT_S, errors="replace")
        return r.returncode, (r.stdout + r.stderr).strip()
    except subprocess.TimeoutExpired:
        return None, f"no answer within {CHECK_TIMEOUT_S} s"
    except OSError as e:
        return None, str(e)


_MODELS_CACHE: dict = {}
MODELS_CACHE_S = 600


def models(a: dict, workdir: Path | None = None) -> dict:
    """The models an agent program offers, for choosing one: {models, choosable, note}.
    The entry's own list (`models`) first, then what its `models_command` prints, one per
    line (asked at most every 10 minutes). `choosable` is false when the entry has no
    model_args, so no model can be passed to it at all."""
    if not a.get("model_args"):
        return {"models": [], "choosable": False,
                "note": f'"{a["name"]}" has no model_args in assistants.toml, so its own default model is used'}
    names, notes = list(a.get("models") or []), []
    cmd = a.get("models_command")
    if cmd:
        key = (a["name"], tuple(cmd))
        hit = _MODELS_CACHE.get(key)
        if hit and time.time() - hit[0] < MODELS_CACHE_S:
            found, note = hit[1], hit[2]
        else:
            found, note = [], None
            try:
                r = subprocess.run(cmd, cwd=workdir, stdin=subprocess.DEVNULL, capture_output=True, text=True,
                                   timeout=CHECK_TIMEOUT_S, errors="replace")
                found = _model_names(r.stdout)
                if r.returncode or not found:
                    note = f"{' '.join(cmd)} gave no list (exit {r.returncode})"
            except (OSError, subprocess.TimeoutExpired) as e:
                note = f"{' '.join(cmd)} could not be run: {type(e).__name__}"
            _MODELS_CACHE[key] = (time.time(), found, note)
        names += [n for n in found if n not in names]
        if note:
            notes.append(note)
    if not names and not notes:
        notes.append("no list of models is known for it: type a name (add models = [...] to its entry in "
                     "assistants.toml to list them here)")
    return {"models": names, "choosable": True, "note": "; ".join(notes) or None, **efforts(a)}


def efforts(a: dict) -> dict:
    """The effort levels to offer for an agent program: {efforts, effort_choosable,
    effort_note}. Programs differ: an option (effort_args), a suffix of the model name
    (effort_in_model, OpenCode), or no per-run setting at all."""
    ok = bool(a.get("effort_args") or a.get("effort_in_model"))
    note = None if ok else f'"{a["name"]}" has no effort setting per run in assistants.toml (effort_args)'
    if ok and a.get("effort_in_model"):
        note = "the level is added to the model's name, so choose a model too; which levels a model has depends on it"
    return {"efforts": list(a.get("efforts") or []) if ok else [], "effort_choosable": ok, "effort_note": note}


def _model_names(text: str) -> list[str]:
    """Model names from a program's listing: one per line, or JSON (a list of names or of
    objects with id / slug / model / name, possibly under a key such as "models" or "data"),
    as some programs print their catalog. In JSON only the models themselves are read, never
    what is nested inside one: a model's details (its reasoning levels, service tiers, ...)
    hold names too, and `codex debug models` gave "standard" that way (2026-12-05), which
    a test battery then passed to Codex as a model."""
    import json as _json
    try:
        data = _json.loads(text)
    except ValueError:
        import re as _re
        names = []
        for line in text.splitlines():
            first = (line.split() or [""])[0]
            # a name alone, or a name followed by a description; not a heading such as "NAME"
            if first and _re.fullmatch(r"[\w.\-/:@#]+", first) and (len(line.split()) == 1 or _re.search(r"[\d/\-]", first)):
                names.append(first)
        return list(dict.fromkeys(names))

    def name_of(x) -> str | None:
        if isinstance(x, str):
            return x if x and " " not in x else None
        if isinstance(x, dict):
            for k in ("slug", "id", "model", "name"):
                if isinstance(x.get(k), str) and x[k] and " " not in x[k]:
                    return x[k]
        return None

    items = data
    if isinstance(data, dict):           # {"models": [...]} or {"data": [...]}: the first list of models
        items = next((v for k, v in data.items() if k in ("models", "data", "items") and isinstance(v, list)),
                     next((v for v in data.values() if isinstance(v, list)), []))
    if not isinstance(items, list):
        return []
    return list(dict.fromkeys(n for n in map(name_of, items) if n))


GUIDE = "rhythmock/docs/TESTING_AGENTS.md"


def trust(a: dict, version: str | None = None) -> list[str]:
    """Warnings for an assistant that has not been tested with rhythmock: its entry
    has no `verified`, its output reader has not been checked against real output,
    or the installed version differs from the one tested. [] when there is nothing to
    say. Shown in the health check, the web UI, and every run's logs and summary."""
    from .agentlog import VERIFIED_FORMATS
    out = []
    if not a.get("verified"):
        out.append(f'WARNING: "{a["name"]}" has not been tested with rhythmock (its assistants.toml entry has no '
                   f'"verified"). Its runs may fail in ways rhythmock cannot see, and their results, token counts '
                   f'and reasoning log are not confirmed. To test it: rhythmock agent verify -a "{a["name"]}" '
                   f'(see {GUIDE}).')
    fmt = a.get("output", "text")
    if fmt not in VERIFIED_FORMATS:
        out.append(f'WARNING: rhythmock\'s reader for the output format "{fmt}" follows the program\'s documentation '
                   f'and has not been checked against its real output: token counts and the reasoning log may be '
                   f'wrong or missing (see {GUIDE}).')
    if a.get("verified") and version:
        import re
        m = re.search(r"\d+(?:\.\d+)+", version)             # the version number, e.g. 2.1.330
        if m and m.group(0) not in a["verified"]:
            out.append(f'Note: "{a["name"]}" was tested as {a["verified"]}; installed: {version}. Programs change '
                       f'their output between versions: check this run\'s summary, or test it again with '
                       f'rhythmock agent verify -a "{a["name"]}".')
    return out


def program_version(a: dict) -> str | None:
    path = shutil.which(a["command"][0]) or (a["command"][0] if Path(a["command"][0]).is_file() else None)
    if not path:
        return None
    code, text = _run_quietly([path, "--version"], a.get("cwd") or Path.home())
    return (text.splitlines() or [""])[0][:120] if code == 0 else None


FIXED_PORT = 8765          # where programs connected once reach rhythmock (`pixi run ui` holds it)


def per_run_address(a: dict) -> bool:
    """Does each run give the program rhythmock's address itself (in its command, or in a
    file or setting written for the run), instead of the one it was connected to once?"""
    return (any("{mcp_url}" in c for c in a["command"]) or any("{mcp_url}" in v for v in (a.get("files") or {}).values())
            or any("{mcp_url}" in v for v in (a.get("env") or {}).values()))


def fixed_address(a: dict) -> bool:
    """True for a program that reaches rhythmock at the fixed address it was connected to
    once (its `setup` names {mcp_url}), so every run of it reaches whatever server holds that
    address, not necessarily the run's own. A program given the address per run counts as
    fixed until `agent verify` has shown that it really uses it (`verified`): until then, if
    it ignored the run's address it would reach the fixed one."""
    if "{mcp_url}" not in (a.get("setup") or ""):
        return False
    return not (per_run_address(a) and a.get("verified"))


def connected_once(a: dict) -> bool:
    """A program that can only reach rhythmock at the fixed address it was connected to once
    (Antigravity): its entry gives it no address per run. From the page, its runs (test
    battery, Verify) reach the page, which passes their calls on to the run's own server
    (agent_pause.py, relaying)."""
    return fixed_address(a) and not per_run_address(a)


def health(a: dict, mcp_url: str | None, workdir: Path) -> dict:
    """What can be known about an assistant without asking its AI anything (free, a few
    seconds): installed? starts? connected to rhythmock? `ready` is the overall verdict."""
    values = {"mcp_url": mcp_url or "http://127.0.0.1:8765/mcp", "design": "", "prompt": ""}
    cwd = a.get("cwd") or workdir
    out = {"name": a["name"], "program": a["command"][0], "installed": False, "path": None,
           "version": None, "starts": None, "connected": None, "connection": "", "hint": "", "ready": False,
           "untested": trust(a)}
    path = shutil.which(a["command"][0]) or (a["command"][0] if Path(a["command"][0]).is_file() else None)
    if not path:
        out["hint"] = (f'"{a["command"][0]}" is not installed (not on PATH)'
                       + (f". Install: {a['install']}" if a.get("install") else ""))
        return out
    out.update(installed=True, path=path)
    code, text = _run_quietly([path, "--version"], cwd)
    out["starts"] = code == 0
    out["version"] = (text.splitlines() or [""])[0][:120] if code == 0 else None
    if code != 0:
        out["hint"] = f"it is installed but `{a['command'][0]} --version` failed: {text.splitlines()[-1][:200] if text else code}"
        return out
    if per_run_address(a):
        where = [*(["its command"] if any("{mcp_url}" in c for c in a["command"]) else []),
                 *(a.get("files") or {}), *(a.get("env") or {})]
        out.update(connected=True, connection="each run gives it rhythmock's address (" + ", ".join(where) + ")"
                   + ("" if a.get("verified") or "{mcp_url}" not in (a.get("setup") or "")
                      else "; not yet confirmed by `rhythmock agent verify`"))
    elif a.get("check"):
        argv = [_fill(c, values) for c in a["check"]]
        code, text = _run_quietly(argv, cwd)
        ok = code == 0 and "rhythmock" in text.lower()
        out.update(connected=ok, connection=f"`{' '.join(argv)}`: " + ("mentions rhythmock" if ok else
                   (f"no rhythmock in its answer" if code == 0 else f"failed ({text.splitlines()[-1][:160] if text else code})")))
        if not ok:
            out["hint"] = "not connected to rhythmock yet" + (f": {_fill(a['setup'], values)}" if a.get("setup") else "")
    else:
        out["connection"] = "no check command in assistants.toml; press Test to find out"
    out["ready"] = out["connected"] is not False
    out["untested"] = trust(a, out["version"])
    return out


def health_all(assistants: list[dict], mcp_url: str | None, workdir: Path) -> list[dict]:
    """Checks every assistant at once (each can take a few seconds)."""
    res: list = [None] * len(assistants)

    def one(i, a):
        try:
            res[i] = health(a, mcp_url, workdir)
        except Exception as e:                      # a check must never break the page
            res[i] = {"name": a["name"], "program": a["command"][0], "installed": None, "ready": False,
                      "hint": f"the check itself failed: {e}"}
    ts = [threading.Thread(target=one, args=(i, a), daemon=True) for i, a in enumerate(assistants)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(CHECK_TIMEOUT_S * 2 + 5)
    return [r or {"name": a["name"], "ready": False, "hint": "the check did not finish"} for r, a in zip(res, assistants)]


def build_prompt(request: str, design: str | None, selected: dict | None, mcp_url: str | None,
                 context: bool = True) -> str:
    if not context:
        return request
    lines = ["You are assisting the owner of a rhythmock workspace (rhythmock is a mock of Cadence Virtuoso "
             "for chip layout). Use the rhythmock MCP tools to look at or change designs"
             + (f" (server: {mcp_url})." if mcp_url else ".")
             + " Your edits appear in the owner's web UI as they happen and can be undone there. "
               "Answer briefly and say what you changed. If the request leaves something important open "
               "that changes the design (for example whether to favour speed, area or power, a bit width, "
               "reset behaviour), ask the owner with the tool ask_owner, giving a few options, instead of "
               "guessing; ask few questions."]
    if design:
        lines.append(f'The owner has the design "{design}" open.')
    if selected:
        what = {k: selected[k] for k in ("id", "type", "layer", "viadef", "name", "master", "text", "net", "bbox_abs")
                if selected.get(k) is not None}
        lines.append(f"They have this object selected: {what}.")
    lines += ["", "Their request:", request]
    return "\n".join(lines)


class Runner:
    """At most one assistant run at a time, per web server."""

    def __init__(self, workdir: Path, workspace: Path | None = None, record_runs: bool = False):
        """record_runs: each run (not a Test) leaves a run folder in the workspace's runs/
        (the web UI; `agent prompt` writes its own)."""
        self.workdir = workdir
        self.record_runs = record_runs and workspace is not None
        self.activity = Path(workspace) / "activity.jsonl" if workspace else None
        self.lock = threading.Lock()
        self.run: dict | None = None
        self.proc: subprocess.Popen | None = None
        self.n = 0

    def start(self, a: dict, request: str, design: str | None, selected: dict | None, mcp_url: str | None,
              test: bool = False, model: str | None = None, effort: str | None = None) -> dict:
        if test:
            request, design, selected, a = TEST_REQUEST, None, None, {**a, "context": True}
        if not request.strip():
            raise AssistantError("the request is empty")
        if not mcp_url and per_run_address(a):
            raise AssistantError("rhythmock's MCP server is not running, and this assistant's command needs its "
                                 "address: start rhythmock with `pixi run ui`")
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                raise AssistantError(f'"{self.run["name"]}" is still working; stop it first')
            prompt = build_prompt(request, design, selected, mcp_url, a["context"])
            values = {"prompt": prompt, "design": design or "", "mcp_url": mcp_url or ""}
            uses_prompt = any("{prompt}" in c for c in a["command"])
            argv = [c.replace("{prompt}", values["prompt"]).replace("{design}", values["design"])
                     .replace("{mcp_url}", values["mcp_url"]) for c in a["command"]]
            env = {**os.environ, "RHYTHMOCK_PROMPT": prompt, "RHYTHMOCK_DESIGN": values["design"],
                   "RHYTHMOCK_MCP_URL": values["mcp_url"],
                   **{k: v.replace("{mcp_url}", values["mcp_url"]) for k, v in (a.get("env") or {}).items()}}
            kw = {"start_new_session": True} if os.name != "nt" else \
                {"creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)}
            if not a.get("cwd"):
                Path(self.workdir).mkdir(parents=True, exist_ok=True)
                for rel, text in (a.get("files") or {}).items():     # e.g. its MCP settings, with this run's address
                    f = Path(self.workdir) / rel
                    f.parent.mkdir(parents=True, exist_ok=True)
                    f.write_text(text.replace("{mcp_url}", values["mcp_url"]), encoding="utf-8")
            try:
                proc = subprocess.Popen(argv, cwd=a.get("cwd") or self.workdir, env=env,
                                        stdin=subprocess.PIPE if not uses_prompt else subprocess.DEVNULL,
                                        stdout=subprocess.PIPE, stderr=subprocess.STDOUT, **kw)
            except OSError as e:
                raise AssistantError(f'could not start "{a["name"]}" ({argv[0]}): {e}') from e
            self.n += 1
            self.proc = proc
            from .agentlog import AgentStream
            self.run = {"id": self.n, "name": a["name"], "design": design, "request": request, "test": test,
                        "started": time.time(), "lines": [], "running": True, "exit_code": None, "stopped": False,
                        "log_from": self._log_size(), "calls": [],
                        # the program's output read in its format: reasoning, actions, token use (agentlog.py)
                        "stream": AgentStream(a.get("output", "text"), a["name"]), "output": a.get("output", "text"),
                        "trust": trust(a), "entry": a, "model": model, "effort": effort, "prompt_sent": prompt,
                        "folder": None}
            run = self.run
            if not test and self.record_runs:             # a run folder in the workspace, like `agent prompt`
                run["folder"] = self._new_run_folder(request)
        if not uses_prompt:
            try:
                proc.stdin.write(prompt.encode())
                proc.stdin.close()
            except OSError:
                pass
        threading.Thread(target=self._read, args=(proc, run), daemon=True).start()
        threading.Thread(target=self._watch, args=(proc, run, a["timeout_s"]), daemon=True).start()
        return {"id": run["id"], "name": run["name"]}

    def _read(self, proc, run):
        from .agentlog import AgentStream
        stream = run["stream"]

        def add(events):
            for e in events:
                e["t"] = time.time()
                run["lines"].extend(AgentStream.render(e))     # readable, whatever the program's format
            if len(run["lines"]) > MAX_LINES:
                del run["lines"][:len(run["lines"]) - MAX_LINES]
        for raw in proc.stdout:
            add(stream.feed(raw.decode("utf-8", "replace").rstrip("\n")))
        add(stream.finish())
        run["exit_code"] = proc.wait()
        if run.get("folder"):
            try:
                self._write_run(run)
            except Exception as e:                     # the run's result must not be lost over its files
                run["lines"].append(f"[rhythmock: could not write the run folder: {type(e).__name__}: {e}]")
        run["running"] = False

    def _watch(self, proc, run, timeout_s):
        try:
            proc.wait(timeout=timeout_s)
        except subprocess.TimeoutExpired:
            run["lines"].append(f"[rhythmock: stopped after {timeout_s:.0f} s (timeout_s in assistants.toml)]")
            self._kill(proc)

    @staticmethod
    def _kill(proc):
        try:
            if os.name != "nt":
                os.killpg(proc.pid, signal.SIGTERM)
            else:
                proc.kill()
        except (OSError, ProcessLookupError):
            pass

    def stop(self) -> dict:
        with self.lock:
            if self.proc is None or self.proc.poll() is not None:
                return {"stopped": False, "note": "nothing is running"}
            self.run["stopped"] = True
            self.run["lines"].append("[rhythmock: stopped by the owner]")
            self._kill(self.proc)
        return {"stopped": True}

    # ---------------------------------------------- the run folder (runs/<time>-web-<words>/)
    def _new_run_folder(self, request: str) -> Path:
        from .autorun import _slug
        runs = self.activity.parent / "runs"
        name = f"{time.strftime('%Y%m%d-%H%M%S')}-web-{_slug(request)}"
        folder = runs / name
        k = 2
        while folder.exists():
            folder, k = runs / f"{name}-{k}", k + 1
        folder.mkdir(parents=True)
        (folder / "prompt.txt").write_text(request.strip() + "\n", encoding="utf-8")
        return folder

    def _write_run(self, run: dict):
        """summary.txt/.json, report.txt/.json and verbose-log.txt/.jsonl of a run started
        from the web page: the same files as `agent prompt`, without its design summary
        (a page task is often one step; `rhythmock summary` shows where designs stand)."""
        from .agentlog import AgentStream, describe_tokens
        from .autorun import _last_words, _VerboseLog
        folder, t0, a = Path(run["folder"]), run["started"], run["entry"]
        ws = self.activity.parent
        calls = self._calls(run)
        tokens = run["stream"].tokens()
        notes = list(run.get("trust", []))
        warnings = [w for w in notes if w.startswith("WARNING")]
        minutes = (time.time() - t0) / 60
        failed = sum(not c.get("ok") for c in calls)
        end = "stopped by the owner" if run["stopped"] else f"agent exit code {run['exit_code']}"
        model = run.get("model")
        vlog = _VerboseLog(folder, t0)
        vlog.header(folder.name, ws.name, a, model, run["prompt_sent"], notes)
        vlog.write(run)
        vlog.footer(describe_tokens(tokens), end, minutes)
        vlog.close()
        # report.txt: the agent's output and the design-tool calls, in time order
        stamp = lambda ts: "[%02d:%02d]" % divmod(max(0, int(ts - t0)), 60)
        events = [(e.get("t", t0), "agent", line) for e in run["stream"].events for line in AgentStream.render(e)]
        events += [(c.get("ts", t0), "call", f"{c.get('tool')}" + (f"  {c['design']}" if c.get("design") else "")
                    + (f"  {c.get('args', '')}" if c.get("args") else "")
                    + ("" if c.get("ok") else f"  ERROR: {c.get('error', '')}")) for c in calls]
        events.sort(key=lambda x: x[0])
        head = notes + [f"Run {folder.name} in workspace {ws.name}, started from the web page: {a['name']}"
                        + (f" ({model})" if model else "") + f", {minutes:.1f} min, {len(calls)} design-tool calls "
                        f"({failed} failed), {end}", describe_tokens(tokens)]
        last = _last_words(run, run["lines"])
        summary = ("\n".join(head) + "\n\nThe request:\n  " + run["request"].strip().replace("\n", "\n  ")
                   + "\n\nThe agent's last words:\n" + ("\n".join("  " + l for l in last) if last else "  (none)")
                   + f"\n\nWhere each design stands now: pixi run rhythmock -w {ws.name} summary\n")
        (folder / "summary.txt").write_text(summary, encoding="utf-8")
        report = ("\n".join(head) + "\n\n----- the request sent to the agent -----\n" + run["prompt_sent"]
                  + "\n\n----- the run: agent = the agent's output, call = a design-tool call -----\n"
                  + "".join(f"{stamp(ts)} {kind:<6} {line}\n" for ts, kind, line in events)
                  + f"\n----- end: {end}, {minutes:.1f} min -----\n\n----- summary -----\n" + summary)
        (folder / "report.txt").write_text(report, encoding="utf-8")
        from .workspaces import Workspace
        try:                                  # the run's folder gets its tool calls and its designs as they ended
            kept = Workspace(ws).keep_with_run(folder, t0)
        except OSError as e:
            kept = {"designs": [], "problem": f"{type(e).__name__}: {e}"}
        info = {"run": folder.name, "paths": "relative to this file's folder (the run's folder), so it can be moved",
                "kept_here": {"activity": "activity.jsonl", "designs": [f"designs/{d}" for d in kept["designs"]],
                              **({"problem": kept["problem"]} if kept.get("problem") else {})},
                "folder": ".", "workspace": ws.name, "workspace_path": os.path.relpath(ws, folder),
                "assistant": a["name"], "model": model, "effort": run.get("effort"), "source": "web page",
                "prompt": run["request"], "command": a["command"],
                "minutes": round(minutes, 2), "interrupted": run["stopped"], "exit_code": run["exit_code"],
                "success": run["exit_code"] == 0 and not run["stopped"],
                "calls": {"n": len(calls), "failed": failed}, "tokens": tokens,
                "output_format": a.get("output", "text"), "untested": warnings, "notes": notes,
                "verified": a.get("verified")}
        (folder / "summary.json").write_text(json.dumps(info, indent=1, default=str), encoding="utf-8")
        (folder / "report.json").write_text(json.dumps({**info, "request": run["prompt_sent"], "calls_made": calls,
                                                        "agent_output": run["lines"],
                                                        "agent_events": "verbose-log.jsonl"},
                                                       indent=1, default=str), encoding="utf-8")

    # ---------------------------------------------- what the agent did in rhythmock
    def _log_size(self) -> int:
        try:
            return self.activity.stat().st_size if self.activity else 0
        except OSError:
            return 0

    def _calls(self, r: dict) -> list[dict]:
        """Agent (MCP) calls logged since the run started, read from where the log
        ended then. Calls by other agents working at the same time are included."""
        if not self.activity:
            return list(r["calls"])
        with self.lock:                 # the page may ask from two threads at once
            try:
                with open(self.activity, "rb") as f:
                    f.seek(r["log_from"])
                    data = f.read()
            except OSError:
                return list(r["calls"])
            end = data.rfind(b"\n") + 1
            r["log_from"] += end
            for line in data[:end].decode("utf-8", "replace").splitlines():
                try:
                    rec = json.loads(line)
                except ValueError:
                    continue
                if rec.get("source") == "mcp":
                    r["calls"].append({k: rec.get(k) for k in ("t", "ts", "tool", "design", "ok", "error", "args", "ms")
                                       if rec.get(k) is not None})
            return list(r["calls"])

    def status(self, since: int = 0) -> dict:
        r = self.run
        if r is None:
            return {"run": None}
        lines = r["lines"]
        calls = self._calls(r)
        out = {"run": {k: r[k] for k in ("id", "name", "design", "request", "running", "exit_code", "stopped", "test")},
               "trust": r.get("trust", []),
               "seconds": round(time.time() - r["started"], 1), "n_lines": len(lines),
               "lines": lines[since:] if since < len(lines) else [],
               "calls": {"n": len(calls), "failed": sum(not c.get("ok") for c in calls), "recent": calls[-8:]}}
        if not r["running"]:
            from .agentlog import describe_tokens
            out["tokens"] = r["stream"].tokens()
            out["tokens_text"] = describe_tokens(out["tokens"])
            warn = []
            if r["exit_code"] not in (0, None) and not r["stopped"]:
                warn.append(f"The program ended with exit code {r['exit_code']} (an error); see its output above.")
            if not calls and not r["stopped"] and self.activity:
                warn.append(NO_CALLS)
            refused = [c for c in calls if "did not approve" in (c.get("error") or "")]
            if refused:
                warn.append(f"{len(refused)} change(s) were not approved by you, so they were not made.")
            out["warnings"] = warn
            if r["test"]:
                reached = any(c.get("tool") == "list_designs" and c.get("ok") for c in calls)
                out["test_result"] = {"passed": reached, "verdict": (
                    "works: the assistant started, reached rhythmock and was allowed to use its tools" if reached else
                    "failed: " + ("the program did not finish normally" if r["exit_code"] not in (0,) else
                                  "it ran, but never called rhythmock. Either it is not connected to rhythmock, or "
                                  "its program does not let it use the rhythmock tools without asking (see the "
                                  "comments in assistants.toml)"))}
        return out


# ------------------------------------------------- setting up agents (page, command line)
# The list in use is the owner's own (USER-DATA/agents/assistants.toml) when it exists,
# else the default list that comes with rhythmock (assistants.default.toml). Adding or
# editing an agent writes the owner's own list, starting from the default one.

def entry_toml(fields: dict) -> str:
    """An [[assistant]] entry from plain fields: name, command (as typed, e.g.
    `myagent -p {prompt} --json`), output (a format of agentlog.FORMATS), model_option
    (e.g. --model), models (comma-separated), effort_option (e.g. --effort), efforts,
    check (a command), setup (how to connect it), install (where to get it)."""
    import shlex
    from .agentlog import FORMATS
    q = lambda s: json.dumps(str(s), ensure_ascii=False)           # a JSON string is a TOML string
    ql = lambda xs: "[" + ", ".join(q(x) for x in xs) + "]"
    split_list = lambda s: [x.strip() for x in str(s or "").split(",") if x.strip()]
    name = str(fields.get("name") or "").strip()
    if not name:
        raise AssistantError("give the agent a name")
    try:
        command = shlex.split(str(fields.get("command") or ""))
    except ValueError as e:
        raise AssistantError(f"the command could not be read: {e}") from None
    if not command:
        raise AssistantError("give the command that starts the agent program, e.g. myagent -p {prompt}")
    output = str(fields.get("output") or "text")
    if output not in FORMATS:
        raise AssistantError(f"output must be one of {', '.join(FORMATS)}")
    lines = ["[[assistant]]", f"name = {q(name)}", f"command = {ql(command)}", f"output = {q(output)}"]
    if str(fields.get("model_option") or "").strip():
        lines.append(f"model_args = {ql([fields['model_option'].strip(), '{model}'])}")
    if split_list(fields.get("models")):
        lines.append(f"models = {ql(split_list(fields['models']))}")
    if str(fields.get("effort_option") or "").strip():
        lines.append(f"effort_args = {ql([fields['effort_option'].strip(), '{effort}'])}")
    if split_list(fields.get("efforts")):
        lines.append(f"efforts = {ql(split_list(fields['efforts']))}")
    if str(fields.get("check") or "").strip():
        lines.append(f"check = {ql(shlex.split(fields['check']))}")
    for key in ("setup", "install"):
        if str(fields.get(key) or "").strip():
            lines.append(f"{key} = {q(fields[key].strip())}")
    return "\n".join(lines) + "\n"


def list_text(own: Path, default: Path) -> str:
    return (own if own.exists() else default).read_text(encoding="utf-8")


def save_list(text: str, own: Path) -> list[dict]:
    """Check a whole list and, if it is valid, make it the owner's own (the one before is
    kept as assistants.toml.bak). Raises AssistantError with the reason otherwise."""
    import tempfile
    own.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", suffix=".toml", dir=own.parent, delete=False, encoding="utf-8") as f:
        f.write(text)
        trial = Path(f.name)
    try:
        found = load(trial)
    except AssistantError as e:
        raise AssistantError(str(e).replace(str(trial), "the list")) from None
    except Exception as e:                       # not TOML at all
        raise AssistantError(f"the list could not be read: {e}") from None
    finally:
        trial.unlink(missing_ok=True)
    if own.exists():
        own.replace(own.with_name(own.name + ".bak"))
    own.write_text(text, encoding="utf-8")
    return found


def add_entry(fields: dict, own: Path, default: Path) -> dict:
    """Add an agent to the owner's own list (made from the default one if needed)."""
    entry = entry_toml(fields)
    text = list_text(own, default).rstrip() + "\n\n" + entry
    found = save_list(text, own)
    return next(a for a in found if a["name"] == str(fields["name"]).strip())


def reset_list(own: Path) -> Path | None:
    """Go back to the default list: the owner's own is kept as assistants.toml.bak (it
    can be renamed back). Returns where it was kept, or None if there was none."""
    if not own.exists():
        return None
    kept = own.with_name(own.name + ".bak")
    own.replace(kept)
    return kept
