# Notes for coding agents

If this folder sits inside the restart kit, read `../FOR_FUTURE_MODELS.md` first: it has the
full rules, checklists and the owner's situation. Then `WORK_IN_PROGRESS.md` (is something
half-finished?) and `docs/BACKLOG.md` (what is left, with steps).

Otherwise start with `RESTART_GUIDE.md` (setup per platform, rules for private kit files, work plan),
then `HANDOFF.md` (state, decisions, module map, backlog), then `README.md`.

    pip install -e ".[dev]"     # Python >= 3.10
    pytest                      # must stay green
    virtmock flow examples/counter4.v --top counter4

Rules for this repository:
* Commit with the identity already set in `.git/config` (`Local Dev <local@localhost>`).
* Private kits live in `pdks/private/` (git-ignored); nothing from them goes into git, tests, docs or off the machine.
* PDK files under `pdks/freepdk45/` are third-party and stay unmodified; kit-specific
  values belong in `pdk.toml`, never in the Python code.
* Every DRC rule from the tech file must be either checked or reported in
  `unsupported_rules`.
* Every tool goes in `src/virtmock/tools.py` so the MCP server and the web UI stay equal.
* Update `HANDOFF.md` when the state changes; the plan lives in `docs/BACKLOG.md`.
* Before a piece of work, write goal and plan into `WORK_IN_PROGRESS.md` and commit; after it,
  explain what and why in the commit message.
* Run `python -m pytest -q` and read the result *before* committing; never
  `pytest | tail && git commit` (the pipe hides failures).
