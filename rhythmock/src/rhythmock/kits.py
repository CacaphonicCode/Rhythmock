"""The kits (process design kits) rhythmock can work with, and which one a
workspace uses.

Every folder in `Rhythmock/USER-DATA/ProcessDesignKit/` is one complete kit, named by its
folder: its `pdk.toml` (docs/PDK_GUIDE.md) and the files that names. Only
`freepdk45/` is in git; every other folder there is git-ignored, so a
confidential kit can live there safely. `$RHYTHMOCK_KITS` moves the folder.

`--pdk` takes a kit's name (a folder there) or a path to a kit folder or its
pdk.toml. A named workspace remembers its kit in workspace.json ("pdk": the
name, or the absolute path for a kit outside the folder), set when it is made
(`workspace new NAME --pdk KIT`), inherited by copies and diverges, and changed
with `pdk use KIT` only while the workspace has no designs: a layout made with
one kit means nothing in another. A command that names a different kit for a
workspace is refused instead of silently mixing the two.
"""
from __future__ import annotations

import os
import tomllib
from pathlib import Path

from .userdata import PROJECT, user_data  # noqa: E402,F401
DEFAULT = "freepdk45"


class KitError(Exception):
    pass


def kits_dir() -> Path:
    r = os.environ.get("RHYTHMOCK_KITS")
    if r:
        return Path(r).expanduser().resolve()
    return user_data() / "ProcessDesignKit"


def default_name() -> str:
    """The kit for workspaces that do not name one: $RHYTHMOCK_PDK, else freepdk45."""
    return os.environ.get("RHYTHMOCK_PDK") or DEFAULT


def _is_path(v: str) -> bool:
    return "/" in v or os.sep in v or v.startswith(("~", ".")) or v.endswith(".toml") or Path(v).is_absolute()


def _folder(p: Path) -> Path:
    """The kit's folder, links followed (to compare two kits)."""
    p = Path(p).resolve()
    return p.parent if p.suffix == ".toml" else p


def _named(p: Path) -> Path:
    """The kit's folder as given, links not followed (a kit linked into ProcessDesignKit/
    keeps its folder name there)."""
    p = Path(p).expanduser().absolute()
    return p.parent if p.suffix == ".toml" else p


def list_kits() -> list[dict]:
    """Every kit folder, with whether it is ready to use (has a readable pdk.toml)."""
    d = kits_dir()
    if not d.is_dir():
        return []
    try:
        default = _folder(resolve(default_name(), need_config=False))
    except KitError:
        default = None
    out = []
    for p in sorted(d.iterdir(), key=lambda q: q.name.lower()):
        if not p.is_dir() or p.name.startswith((".", "_")):
            continue
        k = {"name": p.name, "path": str(p.resolve()), "ready": False, "title": None,
             "default": p.resolve() == default}
        cfg = p / "pdk.toml"
        if not cfg.exists():
            k["problem"] = f"no pdk.toml yet (rhythmock --pdk {p.name} doctor says what it needs)"
        else:
            try:
                c = tomllib.loads(cfg.read_text(encoding="utf-8"))
                k["title"] = c.get("name") or p.name
                if (c.get("files") or {}).get("techfile"):
                    k["ready"] = True
                else:
                    k["problem"] = (f"pdk.toml not filled in yet: put the files in its folders, then "
                                    f"rhythmock pdk scan {p.name}")
            except (OSError, ValueError) as e:
                k["problem"] = f"pdk.toml does not read: {e}"
        out.append(k)
    return out


def resolve(value: str | Path, need_config: bool = True) -> Path:
    """A kit's folder (or the pdk.toml given) from a name in ProcessDesignKit/ or a path."""
    v = str(value)
    if _is_path(v):
        p = Path(v).expanduser().absolute()
        if not p.exists():
            raise KitError(f"no kit at {p}")
    else:
        p = kits_dir() / v
        if not p.is_dir():
            names = [k["name"] for k in list_kits()]
            raise KitError(f'no kit "{v}" in {kits_dir()} (kits there: {", ".join(names) or "none"}); '
                           "each kit is one folder there, or give a path")
    if need_config and not (p if p.suffix == ".toml" else p / "pdk.toml").exists():
        raise KitError(f"the kit {label(p)} has no pdk.toml yet; `rhythmock --pdk {label(p)} doctor` "
                       "says what it needs (docs/PDK_GUIDE.md describes the file)")
    return p


