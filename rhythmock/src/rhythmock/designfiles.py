"""The files of one design, and how a large layout is written without rewriting it.

    <design>/schematic.json   the schematic (always written whole)
    <design>/layout.json      the layout: objects and constraints
    <design>/layout.journal   only for large layouts: the changes since layout.json
                              was last written, one line per saved edit

A layout with fewer than JOURNAL_MIN_OBJECTS objects is written whole on every
edit, as it always was. A larger one appends its edit to `layout.journal`, so an
edit costs what it changes, not what the layout holds; when the journal has grown
to half the size of `layout.json`, the whole layout is written again and the
journal removed. Each journal line is one JSON object:

    {"put": [object, ...], "del": [id, ...], "meta": {everything but the objects}}

`put` replaces an object with the same id or adds one at the end, `del` removes
ids. Reading a layout is layout.json with its journal lines applied in order.
Applying the journal again to a layout.json that already contains it (another
process may read between the two writes of a rewrite) gives the same result,
because each line carries whole objects. A last line without its newline is
being written and is ignored until it is complete.

`stamp()` is the size and modification time of every file; the design history
(history.py) and the session (api.py) use it to know that nothing else has
written the files since they last did.

Environment (for tests): RHYTHMOCK_JOURNAL_MIN sets the size from which the
journal is used (0: always); RHYTHMOCK_VERIFY_STORE=1 makes every write read back
and compared, and every incremental hash recomputed in full.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

FILES = ("schematic", "layout")
JOURNAL = "layout.journal"
JOURNAL_MIN_OBJECTS = 20000
REWRITE_MIN_BYTES = 1 << 20          # never rewrite for a journal smaller than this
PRETTY_MAX_OBJECTS = 20000           # smaller layouts are written indented, readable by eye


def journal_min() -> int:
    return int(os.environ.get("RHYTHMOCK_JOURNAL_MIN", JOURNAL_MIN_OBJECTS))


def verifying() -> bool:
    return os.environ.get("RHYTHMOCK_VERIFY_STORE") == "1"


def _replace(tmp: Path, f: Path):
    for attempt in range(20):       # Windows refuses to replace a file another process is reading
        try:
            os.replace(tmp, f)
            return
        except PermissionError:
            if attempt == 19:
                raise
            time.sleep(0.05)


def write_json(f: Path, data, indent: int | None = None):
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_name(f"{f.name}.tmp{os.getpid()}")
    tmp.write_text(json.dumps(data, indent=indent), encoding="utf-8")
    _replace(tmp, f)


def _stat(f: Path):
    try:
        st = f.stat()
        return [st.st_mtime_ns, st.st_size]
    except FileNotFoundError:
        return None


def stamp(d: Path) -> dict:
    """Size and modification time of each file of the design (None: no such file)."""
    d = Path(d)
    return {"schematic": _stat(d / "schematic.json"), "layout": _stat(d / "layout.json"),
            "journal": _stat(d / JOURNAL)}


def layout_stamp(d: Path) -> list:
    s = stamp(d)
    return [s["layout"], s["journal"]]


# ------------------------------------------------------------------ reading
def meta_of(layout: dict) -> dict:
    return {k: v for k, v in layout.items() if k != "objects"}


def read_journal(d: Path, offset: int = 0) -> tuple[list[dict], int]:
    """Complete journal lines from byte `offset` on, and the offset after the last one."""
    try:
        with open(Path(d) / JOURNAL, "rb") as f:
            f.seek(offset)
            data = f.read()
    except FileNotFoundError:
        return [], 0
    end = data.rfind(b"\n") + 1
    ops = [json.loads(line) for line in data[:end].splitlines() if line.strip()]
    return ops, offset + end


def apply_ops(layout: dict, ops: list[dict]) -> dict:
    """A layout's JSON with journal lines applied (a new dict; `layout` is not changed)."""
    objs = {o["id"]: o for o in layout.get("objects", [])}
    meta = meta_of(layout)
    for op in ops:
        for o in op.get("put", ()):
            objs[o["id"]] = o
        for i in op.get("del", ()):
            objs.pop(i, None)
        if op.get("meta") is not None:
            meta = dict(op["meta"])
    return {**meta, "objects": list(objs.values())}


def read_layout(d: Path) -> dict | None:
    f = Path(d) / "layout.json"
    try:
        base = json.loads(f.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    ops, _ = read_journal(d)
    return apply_ops(base, ops) if ops else base


def read_schematic(d: Path) -> dict | None:
    try:
        return json.loads((Path(d) / "schematic.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def read_state(d: Path) -> dict:
    return {"schematic": read_schematic(d), "layout": read_layout(d)}


# ------------------------------------------------------------------ writing
def write_schematic(d: Path, data: dict | None):
    f = Path(d) / "schematic.json"
    if data is None:
        f.unlink(missing_ok=True)
    else:
        write_json(f, data, indent=1)


def write_layout(d: Path, data: dict | None):
    """Write the whole layout (and drop the journal, which it contains)."""
    d = Path(d)
    if data is None:
        (d / "layout.json").unlink(missing_ok=True)
    else:
        small = len(data.get("objects", ())) < PRETTY_MAX_OBJECTS
        write_json(d / "layout.json", data, indent=1 if small else None)
    (d / JOURNAL).unlink(missing_ok=True)


def write_state(d: Path, state: dict):
    write_schematic(d, state.get("schematic"))
    write_layout(d, state.get("layout"))


def journal_mode(d: Path, n_objects: int | None = None) -> bool:
    """Whether an edit of this layout is appended to the journal (a large layout, or
    one that has a journal already) rather than written whole. Without the number of
    objects, the size of layout.json stands for it (about 80 bytes per object at least)."""
    d = Path(d)
    base = _stat(d / "layout.json")
    if base is None:
        return False                    # a journal needs the layout.json it continues
    if (d / JOURNAL).exists() or journal_min() == 0:
        return True
    if n_objects is not None:
        return n_objects >= journal_min()
    return base[1] >= journal_min() * 80


def append_layout(d: Path, put: list[dict], dels: list[str], meta: dict | None):
    """Append one edit to the journal, in one write (a reader never sees half a line)."""
    line = json.dumps({"put": put, "del": dels, "meta": meta}) + "\n"
    fd = os.open(Path(d) / JOURNAL, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    try:
        os.write(fd, line.encode("utf-8"))
    finally:
        os.close(fd)


def journal_too_long(d: Path) -> bool:
    s = stamp(d)
    if not s["journal"]:
        return False
    return s["journal"][1] > max(REWRITE_MIN_BYTES, (s["layout"] or [0, 0])[1] // 2)


def changed_since(d: Path, then: dict | None) -> bool:
    return then is None or stamp(d) != then


def same_layout(a: dict | None, b: dict | None) -> bool:
    """Equal layouts, objects compared by id (their order is not part of the state)."""
    if a is None or b is None:
        return a is b
    return meta_of(a) == meta_of(b) and {o["id"]: o for o in a["objects"]} == {o["id"]: o for o in b["objects"]}
