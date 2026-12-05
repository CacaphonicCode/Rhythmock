"""Undo/redo history and saved versions of a design, kept on disk.

A design's files (`layout.json` with its journal, `schematic.json`;
designfiles.py) are its *working copy*: every edit is written there at once,
because that is how the web UI, the MCP server and the command line see each
other's work. Two things sit next to it, in `<design>/history/`:

* **Steps** (undo/redo). After every change the change is recorded, with who
  made it (owner or agent) and which tool. `undo` puts the previous state back
  into the working copy, `redo` the next one. A new change after an undo drops
  the steps that could have been redone. The oldest steps are dropped beyond
  MAX_STEPS. Because the history is on disk, it is shared by every process on
  the workspace and survives restarts.
* **Saved versions.** `save` records the working copy as a numbered, labelled
  version; nothing else does. The working copy has unsaved changes whenever it
  differs from the last saved version. `revert` brings back a saved version as
  a new step, so a revert can itself be undone.

    history/index.json        {"format": 2, "steps": [...], "cursor": i, "saved": [...], "files": stamp}
    history/steps/000017.json a "diff" step: the objects it changed, before and after
                              {"diff": 2, "layout": {"put": [...], "del": [...], "old": {id: object | null},
                                                    "meta": {...}, "meta_old": {...}} | null,
                                          "schematic": {"old": ..., "new": ...} | null}
                              or a "full" step: {"schematic": {...} | null, "layout": {...} | null}
    history/saved/v0003.json  a whole state, for saved version 3

A step stores only what it changed when the session knows exactly that (it
tracks every object it replaces; layout.py `_Objects`). A change found in the
files (made outside rhythmock), a revert or a newly made layout is stored whole.
Undo and redo apply the stored changes, so they cost what a step changed; going
across a whole step to a state before it starts from the nearest whole step
before the target and applies the changes after it. If the oldest whole step was
dropped, the states before the next whole one cannot be reached any more.

A state is compared by a hash of its content, not by file times, so a call that
changes nothing adds no step, and undoing back to the saved state counts as
saved again. The hash is made of three parts (`parts_of`): the schematic's, the
layout's settings and constraints, and the *sum* of a hash of each layout
object, so that an edit updates it by what it changed. The index also notes the
size and modification time of the files as they were when the current step was
recorded (`files`); while they are unchanged, the current step's hash is the
working copy's, without reading it. Indexes written before (format 1, one hash
of the whole state, every step whole) are converted on first use.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

from . import designfiles as F

MAX_STEPS = 100
FILES = F.FILES
FORMAT = 2
_MASK = (1 << 128) - 1


class HistoryError(Exception):
    pass


# ------------------------------------------------------------------ hashing
def _canon(x) -> bytes:
    return json.dumps(x, sort_keys=True, separators=(",", ":")).encode()


def _digest(x) -> str:
    return "-" if x is None else hashlib.blake2b(_canon(x), digest_size=16).hexdigest()


def object_digest(o: dict) -> int:
    return int.from_bytes(hashlib.blake2b(_canon(o), digest_size=16).digest(), "big")


def parts_of(state: dict) -> dict:
    lay = state.get("layout")
    objs = None
    if lay is not None:
        s = 0
        for o in lay.get("objects", ()):
            s += object_digest(o)
        objs = f"{s & _MASK:032x}"
    return {"schematic": _digest(state.get("schematic")),
            "meta": _digest(None if lay is None else F.meta_of(lay)), "objects": objs}


def combine(parts: dict) -> str:
    return hashlib.blake2b(f"{parts['schematic']}|{parts['meta']}|{parts['objects']}".encode(),
                           digest_size=8).hexdigest()


def state_hash(state: dict) -> str:
    return combine(parts_of(state))


def advance(parts: dict, changes: dict) -> dict:
    """The parts after `changes` (as Session._save describes them), from the parts before."""
    p = dict(parts)
    if changes.get("schematic") is not None:
        p["schematic"] = _digest(changes["schematic"]["new"])
    lay = changes.get("layout")
    if lay is not None:
        s = int(p["objects"], 16)
        for old in lay["old"].values():
            if old is not None:
                s -= object_digest(old)
        for o in lay["put"]:
            s += object_digest(o)
        p["objects"] = f"{s & _MASK:032x}"
        p["meta"] = _digest(lay["meta"])
    return p


# ------------------------------------------------------------ applying steps
def _forward_op(lay: dict) -> dict:
    return {"put": lay["put"], "del": lay["del"], "meta": lay["meta"]}


def _backward_op(lay: dict) -> dict:
    return {"put": [o for o in lay["old"].values() if o is not None],
            "del": [i for i, o in lay["old"].items() if o is None], "meta": lay["meta_old"]}


def _apply(state: dict, diff: dict, forward: bool) -> dict:
    out = dict(state)
    if diff.get("schematic") is not None:
        out["schematic"] = diff["schematic"]["new" if forward else "old"]
    if diff.get("layout") is not None:
        op = _forward_op(diff["layout"]) if forward else _backward_op(diff["layout"])
        out["layout"] = F.apply_ops(state["layout"], [op])
    return out


class History:
    def __init__(self, design_dir: Path):
        self.dir = Path(design_dir)
        self.hdir = self.dir / "history"

    # ------------------------------------------------------------ storage
    def read_state(self) -> dict:
        """The working copy as it is on disk now."""
        return F.read_state(self.dir)

    def write_state(self, state: dict):
        """Put a whole state into the working copy."""
        F.write_state(self.dir, state)

    def _stamp(self) -> dict:
        return F.stamp(self.dir)

    def _index(self) -> dict:
        try:
            idx = json.loads((self.hdir / "index.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {"format": FORMAT, "steps": [], "cursor": -1, "saved": [], "next": 1}
        if idx.get("format") != FORMAT:
            idx = self._convert(idx)
        return idx

    def _convert(self, idx: dict) -> dict:
        """An index written before format 2: every step is a whole state; give each step
        and saved version the hash parts of this format."""
        for sub, entries in (("steps", idx["steps"]), ("saved", idx["saved"])):
            for e in entries:
                try:
                    st = self._load(sub, e["file"])
                except FileNotFoundError:
                    st = {"schematic": None, "layout": None}
                e["parts"] = parts_of(st)
                e["hash"] = combine(e["parts"])
                if sub == "steps":
                    e["kind"] = "full"
        idx["format"] = FORMAT
        idx.pop("files", None)
        self._put_index(idx)
        return idx

    def _put_index(self, idx: dict):
        F.write_json(self.hdir / "index.json", idx, indent=1)

    def _load(self, sub: str, name: str) -> dict:
        return json.loads((self.hdir / sub / name).read_text(encoding="utf-8"))

    @contextmanager
    def _locked(self):
        """One process at a time changes the history (the web UI and an MCP server may
        both be editing). A lock left by a crashed process is broken after 10 s."""
        self.hdir.mkdir(parents=True, exist_ok=True)
        lock = self.hdir / ".lock"
        for _ in range(200):
            try:
                fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.close(fd)
                break
            except FileExistsError:
                try:
                    if time.time() - lock.stat().st_mtime > 10:
                        lock.unlink(missing_ok=True)
                        continue
                except FileNotFoundError:
                    continue
                time.sleep(0.02)
        else:
            raise HistoryError(f"the history of this design is locked ({lock}); try again")
        try:
            yield
        finally:
            lock.unlink(missing_ok=True)

    # --------------------------------------------------- the working copy's hash
    def _current(self, idx: dict) -> dict | None:
        return idx["steps"][idx["cursor"]] if idx["cursor"] >= 0 else None

    def _current_hash(self, idx: dict) -> str | None:
        c = self._current(idx)
        return c["hash"] if c else None

    def _known_parts(self, idx: dict) -> dict | None:
        """The working copy's hash parts without reading it, when its files are exactly as
        they were when the current step was recorded; else None."""
        c = self._current(idx)
        if c is not None and idx.get("files") is not None and idx["files"] == self._stamp():
            return c["parts"]
        return None

    def _working_parts(self, idx: dict) -> dict:
        return self._known_parts(idx) or parts_of(self.read_state())

    def _working_hash(self, idx: dict) -> str:
        return combine(self._working_parts(idx))

    def working_hash(self) -> str:
        """A fingerprint of the working copy's content (unchanged by saving or by the history)."""
        return self._working_hash(self._index())

    # -------------------------------------------------------------- steps
    def _append(self, idx: dict, by: str, what: str, parts: dict, full: dict | None = None,
                diff: dict | None = None):
        for s in idx["steps"][idx["cursor"] + 1:]:          # a new change ends the redo branch
            (self.hdir / "steps" / s["file"]).unlink(missing_ok=True)
        del idx["steps"][idx["cursor"] + 1:]
        n = idx.get("next", 1)
        idx["next"] = n + 1
        name = f"{n:06d}.json"
        if diff is not None:
            F.write_json(self.hdir / "steps" / name, {"diff": FORMAT, **diff})
        else:
            F.write_json(self.hdir / "steps" / name, full)
        idx["steps"].append({"n": n, "file": name, "by": by, "what": what,
                             "time": time.strftime("%Y-%m-%d %H:%M:%S"), "hash": combine(parts),
                             "parts": parts, "kind": "diff" if diff is not None else "full"})
        while len(idx["steps"]) > MAX_STEPS:
            old = idx["steps"].pop(0)
            (self.hdir / "steps" / old["file"]).unlink(missing_ok=True)
        idx["cursor"] = len(idx["steps"]) - 1

    def before_change(self):
        """Call before writing an edit: makes sure the state being changed is in the
        history, so the edit can be undone. That is the case unless this is the
        design's first recorded edit, or someone changed the files without rhythmock."""
        with self._locked():
            idx = self._index()
            if self._known_parts(idx) is not None:
                return                                      # the files are as last recorded
            state = self.read_state()
            if all(v is None for v in state.values()):
                return
            parts = parts_of(state)
            if combine(parts) != self._current_hash(idx):
                self._append(idx, "unknown", "as found" if not idx["steps"] else "changed outside rhythmock",
                             parts, full=state)
            idx["files"] = self._stamp()
            self._put_index(idx)

    def record(self, by: str, what: str, changes: dict | None = None) -> bool:
        """Call after writing an edit. `changes` (from Session._save) says exactly what the
        edit changed, relative to the state before_change made sure of: then the step
        stores only that. Without it the step is the whole state, read from the files.
        Returns False when nothing changed."""
        with self._locked():
            idx = self._index()
            cur = self._current(idx)
            usable = (changes is not None and cur is not None
                      and (changes.get("layout") is None or cur["parts"]["objects"] is not None))
            if usable:
                parts = advance(cur["parts"], changes)
                if F.verifying():
                    full = parts_of(self.read_state())
                    assert full == parts, f"incremental hash {parts} differs from the files' {full} ({what})"
                if combine(parts) == cur["hash"]:
                    changed = False
                else:
                    diff = {"schematic": changes.get("schematic"), "layout": changes.get("layout")}
                    self._append(idx, by, what, parts, diff=diff)
                    changed = True
            else:
                state = self.read_state()
                parts = parts_of(state)
                changed = combine(parts) != self._current_hash(idx)
                if changed:
                    self._append(idx, by, what, parts, full=state)
            idx["files"] = self._stamp()
            self._put_index(idx)
            return changed

    def _earliest(self, idx: dict) -> int:
        """The oldest step whose state can still be reached from the current one."""
        steps, c = idx["steps"], idx["cursor"]
        if not steps or steps[0]["kind"] == "full":
            return 0
        fulls = [i for i in range(0, c + 1) if steps[i]["kind"] == "full"]
        return fulls[0] if fulls else 0

    def _state_at(self, idx: dict, t: int) -> dict:
        steps = idx["steps"]
        base = max(i for i in range(0, t + 1) if steps[i]["kind"] == "full")
        state = self._load("steps", steps[base]["file"])
        for i in range(base + 1, t + 1):
            state = _apply(state, self._load("steps", steps[i]["file"]), True)
        return state

    def _go(self, idx: dict, c: int, t: int):
        """Change the working copy from the state of step c to that of step t."""
        steps = idx["steps"]
        path = list(range(c, t, -1)) if t < c else list(range(c + 1, t + 1))
        if not all(steps[i]["kind"] == "diff" for i in path):
            self.write_state(self._state_at(idx, t))
            return
        diffs = [self._load("steps", steps[i]["file"]) for i in path]
        forward = t > c
        sch = [d["schematic"]["new" if forward else "old"] for d in diffs if d.get("schematic") is not None]
        if sch:
            F.write_schematic(self.dir, sch[-1])
        ops = [(_forward_op if forward else _backward_op)(d["layout"]) for d in diffs if d.get("layout") is not None]
        if ops:
            if F.journal_mode(self.dir):
                for op in ops:
                    F.append_layout(self.dir, op["put"], op["del"], op["meta"])
            else:
                F.write_layout(self.dir, F.apply_ops(F.read_layout(self.dir), ops))

    def _move(self, by: str, step: int, n: int) -> list[dict]:
        moved = []
        with self._locked():
            idx = self._index()
            if idx["cursor"] >= 0 and self._working_hash(idx) != self._current_hash(idx):
                raise HistoryError("the design files were changed without rhythmock since the last recorded "
                                   "step; make any edit (or save) first so that state is recorded")
            low = self._earliest(idx)
            start = c = idx["cursor"]
            for _ in range(n):
                frm = c
                to = frm + step
                if to < 0 or to >= len(idx["steps"]) or (step < 0 and (frm <= 0 or to < low)):
                    break
                s = idx["steps"][frm if step < 0 else to]   # the step being undone or redone
                if by == "agent" and s["by"] != "agent":
                    if not moved:
                        raise HistoryError(f"the {'last' if step < 0 else 'next'} change ({s['what']}, "
                                           f"{s['time']}) was made by the {s['by']}; an agent can only "
                                           f"{'undo' if step < 0 else 'redo'} its own changes")
                    break
                c = to
                moved.append({k: s[k] for k in ("what", "by", "time")})
            if moved:
                self._go(idx, start, c)
                idx["cursor"] = c
                idx["files"] = self._stamp()
                if F.verifying():
                    got = parts_of(self.read_state())
                    assert got == idx["steps"][c]["parts"], f"undo/redo gave {got}, the step says {idx['steps'][c]['parts']}"
                self._put_index(idx)
        return moved

    def undo(self, by: str, n: int = 1) -> list[dict]:
        return self._move(by, -1, n)

    def redo(self, by: str, n: int = 1) -> list[dict]:
        return self._move(by, +1, n)

    # ---------------------------------------------------- saved versions
    def save(self, by: str, label: str = "") -> dict:
        with self._locked():
            idx = self._index()
            state = self.read_state()
            if all(v is None for v in state.values()):
                raise HistoryError("nothing to save: the design has no schematic and no layout")
            parts = self._known_parts(idx) or parts_of(state)
            v = (idx["saved"][-1]["version"] + 1) if idx["saved"] else 1
            name = f"v{v:04d}.json"
            F.write_json(self.hdir / "saved" / name, state)
            entry = {"version": v, "label": label, "by": by, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "hash": combine(parts), "parts": parts, "file": name}
            idx["saved"].append(entry)
            if entry["hash"] != self._current_hash(idx):
                self._append(idx, by, "changed outside rhythmock", parts, full=state)
                idx["files"] = self._stamp()
            self._put_index(idx)
        return {k: entry[k] for k in ("version", "label", "by", "time")}

    def saved_state(self, version: int | None = None) -> tuple[dict, dict]:
        idx = self._index()
        if not idx["saved"]:
            raise HistoryError("this design has no saved version yet")
        if version is None:
            entry = idx["saved"][-1]
        else:
            found = [e for e in idx["saved"] if e["version"] == version]
            if not found:
                raise HistoryError(f"no saved version {version}; saved versions: "
                                   f"{[e['version'] for e in idx['saved']]}")
            entry = found[0]
        return self._load("saved", entry["file"]), entry

    # ------------------------------------------------------------ summary
    def summary(self, limit: int = 10) -> dict:
        idx = self._index()
        cur_hash = self._working_hash(idx)
        steps, c = idx["steps"], idx["cursor"]
        low = self._earliest(idx)
        last = idx["saved"][-1] if idx["saved"] else None
        # changes since the last save: steps back from the current one to a step with the saved content
        since = None
        if last:
            if cur_hash == last["hash"]:
                since = 0
            else:
                for back, i in enumerate(range(c, -1, -1)):
                    if steps[i]["hash"] == last["hash"]:
                        since = back
                        break
        brief = lambda s: {k: s[k] for k in ("what", "by", "time")}
        in_sync = c < 0 or steps[c]["hash"] == cur_hash
        return {
            "unsaved_changes": last is None or cur_hash != last["hash"],
            "never_saved": last is None,
            "changes_since_save": since,          # None: unknown (e.g. the saved state is no longer in the history)
            "last_saved": None if not last else {k: last[k] for k in ("version", "label", "by", "time")},
            "can_undo": in_sync and c > max(low, 0),
            "can_redo": in_sync and c < len(steps) - 1,
            "undo": [brief(steps[i]) for i in range(c, max(low, 0), -1)][:limit],     # newest first; each one undoable
            "redo": [brief(steps[i]) for i in range(c + 1, len(steps))][:limit],
            "saved": [{k: e[k] for k in ("version", "label", "by", "time")} for e in reversed(idx["saved"])],
        }

    def index_mtime(self) -> int:
        f = self.hdir / "index.json"
        return f.stat().st_mtime_ns if f.exists() else 0
