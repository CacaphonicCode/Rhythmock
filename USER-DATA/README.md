# USER-DATA: everything that is yours

Everything rhythmock keeps for you is in this folder, and **git ignores all of
it** except this README, the example AI-program list and the open kits. Back it
up yourself if it matters to you.

| folder | what goes in it |
|---|---|
| `workspaces/` | your workspaces, one folder each: designs, input files, AI runs (summaries and full logs), snapshots. `default/` is used when a command names no workspace (`-w NAME` picks another) |
| `ProcessDesignKit/` | the kits, one folder each. `freepdk45/` and `gf180mcu/` are the open kits (the only ones git keeps). `pixi run rhythmock pdk new NAME` makes a folder for a new kit, with labeled folders for its files |
| `agents/` | the AI agent programs rhythmock may start: `assistants.default.toml` (comes with rhythmock, used as it is) and, once you add or edit an agent, your own `assistants.toml` |
| anything else | your own notes and files: git ignores them here too |

A licensed (commercial) kit's files belong in its own folder in
`ProcessDesignKit/`, which git ignores.
