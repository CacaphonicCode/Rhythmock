"""Rule decks as a second source of design rules.

A Virtuoso tech file holds only part of a kit's rules; the rest live in
sign-off decks.  Decks written for KLayout's DRC engine (.lydrc / .drc, an
open language) can be run here through the KLayout application.  Calibre,
PVS and Assura decks cannot.

pdk.toml:

    [[drc.decks]]
    name       = "FreePDK45"            # prefix of the rule names in reports
    file       = "FreePDK45.lydrc"
    engine     = "klayout"              # the only engine so far
    input_var  = "in_gds"               # deck variable that receives the layout file
    report_var = "report_file"          # deck variable that receives the report file
    counts     = true                   # false: report only, do not make the design dirty
    timeout_s  = 600
    reach_um   = 5.0                    # optional: no rule of the deck looks farther (see below)

A deck with `reach_um` is run again on a large layout (DECK_WINDOW_MIN objects or
more) only around what changed since its last run in this process: on the area of
the changed objects (old and new outlines) extended by three times the reach,
cut out of the layout. Its findings within one reach of the changes replace the
earlier ones there; everything farther away cannot have changed, because no rule
looks farther. Only for decks whose every rule is local: no density, antenna or
connectivity checks (they look at a whole chip or net). A change that covers a
quarter of the layout or more runs the whole deck.

Needs the KLayout application on PATH, a current one: rhythmock is tested with
0.30.13 (the version of the klayout Python package). Ubuntu 22.04's package
(`apt install klayout`, 0.26.2) crashes when it starts its Ruby interpreter;
get a current package from https://www.klayout.de/build.html. `klayout_app()`
checks this once per process with a tiny script.
"""
from __future__ import annotations

import hashlib
import json
import re
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from .layout import Layout


_APP: dict[str, dict] = {}
_HINT = ("Install a current KLayout from https://www.klayout.de/build.html (rhythmock is tested with 0.30.13; "
         "Ubuntu 22.04's package 0.26.2 crashes).")


def klayout_app(program: str = "klayout") -> dict:
    """Whether the KLayout application can run decks here:
    {"path", "version", "works", "reason"}. Checked once per process by running
    a one-line Ruby script through it, since decks run in its Ruby interpreter."""
    if program in _APP:
        return _APP[program]
    exe = shutil.which(program)
    if not exe:
        res = {"path": None, "version": None, "works": False,
               "reason": f"the KLayout application ('{program}') is not on PATH. " + _HINT}
    else:
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
        try:
            ver = subprocess.run([exe, "-v"], capture_output=True, text=True, timeout=60, env=env).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            ver = ""
        works, how = False, "failed"
        with tempfile.TemporaryDirectory() as td:
            mark = Path(td) / "ok.txt"
            probe = Path(td) / "probe.rb"
            probe.write_text(f"File.write({json.dumps(str(mark))}, 'ok')\n")
            try:
                p = subprocess.run([exe, "-b", "-r", str(probe)], capture_output=True, text=True,
                                   timeout=120, env=env, cwd=td)
                works = mark.exists()
                if p.returncode < 0 or "libc" in (p.stdout + p.stderr):
                    how = "crashed"
            except subprocess.TimeoutExpired:
                how = "did not finish within 2 minutes"
            except OSError as e:
                how = f"could not be started ({e})"
        res = {"path": exe, "version": ver or None, "works": works,
               "reason": None if works else f"{ver or 'the KLayout application'} at {exe} cannot run scripts "
                                            f"(a test script {how}). " + _HINT}
    _APP[program] = res
    return res


def deck_configs(pdk) -> list[dict]:
    return list(pdk.cfg.get("drc", {}).get("decks", []))


def layers_in_text(pdk, text: str) -> list[str]:
    """PDK layers named in a deck rule's name or description (METAL1.3 -> metal1)."""
    return [l for l in pdk.layer_names() if re.search(rf"(?<![A-Za-z0-9]){re.escape(l)}(?![A-Za-z0-9])", text, re.I)]


