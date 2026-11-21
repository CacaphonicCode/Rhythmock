"""Kits as folders of ProcessDesignKit/ (kits.py), and the kit each workspace uses."""
import json
import shutil
import subprocess

import pytest

from rhythmock import cli
from rhythmock import kits as K
from rhythmock import workspaces as W

ROOT_KITS = K.PROJECT / "ProcessDesignKit"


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


def test_only_the_free_kit_is_kept_by_git_every_other_kit_folder_is_ignored():
    # the line that keeps a confidential kit out of the repository
    assert (ROOT_KITS / "freepdk45" / "pdk.toml").exists()
    if not (shutil.which("git") and (K.PROJECT / ".git").exists()):
        pytest.skip("not a git checkout")

    def ignored(path):
        return subprocess.run(["git", "check-ignore", "-q", path], cwd=K.PROJECT).returncode == 0
    assert ignored("ProcessDesignKit/<confidential kit>/<confidential kit>.tf")
    assert ignored("ProcessDesignKit/AnyOtherKit/deep/inside/rules.drc")
    assert ignored("ProcessDesignKit/loose_file.gds")
    assert ignored("rhythmock/pdks/private/<confidential kit>/pdk.toml")                  # the old place, still ignored
    assert not ignored("ProcessDesignKit/freepdk45/pdk.toml")
    assert not ignored("ProcessDesignKit/README.md")


def test_the_kits_are_listed_and_named_by_their_folder(kits, capsys):
    ks = {k["name"]: k for k in K.list_kits()}
    assert set(ks) == {"freepdk45", "half", "mini"}
    assert ks["freepdk45"]["ready"] and ks["freepdk45"]["default"]
    assert not ks["half"]["ready"] and "pdk.toml" in ks["half"]["problem"]
    assert K.resolve("mini") == kits / "mini" and K.label(K.resolve("mini")) == "mini"
    with pytest.raises(K.KitError, match="kits there: freepdk45, half, mini"):
        K.resolve("nope")
    with pytest.raises(K.KitError, match="no pdk.toml yet"):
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
    assert code == 2 and "no pdk.toml" in out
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
