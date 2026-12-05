"""Large layouts (backlog B13): an edit costs what it changes. A large layout's edits go
to a journal next to layout.json (designfiles.py), undo steps hold only the objects a
step changed (history.py), and another process reading the design takes only the new
journal lines. "Large" is made small here (RHYTHMOCK_JOURNAL_MIN)."""
import json

import pytest

from rhythmock import designfiles as F
from rhythmock import history
from rhythmock.api import ApiError, Session

R = lambda x, y, layer="metal2": {"type": "rect", "layer": layer, "bbox": [x, y, x + 0.2, y + 0.2]}


@pytest.fixture()
def journal(monkeypatch):
    monkeypatch.setenv("RHYTHMOCK_JOURNAL_MIN", "20")
    monkeypatch.setenv("RHYTHMOCK_VERIFY_STORE", "1")
    monkeypatch.setattr(F, "REWRITE_MIN_BYTES", 0)


def grid(n, y=0.0):
    return [R(0.5 * i, y) for i in range(n)]


def test_a_large_layout_appends_its_edits_and_is_rewritten_now_and_then(pdk, tmp_path, journal):
    S = Session(pdk, tmp_path)
    S.layout_add_shapes("d", grid(30))                       # a new layout: written whole
    d = tmp_path / "d"
    assert not (d / F.JOURNAL).exists()
    base = (d / "layout.json").read_bytes()
    S.layout_add_shapes("d", [R(0, 5)])
    assert (d / "layout.json").read_bytes() == base        # the edit went to the journal ...
    lines = (d / F.JOURNAL).read_text().splitlines()
    assert len(lines) == 1 and [o["id"] for o in json.loads(lines[0])["put"]] == ["S31"]
    assert len(F.read_layout(d)["objects"]) == 31          # ... and reading the layout includes it
    for k in range(60):                                     # the journal outgrows half of layout.json:
        S.layout_move("d", ["S31"], 0.01, 0)                # written whole again, journal gone
        if not (d / F.JOURNAL).exists():
            break
    else:
        pytest.fail("the journal was never folded into layout.json")
    assert (d / "layout.json").read_bytes() != base and len(F.read_layout(d)["objects"]) == 31


def test_another_process_takes_only_the_new_lines(pdk, tmp_path, journal):
    owner, agent = Session(pdk, tmp_path), Session(pdk, tmp_path, role="agent")
    owner.layout_add_shapes("d", grid(30))
    owner.layout_add_shapes("d", [R(0, 5)])                 # a journal exists from here
    seen = agent.lay("d")
    owner.layout_add_shapes("d", [R(1, 5)])
    owner.layout_delete("d", ["S1"])
    assert agent.lay("d") is seen                            # the same object, brought up to date
    assert "S32" in seen.objects and "S1" not in seen.objects and not seen.objects.changes
    agent.layout_add_shapes("d", [R(2, 5)])                  # and its own edit builds on it
    assert sorted(owner.lay("d").objects) == sorted(agent.lay("d").objects)


def test_an_undo_step_holds_only_what_changed(pdk, tmp_path, journal):
    S = Session(pdk, tmp_path)
    S.layout_add_shapes("d", grid(500))
    S.layout_add_shapes("d", [R(0, 5)])
    S.layout_modify("d", "S7", {"bbox": [3, 3, 4, 4]})
    S.layout_delete("d", ["S8"])
    steps = sorted((tmp_path / "d" / "history" / "steps").iterdir())
    assert len(steps) == 4 and steps[0].stat().st_size > 20 * max(s.stat().st_size for s in steps[1:])
    S.undo("d", 3)
    objs = S.lay("d").objects
    assert len(objs) == 500 and objs["S7"]["bbox"] == [3.0, 0.0, 3.2, 0.2] and "S8" in objs
    S.redo("d", 3)
    objs = S.lay("d").objects
    assert len(objs) == 500 and objs["S7"]["bbox"] == [3, 3, 4, 4] and "S8" not in objs and "S501" in objs


def test_undo_across_a_whole_step_starts_from_the_whole_step_before(pdk, tmp_path, journal):
    S = Session(pdk, tmp_path)
    S.layout_add_shapes("d", grid(30))                       # step 1: whole (a new layout)
    S.design_save("d", "start")
    S.layout_add_shapes("d", [R(0, 5)])                      # step 2: only S31
    S.design_revert("d")                                     # step 3: whole
    S.layout_add_shapes("d", [R(1, 5)])                      # step 4: only S31 again (the counter went back)
    assert [s["kind"] for s in history.History(tmp_path / "d")._index()["steps"]] == ["full", "diff", "full", "diff"]
    S.undo("d", 2)                                           # across the revert: built from step 1 and step 2
    assert sorted(S.lay("d").objects) == sorted([f"S{i}" for i in range(1, 32)])
    assert S.lay("d").objects["S31"]["bbox"] == [0, 5, 0.2, 5.2]
    S.redo("d", 2)
    assert S.lay("d").objects["S31"]["bbox"] == [1, 5, 1.2, 5.2]


