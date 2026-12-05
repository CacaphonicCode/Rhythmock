"""Undo/redo history and saved versions of a design, kept on disk.

A design's files (`layout.json`, `schematic.json`) are its *working copy*: every
edit is written there at once, because that is how the web UI, the MCP server
and the command line see each other's work. Two things sit next to it, in
`<design>/history/`:

* **Steps** (undo/redo). After every change the new state of both files is
  recorded, with who made it (owner or agent) and which tool. `undo` puts the
  previous state back into the working copy, `redo` the next one. A new change
  after an undo drops the steps that could have been redone. The oldest steps
  are dropped beyond MAX_STEPS. Because the history is on disk, it is shared by
  every process on the workspace and survives restarts.
* **Saved versions.** `save` records the working copy as a numbered, labelled
  version; nothing else does. The working copy has unsaved changes whenever it
  differs from the last saved version. `revert` brings back a saved version as
  a new step, so a revert can itself be undone.

    history/index.json        {"steps": [...], "cursor": i, "saved": [...]}
    history/steps/000017.json {"schematic": {...} | null, "layout": {...} | null}
    history/saved/v0003.json  the same, for saved version 3

A state is compared by a hash of its content, not by file times, so a call that
changes nothing adds no step, and undoing back to the saved state counts as
saved again. To avoid reading and hashing a large layout on every edit and every
page refresh, the index also notes the size and modification time of both files
as they were when the current step was recorded (`files`); while they are
unchanged, the current step's hash is the working copy's. A file changed by
anything else gets another time or size, and is then read and hashed again.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from contextlib import contextmanager
from pathlib import Path

MAX_STEPS = 100
FILES = ("schematic", "layout")


class HistoryError(Exception):
    pass


def state_hash(state: dict) -> str:
    return hashlib.sha1(json.dumps(state, sort_keys=True).encode()).hexdigest()[:16]


def _replace(tmp: Path, f: Path):
    for attempt in range(20):       # Windows refuses to replace a file another process is reading
        try:
            os.replace(tmp, f)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def _write_json(f: Path, data, indent: int | None = None):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"{f.name}.tmp{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=indent), encoding="utf-8")
    _replace(tmp, f)


class History:
    def __init__(self, design_dir: Path):
        self.dir = Path(design_dir)
        self.hdir = self.dir / "history"

    # ------------------------------------------------------------ storage
    def read_state(self) -> dict:
        """The working copy as it is on disk now."""
        out = {}
        for n in FILES:
            f = self.dir / f"{n}.json"
            try:
                out[n] = json.loads(f.read_text(encoding="utf-8"))
            except FileNotFoundError:
                out[n] = None
        return out

    def _stamp(self) -> dict:
        """Size and modification time of the working copy's files (None: no file)."""
        out = {}
        for n in FILES:
            try:
                st = (self.dir / f"{n}.json").stat()
                out[n] = [st.st_mtime_ns, st.st_size]
            except FileNotFoundError:
                out[n] = None
        return out

    def _known_hash(self, idx: dict) -> str | None:
        """The working copy's hash without reading it, when its files are exactly as
        they were when the current step was recorded; else None."""
        if idx["cursor"] >= 0 and idx.get("files") is not None and idx["files"] == self._stamp():
            return self._current_hash(idx)
        return None

    def _working_hash(self, idx: dict) -> str:
        return self._known_hash(idx) or state_hash(self.read_state())

    def write_state(self, state: dict):
        """Put a recorded state back into the working copy."""
        for n in FILES:
            f = self.dir / f"{n}.json"
            if state.get(n) is None:
                f.unlink(missing_ok=True)
            else:
                _write_json(f, state[n], indent=1)

    def _index(self) -> dict:
        try:
            return json.loads((self.hdir / "index.json").read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            return {"steps": [], "cursor": -1, "saved": [], "next": 1}

    def _put_index(self, idx: dict):
        _write_json(self.hdir / "index.json", idx, indent=1)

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

    # -------------------------------------------------------------- steps
    def _append(self, idx: dict, state: dict, by: str, what: str, digest: str | None = None):
        for s in idx["steps"][idx["cursor"] + 1:]:          # a new change ends the redo branch
            (self.hdir / "steps" / s["file"]).unlink(missing_ok=True)
        del idx["steps"][idx["cursor"] + 1:]
        n = idx.get("next", 1)
        idx["next"] = n + 1
        name = f"{n:06d}.json"
        _write_json(self.hdir / "steps" / name, state)
        idx["steps"].append({"n": n, "file": name, "by": by, "what": what,
                             "time": time.strftime("%Y-%m-%d %H:%M:%S"), "hash": digest or state_hash(state)})
        while len(idx["steps"]) > MAX_STEPS:
            old = idx["steps"].pop(0)
            (self.hdir / "steps" / old["file"]).unlink(missing_ok=True)
        idx["cursor"] = len(idx["steps"]) - 1

    def _current_hash(self, idx: dict) -> str | None:
        return idx["steps"][idx["cursor"]]["hash"] if idx["cursor"] >= 0 else None

    def before_change(self):
        """Call before writing an edit: makes sure the state being changed is in the
        history, so the edit can be undone. That is the case unless this is the
        design's first recorded edit, or someone changed the files without rhythmock."""
        with self._locked():
            idx = self._index()
            if self._known_hash(idx) is not None:
                return                                  # the files are as last recorded
            state = self.read_state()
            if all(v is None for v in state.values()):
                return
            digest = state_hash(state)
            if digest != self._current_hash(idx):
                self._append(idx, state, "unknown", "as found" if not idx["steps"] else "changed outside rhythmock",
                             digest)
            idx["files"] = self._stamp()
            self._put_index(idx)

    def record(self, by: str, what: str, written: dict | None = None) -> bool:
        """Call after writing an edit. `written`: the content just written to some of the
        files ({"layout": ...}), so they need not be read back. Returns False when
        nothing changed."""
        with self._locked():
            idx = self._index()
            state = self.read_state() if not written else \
                {n: written[n] if n in written else self._read_one(n) for n in FILES}
            digest = state_hash(state)
            if digest != self._current_hash(idx):
                self._append(idx, state, by, what, digest)
                changed = True
            else:
                changed = False
            idx["files"] = self._stamp()
            self._put_index(idx)
            return changed

    def _read_one(self, n: str):
        try:
            return json.loads((self.dir / f"{n}.json").read_text(encoding="utf-8"))
        except FileNotFoundError:
            return None

    def _move(self, by: str, step: int, n: int) -> list[dict]:
        moved = []
        with self._locked():
            idx = self._index()
            if idx["cursor"] >= 0 and self._working_hash(idx) != self._current_hash(idx):
                raise HistoryError("the design files were changed without rhythmock since the last recorded "
                                   "step; make any edit (or save) first so that state is recorded")
            for _ in range(n):
                frm = idx["cursor"]
                to = frm + step
                if to < 0 or to >= len(idx["steps"]) or (step < 0 and frm <= 0):
                    break
                s = idx["steps"][frm if step < 0 else to]   # the step being undone or redone
                if by == "agent" and s["by"] != "agent":
                    if not moved:
                        raise HistoryError(f"the {'last' if step < 0 else 'next'} change ({s['what']}, "
                                           f"{s['time']}) was made by the {s['by']}; an agent can only "
                                           f"{'undo' if step < 0 else 'redo'} its own changes")
                    break
                idx["cursor"] = to
                moved.append({k: s[k] for k in ("what", "by", "time")})
            if moved:
                self.write_state(self._load("steps", idx["steps"][idx["cursor"]]["file"]))
                idx["files"] = self._stamp()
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
            v = (idx["saved"][-1]["version"] + 1) if idx["saved"] else 1
            name = f"v{v:04d}.json"
            _write_json(self.hdir / "saved" / name, state)
            entry = {"version": v, "label": label, "by": by, "time": time.strftime("%Y-%m-%d %H:%M:%S"),
                     "hash": state_hash(state), "file": name}
            idx["saved"].append(entry)
            if state_hash(state) != self._current_hash(idx):
                self._append(idx, state, by, "changed outside rhythmock")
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
            "can_undo": in_sync and c > 0,
            "can_redo": in_sync and c < len(steps) - 1,
            "undo": [brief(steps[i]) for i in range(c, 0, -1)][:limit],     # newest first; each one undoable
            "redo": [brief(steps[i]) for i in range(c + 1, len(steps))][:limit],
            "saved": [{k: e[k] for k in ("version", "label", "by", "time")} for e in reversed(idx["saved"])],
        }

    def index_mtime(self) -> int:
        f = self.hdir / "index.json"
        return f.stat().st_mtime_ns if f.exists() else 0
