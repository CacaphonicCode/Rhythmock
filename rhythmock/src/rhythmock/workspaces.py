"""Named workspaces, the files given to agents, and snapshots.

A workspace is one folder that holds everything about one piece of work:

    Rhythmock/USER-DATA/workspaces/<name>/   (ignored by git;
                                         RHYTHMOCK_WORKSPACES moves the root)
        workspace.json      its name, when it was made, the declared agent
        inputs/             files for the agent (Verilog, testbenches, netlists):
                            every file here is named in the agent's request
        <design>/           one folder per design: schematic, layout, history,
                            check results, simulations, exports
        runs/<run>/         one folder per agent prompt: report.txt (the full
                            log), summary.txt, server.log
        snapshots/<name>/   copies of the workspace to go back to or branch off
        activity.jsonl      every tool call, by the owner or an agent
        approvals/          the owner's Allow/Deny answers (approvals.py)

Agent programs read instruction files (CLAUDE.md, AGENTS.md) from the folder
they start in and every folder above it, and the project folder has such files.
So an agent is started from a temporary folder whenever one is above the
workspace (agent_folder below); it reaches the workspace only through rhythmock.

A snapshot copies the designs and inputs. It leaves out what records what
happened (runs, the activity log, approvals, other snapshots) and the
workspace's own settings (workspace.json), so restoring a snapshot undoes
design work without erasing the record of it.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import time
from pathlib import Path

NAME_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.\-]*")
META = "workspace.json"
# folders and files of a workspace that are not designs (a design may not take these names)
RESERVED = frozenset({"inputs", "runs", "snapshots", "approvals", "_verilog_sim"})
# the files of a run the web UI may show (and `rhythmock report` prints)
RUN_FILES = ("summary.txt", "report.txt", "verbose-log.txt", "prompt.txt")

NOT_IN_SNAPSHOT = frozenset({"runs", "snapshots", "approvals", "activity.jsonl", "agent_server.json", META})


class WorkspaceError(Exception):
    pass


from .userdata import PROJECT, user_data  # noqa: E402,F401

INSTRUCTION_FILES = ("CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", "GEMINI.md", ".git")


def root() -> Path:
    """Where named workspaces live: USER-DATA/workspaces/, or $RHYTHMOCK_WORKSPACES."""
    r = os.environ.get("RHYTHMOCK_WORKSPACES")
    if r:
        return Path(r).expanduser().resolve()
    return user_data() / "workspaces"


def default_workspace() -> str:
    """The workspace of commands that choose none: the named workspace "default",
    made the first time it is needed."""
    p = root() / "default"
    if not (p / META).exists():
        if p.is_dir():                                   # a folder from before it was named
            Workspace(p).update_meta(name="default", created=time.strftime("%Y-%m-%d %H:%M:%S"))
        else:
            create("default")
    return str(p)


def has_instructions_above(p: Path) -> bool:
    p = Path(p).resolve()
    return any((d / f).exists() for d in (p, *p.parents) for f in INSTRUCTION_FILES)


def agent_folder(own: Path, workspace: Path) -> Path:
    """The folder to start an agent program in: `own` (inside the workspace), or a
    new temporary folder when an instruction file is in or above the workspace, so
    the agent does not take the project's notes for its instructions."""
    if has_instructions_above(workspace):
        return Path(tempfile.mkdtemp(prefix="rhythmock-agent-"))
    own.mkdir(parents=True, exist_ok=True)
    return own


def check_name(name: str, what: str = "workspace") -> str:
    if not name or not NAME_RE.fullmatch(name) or ".." in name:
        raise WorkspaceError(f'bad {what} name "{name}": use letters, digits, _ - . (no spaces), '
                             'starting with a letter or digit')
    return name


