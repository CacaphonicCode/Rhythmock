"""Region constraints belong to whoever made them. The owner (web UI, CLI, tasks)
and an agent (MCP server) share one workspace, as when the UI is open next to a
running agent: the agent can remove only its own constraints."""
import json

import pytest

from rhythmock.api import ApiError, Session


def test_agent_cannot_remove_the_owners_areas(pdk, tmp_path):
    owner = Session(pdk, tmp_path)                       # the web UI's session
    agent = Session(pdk, tmp_path, role="agent")         # the MCP server's session
    assert owner.constraint_add("d", "keepout", [5, 5, 6, 6], mode="enforce")["by"] == "owner"
    assert agent.constraint_add("d", "keepout", [8, 8, 9, 9])["by"] == "agent"

    with pytest.raises(ApiError, match="belongs to the owner"):
        agent.constraint_remove("d", "C1")
    assert agent.constraint_remove("d", "C2") == {"removed": "C2"}
    assert [c["id"] for c in owner.constraint_list("d")["constraints"]] == ["C1"]

    # the owner may remove anything, including what an agent added
    agent.constraint_add("d", "locked", [0, 0, 1, 1])
    assert owner.constraint_remove("d", "C2") == {"removed": "C2"}
    assert owner.constraint_remove("d", "C1") == {"removed": "C1"}
    assert "by owner" in agent.constraint_list("d")["legend"]


def test_constraints_without_an_owner_field_count_as_the_owners(pdk, tmp_path):
    owner = Session(pdk, tmp_path)
    owner.constraint_add("d", "keepout", [1, 1, 2, 2])
    f = tmp_path / "d" / "layout.json"
    data = json.loads(f.read_text())
    del data["constraints"][0]["by"]                     # as written before v0.8.0
    f.write_text(json.dumps(data))
    agent = Session(pdk, tmp_path, role="agent")
    with pytest.raises(ApiError, match="belongs to the owner"):
        agent.constraint_remove("d", "C1")


def test_role_is_checked(pdk, tmp_path):
    with pytest.raises(ApiError):
        Session(pdk, tmp_path, role="admin")