def label(p: Path) -> str:
    """How a workspace records a kit: its name when it is in ProcessDesignKit/, else its path."""
    f = _named(p)
    if f.parent.resolve() == kits_dir():
        return f.name
    return f.name if _folder(f).parent == kits_dir() else str(_folder(f))


def same(a: str | Path, b: str | Path) -> bool:
    try:
        return _folder(resolve(a, need_config=False)) == _folder(resolve(b, need_config=False))
    except KitError:
        return False


def for_workspace(given: str | None, workspace: str | Path) -> Path:
    """The kit to open a workspace with. A named workspace's recorded kit wins; a
    different --pdk is refused. A named workspace from before kits were recorded
    adopts the kit it is first opened with."""
    from .workspaces import META, Workspace
    w = Workspace(workspace)
    named = (w.path / META).exists()
    recorded = w.meta().get("pdk") if named else None
    if recorded:
        if given and not same(given, recorded):
            raise KitError(f'workspace {w.name} uses the kit "{recorded}", not "{given}": a layout made with one '
                           f"kit means nothing in another. Leave out --pdk, or start a new workspace with that kit "
                           f"(rhythmock workspace new NAME --pdk {given})"
                           + ("" if w.designs() else f", or switch this one: rhythmock -w {w.name} pdk use {given}"))
        try:
            return resolve(recorded)
        except KitError as e:
            raise KitError(f'workspace {w.name} uses the kit "{recorded}": {e}') from None
    p = resolve(given or default_name())
    if named:
        w.update_meta(pdk=label(p))
    return p


def use(workspace: str | Path, value: str) -> dict:
    """Switch a named workspace to another kit; only while it has no designs."""
    from .workspaces import META, Workspace
    w = Workspace(workspace)
    if not (w.path / META).exists():
        raise KitError(f"{w.path} is not a named workspace, so it does not remember a kit; give --pdk with each "
                       "command, or make a named one: rhythmock workspace new NAME --pdk KIT")
    p = resolve(value)
    old = w.meta().get("pdk")
    if w.designs() and not (old and same(old, p)):
        raise KitError(f"workspace {w.name} already has designs ({', '.join(w.designs())}) made with the kit "
                       f'"{old or default_name()}"; they would mean nothing in another kit. Start a new workspace '
                       f"instead: rhythmock workspace new NAME --pdk {value} (and copy the files in "
                       f"{w.inputs_dir} over with inputs add)")
    w.update_meta(pdk=label(p))
    return {"workspace": w.name, "pdk": label(p), "path": str(_folder(p)), "was": old}


def describe(workspace: str | Path) -> dict:
    """Which kit a workspace uses, and why."""
    from .workspaces import META, Workspace
    w = Workspace(workspace)
    recorded = w.meta().get("pdk") if (w.path / META).exists() else None
    value = recorded or default_name()
    p = resolve(value, need_config=False)
    title = next((k["title"] for k in list_kits() if Path(k["path"]).resolve() == _folder(p)), None)
    return {"workspace": w.name, "pdk": label(p), "path": str(_folder(p)), "title": title,
            "how": "recorded in workspace.json" if recorded else "the default (nothing recorded yet)"}


