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
                    full = Path(td) / "full.gds"
                    layout.build()[0].write(str(full))
                    found, replayed = _run_recorded(pdk, cfg, full, _content(layout))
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
