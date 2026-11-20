"""The KLayout application check: a missing, crashing or working program is
told apart, and a crashing one is explained in one sentence (Ubuntu 22.04's
`apt install klayout` gives 0.26.2, which crashes when it starts Ruby)."""
import os
import sys

import pytest

from rhythmock import deck

pytestmark = pytest.mark.skipif(os.name == "nt", reason="fake programs are shell scripts")


def _fake(tmp_path, monkeypatch, name, body):
    exe = tmp_path / name
    exe.write_text("#!/bin/sh\n" + body)
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    deck._APP.pop(name, None)
    return name


def test_missing_program(monkeypatch):
    deck._APP.pop("no-such-klayout", None)
    st = deck.klayout_app("no-such-klayout")
    assert not st["works"] and "not on PATH" in st["reason"] and "klayout.de" in st["reason"]


def test_crashing_program_is_explained(tmp_path, monkeypatch):
    name = _fake(tmp_path, monkeypatch, "fakeklayout-old",
                 'if [ "$1" = "-v" ]; then echo "KLayout 0.26.2"; exit 0; fi\n'
                 'echo "/lib/x86_64-linux-gnu/libc.so.6 +0x29e40 __libc_start_main" >&2; kill -SEGV $$\n')
    st = deck.klayout_app(name)
    assert not st["works"] and st["version"] == "KLayout 0.26.2"
    assert "crashed" in st["reason"] and "0.30.13" in st["reason"]


def test_working_program(tmp_path, monkeypatch):
    # runs the probe script's one job: write the file it names
    name = _fake(tmp_path, monkeypatch, "fakeklayout-good",
                 'if [ "$1" = "-v" ]; then echo "KLayout 0.30.13"; exit 0; fi\n'
                 f'exec "{sys.executable}" -c "import re,sys; f=re.search(r\'write\\\\(\\"(.*?)\\"\', '
                 'open(sys.argv[1]).read()).group(1); open(f,\'w\').write(\'ok\')" "$3"\n')
    st = deck.klayout_app(name)
    assert st["works"] and st["reason"] is None and st["version"] == "KLayout 0.30.13"


def test_a_missing_recording_says_how_to_make_one(pdk, tmp_path, monkeypatch):
    from rhythmock.drc import run_drc
    from rhythmock.layout import Layout
    monkeypatch.setenv("RHYTHMOCK_DECK_RECORDINGS", str(tmp_path / "recordings"))     # empty
    monkeypatch.setitem(deck._APP, "klayout", {"path": None, "version": None, "works": False,
                                               "reason": "the KLayout application is not on PATH."})
    l = Layout(pdk, "never_recorded")
    l.add({"type": "rect", "layer": "metal1", "bbox": [0, 0, 1, 1]})
    st = run_drc(l)["decks"][0]
    assert not st["available"] and "no recorded deck result" in st["reason"] and "RHYTHMOCK_DECK_MODE" in st["reason"]
