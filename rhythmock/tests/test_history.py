"""Undo/redo and saved versions (history.py). The owner (web UI, CLI) and an agent
(MCP server) share one workspace; two Session objects on one folder stand for those
two processes. The owner once drew into the example counter in the UI without
knowing every edit was being written; these tests pin down the cure: every change
can be undone, saving is explicit, and "unsaved changes" is always known."""
import json

import pytest

from rhythmock import history
from rhythmock.api import ApiError, Session

RECT = lambda layer, b: {"type": "rect", "layer": layer, "bbox": b}


@pytest.fixture()
def two(pdk, tmp_path):
    owner = Session(pdk, tmp_path)
    agent = Session(pdk, tmp_path, role="agent")
    owner.layout_add_shapes("d", [RECT("metal1", [0, 0, 1, 1])])        # the design's first state
    return owner, agent


def ids(S, design="d"):
    return sorted(o["id"] for o in S.layout_query(design)["objects"])


def test_undo_and_redo_across_processes_and_restarts(two, pdk, tmp_path):
    owner, agent = two
    owner.layout_add_shapes("d", [RECT("metal2", [0, 0, 1, 1])])
    agent.layout_add_shapes("d", [RECT("metal3", [0, 0, 1, 1])])
    assert ids(owner) == ["S1", "S2", "S3"]

    r = owner.undo("d")                                   # the owner may undo the agent's change
    assert r["undone"][0]["by"] == "agent" and r["undone"][0]["what"] == "layout_add_shapes"
    assert ids(agent) == ["S1", "S2"]                     # the other process sees it at once
    later = Session(pdk, tmp_path)                        # a restart keeps the history
    assert later.redo("d")["redone"][0]["by"] == "agent" and ids(owner) == ["S1", "S2", "S3"]

    assert owner.undo("d", steps=5)["undone"].__len__() == 2      # stops at the first state
    assert ids(owner) == ["S1"]
    assert owner.undo("d")["note"] == "nothing to undo"
    owner.layout_add_shapes("d", [RECT("metal4", [2, 2, 3, 3])])   # a new change ends the redo branch
    assert owner.design_history("d")["can_redo"] is False


def test_an_agent_undoes_only_its_own_changes(two):
    owner, agent = two
    agent.layout_add_shapes("d", [RECT("metal2", [0, 0, 1, 1])])
    owner.layout_add_shapes("d", [RECT("metal3", [0, 0, 1, 1])])
    with pytest.raises(ApiError, match="made by the owner; an agent can only undo its own"):
        agent.undo("d")
    owner.undo("d")
    assert agent.undo("d", steps=3)["undone"] == [{"what": "layout_add_shapes", "by": "agent",
                                                    "time": agent.design_history("d")["redo"][0]["time"]}]
    assert ids(owner) == ["S1"]                          # stopped before the owner's first state


def test_saving_is_explicit_and_unsaved_changes_are_counted(two):
    owner, agent = two
    h = owner.design_history("d")
    assert h["never_saved"] and h["unsaved_changes"]
    assert owner.design_save("d", "first")["saved"]["version"] == 1
    assert owner.design_history("d")["unsaved_changes"] is False

    agent.layout_add_shapes("d", [RECT("metal2", [0, 0, 1, 1])])
    owner.layout_move("d", ["S2"], 1, 0)
    h = owner.design_history("d")
    assert h["unsaved_changes"] and h["changes_since_save"] == 2 and h["last_saved"]["label"] == "first"
    owner.undo("d", 2)                                   # back at the saved content: saved again
    assert owner.design_history("d")["unsaved_changes"] is False
    owner.redo("d", 2)

    r = owner.design_revert("d")                         # discard both changes ...
    assert r["reverted_to"]["version"] == 1 and ids(owner) == ["S1"] and r["unsaved_changes"] is False
    owner.undo("d")                                      # ... and a revert is undoable
    assert ids(owner) == ["S1", "S2"]
    with pytest.raises(ApiError, match="no saved version 7"):
        owner.design_revert("d", 7)


def test_save_as_copies_and_leaves_the_original(two):
    owner, _ = two
    owner.design_save("d")
    owner.layout_add_shapes("d", [RECT("metal2", [0, 0, 1, 1])])
    r = owner.design_save_as("d", "d_try")
    assert r["saved"]["version"] == 1 and r["saved"]["label"] == "copy of d"
    assert ids(owner, "d_try") == ["S1", "S2"] and owner.lay("d_try").name == "d_try"
    assert owner.design_history("d")["unsaved_changes"]          # the original keeps its unsaved change
    assert owner.design_history("d_try")["unsaved_changes"] is False
    with pytest.raises(ApiError, match="already exists"):
        owner.design_save_as("d", "d_try")


