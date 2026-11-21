"""Named workspaces, their input files and snapshots (workspaces.py), through the
command line as a script would use them."""
import json
import time

import pytest

from rhythmock import cli
from rhythmock import workspaces as W
from rhythmock.api import ApiError, Session

INV = "module inv(input a, output y); assign y = ~a; endmodule\n"


def run(capsys, *args):
    code = cli.main(list(args))
    out = capsys.readouterr()
    return code, out.out + out.err


def test_a_scripted_session_new_inputs_snapshot_restore_diverge(pdk, tmp_path, capsys):
    v = tmp_path / "inv.v"
    v.write_text(INV)
    assert run(capsys, "workspace", "new", "Mult4x8")[0] == 0
    ws = W.root() / "Mult4x8"
    assert (ws / "workspace.json").exists() and (ws / "inputs").is_dir()
    code, out = run(capsys, "workspace", "load", "Mult4x8", "inputs", "add", str(v))       # the "load" form
    assert code == 0 and (ws / "inputs" / "inv.v").read_text() == INV
    # half-finished starting point: synthesized and placed, as for a "route it" task
    assert run(capsys, "--pdk", str(pdk.dir), "-w", "Mult4x8", "flow", str(ws / "inputs" / "inv.v"),
               "--top", "inv", "--stop-after", "place")[0] in (0, None)
    assert W.Workspace(ws).designs() == ["inv"]
    assert run(capsys, "workspace", "load", "Mult4x8", "snapshot", "new", "Pre-Agent Snapshot")[0] == 0
    placed = (ws / "inv" / "layout.json").read_text()
    # "the agent" changes things: a second design, and the first one is routed
    S = Session(pdk, ws)
    S.auto_route("inv")
    assert (ws / "inv" / "layout.json").read_text() != placed
    S.synthesize("extra", "inv", verilog_source=INV)
    S.log_call("mcp", "synthesize", {"design": "extra"}, True)              # as the MCP server logs it
    assert W.Workspace(ws).designs() == ["extra", "inv"]
    code, out = run(capsys, "-w", "Mult4x8", "snapshot", "diverge", "Pre-Agent Snapshot", "Mult4x8_b")
    assert code == 0 and W.Workspace(W.root() / "Mult4x8_b").designs() == ["inv"]
    assert W.Workspace(ws).designs() == ["extra", "inv"]                     # diverge leaves this one alone
    code, out = run(capsys, "-w", "Mult4x8", "snapshot", "restore", "pre-agent snapshot")   # any case
    assert code == 0 and "before restoring Pre-Agent Snapshot" in out
    assert W.Workspace(ws).designs() == ["inv"] and (ws / "inv" / "layout.json").read_text() == placed
    # the restore can itself be undone
    assert run(capsys, "-w", "Mult4x8", "snapshot", "restore", "before restoring Pre-Agent Snapshot")[0] == 0
    assert W.Workspace(ws).designs() == ["extra", "inv"]
    code, out = run(capsys, "-w", "Mult4x8", "snapshot", "list", "--json")
    assert [s["name"] for s in json.loads(out)] == ["Pre-Agent Snapshot", "before restoring Pre-Agent Snapshot",
                                                    "before restoring before restoring Pre-Agent Snapshot"]
    # the record of what happened is not rolled back
    assert '"extra"' in (ws / "activity.jsonl").read_text() and (ws / "workspace.json").exists()
    code, out = run(capsys, "workspace", "show", "Mult4x8_b")
    assert 'made from : workspace Mult4x8, snapshot "Pre-Agent Snapshot"' in out and "inputs/inv.v" in out
    code, out = run(capsys, "workspace", "list", "--json")
    assert [w["name"] for w in json.loads(out)] == ["Mult4x8", "Mult4x8_b"]
    code, out = run(capsys, "workspace", "new", "Copy", "--from", "Mult4x8")
    assert code == 0 and W.Workspace(W.root() / "Copy").designs() == ["extra", "inv"]
    assert not (W.root() / "Copy" / "snapshots").exists()                   # a copy starts without history