def _slug(label: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-")
    return s[:60] or "snapshot"


def find(value: str, must_exist: bool = True) -> Path:
    """A workspace name (in the root) or a path (anything with a slash, or ~)."""
    if "/" in value or os.sep in value or value.startswith(("~", ".")):
        p = Path(value).expanduser().resolve()
    else:
        p = root() / check_name(value)
    if must_exist and not p.is_dir():
        known = ", ".join(w["name"] for w in list_all()) or "none yet"
        raise WorkspaceError(f'no workspace "{value}" (in {root()}); make it with: rhythmock workspace new {value}'
                             f'   (existing: {known})')
    return p


def choose(name: str | None = None, path: str | None = None, make_default: bool = True) -> str:
    """The workspace folder a command works in: -w NAME, else --workspace PATH, else
    $RHYTHMOCK_WORKSPACE (a name), else the workspace "default"."""
    if name and path:
        raise WorkspaceError("give -w NAME or --workspace PATH, not both")
    if name:
        return str(find(name))
    if path:
        return path
    env = os.environ.get("RHYTHMOCK_WORKSPACE")
    if env:
        return str(find(env))
    return default_workspace() if make_default else str(root() / "default")


def _copy_contents(src: Path, dst: Path, skip=frozenset()):
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.name in skip or item.name.endswith(".tmp") or ".tmp" in item.suffix:
            continue
        if item.is_dir():
            shutil.copytree(item, dst / item.name, symlinks=True)
        else:
            shutil.copy2(item, dst / item.name)


def list_all() -> list[dict]:
    r = root()
    if not r.is_dir():
        return []
    out = []
    for d in sorted(r.iterdir()):
        if d.is_dir() and (d / META).exists():
            w = Workspace(d)
            out.append({"name": d.name, "path": str(d), "designs": w.designs(),
                        "created": w.meta().get("created"), "pdk": w.meta().get("pdk"),
                        "agent": w.meta().get("agent")})
    return out


def create(name: str, copy_from: Path | None = None, pdk: str | None = None) -> "Workspace":
    """A new, empty workspace that uses the kit `pdk` (a name in ProcessDesignKit/ or a
    path; default freepdk45); or, with copy_from, a copy of another one's current
    designs and inputs, with its kit (the other one is not touched)."""
    from . import kits
    p = root() / check_name(name)
    if p.exists():
        raise WorkspaceError(f'workspace "{name}" already exists ({p})')
    if copy_from is not None:
        src = Workspace(copy_from)
        theirs = src.meta().get("pdk")
        if pdk and theirs and not kits.same(pdk, theirs):
            raise WorkspaceError(f'{src.name} uses the kit "{theirs}"; a copy of its designs keeps that kit. '
                                 f"For another kit, make an empty workspace: rhythmock workspace new {name} --pdk {pdk}")
        return _create_from_files(name, src.path, src, {"workspace": src.name},
                                  kit=theirs or (kits.label(kits.resolve(pdk)) if pdk else None))
    kit = kits.label(kits.resolve(pdk or kits.default_name()))
    p.mkdir(parents=True)
    (p / "inputs").mkdir(exist_ok=True)
    w = Workspace(p)
    w._put_meta({"name": name, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "pdk": kit})
    return w


class Workspace:
    def __init__(self, path: Path | str):
        self.path = Path(path).resolve()

    @property
    def name(self) -> str:
        return self.meta().get("name") or self.path.name

    # ------------------------------------------------------------ settings
    def meta(self) -> dict:
        try:
            return json.loads((self.path / META).read_text())
        except (OSError, ValueError):
            return {}

    def _put_meta(self, meta: dict):
        self.path.mkdir(parents=True, exist_ok=True)
        tmp = self.path / f"{META}.{os.getpid()}.tmp"
        tmp.write_text(json.dumps(meta, indent=1))
        os.replace(tmp, self.path / META)

    def update_meta(self, **kw) -> dict:
        m = {**self.meta(), **kw}
        m.setdefault("name", self.path.name)
        self._put_meta(m)
        return m

    # ------------------------------------------------------------ contents
    def designs(self) -> list[str]:
        if not self.path.is_dir():
            return []
        return [d.name for d in sorted(self.path.iterdir()) if d.is_dir() and d.name not in RESERVED
                and ((d / "schematic.json").exists() or (d / "layout.json").exists())]

    def keep_with_run(self, folder: Path, since: float, inputs=()) -> dict:
        """Copy into a run's own folder what the run did, so that the folder is complete by itself
        (to analyse, or to move to another computer): its lines of the tool-call log
        (activity.jsonl, from `since` on), the designs it worked on as they ended (designs/), and
        the files it was given (inputs/). The workspace itself is not changed."""
        folder = Path(folder)
        lines, touched = [], []
        log = self.path / "activity.jsonl"
        for line in (log.read_text(encoding="utf-8").splitlines() if log.exists() else []):
            try:
                r = json.loads(line)
            except ValueError:
                continue
            if (r.get("ts") or 0) >= since:
                lines.append(line)
                if r.get("design") and r["design"] not in touched:
                    touched.append(r["design"])
        (folder / "activity.jsonl").write_text("".join(l + "\n" for l in lines), encoding="utf-8")
        designs = [d for d in touched if d in self.designs()]
        for d in designs:
            shutil.copytree(self.path / d, folder / "designs" / d, dirs_exist_ok=True)
        kept_inputs = []
        for p in inputs:
            p = Path(p)
            if p.is_file():
                (folder / "inputs").mkdir(exist_ok=True)
                shutil.copy2(p, folder / "inputs" / p.name)
                kept_inputs.append(f"inputs/{p.name}")
        return {"calls": len(lines), "designs": designs, "inputs": kept_inputs}

    @property
    def inputs_dir(self) -> Path:
        return self.path / "inputs"

    def inputs(self) -> list[Path]:
        d = self.inputs_dir
        if not d.is_dir():
            return []
        return sorted(f for f in d.rglob("*") if f.is_file() and not f.name.startswith("."))

    def add_inputs(self, files: list[str | Path]) -> list[Path]:
        src = [Path(f).expanduser().resolve() for f in files]
        missing = [str(f) for f in src if not f.is_file()]
        if missing:
            raise WorkspaceError(f"file(s) not found: {', '.join(missing)}")
        self.inputs_dir.mkdir(parents=True, exist_ok=True)
        out = []
        for f in src:
            dst = self.inputs_dir / f.name
            if f != dst:
                shutil.copy2(f, dst)
            out.append(dst)
        return out

    @property
    def runs_dir(self) -> Path:
        return self.path / "runs"

    def runs(self) -> list[Path]:
        d = self.runs_dir
        # a run is a folder with its prompt (runs/web/ is where the web UI's agents start, not a run)
        return sorted(p for p in d.iterdir() if p.is_dir() and (p / "prompt.txt").exists()) if d.is_dir() else []

    def run_rows(self) -> list[dict]:
        """One row per run (oldest first): agent, model, where it was started, minutes,
        calls, tokens, success, untested. For `report --all` and the web UI."""
        rows = []
        for r in self.runs():
            try:
                s = json.loads((r / "summary.json").read_text())
            except (OSError, ValueError):
                s = {"run": r.name, "unfinished": True}
            t = s.get("tokens") or {}
            rows.append({"run": r.name, "assistant": s.get("assistant"), "model": s.get("model"),
                         "source": s.get("source") or ("agent prompt" if not s.get("unfinished") else None),
                         "minutes": s.get("minutes"), "calls": (s.get("calls") or {}).get("n"),
                         "failed_calls": (s.get("calls") or {}).get("failed"), "tokens": t.get("total"),
                         "tokens_in": t.get("input"), "tokens_out": t.get("output"), "cost_usd": t.get("cost_usd"),
                         "success": s.get("success"), "untested": bool(s.get("untested")),
                         "unfinished": bool(s.get("unfinished")),
                         "files": sorted(p.name for p in r.iterdir() if p.name in RUN_FILES)})
        return rows

    def find_run(self, which: str | None = None) -> Path:
        runs = self.runs()
        if not runs:
            raise WorkspaceError(f"no agent runs in workspace {self.name} yet")
        if not which:
            return runs[-1]
        hits = [r for r in runs if r.name == which] or [r for r in runs if which in r.name]
        if len(hits) != 1:
            raise WorkspaceError(f'"{which}" matches {len(hits)} runs; runs: {", ".join(r.name for r in runs)}')
        return hits[0]

    def show(self) -> dict:
        m = self.meta()
        return {"name": self.name, "path": str(self.path), "created": m.get("created"), "from": m.get("from"),
                "pdk": m.get("pdk"), "agent": m.get("agent"), "designs": self.designs(),
                "inputs": [str(f.relative_to(self.path)) for f in self.inputs()],
                "snapshots": [{"name": s["name"], "created": s["created"]} for s in self.snapshots()],
                "runs": [r.name for r in self.runs()]}

    # ------------------------------------------------------------ snapshots
    @property
    def snapshots_dir(self) -> Path:
        return self.path / "snapshots"

    def snapshots(self) -> list[dict]:
        d = self.snapshots_dir
        out = []
        if d.is_dir():
            for s in d.iterdir():
                try:
                    out.append({**json.loads((s / "snapshot.json").read_text()), "folder": str(s)})
                except (OSError, ValueError):
                    continue
        return sorted(out, key=lambda s: s.get("ts", 0))

    def find_snapshot(self, name: str) -> dict:
        snaps = self.snapshots()
        hits = [s for s in snaps if s["name"] == name] or \
               [s for s in snaps if s["name"].lower() == name.lower() or Path(s["folder"]).name == _slug(name)]
        if not hits:
            known = "; ".join(s["name"] for s in snaps) or "none"
            raise WorkspaceError(f'no snapshot "{name}" in workspace {self.name} (snapshots: {known})')
        return hits[-1]

    def free_snapshot_name(self, base: str) -> str:
        names, k, name = {s["name"] for s in self.snapshots()}, 2, base
        while name in names:
            name, k = f"{base} ({k})", k + 1
        return name

    def snapshot(self, name: str, note: str = "") -> dict:
        if not name or not name.strip():
            raise WorkspaceError("give the snapshot a name")
        name = name.strip()
        if any(s["name"] == name for s in self.snapshots()):
            raise WorkspaceError(f'workspace {self.name} already has a snapshot "{name}"; '
                                 'choose another name or delete that one first')
        base = _slug(name)
        folder, k = self.snapshots_dir / base, 2
        while folder.exists():
            folder, k = self.snapshots_dir / f"{base}-{k}", k + 1
        _copy_contents(self.path, folder / "files", NOT_IN_SNAPSHOT)
        rec = {"name": name, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "ts": time.time(),
               "designs": self.designs(), "inputs": [f.name for f in self.inputs()], "note": note}
        (folder / "snapshot.json").write_text(json.dumps(rec, indent=1))
        return {**rec, "folder": str(folder)}

    def _clear_work(self):
        for item in self.path.iterdir():
            if item.name in NOT_IN_SNAPSHOT:
                continue
            if item.is_dir() and not item.is_symlink():
                shutil.rmtree(item)
            else:
                item.unlink()

    def restore(self, name: str) -> dict:
        """Puts a snapshot's designs and inputs back. The current state is snapshotted
        first, so a restore can itself be undone."""
        snap = self.find_snapshot(name)
        safety = self.snapshot(self.free_snapshot_name(f"before restoring {snap['name']}"),
                               note="made automatically by snapshot restore")
        self._clear_work()
        _copy_contents(Path(snap["folder"]) / "files", self.path)
        self.inputs_dir.mkdir(exist_ok=True)
        return {"restored": snap["name"], "designs": self.designs(), "saved_current_as": safety["name"]}

    def diverge(self, name: str, new_name: str) -> "Workspace":
        """A new workspace that starts from a snapshot; this one is not touched."""
        snap = self.find_snapshot(name)
        return _create_from_files(new_name, Path(snap["folder"]) / "files", self,
                                  {"workspace": self.name, "snapshot": snap["name"]})

    def delete_snapshot(self, name: str) -> dict:
        snap = self.find_snapshot(name)
        shutil.rmtree(snap["folder"])
        return {"deleted": snap["name"]}


def _create_from_files(new_name: str, files: Path, origin: Workspace, note: dict, kit: str | None = None) -> Workspace:
    p = root() / check_name(new_name)
    if p.exists():
        raise WorkspaceError(f'workspace "{new_name}" already exists ({p})')
    _copy_contents(files, p, NOT_IN_SNAPSHOT)
    (p / "inputs").mkdir(exist_ok=True)
    w = Workspace(p)
    agent = origin.meta().get("agent")
    kit = kit or origin.meta().get("pdk")
    w._put_meta({"name": new_name, "created": time.strftime("%Y-%m-%d %H:%M:%S"), "from": note,
                 **({"pdk": kit} if kit else {}), **({"agent": agent} if agent else {})})
    return w


def delete(name: str) -> dict:
    p = find(name)
    if not (p / META).exists():
        raise WorkspaceError(f"{p} is not a named workspace (no {META}); delete it by hand if you mean it")
    shutil.rmtree(p)
    return {"deleted": name, "path": str(p)}