def test_a_history_written_before_is_converted_and_kept(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.layout_add_shapes("d", [R(0, 0)])
    S.layout_add_shapes("d", [R(1, 0)])
    S.design_save("d", "v1")
    d = tmp_path / "d"
    # rewrite the history as v0.47.0 wrote it: whole steps, one hash of the whole state
    idx = json.loads((d / "history" / "index.json").read_text())
    whole =[json.loads((d / "history" / "steps" / s["file"]).read_text()) for s in idx["steps"]]
    state1 = whole[0]
    state2 = history._apply(state1, whole[1], True)
    legacy = lambda st: __import__("hashlib").sha1(json.dumps(st, sort_keys=True).encode()).hexdigest()[:16]
    for s, st in zip(idx["steps"], (state1, state2)):
        (d / "history" / "steps" / s["file"]).write_text(json.dumps(st))
        s["hash"] = legacy(st)
        s.pop("parts"), s.pop("kind")
    for e in idx["saved"]:
        e["hash"] = legacy(json.loads((d / "history" / "saved" / e["file"]).read_text()))
        e.pop("parts")
    idx.pop("format"), idx.pop("files")
    (d / "history" / "index.json").write_text(json.dumps(idx))
    later = Session(pdk, tmp_path)
    h = later.design_history("d")
    assert h["unsaved_changes"] is False and h["can_undo"] and len(h["undo"]) == 1
    later.layout_add_shapes("d", [R(2, 0)])                  # no "changed outside rhythmock" step
    assert [s["what"] for s in later.design_history("d")["undo"]] == ["layout_add_shapes", "layout_add_shapes"]
    later.undo("d", 2)
    assert sorted(later.lay("d").objects) == ["S1"]


def test_without_its_oldest_whole_step_the_history_stops_at_the_next_whole_one(pdk, tmp_path, journal, monkeypatch):
    monkeypatch.setattr(history, "MAX_STEPS", 4)
    S = Session(pdk, tmp_path)
    S.layout_add_shapes("d", grid(30))
    for k in range(4):
        S.layout_move("d", ["S1"], 1, 0)                    # the whole first step is dropped
    assert history.History(tmp_path / "d")._index()["steps"][0]["kind"] == "diff"
    assert len(S.undo("d", 9)["undone"]) == 3                # only differences: all the way back
    S.redo("d", 3)
    f = tmp_path / "d" / "layout.json"                       # a change outside rhythmock: a whole step
    data = F.read_layout(tmp_path / "d")
    data["objects"][1]["bbox"] = [9, 9, 10, 10]
    f.write_text(json.dumps(data))
    (tmp_path / "d" / F.JOURNAL).unlink(missing_ok=True)
    S.layout_move("d", ["S1"], 1, 0)
    kinds = [s["kind"] for s in history.History(tmp_path / "d")._index()["steps"]]
    assert kinds == ["diff", "diff", "full", "diff"]
    assert len(S.design_history("d")["undo"]) == 1 and len(S.undo("d", 9)["undone"]) == 1


def test_a_refused_batch_leaves_the_large_layout_as_it_was(pdk, tmp_path, journal):
    S = Session(pdk, tmp_path)
    S.layout_add_shapes("d", grid(30))
    S.layout_add_shapes("d", [R(0, 5)])
    before = F.read_layout(tmp_path / "d")
    with pytest.raises(ApiError):
        S.layout_add_shapes("d", [R(0, 6), R(1, 6), {"type": "rect", "layer": "nosuch", "bbox": [0, 0, 1, 1]}])
    assert F.read_layout(tmp_path / "d") == before and len(S.lay("d").objects) == 31
    assert S.layout_add_shapes("d", [R(0, 6)])["added"][0]["id"] == "S32"


def test_the_deck_is_run_again_only_around_the_changes(pdk, tmp_path, counter_sch, monkeypatch):
    """FreePDK45's deck declares that its rules look no farther than 5 um (pdk.toml
    reach_um), so on a large layout it is run on a window around each change. With
    RHYTHMOCK_VERIFY_STORE every windowed result is compared with the whole deck."""
    from rhythmock import deck
    if not deck.klayout_app()["works"]:
        pytest.skip("needs the KLayout application to run the deck")
    monkeypatch.setenv("RHYTHMOCK_DECK_WINDOW_MIN", "0")
    monkeypatch.setenv("RHYTHMOCK_DECK_MODE", "live")
    monkeypatch.setenv("RHYTHMOCK_VERIFY_STORE", "1")
    S = Session(pdk, tmp_path)
    S._adopt_schematic("c", counter_sch, True)
    S.auto_place("c"), S.add_power_straps("c"), S.auto_route("c")
    S.layout_add_shapes("c", [R(20 + 5 * i, 20 + 5 * j) for i in range(36) for j in range(36)])
    windows = []
    real = deck._write_window
    monkeypatch.setattr(deck, "_write_window", lambda *a: (windows.append(a[1]), real(*a))[1])
    S.run_drc("c")                                         # the whole deck, once
    for edit in (lambda: S.layout_add_shapes("c", [{"type": "rect", "layer": "metal2", "bbox": [100, 100, 101, 100.04]}]),
                 lambda: S.layout_add_shapes("c", [R(150.25, 150)]),             # too close to a square
                 lambda: S.layout_move("c", [S.lay("c").instances()[0]["id"]], 0.0, 0.0),
                 lambda: S.layout_delete("c", [max(S.lay("c").objects, key=lambda i: int(i[1:]))])):
        edit()
        r = S.run_drc("c")                                 # compared with the whole deck inside
    assert len(windows) >= 3 and all(w[2] - w[0] < 60 for w in windows)
    assert any(v["rule"].startswith("FreePDK45:") for v in r["violations"])     # the narrow wire is still there
