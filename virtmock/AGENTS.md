# Notes for coding agents

Start with `HANDOFF.md` (state, decisions, module map, next steps), then `README.md`.

    pip install -e ".[dev]"     # Python >= 3.11
    pytest                      # must stay green
    virtmock flow examples/counter4.v --top counter4

Rules for this repository:
* Commit with the identity already set in `.git/config` (`Local Dev <local@localhost>`).
* PDK files under `pdks/` are third-party and stay unmodified; kit-specific
  values belong in `pdk.toml`, never in the Python code.
* Every DRC rule from the tech file must be either checked or reported in
  `unsupported_rules`.
* Update `HANDOFF.md` when the state or the plan changes.
