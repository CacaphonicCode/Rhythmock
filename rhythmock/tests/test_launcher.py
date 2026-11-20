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
