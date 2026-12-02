"""Moving the project needs no maintenance: programs built into it (FasterCap, Magic)
are rebuilt once by themselves when they no longer start, Magic finds its own files
wherever the project is, and a workspace remembers its agent list relative to USER-DATA.
(The pixi environments are kept outside the project: .pixi/config.toml.)"""
import os
import stat
import sys
import tomllib
from pathlib import Path

import pytest

from rhythmock import builds, fastercap, magic

ROOT = Path(__file__).resolve().parents[2]


def _program(path: Path, says: str):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!{sys.executable}\nprint({says!r})\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture()
def project(tmp_path, monkeypatch):
    """A project folder whose FasterCap was built for another place: it no longer starts.
    The stand-in for `pixi run build-fastercap` writes one that does, and counts its runs."""
    monkeypatch.setenv("PIXI_PROJECT_ROOT", str(tmp_path))
    monkeypatch.delenv("RHYTHMOCK_FASTERCAP", raising=False)
    monkeypatch.delenv("RHYTHMOCK_NO_AUTO_BUILD", raising=False)
    monkeypatch.setattr(builds, "_TRIED", set())
    exe = tmp_path / ".pixi" / "fastercap" / "build" / "FasterCap"
    _program(exe, "error while loading shared libraries")
    builder = tmp_path / "builder.py"
    builder.write_text(f"import pathlib, stat, sys\np = pathlib.Path({str(exe)!r})\n"
                       f"p.write_text('#!' + sys.executable + '\\nprint(\"FasterCap version 6.4.0\")\\n')\n"
                       f"pathlib.Path({str(tmp_path / 'runs')!r}).open('a').write('x')\n")
    monkeypatch.setattr(builds, "_command", lambda pixi, task, prj: [sys.executable, str(builder)])
    return tmp_path, exe


def test_a_build_that_no_longer_starts_is_rebuilt_once_by_itself(project, capsys):
    folder, exe = project
    assert fastercap.program() == str(exe)
    assert (folder / "runs").read_text() == "x"
    said = capsys.readouterr().err
    assert "does not start now" in said and "pixi run build-fastercap" in said and "rebuilt and works" in said
    assert fastercap.program() == str(exe) and (folder / "runs").read_text() == "x"     # works now: no second build


def test_it_is_tried_once_per_process_and_can_be_switched_off(project, monkeypatch):
    folder, exe = project
    monkeypatch.setattr(builds, "_command", lambda pixi, task, prj: [sys.executable, "-c", "import sys; sys.exit(1)"])
    assert fastercap.program() is None and fastercap.program() is None       # failed once; not tried again
    monkeypatch.setattr(builds, "_TRIED", set())
    monkeypatch.setenv("RHYTHMOCK_NO_AUTO_BUILD", "1")
    assert fastercap.program() is None and not (folder / "runs").exists()


def test_magic_is_given_its_own_folder_wherever_the_project_is(tmp_path):
    exe = tmp_path / "moved" / ".pixi" / "magic" / "inst" / "bin" / "magic"
    _program(exe, "x")
    assert magic._env(exe)["CAD_ROOT"] == str((tmp_path / "moved" / ".pixi" / "magic" / "inst" / "lib").resolve())


def test_the_environments_are_kept_outside_the_project():
    config = tomllib.loads((ROOT / ".pixi" / "config.toml").read_text())
    assert config["detached-environments"] is True
    ignored = (ROOT / ".gitignore").read_text()
    assert "/.pixi/*" in ignored and "!/.pixi/config.toml" in ignored


def test_a_workspace_remembers_its_agent_list_relative_to_user_data(tmp_path):
    from rhythmock import autorun
    from rhythmock import workspaces as W
    from rhythmock.userdata import user_data
    conf = user_data() / "agents" / "mine.toml"
    conf.parent.mkdir(parents=True, exist_ok=True)
    conf.write_text('[[assistant]]\nname = "Echo"\ncommand = ["echo", "{prompt}"]\n')
    ws = W.create("Remember")
    autorun.init(ws, "echo", assistants_path=str(conf))
    assert ws.meta()["agent"]["assistants"] == os.path.join("agents", "mine.toml")
    assert autorun._assistants_path(None, ws) == conf


def test_a_build_folder_set_up_elsewhere_is_started_afresh(tmp_path):
    import importlib.util
    spec = importlib.util.spec_from_file_location("bfs", ROOT / "rhythmock" / "tools" / "build_from_source.py")
    common = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(common)
    folder = tmp_path / "fastercap"
    (folder / "build").mkdir(parents=True)
    (folder / "build" / "CMakeCache.txt").write_text("made in /old/place")
    (folder / "src").mkdir()
    assert common.start_afresh_if_moved(folder, folder / "build")          # no record: made elsewhere
    assert not (folder / "build").exists() and (folder / "src").exists()   # the sources are kept
    common.mark_built(folder)
    (folder / "build").mkdir()
    assert not common.start_afresh_if_moved(folder, folder / "build")      # made here: kept
    moved = tmp_path / "moved"
    folder.rename(moved)
    assert common.start_afresh_if_moved(moved, moved / "build") and not (moved / "build").exists()
