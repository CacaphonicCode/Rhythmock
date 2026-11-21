"""The graded tasks: each one can be set up, starts unfinished, and has a solution
that reaches done=true (so a task an agent fails is the agent's failure, not the task's)."""
import pytest

from rhythmock import tasks
from rhythmock.api import ApiError, Session

# A hand-drawn inverter that satisfies the tech-file rules, the rule deck and transistor-level LVS.
R = lambda layer, x1, y1, x2, y2: {"type": "rect", "layer": layer, "bbox": [x1, y1, x2, y2]}
L = lambda text, x, y: {"type": "label", "layer": "metal1", "x": x, "y": y, "text": text}
INVERTER = [
    R("pwell", -0.3, -0.2, 0.35, 0.5), R("nwell", -0.3, 0.5, 0.35, 1.45),
    R("nimplant", -0.3, -0.2, 0.35, 0.55), R("pimplant", -0.3, 0.55, 0.35, 1.45),
    R("active", -0.16, 0.0, 0.21, 0.415), R("active", -0.16, 0.66, 0.21, 1.29),         # W = 0.415 and 0.63
    R("poly", 0.0, -0.06, 0.05, 1.35), R("poly", -0.075, 0.47, 0.05, 0.545),             # gate, and a pad for its contact
    R("contact", -0.155, 0.17, -0.09, 0.235), R("contact", 0.14, 0.17, 0.205, 0.235),
    R("contact", -0.155, 0.94, -0.09, 1.005), R("contact", 0.14, 0.94, 0.205, 1.005),
    R("contact", -0.07, 0.475, -0.005, 0.54),
    R("metal1", -0.155, 0.135, -0.09, 0.27), R("metal1", -0.155, 0.905, -0.09, 1.04),
    R("metal1", 0.14, 0.135, 0.205, 1.04), R("metal1", -0.105, 0.475, 0.03, 0.54),
    L("VSS", -0.12, 0.2), L("VDD", -0.12, 0.97), L("out", 0.17, 0.5), L("in", -0.04, 0.5),
]


def test_task_files():
    names = [t["name"] for t in tasks.list_tasks()]
    assert names == sorted(names) and len(names) == 6 and [t["level"] for t in tasks.list_tasks()] == [1, 2, 2, 3, 4, 5]
    with pytest.raises(ApiError, match="not found"):
        tasks.load_task("no_such_task")


def test_freeform_inverter_task(pdk, tmp_path):
    S = Session(pdk, tmp_path)
    r = tasks.setup(S, "t5_freeform_inverter", design="inv")
    assert r["status"] == {"n_objects": 0, "unplaced_instances": [], "done": False}
    assert "transistor level" in (tmp_path / "inv" / "TASK.md").read_text()
    S.layout_add_shapes("inv", INVERTER)
    st = S.design_status("inv")
    assert st["drc"]["clean"], S.run_drc("inv")["violations"][:3]
    assert st["lvs"]["level"] == "transistor" and st["lvs"]["match"] and st["done"]
    assert st["lvs"]["layout_devices"] == {"NMOS_VTL": 1, "PMOS_VTL": 1}
    sc = S.score("inv")
    assert sc["done"] and sc["lvs_match"] and sc["calls"]["total"] == 0            # setup is not counted as agent effort
    # a wrong transistor width keeps the task unfinished
    S.layout_modify("inv", S.layout_query("inv", layer="active")["objects"][0]["id"], {"bbox": [-0.16, 0.0, 0.21, 0.5]})
    st = S.design_status("inv")
    assert not st["lvs"]["match"] and not st["done"]


def test_connect_two_cells_task(pdk, tmp_path):
    S = Session(pdk, tmp_path, allow_auto=False)
    tasks.setup(S, "t1_connect_two_cells", design="t1")
    assert S.design_status("t1")["lvs"]["summary"] == {"missing_port_label": 5, "open": 1}
    pad = {"enc1": [0, 0], "enc2": [0.0025, 0.035], "net": "n"}
    shapes = [{"type": "via", "viadef": "M2_M1", "x": 0.285, "y": 0.855, **pad},
              {"type": "via", "viadef": "M2_M1", "x": 0.6825, "y": 0.6125, **pad},
              {"type": "path", "layer": "metal2", "width": 0.07, "net": "n",
               "points": [[0.285, 0.855], [0.285, 1.0], [0.6825, 1.0], [0.6825, 0.6125]]}]
    for inst, pin, port in (("u1", "A1", "a"), ("u1", "A2", "b"), ("u2", "ZN", "y"), ("u1", "VDD", "VDD"), ("u1", "VSS", "VSS")):
        x, y = S.layout_instance_pins("t1", inst)["pins"][pin]["shapes"][0]["anchor"]
        shapes.append({"type": "label", "layer": "metal1", "x": x, "y": y, "text": port})
    S.layout_add_shapes("t1", shapes)
    assert S.design_status("t1")["done"]


@pytest.mark.parametrize("name", ["t2_route_counter", "t3_route_counter_obstacles", "t4_place_and_route"])
def test_cell_tasks_are_solvable(pdk, tmp_path, name):
    S = Session(pdk, tmp_path)
    r = tasks.setup(S, name)
    task, _ = tasks.load_task(name)
    assert not r["status"]["done"] and r["constraints"] == len(task["constraints"])
    assert S.lay(name).constraints_frozen
    with pytest.raises(ApiError, match="frozen"):
        S.constraint_add(name, "keepout", [0, 0, 1, 1])
    if r["status"]["unplaced_instances"]:
        S.auto_place(name)
        S.add_power_straps(name)
    assert S.auto_route(name)["failed"] == []
    st = S.design_status(name)
    assert st["drc"]["n_constraint_violations"] == 0
    assert st["done"], (st["drc"]["summary"], st["lvs"]["summary"])


def test_prepare_run_writes_everything_an_agent_run_needs(tmp_path):
    """`rhythmock task prepare-run`: the set-up of the agent runs recorded in HANDOFF.md, as one command."""
    import os
    import subprocess
    S = Session("../USER-DATA/ProcessDesignKit/freepdk45", tmp_path / "ws")
    r = tasks.prepare_run(S, "t1b_connect_two_cells_obstacle", tmp_path / "agent", port=8799, calls=77)
    d = tmp_path / "agent"
    wrapper = "vm.cmd" if os.name == "nt" else "vm"
    assert r["files"] == sorted(["PROMPT.md", "RUN.md", "TASK.md", wrapper])
    assert "--no-auto --freeze-constraints --transport streamable-http --port 8799" in r["start_server"]
    prompt = (d / "PROMPT.md").read_text()
    assert "at most about 77" in prompt and '{"design": "t1b_connect_two_cells_obstacle"}' in prompt and "{" + "vm}" not in prompt
    assert "keep-out" in (d / "TASK.md").read_text() and "LOOK at the picture" in (d / "RUN.md").read_text()
    assert not S.design_status("t1b_connect_two_cells_obstacle")["done"]          # the design exists and is open
    if os.name != "nt":                                                           # the wrapper only passes tools/call
        p = subprocess.run([str(d / "vm"), "flow"], capture_output=True, text=True)
        assert p.returncode == 2 and "usage" in p.stderr
