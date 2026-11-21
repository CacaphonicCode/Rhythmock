"""The kits (process design kits) rhythmock can work with, and which one a
workspace uses.

Every folder in `Rhythmock/USER-DATA/ProcessDesignKit/` is one complete kit, named by its
folder: its files in labeled subfolders (kitlayout.py) and a `pdk.toml` with the
settings that cannot be found by looking (docs/PDK_GUIDE.md). Only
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
        k.update(_state(p))
        out.append(k)
    return out


def _state(p: Path) -> dict:
    """Whether a kit folder can be loaded: a readable pdk.toml (if any) and a technology file."""
    from .kitlayout import LayoutError, effective_config, is_laid_out
    cfg = p / "pdk.toml"
    if not cfg.exists() and not is_laid_out(p):
        return {"problem": "not a kit: no pdk.toml and none of the kit folders (rhythmock pdk new NAME makes them)"}
    try:
        raw = tomllib.loads(cfg.read_text(encoding="utf-8")) if cfg.exists() else {}
        c, _found = effective_config(p, raw)
    except (OSError, ValueError) as e:
        return {"problem": f"pdk.toml does not read: {e}"}
    except LayoutError as e:
        return {"title": raw.get("name") or p.name, "problem": str(e)}
    out = {"title": c.get("name") or p.name}
    if c["files"].get("techfile"):
        out["ready"] = True
    else:
        out["problem"] = f"no technology file yet: put the kit's .tf in {p.name}/technology/"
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
    if need_config and p.suffix != ".toml":
        problem = _state(p).get("problem")
        if problem:
            raise KitError(f"the kit {label(p)} cannot be used yet: {problem}. `rhythmock --pdk {label(p)} doctor` "
                           "says what it needs")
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
TEMPLATE = '''# Settings of the kit {name} that cannot be found by looking at its files.
# The files themselves are read from the labeled folders next to this file
# (technology/, design_rules/, cell_library/, device_models/): put a file in its
# folder and rhythmock uses it. `pixi run rhythmock --pdk {name} doctor` says
# what is still missing. rhythmock/docs/PDK_GUIDE.md explains every key;
# USER-DATA/ProcessDesignKit/freepdk45/pdk.toml is a complete example.
name = "{name}"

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
# vdd = 1.0                  # TODO supply voltage
temperature = 27
# model_libs = [["device_models/corners.lib", "tt"]]   # only for .lib corner libraries
'''


def new(name: str) -> dict:
    """A new kit folder in ProcessDesignKit/: the labeled folders the kit is stored
    in (a README in each) and a pdk.toml for the settings. Git ignores it."""
    from .kitlayout import FOLDERS, write_folders
    from .workspaces import check_name
    check_name(name, "kit")
    p = kits_dir() / name
    if p.exists():
        raise KitError(f"the kit {name} exists already ({p})")
    p.mkdir(parents=True)
    write_folders(p)
    (p / "pdk.toml").write_text(TEMPLATE.format(name=name), encoding="utf-8")
    (p / "README.md").write_text(
        f"# Kit {name}\n\nGit never uploads this folder. The kit is stored in these folders; put each file "
        "in its folder and rhythmock uses it:\n\n"
        + "".join(f"* `{f}/`: {what}.\n" for f, what in FOLDERS.items())
        + "\n`pdk.toml` holds the settings that cannot be found by looking (supply pins, routing layers, "
          f"...). Then:\n\n    pixi run rhythmock --pdk {name} doctor    # what is still missing, and how to fix it\n"
          f"    pixi run rhythmock workspace new MyWork --pdk {name}\n", encoding="utf-8")
    return {"kit": name, "path": str(p), "folders": list(FOLDERS),
            "next": f"put the kit's files in its folders, then: rhythmock --pdk {name} doctor"}
