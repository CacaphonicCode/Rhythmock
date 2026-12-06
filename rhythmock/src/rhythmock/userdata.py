"""Where the owner's own data lives: one folder, `Rhythmock/USER-DATA/`.

    USER-DATA/
        workspaces/<name>/        named workspaces; "default" when none is chosen
        ProcessDesignKit/<kit>/   one folder per kit (only freepdk45/ is in git)
        agents/assistants.toml    your own list of AI agent programs, if you made one
                                  (else agents/assistants.default.toml is used)
        agents/prices.toml        your own price list for test-battery prices, if you made
                                  one (else agents/prices.default.toml is used)
        (anything else)           your own notes; ignored by git like the rest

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
    """The AI-program list in use: the owner's own (assistants_own(); an assistants.toml in
    the current folder, where it was before v0.20.0, also counts), else the default list
    that comes with rhythmock (assistants_default())."""
    own = assistants_own()
    old = Path.cwd() / "assistants.toml"
    if own.exists():
        return own
    if old.exists():
        return old
    return assistants_default()


def assistants_own() -> Path:
    """The owner's own list of AI agent programs: USER-DATA/agents/assistants.toml, made
    when they add or edit an agent (it need not exist)."""
    return user_data() / "agents" / "assistants.toml"


def assistants_default() -> Path:
    """The default list that comes with rhythmock (committed; replaced on updates)."""
    return PROJECT / FOLDER / "agents" / "assistants.default.toml"