# ------------------------------------------------------------ a new kit
# `pdk new NAME` makes these labeled folders; `pdk scan NAME` fills pdk.toml from
# what was put in them. (folder, what goes in, file endings scan looks for)
FOLDERS = {
    "technology": ("the technology file (.tf, Virtuoso ASCII: layers and rules), the stream layer map "
                   "(.map / .layermap) and the display file (.drf)", (".tf", ".map", ".layermap", ".drf")),
    "design_rules": ("rule decks. Decks for KLayout's DRC engine (.lydrc) are run by rhythmock; Calibre, PVS "
                     "and Assura decks may be kept here for reference, but rhythmock never reads them",
                     (".lydrc",)),
    "cell_library": ("the standard-cell library: LEF (.lef, the technology LEF and the cell outlines and pins), "
                     "cell layouts (.gds / .oas), transistor-level netlists (.cdl / .sp / .spi) and timing "
                     "(.lib, Liberty: used to map Verilog onto cells)",
                     (".lef", ".gds", ".gds2", ".oas", ".cdl", ".sp", ".spi", ".lib")),
    "device_models": ("SPICE transistor models for simulation (.inc / .lib / .mdl / .scs / .l)",
                      (".inc", ".lib", ".mdl", ".scs", ".l", ".pm")),
    "reference": ("manuals, rule documents and your own notes about the kit; rhythmock does not read this "
                  "folder", ()),
}

TEMPLATE = '''# Kit description for rhythmock. Every path is relative to this file.
# Put the kit's files in the labeled folders next to it, then run
#     pixi run rhythmock pdk scan {name}      (fills in the file paths below)
#     pixi run rhythmock --pdk {name} doctor  (says what is still missing)
# rhythmock/docs/PDK_GUIDE.md explains every key; USER-DATA/ProcessDesignKit/
# freepdk45/pdk.toml is a complete working example.
name = "{name}"

[files]
techfile = ""        # technology/  Virtuoso ASCII technology file (required)
layermap = ""        # technology/  stream layer map (optional if the .tf has streamLayers)
display  = ""        # technology/  display file (optional, kept for reference)
liberty  = ""        # cell_library/  Liberty timing file, used to map Verilog onto cells
lef      = []        # cell_library/  technology LEF first, then the cell LEF(s)
gds      = []        # cell_library/  cell layouts
cdl      = []        # cell_library/  transistor-level cell netlists (optional)

[tech]
# dbu = 0.001                # TODO database unit in microns (from the .tf or LEF)
# mfg_grid = 0.005           # TODO manufacturing grid, if the .tf / LEF do not give it
drc_groups = []              # TODO constraint groups of the .tf that DRC checks (e.g. ["foundry"])
geometry_purposes = ["drawing"]

[stdcell]
# power_net  = "VDD"         # TODO the cells' supply pin names
# ground_net = "VSS"
fillers    = []              # TODO filler cell names, widest first
dont_use   = []              # cells synthesis must not use (patterns allowed)

[routing]
layers = []                  # TODO routing layers for the helper router, bottom to top
# pin_layer = ""             # TODO the layer of the cells' pins
# track_offset = 0.0

[lvs]
layers = []                  # empty: derived from the via definitions of the .tf

[lvs.devices]
# Layer roles for transistor-level LVS (see the freepdk45 example).
# active = ""
# poly = ""
# contact = ""
# nplus = ""
# pplus = ""
# nwell = ""
# nmos = ""                  # model names of the n- and p-channel transistors
# pmos = ""
bulk = "assume_supply"

[spice]
simulator = "ngspice"
models    = []               # device_models/  files that are .include'd
# vdd = 1.0                  # TODO supply voltage
temperature = 27
'''


def new(name: str) -> dict:
    """A new kit folder in ProcessDesignKit/ with labeled subfolders, a README in
    each, and a pdk.toml to fill in. Git ignores it (only freepdk45/ is kept)."""
    from .workspaces import check_name
    check_name(name, "kit")
    p = kits_dir() / name
    if p.exists():
        raise KitError(f"the kit {name} exists already ({p}); `rhythmock pdk scan {name}` fills its pdk.toml")
    p.mkdir(parents=True)
    for folder, (what, _ends) in FOLDERS.items():
        (p / folder).mkdir()
        (p / folder / "README.md").write_text(f"# {folder}\n\nPut here: {what}.\n", encoding="utf-8")
    (p / "pdk.toml").write_text(TEMPLATE.format(name=name), encoding="utf-8")
    (p / "README.md").write_text(
        f"# Kit {name}\n\nGit never uploads this folder. Put the kit's files in the labeled folders:\n\n"
        + "".join(f"* `{f}/`: {what}.\n" for f, (what, _e) in FOLDERS.items())
        + f"\nThen:\n\n    pixi run rhythmock pdk scan {name}        # fills in the file paths in pdk.toml\n"
          f"    pixi run rhythmock --pdk {name} doctor    # says what is still missing, and how to fix it\n"
          f"    pixi run rhythmock workspace new MyWork --pdk {name}\n", encoding="utf-8")
    return {"kit": name, "path": str(p), "folders": list(FOLDERS),
            "next": f"put the kit's files in its folders, then: rhythmock pdk scan {name}"}