def test_mistakes_get_a_clear_message_and_exit_code_2(pdk, capsys, monkeypatch):
    code, out = run(capsys, "workspace", "new", "has space")
    assert code == 2 and "bad workspace name" in out
    code, out = run(capsys, "-w", "NoSuch", "snapshot", "list")
    assert code == 2 and "workspace new NoSuch" in out
    run(capsys, "workspace", "new", "A")
    assert run(capsys, "workspace", "new", "A")[1].count("already exists") == 1
    code, out = run(capsys, "-w", "A", "snapshot", "restore", "never made")
    assert code == 2 and 'no snapshot "never made"' in out
    code, out = run(capsys, "workspace", "delete", "A")
    assert code == 2 and "--yes" in out and (W.root() / "A").exists()
    assert run(capsys, "workspace", "delete", "A", "--yes")[0] == 0 and not (W.root() / "A").exists()
    run(capsys, "workspace", "new", "B")
    monkeypatch.setenv("RHYTHMOCK_WORKSPACE", "B")                              # chosen for every command
    code, out = run(capsys, "snapshot", "new", "s1")
    assert code == 0 and W.Workspace(W.root() / "B").find_snapshot("s1")
    assert run(capsys, "-w", "B", "--workspace", "x", "snapshot", "list")[0] == 2
    with pytest.raises(ApiError, match="workspace folder"):
        Session(pdk, W.root() / "B").synthesize("inputs", "inv", verilog_source=INV)


def test_restore_waits_while_an_agent_server_works_on_the_workspace(capsys):
    w = W.create("Busy")
    w.snapshot("s")
    (w.path / "agent_server.json").write_text(json.dumps({"pid": 1, "started": "now", "heartbeat": time.time()}))
    code, out = run(capsys, "-w", "Busy", "snapshot", "restore", "s")
    assert code == 2 and "stop it first" in out
    assert run(capsys, "-w", "Busy", "snapshot", "restore", "s", "--force")[0] == 0
    assert run(capsys, "workspace", "delete", "Busy", "--yes")[0] == 2           # never deleted under a server


def test_workspace_load_is_another_way_to_write_dash_w():
    assert cli._expand_load(["--pdk", "k", "workspace", "load", "N", "snapshot", "list"]) == \
        ["--pdk", "k", "-w", "N", "snapshot", "list"]
    assert cli._expand_load(["workspace", "list"]) == ["workspace", "list"]
    assert cli._expand_load(["flow", "workspace", "load", "x"]) == ["flow", "workspace", "load", "x"]
    with pytest.raises(SystemExit):
        cli._expand_load(["workspace", "load", "N"])                      # no command after the name
    with pytest.raises(SystemExit) as e:                                  # -w reaches the MCP server too
        cli.main(["-w", "NoSuch", "mcp", "--ui-port", "0"])
    assert e.value.code == 2


def test_named_workspaces_live_in_user_data_and_git_ignores_them(monkeypatch):
    import shutil
    import subprocess
    monkeypatch.delenv("RHYTHMOCK_WORKSPACES")
    monkeypatch.delenv("RHYTHMOCK_USER_DATA")
    assert W.root() == W.PROJECT / "USER-DATA" / "workspaces" and (W.PROJECT / "pixi.toml").exists()
    if shutil.which("git") and (W.PROJECT / ".git").exists():
        r = subprocess.run(["git", "check-ignore", "-q", "USER-DATA/workspaces/x/workspace.json"], cwd=W.PROJECT)
        assert r.returncode == 0
    # an agent never starts below the project's instruction files, nor in the home folder
    inside = W.PROJECT / "USER-DATA" / "workspaces" / "x"
    assert W.has_instructions_above(inside)
    start = W.agent_folder(inside / "runs" / "web", inside)
    assert W.PROJECT not in start.parents and not inside.exists()
    start.rmdir()


def test_commands_without_a_workspace_use_the_named_workspace_default(capsys):
    assert not (W.root() / "default").exists()
    code, out = run(capsys, "workspace", "show")
    assert code == 0 and "workspace default:" in out and "kit       : freepdk45" in out
    assert W.choose() == str(W.root() / "default")
    # an unnamed folder left there (as the old ./workspace was) becomes the named one
    W.delete("default")
    (W.root() / "default" / "counter4").mkdir(parents=True)
    assert W.choose() == str(W.root() / "default") and W.Workspace(W.root() / "default").meta()["name"] == "default"
