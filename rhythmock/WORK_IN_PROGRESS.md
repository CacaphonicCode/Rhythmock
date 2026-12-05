# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-12-04): large layouts (backlog B13), first the storage

**Why.** The owner wants layouts of millions, eventually billions, of rectangles;
the owner allowed deep changes and is away overnight. Measured at 200,000
rectangles (v0.48.0): one edit 1.36 s, a query of a small area 2.0 s, undo
1.06 s, a full check 13.9 s; each undo step stores a full copy (54 MB after two
edits). The edit and undo costs are writing and hashing the whole layout.

**Plan** (tick when committed; each step is its own commit):

1. [x] Storage: large layouts write a journal of their changes
   (`layout.journal`) next to `layout.json`, rewritten into it now and then;
   undo steps store only the changed objects; the state's hash is a sum of
   per-object hashes, updated per change. Small layouts are written as before.
   Old histories are converted on first use. Verified by running the whole
   suite with the journal forced on and every write read back and compared.
2. [x] Geometry kept up to date per edit instead of rebuilt (queries, pictures,
   checks); queries of an area use a spatial search.
3. [x] Checks (DRC, LVS) on large layouts: profile, then the largest costs.
4. [ ] Measure again at 200,000 and 1,000,000; record in `HANDOFF.md` and B13.

**If you pick this up half-way:** `git log` shows which steps are committed.
Run `git status` and `pixi run test` first. Benchmarks:
`rhythmock/tools/bench_large.py` (added in step 1).

## Log

(newest first)

* Steps 2 and 3, geometry and the rule deck: a small-area query 2.0 s -> 0 s after the
  first (which builds the index, 2.3 s); a full check after one edit 14.9 s -> 6.6 s
  (the deck runs on a window around the change; rhythmock's own DRC and LVS are still
  whole: about 5 s at 200,000 rectangles).
* Step 1, storage: edit 1.36 s -> under 5 ms, undo 1.06 s -> under 5 ms at 200,000 rectangles; full suite also passes with the journal forced on for every design.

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
