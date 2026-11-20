"""The top-level launcher (../launcher.py): when it decides to rebuild, and what
it refuses to delete. Builds nothing; the full build is checked by hand (see
the commit that added the launcher)."""
import importlib.util
import json
from pathlib import Path

import pytest

TOP = Path(__file__).resolve().parents[2]


@pytest.fixture()
def L(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("rhythmock_launcher", TOP / "launcher.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    env = tmp_path / "RhythmockVirtEnv"
    for name, value in {"ENV": env, "MARKER": env / "made-by-rhythmock-launcher.txt",
                        "STAMP": env / "rhythmock-stamp.json", "LOG": env / "build.log"}.items():
        monkeypatch.setattr(mod, name, value)
    return mod


def _fake_env(L, **stamp_changes):
    py = L.env_python()
    py.parent.mkdir(parents=True)
    py.write_text("")
    L.STAMP.write_text(json.dumps({**L.wanted_stamp(), **stamp_changes}))


def test_reasons_to_rebuild_are_named(L):
    assert L.problem() == "there is none yet"
    L.ENV.mkdir()
    assert "no Python" in L.problem()
    L.ENV.rmdir()
    _fake_env(L, folder="/somewhere/else")
    assert "another folder" in L.problem()            # a moved folder breaks a virtual environment
    L.STAMP.write_text(json.dumps({**L.wanted_stamp(), "pyproject_sha256": "0"}))
    assert "pyproject.toml" in L.problem()            # the package list changed
    L.STAMP.write_text(json.dumps({**L.wanted_stamp(), "launcher": 0}))
    assert "older version of this launcher" in L.problem()
    L.STAMP.write_text("{not json")
    assert "never finished" in L.problem()
    L.STAMP.write_text(json.dumps(L.wanted_stamp()))
    assert "does not start" in L.problem()            # stamp fine, but the "python" is an empty file


def test_wipe_deletes_only_environments(L):
    L.ENV.mkdir()
    (L.ENV / "notes.txt").write_text("someone's work")
    with pytest.raises(SystemExit):
        L.wipe()
    assert (L.ENV / "notes.txt").read_text() == "someone's work"
    (L.ENV / "pyvenv.cfg").write_text("home = /usr/bin\n")
    L.wipe()
    assert not L.ENV.exists()


def test_missing_optional_programs_are_named_with_their_install_command(L, monkeypatch, capsys):
    monkeypatch.setenv("PATH", "/nonexistent")                       # no ngspice
    monkeypatch.setattr(L, "_klayout_status", lambda: {"works": False, "version": "KLayout 0.26.2",
                                                       "reason": "KLayout 0.26.2 at /usr/bin/klayout cannot run "
                                                                 "scripts (a test script crashed). Install ..."})
    assert L.report_external(full=True) is False
    err = capsys.readouterr().err
    assert "MISSING  ngspice" in err and "sudo apt install ngspice" in err
    assert "MISSING  KLayout application: KLayout 0.26.2" in err and "klayout.de/build.html" in err
    assert L.report_external(full=False) is False
    assert "./launcher.py --check" in capsys.readouterr().err       # other starts: one line only


def test_all_optional_programs_present_prints_nothing_on_normal_starts(L, monkeypatch, capsys, tmp_path):
    fake = tmp_path / "ngspice"
    fake.write_text("#!/bin/sh\n")
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path))
    monkeypatch.setattr(L, "_klayout_status", lambda: {"works": True, "version": "KLayout 0.30.13", "reason": None})
    assert L.report_external(full=False) is True and capsys.readouterr().err == ""