def deck_rules(pdk) -> list[dict]:
    """[{id, text, layers}] of the rules in the configured KLayout decks, read from the
    deck source (`.output("NAME", "description")` lines that are not commented out), so
    that an agent can see them before it meets them as violations."""
    out = []
    for cfg in deck_configs(pdk):
        name = cfg.get("name", Path(cfg["file"]).stem)
        f = (pdk.dir / cfg["file"]).resolve()
        try:
            lines = f.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            continue
        seen = set()
        for line in lines:
            if line.lstrip().startswith("#"):
                continue
            for rid, text in re.findall(r'\.output\(\s*"([^"]+)"\s*,\s*"([^"]*)"', line):
                if rid not in seen:
                    seen.add(rid)
                    out.append({"id": f"{name}:{rid}", "text": text, "layers": layers_in_text(pdk, f"{rid} {text}")})
    return out


def _run(pdk, cfg: dict, gds: Path) -> list[tuple[str, str, tuple]]:
    """[(rule, description, bbox in microns)]"""
    import klayout.rdb as rdb
    deck = (pdk.dir / cfg["file"]).resolve()
    if not deck.exists():
        raise RuntimeError(f"deck file not found: {deck}")
    app = klayout_app(cfg.get("program", "klayout"))
    if not app["works"]:
        raise RuntimeError(app["reason"])
    exe = app["path"]
    with tempfile.TemporaryDirectory() as td:
        rep = Path(td) / "report.lyrdb"
        cmd = [exe, "-b", "-r", str(deck), "-rd", f"{cfg.get('input_var', 'in_gds')}={gds}",
               "-rd", f"{cfg.get('report_var', 'report_file')}={rep}"]
        for k, v in cfg.get("variables", {}).items():
            cmd += ["-rd", f"{k}={v}"]
        env = {**os.environ, "QT_QPA_PLATFORM": "offscreen"}
        try:
            p = subprocess.run(cmd, cwd=td, capture_output=True, text=True, env=env,
                               timeout=float(cfg.get("timeout_s", 600)))
        except subprocess.TimeoutExpired:
            raise RuntimeError("deck run timed out") from None
        if not rep.exists():
            last = [l for l in (p.stdout + p.stderr).strip().splitlines() if l.strip()][-1:] or ["no output"]
            raise RuntimeError(f"deck produced no report (exit code {p.returncode}): {last[0][:200]}")
        db = rdb.ReportDatabase("deck")
        db.load(str(rep))
        out = []
        for cat in db.each_category():
            if not cat.num_items():
                continue
            desc = cat.description or ""
            for item in db.each_item_per_category(cat.rdb_id()):
                box = None
                for val in item.each_value():
                    b = None
                    if val.is_polygon():
                        b = val.polygon().bbox()
                    elif val.is_box():
                        b = val.box()
                    elif val.is_edge_pair():
                        b = val.edge_pair().bbox()
                    elif val.is_edge():
                        b = val.edge().bbox()
                    if b is not None:
                        box = b if box is None else box + b
                if box is not None:
                    out.append((cat.name(), desc, (round(box.left, 6), round(box.bottom, 6),
                                                   round(box.right, 6), round(box.top, 6))))
        return out


# ---------------------------------------------------------------- recorded results
# The tests compare rhythmock's own DRC with this deck case by case. So that they
# do not need the KLayout application, the deck's verdicts can be recorded once
# and replayed. Only used where RHYTHMOCK_DECK_RECORDINGS names a folder (the
# tests set it); the key is the deck file plus the layout's content, so a change
# to either needs a new recording.
#   RHYTHMOCK_DECK_MODE = replay (default): use a recording; without one, run the
#                         deck live (needs the application). Never writes, so an
#                         ordinary test run cannot change the repository.
#                       | record: always run the deck and (re)write the recording
#                       | live:   always run the deck, ignore recordings
#                       | off:    do not run decks (DRC reports them as not run). For
#                         tests about something else, e.g. the web UI, whose edits
#                         make layouts no recording covers.


def _recording(pdk, cfg: dict, content: str) -> Path | None:
    folder = os.environ.get("RHYTHMOCK_DECK_RECORDINGS")
    if not folder:
        return None
    deck = (pdk.dir / cfg["file"]).read_bytes()
    return Path(folder) / (hashlib.sha1(deck + content.encode()).hexdigest()[:24] + ".json")


