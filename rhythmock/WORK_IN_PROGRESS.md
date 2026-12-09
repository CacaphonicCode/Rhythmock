# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Status (2026-12-09, v0.58.0): committed but UNTESTED: run the full suite next time

Branch `feature/keepin-misc-tests` (not pushed, not merged) has v0.58.0: keep-in regions,
the `misc` test category with the two Pac-Man cases, Gemini marked tested, backlog B17
(`HANDOFF.md`, v0.58.0). Only these tests were run: `tests/test_lvs_constraints.py` and
`tests/test_flow.py` (18 passed), plus reference runs of both Pac-Man cases with the
helpers (both solvable). **The full suite has not been run** (the owner stopped it to save
usage). Next session, before anything else:

1. `pixi run test` on the branch; fix what fails (the new tests:
   `test_keepin_*` in `test_lvs_constraints.py`, `test_flow_inside_a_keepin_shape`,
   `test_a_keepin_area_too_small_says_so`, `test_a_misc_case_puts_its_regions_on_the_agents_layout`).
2. Then push, open the pull request and merge it; remove this section.

A test battery of the two misc cases (Claude Code: Opus, Sonnet, Haiku x low, medium, high;
18 runs) was started on 2026-12-09: `USER-DATA/test-battery/20261209-misc-pacman/`.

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
