# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-21): USER-DATA folder, kit data out of core files, `pdk new`, full CLI

**Why.** The owner asked for four things:
1. Workspaces, kits, the AI-program list and any other user-specific data in
   one `USER-DATA/` folder.
2. No data about any kit other than FreePDK45 (not even file names) in the
   project's core files. Allowed exceptions: `VM-PDK-Exporter.py` with its
   test, and the guides telling the owner what to fetch from the university
   machine (`VM-PDK-Exporter.md`, `FILES_TO_COLLECT.md`).
3. A new kit gets labeled subfolders (technology, design rules, cell
   library, ...) automatically.
4. The command line can do a whole implementation from scratch.

**Plan** (each step is its own commit):

1. [x] `USER-DATA/`: `ProcessDesignKit/` (git mv; only `freepdk45/` and READMEs
   tracked), `workspaces/` (the old top-level `workspace/` becomes the named
   workspace `default`), `agents/assistants.toml` (+ the tracked example),
   `kit_records/` (the real kit's records, from `kit_data/`, now ignored);
   code defaults, tests, ignore rules.
2. [ ] Remove the real kit's names and data from every core file (README,
   OWNER_GUIDE, FOR_FUTURE_MODELS, REMINDERS, tests, rhythmock/ docs); the
   allowed exceptions point to the new places.
3. [ ] `rhythmock pdk new NAME`: labeled subfolders with a README each and a
   commented pdk.toml; `pdk scan NAME` fills in the file paths found there.
4. [ ] `rhythmock tool NAME key=value ...` runs any of the agents' tools (same
   table and checks as MCP); `tool --list`, `tool NAME --help`; a test that
   every tool is reachable and one whole design done only with CLI commands.
5. [ ] Docs, v0.20.0.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and
`pixi run test` first.

## Template

    ## Goal (<date>): <what, in one line>

    **Why.** <the reason, in the owner's terms>

    **Plan** (tick when committed; each step is its own commit):

    1. [x] <step>
    2. [x] <step>

    **If you pick this up half-way:** `git log` shows which steps are
    committed. A step that is not ticked here and has no commit has not been
    started, whatever files you find; run `git status` and
    `pixi run test` first.

    ## Log

    (newest first; one line per step with the commit that contains it)
