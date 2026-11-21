# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-20): undo/redo, clickable shapes, and explicit saving (v0.11.0, branch `feature/editing`)

**Why.** The owner opened the web UI, drew four rectangles into the example
counter without realising every edit was being written to disk, and had no
way to see or reverse it. They asked for: (1) undo and redo in the UI and
the MCP server; (2) clicking on drawn shapes and working with them; (3) a
clear way to tell saved from unsaved changes instead of silent auto-save.
Their wording left the design of (3) to us.

**Design.**

* The design files (`layout.json`, `schematic.json`) stay live on disk:
  that is how the UI and an agent see each other's work. They are the
  *working copy*. Saving is explicit: **Save** records a numbered, labelled
  version; **Revert** brings back the last saved (or any) version; **Save
  as** copies the design under a new name. The UI always shows "saved" or
  "N unsaved changes since version K".
* **Undo/redo** is one history per design, on disk in
  `workspace/<design>/history/`, shared by every process on the workspace
  and kept across restarts. It covers layout, schematic and region
  constraints. Each step records who (owner/agent) and which tool. The owner
  can undo anything; an agent only its own steps (as with constraints).
  Replaces the in-memory `Layout._undo` and the `layout_undo` tool.
* **Shapes in the UI:** click selects (repeat clicks cycle through
  overlapping objects); drag moves; corner handles resize rectangles;
  Delete, arrow keys, Ctrl+Z / Ctrl+Y / Ctrl+S; a panel shows the selected
  object's fields for editing. Dragging on empty space still marks a
  region. Every action is an MCP tool (parity test).

**Plan** (tick when committed; each step is its own commit):

1. [x] `history.py` + `Session`: shared undo/redo, saved versions; tools
       `undo`, `redo`, `design_history`, `design_save`, `design_save_as`,
       `design_revert`, `layout_move`; `layout_undo` removed; tests.
2. [x] UI: save bar (state, Save, Save as, Revert, versions), Undo/Redo
       buttons naming the step, keyboard shortcuts; browser test.
3. [x] UI: click-select, highlight, properties panel, drag-move, resize,
       Delete/arrows; browser test.
4. [ ] `flow` and `task setup` save version 1; docs (README, AGENT_GUIDE,
       OWNER_GUIDE, HANDOFF v0.11.0), screenshot; full test run; PR.

Afterwards, as a separate PR (lowest priority, asked by the owner): a
facelift for the web UI.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `pixi run test`
first.

## Log

(newest first; one line per step with the commit that contains it)

* Steps 2 and 3 (one commit, as they share the page code): save bar, history panel, selecting / moving / resizing shapes, shortcuts ("The web UI shows unsaved changes ...").
* Step 1: shared undo/redo, saved versions, new tools (the commit "Undo, redo and saved versions ...").

## Template

    ## Goal (<date>): <what, in one line>

    **Why.** <the reason, in the owner's terms>

    **Plan** (tick when committed; each step is its own commit):

    1. [ ] <step>
    2. [ ] <step>

    **If you pick this up half-way:** `git log` shows which steps are
    committed. A step that is not ticked here and has no commit has not been
    started, whatever files you find; run `git status` and
    `pixi run test` first.

    ## Log

    (newest first; one line per step with the commit that contains it)