def test_a_failed_call_adds_no_step(two):
    owner, _ = two
    n = len(owner.design_history("d")["undo"])
    with pytest.raises(ApiError):
        owner.layout_add_shapes("d", [RECT("metal2", [5, 5, 6, 6]), RECT("nosuch", [0, 0, 1, 1])])
    assert ids(owner) == ["S1"] and len(owner.design_history("d")["undo"]) == n


def test_a_change_made_outside_rhythmock_is_recorded_and_undoable(two, tmp_path):
    owner, _ = two
    f = tmp_path / "d" / "layout.json"
    data = json.loads(f.read_text())
    data["objects"][0]["bbox"] = [0, 0, 2, 2]             # e.g. edited by hand
    f.write_text(json.dumps(data))
    with pytest.raises(ApiError, match="changed without rhythmock"):
        owner.undo("d")                                   # undo would silently lose the hand edit
    owner.layout_add_shapes("d", [RECT("metal2", [0, 0, 1, 1])])
    whats = [s["what"] for s in owner.design_history("d")["undo"]]
    assert whats == ["layout_add_shapes", "changed outside rhythmock"]
    owner.undo("d")
    assert owner.lay("d").objects["S1"]["bbox"] == [0, 0, 2, 2]


def test_the_oldest_steps_are_dropped(two, monkeypatch, tmp_path):
    owner, _ = two
    monkeypatch.setattr(history, "MAX_STEPS", 5)
    for i in range(8):
        owner.layout_move("d", ["S1"], 1, 0)
    assert len(list((tmp_path / "d" / "history" / "steps").iterdir())) == 5
    assert len(owner.undo("d", 99)["undone"]) == 4 and owner.lay("d").objects["S1"]["bbox"][0] == 4


def test_move_shifts_every_kind_of_object_as_one_step(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.layout_add_shapes("m", [RECT("metal1", [0, 0, 1, 1]),
                              {"type": "path", "layer": "metal2", "points": [[0, 0], [2, 0]], "width": 0.1},
                              {"type": "polygon", "layer": "metal3", "points": [[0, 0], [1, 0], [0, 1]]},
                              {"type": "via", "viadef": "M2_M1", "x": 0.5, "y": 0.5},
                              {"type": "label", "layer": "metal1", "x": 0.5, "y": 0.5, "text": "a"}])
    S.layout_place("m", "u1", 5, 5, master="INV_X1")
    every = ids(S, "m")
    n = len(S.design_history("m")["undo"])
    S.layout_move("m", every, 0.25, -0.5)
    o = S.lay("m").objects
    assert o["S1"]["bbox"] == [0.25, -0.5, 1.25, 0.5] and o["S2"]["points"] == [[0.25, -0.5], [2.25, -0.5]]
    assert o["S3"]["points"][1] == [1.25, -0.5] and (o["V4"]["x"], o["L5"]["y"]) == (0.75, 0.0)
    assert (o["I6"]["x"], o["I6"]["y"]) == (5.25, 4.5)
    assert len(S.design_history("m")["undo"]) == n + 1
    S.undo("m")
    assert S.lay("m").objects["I6"]["x"] == 5


def test_move_is_all_or_nothing_at_a_locked_region(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    S.layout_add_shapes("m", [RECT("metal1", [0, 0, 1, 1]), RECT("metal1", [3, 0, 4, 1])])
    S.constraint_add("m", "locked", [10, 0, 12, 2])
    with pytest.raises(ApiError, match="locked region"):
        S.layout_move("m", ["S1", "S2"], 7, 0)            # S2 would land in the locked region
    assert S.lay("m").objects["S1"]["bbox"] == [0, 0, 1, 1]


def test_a_task_starts_saved_and_its_setup_is_not_the_agents_to_undo(pdk, tmp_path):
    from rhythmock import tasks
    owner = Session(pdk, tmp_path)
    tasks.setup(owner, "t1_connect_two_cells", "t")
    h = owner.design_history("t")
    assert h["last_saved"]["label"] == "task start" and not h["unsaved_changes"]
    agent = Session(pdk, tmp_path, role="agent")
    with pytest.raises(ApiError, match="an agent can only undo its own"):
        agent.undo("t")


def test_the_flow_command_saves_its_result_as_version_1(pdk, tmp_path, capsys):
    from rhythmock import cli
    v = tmp_path / "mux2.v"
    v.write_text("module mux2(input a, input b, input s, output y); assign y = s ? b : a; endmodule\n")
    ws = tmp_path / "ws"
    assert cli.main(["--pdk", str(pdk.dir), "--workspace", str(ws), "flow", str(v), "--top", "mux2"]) in (0, None)
    assert "saved     : version 1" in capsys.readouterr().out
    h = Session(pdk, ws).design_history("mux2")
    assert h["last_saved"]["label"] == "result of rhythmock flow" and not h["unsaved_changes"]