def _run_recorded(pdk, cfg: dict, gds: Path, content: str) -> tuple[list[tuple[str, str, tuple]], bool]:
    """(results, replayed). See the comment above."""
    rec = _recording(pdk, cfg, content)
    mode = os.environ.get("RHYTHMOCK_DECK_MODE", "replay")
    if mode == "off":
        raise RuntimeError("rule decks are switched off (RHYTHMOCK_DECK_MODE=off)")
    if rec is not None and mode == "replay" and rec.exists():
        return [(r, d, tuple(b)) for r, d, b in json.loads(rec.read_text(encoding="utf-8"))], True
    try:
        found = _run(pdk, cfg, gds)
    except RuntimeError as e:
        if rec is None:
            raise
        raise RuntimeError(f"no recorded deck result for this layout ({rec.name} in {rec.parent}), and {e} "
                           "To record it, run that test once with RHYTHMOCK_DECK_MODE=record where the KLayout "
                           "application works, and commit the new file.") from None
    if rec is not None and mode == "record":
        rec.parent.mkdir(parents=True, exist_ok=True)
        rec.write_text(json.dumps([list(x) for x in found]) + "\n", encoding="utf-8")
    return found, False


def _content(layout: Layout, only_instances: bool = False) -> str:
    objs = sorted((o for o in layout.objects.values() if not only_instances or o["type"] == "inst"),
                  key=lambda o: o["id"])
    return json.dumps({"name": layout.name, "only_instances": only_instances, "objects": objs}, sort_keys=True)


DECK_WINDOW_MIN = 20000         # smaller layouts are always checked whole


def _window_min() -> int:
    return int(os.environ.get("RHYTHMOCK_DECK_WINDOW_MIN", DECK_WINDOW_MIN))


def _touches(b, a) -> bool:
    return not (b[2] < a[0] or b[0] > a[2] or b[3] < a[1] or b[1] > a[3])


def _write_window(layout: Layout, win: list[float], path: Path):
    """The layout inside `win` (um) as GDS, built like the whole layout's: the drawn
    shapes cut at the window's edges, and every placed cell that reaches into it, whole
    and still a cell (so the deck sees cells as it does in the whole layout; a whole
    cell adds no cut edges). Inside the window nothing is missing."""
    import klayout.db as kdb
    src, top = layout.build()
    out = kdb.Layout()
    out.dbu = src.dbu
    cell = out.create_cell(top.name)
    box = kdb.Box(*[layout._d(v) for v in win])
    for li in src.layer_indexes():
        it = top.begin_shapes_rec_touching(li, box)
        it.max_depth = 0                               # the drawn shapes only, not the cells'
        r = kdb.Region(it) & kdb.Region(box)
        it = top.begin_shapes_rec_touching(li, box)
        it.max_depth = 0
        texts = kdb.Texts(it)
        if not r.is_empty() or not texts.is_empty():
            o = out.layer(src.get_info(li))
            cell.shapes(o).insert(r)
            cell.shapes(o).insert(texts)
    copied: dict[int, int] = {}
    for inst in top.each_touching_inst(box):
        ci = inst.cell_index
        if ci not in copied:
            c = out.create_cell(src.cell(ci).name)
            c.copy_tree(src.cell(ci))
            copied[ci] = c.cell_index()
        arr = inst.cell_inst.dup()
        arr.cell_index = copied[ci]
        cell.insert(arr)
    out.write(str(path))


