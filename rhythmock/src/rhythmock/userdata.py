"""Where the owner's own data lives: one folder, `Rhythmock/USER-DATA/`.

    USER-DATA/
        workspaces/<name>/        named workspaces; "default" when none is chosen
        ProcessDesignKit/<kit>/   one folder per kit (only freepdk45/ is in git)
        agents/assistants.toml    the AI agent programs (copy assistants.example.toml)
        kit_records/              notes and summaries about the owner's real kit

Git ignores everything here except the READMEs, the example AI-program list and
the free kit. `$RHYTHMOCK_USER_DATA` moves the whole folder; `$RHYTHMOCK_WORKSPACES`
and `$RHYTHMOCK_KITS` move one part.
"""
from __future__ import annotations

import os
from pathlib import Path

# The Rhythmock folder (rhythmock is installed from it in place, see pixi.toml).
PROJECT = Path(__file__).resolve().parents[3]
FOLDER = "USER-DATA"


def user_data() -> Path:
    r = os.environ.get("RHYTHMOCK_USER_DATA")
    if r:
        return Path(r).expanduser().resolve()
    base = PROJECT if (PROJECT / "pixi.toml").exists() else Path.cwd()
    return (base / FOLDER).resolve()


def assistants_file() -> Path:
    """The AI-program list: USER-DATA/agents/assistants.toml (an assistants.toml in the
    current folder, where it was before v0.20.0, is still used when that one is missing)."""
    new = user_data() / "agents" / "assistants.toml"
    old = Path.cwd() / "assistants.toml"
    return old if not new.exists() and old.exists() else new


def assistants_example() -> Path:
    return user_data() / "agents" / "assistants.example.toml"
