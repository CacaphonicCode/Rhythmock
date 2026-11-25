"""Kits as folders of ProcessDesignKit/ (kits.py), and the kit each workspace uses."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from rhythmock import cli
from rhythmock import kits as K
from rhythmock import workspaces as W

ROOT_KITS = K.PROJECT / "USER-DATA" / "ProcessDesignKit"


def run(capsys, *args):
    code = cli.main(list(args))
    out = capsys.readouterr()
    return code, out.out + out.err


@pytest.fixture()
def kits(tmp_path, monkeypatch):
    """A kit folder with the free kit, the miniature test kit, and one not set up yet."""
    d = tmp_path / "kits"
    d.mkdir()
    (d / "freepdk45").symlink_to(ROOT_KITS / "freepdk45")
    (d / "mini").symlink_to(K.PROJECT / "rhythmock" / "tests" / "data" / "minipdk")
    (d / "half").mkdir()
    monkeypatch.setenv("RHYTHMOCK_KITS", str(d))
    monkeypatch.delenv("RHYTHMOCK_PDK", raising=False)
    return d


def test_git_keeps_only_the_free_kit_and_the_readmes_of_user_data():
    # the line that keeps the owner's data, and a confidential kit, out of the repository
    assert (ROOT_KITS / "freepdk45" / "pdk.toml").exists()
    if not (shutil.which("git") and (K.PROJECT / ".git").exists()):
        pytest.skip("not a git checkout")

    def ignored(path):
        return subprocess.run(["git", "check-ignore", "-q", path], cwd=K.PROJECT).returncode == 0
    for p in ["USER-DATA/ProcessDesignKit/realkit/realkit.tf",
              "USER-DATA/ProcessDesignKit/AnyOtherKit/deep/inside/rules.drc",
              "USER-DATA/ProcessDesignKit/loose_file.gds",
              "USER-DATA/workspaces/default/workspace.json",
              "USER-DATA/agents/assistants.toml",
              "USER-DATA/kit_records/summary.txt",
              "USER-DATA/anything_else.txt",
              # places used before, still ignored for older checkouts
              "ProcessDesignKit/realkit/x.tf", "workspace/x", "workspaces/x/y", "kit_data/x",
              "rhythmock/pdks/private/realkit/pdk.toml", "rhythmock/ProcessDesignKit/realkit/x.tf"]:
        assert ignored(p), p
    for p in ["USER-DATA/ProcessDesignKit/freepdk45/pdk.toml", "USER-DATA/ProcessDesignKit/README.md",
              "USER-DATA/README.md", "USER-DATA/agents/assistants.example.toml"]:
        assert not ignored(p), p


def test_the_kits_are_listed_and_named_by_their_folder(kits, capsys):
    ks = {k["name"]: k for k in K.list_kits()}
    assert set(ks) == {"freepdk45", "half", "mini"}
    assert ks["freepdk45"]["ready"] and ks["freepdk45"]["default"]
    assert not ks["half"]["ready"] and "not a kit" in ks["half"]["problem"]
    assert K.resolve("mini") == kits / "mini" and K.label(K.resolve("mini")) == "mini"
    with pytest.raises(K.KitError, match="kits there: freepdk45, half, mini"):
        K.resolve("nope")
    with pytest.raises(K.KitError, match="not a kit"):
        K.resolve("half")
    code, out = run(capsys, "pdk", "list")
    assert code == 0 and "freepdk45" in out and "(default)" in out and "not ready" in out
    code, out = run(capsys, "pdk", "list", "--json")
    assert [k["name"] for k in json.loads(out)] == ["freepdk45", "half", "mini"]


def test_each_workspace_keeps_the_kit_it_was_made_with(kits, capsys):
    code, out = run(capsys, "workspace", "new", "A", "--pdk", "mini")
    assert code == 0 and "kit: mini" in out
    assert W.Workspace(W.root() / "A").meta()["pdk"] == "mini"
    assert run(capsys, "workspace", "new", "B")[0] == 0                       # the default, recorded
    assert W.Workspace(W.root() / "B").meta()["pdk"] == "freepdk45"
    code, out = run(capsys, "-w", "A", "pdk", "show")
    assert code == 0 and "uses the kit mini" in out
    code, out = run(capsys, "-w", "A", "info")                                # commands open that kit
    assert code == 0 and "miniature" in out
    code, out = run(capsys, "-w", "A", "--pdk", "freepdk45", "info")          # never two kits in one workspace
    assert code == 2 and 'uses the kit "mini"' in out and "pdk use freepdk45" in out
    code, out = run(capsys, "workspace", "list")
    assert "kit mini" in out and "kit freepdk45" in out
    code, out = run(capsys, "-w", "A", "pdk", "list")
    assert "(this workspace)" in out.split("mini", 1)[1].splitlines()[0]
    # switching is allowed while there are no designs
    code, out = run(capsys, "-w", "A", "pdk", "use", "half")
    assert code == 2 and "not a kit" in out
    code, out = run(capsys, "-w", "A", "pdk", "use", "freepdk45")
    assert code == 0 and "now uses the kit freepdk45 (was mini)" in out
    assert run(capsys, "-w", "A", "flow", "examples/counter4.v", "--top", "counter4", "--stop-after", "place")[0] == 0
    code, out = run(capsys, "-w", "A", "pdk", "use", "mini")                  # not once it has designs
    assert code == 2 and "already has designs (counter4)" in out
    # copies and branches keep the kit of the designs they copy
    code, out = run(capsys, "workspace", "new", "C", "--from", "A", "--pdk", "mini")
    assert code == 2 and "keeps that kit" in out
    assert run(capsys, "workspace", "new", "C", "--from", "A")[0] == 0
    assert W.Workspace(W.root() / "C").meta()["pdk"] == "freepdk45"
    W.Workspace(W.root() / "A").snapshot("placed")
    assert run(capsys, "-w", "A", "snapshot", "diverge", "placed", "D")[0] == 0
    assert W.Workspace(W.root() / "D").meta()["pdk"] == "freepdk45"


def test_a_workspace_from_before_kits_were_recorded_adopts_its_first_kit(kits, capsys, monkeypatch):
    w = W.create("Old")
    meta = w.meta()
    del meta["pdk"]
    w._put_meta(meta)
    code, out = run(capsys, "-w", "Old", "pdk", "show")
    assert "not recorded yet" in out or "default" in out
    assert run(capsys, "-w", "Old", "--pdk", "mini", "info")[0] == 0
    assert w.meta()["pdk"] == "mini"
    monkeypatch.setenv("RHYTHMOCK_PDK", "mini")                               # the default for new ones
    assert W.create("New").meta()["pdk"] == "mini"
    # a folder that is not a named workspace uses --pdk or the default, and records nothing
    assert K.for_workspace(None, W.root() / "plain") == kits / "mini"
    assert not (W.root() / "plain" / W.META).exists()


ALLOWED_TO_NAME_THE_REAL_KIT = {"VM-PDK-Exporter.py", "test_VM-PDK-Exporter.sh", "VM-PDK-Exporter.md",
                                "FILES_TO_COLLECT.md"}


def test_no_core_file_names_the_real_kit():
    """The owner's rule: only the university-machine tools and the fetch guides may name
    the real kit. The names are read from the exporter (an allowed file), so this test
    does not contain them either."""
    import re
    if not (shutil.which("git") and (K.PROJECT / ".git").exists()):
        pytest.skip("not a git checkout")
    src = (K.PROJECT / "VM-PDK-Exporter.py").read_text(encoding="utf-8")
    keys = set(re.findall(r'^DECK_KIT_KEY = r"([^"]+)"', src, re.M))
    install = re.search(r'^INSTALL_KEY = re.compile\(r"([^"]+)"', src, re.M).group(1)
    keys |= {k for k in install.split("|") if k.lower() != "pdk"}
    assert keys and all(len(k) >= 3 for k in keys)
    pattern = re.compile("|".join(re.escape(k) for k in keys), re.I)
    files = subprocess.run(["git", "ls-files"], cwd=K.PROJECT, capture_output=True, text=True).stdout.split()
    found = []
    for f in files:
        if f in ALLOWED_TO_NAME_THE_REAL_KIT or f.startswith("USER-DATA/ProcessDesignKit/freepdk45/"):
            continue
        p = K.PROJECT / f
        if pattern.search(f):
            found.append(f"{f} (its name)")
        elif p.is_file() and p.stat().st_size < 5_000_000:
            raw = p.read_bytes()
            if b"\0" in raw[:8192]:                                    # a picture or other binary file
                continue
            text = raw.decode("utf-8", "ignore")
            found += [f"{f}:{text.count(chr(10), 0, m.start()) + 1}" for m in pattern.finditer(text)]
    assert not found, "the real kit is named in core files: " + ", ".join(found[:20])


def test_a_kit_is_its_folders_files_are_used_where_they_are_put(kits, capsys):
    from rhythmock.pdk import Pdk, PdkError
    code, out = run(capsys, "pdk", "new", "Fresh")
    k = kits / "Fresh"
    assert code == 0 and "nothing to register" in out
    for folder in ("technology", "design_rules", "cell_library", "device_models", "reference"):
        assert "Put here:" in (k / folder / "README.md").read_text()
    assert "[files]" not in (k / "pdk.toml").read_text()                    # settings only
    assert run(capsys, "pdk", "new", "Fresh")[0] == 2                         # never over an existing kit
    code, out = run(capsys, "pdk", "list")
    assert "technology/" in out.split("Fresh", 1)[1].splitlines()[0]          # says what is missing
    # the owner copies the kit's files into its folders (here: the free kit's); that is all
    free = Pdk(ROOT_KITS / "freepdk45")
    for f, folder in [(free.cfg["files"]["techfile"], "technology"), (free.cfg["files"]["layermap"], "technology"),
                      *[(x, "cell_library") for x in free.cfg["files"]["lef"] + free.cfg["files"]["gds"]
                        + free.cfg["files"]["cdl"] + [free.cfg["files"]["liberty"]]],
                      *[(d["file"], "design_rules") for d in free.cfg["drc"]["decks"]],
                      *[(m, "device_models") for m in free.cfg["spice"]["models"]]]:
        shutil.copy(free.dir / f, k / folder / Path(f).name)
    (k / "design_rules" / "signoff.svrf").write_text("not read\n")
    p = Pdk(k)
    assert p.cfg["files"]["techfile"] == "technology/FreePDK45.tf"
    assert p.cfg["files"]["lef"][0].endswith("tech.lef")                      # the technology LEF first
    assert [d["file"] for d in p.cfg["drc"]["decks"]] == ["design_rules/FreePDK45.lydrc"]
    assert p.cfg["spice"]["models"] == ["device_models/NMOS_VTL.inc", "device_models/PMOS_VTL.inc"]
    assert len(p.lef.macros) > 100 and p.liberty.name.endswith(".lib")
    assert p.found["reference_decks"] == ["design_rules/signoff.svrf"]
    code, out = run(capsys, "pdk", "list")
    assert "not ready" not in out.split("Fresh", 1)[1].splitlines()[0]
    # the kit works in a workspace with no further step
    assert run(capsys, "workspace", "new", "OnFresh", "--pdk", "Fresh")[0] == 0
    code, out = run(capsys, "-w", "OnFresh", "info")
    assert code == 0 and "Fresh" in out
    # a choice the folders leave open is an error that says how to settle it
    shutil.copy(k / "technology" / "FreePDK45.tf", k / "technology" / "Other.tf")
    with pytest.raises(PdkError, match=r'2 files could be the techfile.*\[files\] techfile'):
        Pdk(k)
    (k / "pdk.toml").write_text((k / "pdk.toml").read_text()
                                + '\n[files]\ntechfile = "technology/FreePDK45.tf"\n')
    assert Pdk(k).cfg["files"]["techfile"] == "technology/FreePDK45.tf"      # pdk.toml settles it
    # and pdk.toml itself is optional
    (k / "pdk.toml").unlink()
    (k / "technology" / "Other.tf").unlink()
    assert Pdk(k).name == "Fresh"


def test_layers_are_ordered_as_on_the_chip(pdk, tmp_path):
    """Bottom to top: the kit's own list up to the first metal, then the metal/via chain;
    layers that are not made on the chip come last, as markers."""
    from rhythmock.pdk import Pdk
    o = pdk.layer_order()
    chip = [l["layer"] for l in o if l["on_chip"]]
    assert chip[:2] == ["pwell", "nwell"] and chip.index("active") < chip.index("poly") < chip.index("contact")
    assert chip[chip.index("contact"):] == ["contact", "metal1", "via1", "metal2", "via2", "metal3", "via3", "metal4",
                                            "via4", "metal5", "via5", "metal6", "via6", "metal7", "via7", "metal8",
                                            "via8", "metal9", "via9", "metal10"]
    assert [l["layer"] for l in o if not l["on_chip"]] == ["comment"]
    assert sorted(l["layer"] for l in o) == sorted(pdk.layer_names())       # every drawable layer, once
    assert pdk.info()["layer_stack"] == chip and pdk.info()["marker_layers"] == ["comment"]
    # a kit can say it itself
    shutil.copytree(pdk.dir, tmp_path / "k")
    toml = tmp_path / "k" / "pdk.toml"
    toml.write_text(toml.read_text() + '\n[layers]\norder = ["active", "poly", "contact", "metal1"]\n')
    o = Pdk(tmp_path / "k").layer_order()
    assert [l["layer"] for l in o if l["on_chip"]] == ["active", "poly", "contact", "metal1"]
    assert "metal2" in [l["layer"] for l in o if not l["on_chip"]]


def test_every_kit_folder_git_keeps_is_an_open_kit_with_its_licence():
    """The owner's rule (2026-11-25): only open-source kits are in the repository, each named
    in .gitignore by itself and with its licence in reference/licenses/ and an entry in
    THIRD_PARTY.md."""
    import re
    if not (shutil.which("git") and (K.PROJECT / ".git").exists()):
        pytest.skip("not a git checkout")
    ignore = (K.PROJECT / ".gitignore").read_text(encoding="utf-8")
    kept = re.findall(r"^!/USER-DATA/ProcessDesignKit/([^/\s*]+)/\s*$", ignore, re.M)
    assert "freepdk45" in kept
    assert not re.search(r"^!/USER-DATA/ProcessDesignKit/\*", ignore, re.M), "never un-ignore every kit"
    files = subprocess.run(["git", "ls-files", "USER-DATA/ProcessDesignKit"], cwd=K.PROJECT,
                           capture_output=True, text=True).stdout.split()
    committed = {f.split("/")[2] for f in files if f.count("/") >= 3}
    assert committed <= set(kept), f"kit folders in git that .gitignore does not name: {committed - set(kept)}"
    third = (K.PROJECT / "rhythmock" / "THIRD_PARTY.md").read_text(encoding="utf-8")
    for kit in committed:
        lic = ROOT_KITS / kit / "reference" / "licenses"
        assert lic.is_dir() and any(lic.iterdir()), f"{kit}: no licence in reference/licenses/"
        assert f"ProcessDesignKit/{kit}/" in third, f"{kit}: no entry in THIRD_PARTY.md"