def _deck_found(layout: Layout, cfg: dict, name: str, td: str) -> tuple[list, bool]:
    """The deck's findings on the whole layout: (findings, replayed). Run on a window
    around the changes when the deck allows it (`reach_um`, see the top of this file)."""
    pdk = layout.pdk
    reach = cfg.get("reach_um")
    states = layout.__dict__.setdefault("_deck_state", {})
    st = states.get(name)
    use = reach is not None and len(layout.objects) >= _window_min()
    found = None
    if use and st is not None and st["objs"] is layout.objects:
        g = layout._area_index()
        ids = list(st["dirty"])
        boxes = [b for i in ids for b in (st["boxes"].get(i), g["box"].get(i)) if b is not None]
        if not boxes:
            found = list(st["found"])                    # nothing with an outline changed
        else:
            h = float(reach)
            a = [min(b[0] for b in boxes), min(b[1] for b in boxes), max(b[2] for b in boxes), max(b[3] for b in boxes)]
            win = [a[0] - 3 * h, a[1] - 3 * h, a[2] + 3 * h, a[3] + 3 * h]
            whole = layout.bbox()
            if whole and (win[2] - win[0]) * (win[3] - win[1]) < 0.25 * (whole[2] - whole[0]) * (whole[3] - whole[1]):
                near = [a[0] - h, a[1] - h, a[2] + h, a[3] + h]
                gds = Path(td) / "window.gds"
                _write_window(layout, win, gds)
                here, _ = _run_recorded(pdk, cfg, gds, "window " + hashlib.sha1(gds.read_bytes()).hexdigest())
                layout.__dict__["_deck_windows"] = layout.__dict__.get("_deck_windows", 0) + 1
                found = [f for f in st["found"] if not _touches(f[2], near)] + [f for f in here if _touches(f[2], near)]
    replayed = False
    if found is None:
        full = Path(td) / "full.gds"
        layout.build()[0].write(str(full))
        found, replayed = _run_recorded(pdk, cfg, full, _content(layout))
    elif os.environ.get("RHYTHMOCK_VERIFY_STORE") == "1":     # (tests) the same as the whole deck
        full = Path(td) / "full.gds"
        layout.build()[0].write(str(full))
        whole_found = _run(pdk, cfg, full)
        assert sorted(found) == sorted(whole_found), "deck run on a window differs from the whole deck"
    if use:
        if st is not None and st["objs"] is layout.objects:
            layout.objects.unwatch(st["dirty"])
        states[name] = {"objs": layout.objects, "found": list(found), "dirty": layout.objects.watch(),
                        "boxes": dict(layout._area_index()["box"])}
    return found, replayed


def deck_markers(layout: Layout) -> tuple[list[dict], list[dict], list[dict]]:
    """Run every configured deck.  Returns (design violations, violations that
    exist with the placed cells alone, status per deck)."""
    pdk = layout.pdk
    design, baseline, status = [], [], []
    for cfg in deck_configs(pdk):
        name = cfg.get("name", Path(cfg["file"]).stem)
        key = ("deck", name)
        if key not in layout._cache:
            try:
                if cfg.get("engine", "klayout") != "klayout":
                    raise RuntimeError(f"unknown deck engine '{cfg.get('engine')}'")
                with tempfile.TemporaryDirectory() as td:
                    found, replayed = _deck_found(layout, cfg, name, td)
                    # the same placement without any drawn shapes: what the cells alone give
                    insts = sorted((o["master"], o["x"], o["y"], o.get("orient", "R0")) for o in layout.instances())
                    h = hashlib.sha1(json.dumps([name, insts]).encode()).hexdigest()
                    cache = pdk.__dict__.setdefault("_deck_baseline_cache", {})
                    if h not in cache:
                        if not insts:                       # no cells: nothing to set aside
                            cache[h] = set()
                        elif len(layout.objects) == len(insts):   # only cells: all of it is what they bring
                            cache[h] = {(r, b) for r, _, b in found}
                        else:                               # cells and drawn shapes: run the cells alone
                            base = Path(td) / "base.gds"
                            layout.build(only_instances=True)[0].write(str(base))
                            cache[h] = {(r, b) for r, _, b in _run_recorded(pdk, cfg, base, _content(layout, True))[0]}
                        while len(cache) > 8:
                            cache.pop(next(iter(cache)))
                    layout._cache[key] = (found, cache[h], None, replayed)
            except RuntimeError as e:
                layout.__dict__.get("_deck_state", {}).pop(name, None)     # next time: the whole deck
                layout._cache[key] = ([], set(), str(e), False)
        found, base, err, replayed = layout._cache[key]
        n = 0
        for rule, desc, b in found:
            # the deck gives a rule name, a text and a marker; the value is in the text
            m = {"rule": f"{name}:{rule}", "source": "deck", "description": desc,
                 "layers": layers_in_text(pdk, f"{rule} {desc}"),
                 "required": "see description", "measured": None, "bbox": list(b)}
            if (rule, b) in base:
                baseline.append(m)
            else:
                m["counts"] = bool(cfg.get("counts", True))
                design.append(m)
                n += 1
        status.append({"name": name, "file": cfg["file"], "available": err is None,
                       **({"reason": err} if err else {"n_violations": n}),
                       **({"recorded": True} if replayed else {}),
                       "counts": bool(cfg.get("counts", True))})
    return design, baseline, status
