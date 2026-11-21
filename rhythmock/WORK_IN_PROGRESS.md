# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-21): a ProcessDesignKit folder of kits, one chosen per workspace

**Why.** The owner wants a `ProcessDesignKit/` folder in the project where
every subfolder is one complete kit; only the free FreePDK45 kit is committed,
every other folder there is ignored by git (that is where confidential kits go,
replacing `rhythmock/pdks/private/`). The owner picks the kit for each
workspace.

**Plan** (each step is its own commit):

1. [x] Move `rhythmock/pdks/freepdk45` to `ProcessDesignKit/freepdk45` (git mv,
   history kept); `.gitignore`: `/ProcessDesignKit/*` except `freepdk45/` and
   its README; old `rhythmock/pdks/` stays ignored; tests and scripts use the
   new path.
2. [ ] `kits.py`: list the kits, resolve `--pdk NAME` (a folder name there) or a
   path; a workspace records its kit in workspace.json (`workspace new X --pdk
   KIT`, copies and diverges inherit it); every command, the MCP server, the web
   UI and agent runs use it; `--pdk` naming another kit is refused; `pdk list`,
   `pdk show`, `pdk use KIT` (only while the workspace has no designs). Tests.
3. [ ] Docs (paths, NDA notes, how to pick a kit), v0.19.0.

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
