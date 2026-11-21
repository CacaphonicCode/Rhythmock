# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-20): a facelift for the web UI (v0.12.0, branch `ui/facelift`)

**Why.** The owner called the page "pretty obtuse" and asked for a new coat
of paint (lowest priority, after the editing work, which is merged). Today
everything sits in one long right-hand column, drawing needs two steps (drag
a region, then press a button far away), there is no wheel zoom or panning,
and the layout picture changes colour with the zoom level.

**Plan** (tick when committed; each step is its own commit):

1. [x] Stable picture: layer styles without blending dot patterns (solid or
       outline fills, fixed order), so colours no longer change with zoom; a
       layer legend from the same styles. Check: renders at several widths
       look the same.
2. [x] Canvas: tool strip over the picture (Select, Rectangle, Via, Label,
       Keep-out, Locked, Region) that draws directly with the mouse; wheel
       zoom around the pointer; pan with the middle button or Space+drag.
3. [x] Panels: the right-hand column becomes tabs (Design, Layout, Check,
       Simulate, History, Agent, All tools); header tidied; consistent
       spacing and type. Every control keeps calling the same tools
       (test_parity).
4. [ ] Browser tests updated and extended (drawing with the tools, zoom),
       screenshot, docs (README, OWNER_GUIDE), HANDOFF v0.12.0; PR, merge.

**If you pick this up half-way:** `git log` shows which steps are
committed. A step that is not ticked here and has no commit has not been
started, whatever files you find; run `git status` and `pixi run test`
first.

## Log

(newest first; one line per step with the commit that contains it)

* Steps 2 and 3 (one commit; they share the page code): tool strip, zoom and pan, tabs ("The web UI gets drawing tools ...").
* Step 1: stable layer styles and legend data ("Layout pictures keep their colours ...").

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
