# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-23): moving the view, sideways scrolling, layers in chip order

**Why.** The owner: right-click and drag should move the view; horizontal
scrolling should be removed or handled differently (a sideways scroll zoomed
in, since every wheel event zoomed and only the vertical amount was read; and
at about 1100 px the header made the page scroll sideways); the layer list
should follow the order of the layers on the chip, not names.

**Plan** (each step is its own commit):

1. [x] Right-drag moves the view (no context menu on the picture); a sideways
   scroll (touchpad, Shift+wheel) moves the view sideways instead of zooming;
   the header wraps instead of widening the page. Browser test.
2. [ ] `Pdk.layer_order()`: the drawable layers bottom to top: the kit's own
   layer list up to the first metal, then the metal/via chain of the via
   definitions, then the rest as markers (not on the chip); `[layers] order`
   in pdk.toml overrides. The layer list shows the top of the chip at the top,
   markers separate; the layer drop-down follows. Tests.
3. [ ] Docs, v0.26.0.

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
