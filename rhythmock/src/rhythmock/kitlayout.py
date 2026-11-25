"""How a kit is stored: one folder with labeled subfolders, read every time the kit
is loaded.

    <kit>/
        technology/      the technology file (.tf), layer map (.map/.layermap), display file (.drf)
        design_rules/    rule decks; KLayout decks (.lydrc) are run, others are kept for reference
        cell_library/    LEF (.lef), cell layouts (.gds/.oas), netlists (.cdl/.sp/.spi), timing (.lib)
        parametric_cells/  parametric cells: KLayout Python modules (pcells.py runs them)
        device_models/   SPICE models (.inc/.mdl/.scs/.l/.pm are included; a .lib needs a section)
        reference/       manuals and notes; never read
        pdk.toml         settings that cannot be found by looking (optional)

Putting a file in its folder is all it takes; nothing has to be registered.
pdk.toml can still name files explicitly ([files], [spice].models /
model_libs, [[drc.decks]]); an explicit entry wins over what is found, which
also settles a choice the folders leave open (two technology files, say).
"""
from __future__ import annotations

from pathlib import Path

FOLDERS = {
    "technology": "the technology file (.tf, Virtuoso ASCII: layers and rules), the stream layer map "
                  "(.map / .layermap) and the display file (.drf)",
    "design_rules": "rule decks. Decks for KLayout's DRC engine (.lydrc) are run by rhythmock; Calibre, PVS "
                    "and Assura decks may be kept here for reference, but rhythmock never reads them",
    "cell_library": "the standard-cell library: LEF (.lef: the technology LEF and the cell outlines and pins), "
                    "cell layouts (.gds / .oas), transistor-level netlists (.cdl / .sp / .spi) and timing "
                    "(.lib, Liberty: used to map Verilog onto cells)",
    "device_models": "SPICE transistor models for simulation (.inc / .mdl / .scs / .l / .pm are included as "
                     "they are; a .lib corner library needs its section in pdk.toml [spice] model_libs)",
    "parametric_cells": "parametric cells: the kit's KLayout Python modules (a pya.Library with PCells), as they "
                        "are. rhythmock runs them (in a process of their own), so put only code you trust here",
    "reference": "manuals, rule documents, licences and your own notes about the kit; rhythmock does not "
                 "read this folder",
}

MODEL_ENDS = (".inc", ".mdl", ".scs", ".l", ".pm")


class LayoutError(Exception):
    pass


def _files(kit: Path, folder: str, ends: tuple) -> list[Path]:
    d = kit / folder
    if not d.is_dir():
        return []
    return sorted(f for f in d.rglob("*") if f.is_file() and f.suffix.lower() in ends and f.name != "README.md")


def _rel(kit: Path, files: list[Path]) -> list[str]:
    return [f.relative_to(kit).as_posix() for f in files]


def _one(kit: Path, key: str, found: list[Path], prefer: str | None = None, given=()) -> str | None:
    if not found or key in given:                   # pdk.toml names it: nothing to choose
        return None
    if len(found) > 1 and prefer:
        preferred = [f for f in found if prefer in f.name.lower()]
        if len(preferred) == 1:
            return _rel(kit, preferred)[0]
    if len(found) > 1:
        raise LayoutError(f"{len(found)} files could be the {key}: {', '.join(_rel(kit, found))}. "
                          f'Keep one in its folder (move the others to reference/), or name it in '
                          f'pdk.toml: [files] {key} = "{_rel(kit, found)[0]}"')
    return _rel(kit, found)[0]


def _is_tech_lef(f: Path) -> bool:
    """A technology LEF defines layers and has no cells; it must be read first."""
    try:
        head = f.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return False
    return "\nLAYER " in head.replace("\r", "") and "\nMACRO " not in head.replace("\r", "")


def is_laid_out(kit: Path) -> bool:
    return any((kit / f).is_dir() for f in FOLDERS)


def discover(kit: Path, given=()) -> dict:
    """What the labeled folders hold, as pdk.toml entries:
    {"files": {...}, "decks": [{"file": ...}], "models": [...], "reference_decks": [...]}.
    Raises LayoutError when a choice is left open."""
    kit = Path(kit)
    lefs = _files(kit, "cell_library", (".lef",))
    lefs = sorted(lefs, key=lambda f: (not _is_tech_lef(f), f.name))
    files = {
        "techfile": _one(kit, "techfile", _files(kit, "technology", (".tf",)), given=given),
        "layermap": _one(kit, "layermap", _files(kit, "technology", (".map", ".layermap")), given=given),
        "display": _one(kit, "display", _files(kit, "technology", (".drf",)), given=given),
        "liberty": _one(kit, "liberty", _files(kit, "cell_library", (".lib",)), prefer="typ", given=given),
        "lef": _rel(kit, lefs),
        "gds": _rel(kit, _files(kit, "cell_library", (".gds", ".gds2", ".oas"))),
        "cdl": _rel(kit, _files(kit, "cell_library", (".cdl", ".sp", ".spi"))),
    }
    rules = kit / "design_rules"
    others = sorted(f for f in rules.rglob("*") if f.is_file() and f.name != "README.md"
                    and f.suffix.lower() != ".lydrc") if rules.is_dir() else []
    return {"files": {k: v for k, v in files.items() if v},
            "decks": [{"file": f} for f in _rel(kit, _files(kit, "design_rules", (".lydrc",)))],
            "models": _rel(kit, _files(kit, "device_models", MODEL_ENDS)),
            "model_libs_needed": _rel(kit, _files(kit, "device_models", (".lib",))),
            "reference_decks": _rel(kit, others)}


def effective_config(kit: Path, cfg: dict) -> tuple[dict, dict]:
    """pdk.toml's settings with the files found in the folders filled in where pdk.toml
    does not name them. Returns (config, what was found)."""
    found = discover(kit, given=set(cfg.get("files") or {})) if is_laid_out(kit) else {"files": {}, "decks": [], "models": [],
                                                     "model_libs_needed": [], "reference_decks": []}
    out = {**cfg}
    files = {**found["files"], **(cfg.get("files") or {})}
    out["files"] = files
    drc = {**(cfg.get("drc") or {})}
    listed = {Path(d.get("file", "")).as_posix() for d in drc.get("decks", [])}
    drc["decks"] = list(drc.get("decks", [])) + [d for d in found["decks"] if d["file"] not in listed]
    out["drc"] = drc
    spice = {**(cfg.get("spice") or {})}
    if not spice.get("models") and not spice.get("model_libs") and found["models"]:
        spice["models"] = found["models"]
    out["spice"] = spice
    return out, found


def write_folders(kit: Path):
    for folder, what in FOLDERS.items():
        (kit / folder).mkdir(parents=True, exist_ok=True)
        readme = kit / folder / "README.md"
        if not readme.exists():
            readme.write_text(f"# {folder}\n\nPut here: {what}.\n", encoding="utf-8")