def _found(p: Path, folder: str, ends: tuple) -> list[str]:
    d = p / folder
    if not d.is_dir():
        return []
    return sorted(str(f.relative_to(p)) for f in d.rglob("*")
                  if f.is_file() and f.suffix.lower() in ends and f.name != "README.md")


def scan(name: str) -> dict:
    """Fill the empty file entries of a kit's pdk.toml from its labeled folders.
    Entries that already have a value are left alone; a choice that cannot be made
    (two technology files, say) is reported instead of guessed."""
    import re
    p = resolve(name, need_config=False)
    cfg = p / "pdk.toml"
    if not cfg.exists():
        raise KitError(f"{p} has no pdk.toml; `rhythmock pdk new NAME` makes a kit folder with one")
    text = cfg.read_text(encoding="utf-8")
    tech = _found(p, "technology", (".tf",))
    cells = _found(p, "cell_library", FOLDERS["cell_library"][1])
    lefs = sorted([f for f in cells if f.endswith(".lef")], key=lambda f: ("tech" not in f.lower(), f))
    libs = [f for f in cells if f.endswith(".lib")]
    want = {
        "techfile": tech, "layermap": _found(p, "technology", (".map", ".layermap")),
        "display": _found(p, "technology", (".drf",)),
        "liberty": sorted(libs, key=lambda f: ("typ" not in f.lower(), f)),
        "lef": lefs, "gds": [f for f in cells if f.endswith((".gds", ".gds2", ".oas"))],
        "cdl": [f for f in cells if f.endswith((".cdl", ".sp", ".spi"))],
        "models": _found(p, "device_models", FOLDERS["device_models"][1]),
    }
    filled, choose = {}, {}
    for key, files in want.items():
        if not files:
            continue
        single = key in ("techfile", "layermap", "display", "liberty")
        pat = re.compile(rf'^({key}\s*=\s*)("")|^({key}\s*=\s*)(\[\])', re.M)
        m = pat.search(text)
        if not m:
            continue                                        # already set by hand
        if single and len(files) > 1 and key != "liberty":
            choose[key] = files
            continue
        value = json_str(files[0]) if single else "[" + ", ".join(json_str(f) for f in files) + "]"
        text = text[:m.start()] + (m.group(1) or m.group(3)) + value + text[m.end():]
        filled[key] = files[0] if single else files
        if key == "liberty" and len(files) > 1:
            choose[key] = files
    decks = [f for f in _found(p, "design_rules", (".lydrc",)) if f not in text]
    for d in decks:
        text += (f'\n[[drc.decks]]\nname       = "{Path(d).stem}"\nfile       = "{d}"\nengine     = "klayout"\n'
                 'input_var  = "in_gds"        # TODO the deck\'s variable for the input layout\n'
                 'report_var = "report_file"   # TODO the deck\'s variable for the report file\n')
    others = [str(f.relative_to(p)) for f in (p / "design_rules").rglob("*")
              if f.is_file() and f.name != "README.md" and f.suffix.lower() != ".lydrc"] \
        if (p / "design_rules").is_dir() else []
    tomllib.loads(text)                                     # never write a file that does not read
    cfg.write_text(text, encoding="utf-8")
    return {"kit": label(p), "pdk_toml": str(cfg), "filled": filled, "decks_added": decks,
            "choose_by_hand": choose, "kept_for_reference": sorted(others),
            "next": f"rhythmock --pdk {label(p)} doctor"}


def json_str(s: str) -> str:
    import json
    return json.dumps(s)
