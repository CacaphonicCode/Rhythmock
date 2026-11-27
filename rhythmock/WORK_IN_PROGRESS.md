# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-26): FasterCap inside the project, and usable by Rhythmock itself

**Why.** The owner asked for three things after v0.32.0: (A) the project folder
renamed so its path has no space (done outside git: it is now
`mock-environment-files`), (B) a hard stop with a clear message when someone
tries the FasterCap build from a folder whose path has a space, and (C)
FasterCap built inside the project through pixi and, if it truly is the more
reliable way to get capacitance, usable by Rhythmock's own extraction and not
only by a comparison test.

**Plan** (tick when committed; each step is its own commit):

1. [x] The build moves into the project: the build tools become an
   environment of the main `pixi.toml` (one lock file), the result is
   `.pixi/fastercap`, no copy in `~/.cache`. A path with a space stops the
   build with a message that says what to do.
2. [ ] Is the field solver the more reliable one? Evidence, kept as tests:
   FasterCap against cases with an exact answer, and where the kit's rule
   numbers come from. Written down in `docs/LIMITATIONS.md` either way.
3. [ ] If step 2 says yes: the capacitance can come from the field solver
   (a choice next to the rule model, which stays the default: it needs no
   extra program and is fast). Rhythmock builds the 3D model itself from the
   kit's layer heights (`pdk.toml`), so it does not depend on kpex; kpex's
   own FasterCap run is the check on that model.
4. [ ] Docs, version, HANDOFF.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and
`pixi run test` first.

## Log

(newest first; one line per step with the commit that contains it)

* Step 1: "FasterCap is built inside the project; a path with a space stops the build".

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
