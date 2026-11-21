# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-21): a kit is its folders (no `pdk scan`)

**Why.** The owner: "you should not need to run pdk scan; the folders
themselves should be the way kits are stored, they shouldn't just be an
interface to the user." So rhythmock reads a kit's files from its labeled
folders every time it loads it; pdk.toml holds only settings that cannot be
found by looking (supply pins, routing layers, device layers, ...).

**Plan** (each step is its own commit):

1. [x] `kitlayout.py`: the labeled folders and how files are found in them
   (technology LEF first by content; ambiguity is an error naming the files
   and the pdk.toml key that settles it). `Pdk` loads from the folders;
   explicit `[files]`, `[spice].models` and `[[drc.decks]]` still win (the
   test mini-kit and the owner's template use them); pdk.toml becomes
   optional. `pdk scan` removed; `pdk new` writes a settings-only pdk.toml.
2. [ ] The free kit in the same layout (git mv into technology/,
   design_rules/, cell_library/, device_models/, reference/), its pdk.toml
   without file paths; tests, exporter test and docs follow.
3. [ ] Docs, v0.21.0.

Next goal after this one: token counts and reasoning logs for every AI
program (the owner's request of 2026-11-21).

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
