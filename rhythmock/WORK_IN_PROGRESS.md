# Work in progress

This file says what is being worked on **right now** and why, so that anyone
(or any model) picking the repository up mid-way knows where things stand.
It is written before the work starts and updated as it goes. When a goal is
finished, its state goes to `HANDOFF.md`, the what-and-why is in the commit
messages, and its section here is removed.

## Goal (2026-11-23): the web UI shows workspaces, kits, agents and layers plainly

**Why.** The owner, using the web UI: it is not obvious how to connect an agent
to do a task or which agents are available; how to switch or create a
workspace; how to create or switch a kit; and layers should be chosen with
checkboxes on the left instead of typing their names.

**Design.** The process serves the UI and the MCP server for one workspace and
kit, both fixed at start. Switching workspace or kit from the page therefore
restarts the process in place (`os.execve`, same arguments, the workspace given
through `RHYTHMOCK_WORKSPACE`), and the page reloads when it is back. Refused
while an Assistant run is going, when an agent program started rhythmock
(stdio: a restart would cut it off), and in `agent prompt` runs (fixed
workspace). The handler gets the restart as a function, so tests never exec.

**Plan** (each step is its own commit):

1. [ ] Layers: a checkbox list on the left (colour swatch, All / None), remembered
   per browser; the "show layers" text field goes. Browser test.
2. [ ] Workspaces and kits: a header button opens a panel: workspaces (open,
   new with a kit, copy), kits (list with state, new kit = its labeled folders
   and what goes in each, check with doctor), the workspace's kit (change
   while empty). APIs + restart (server and `rhythmock ui`), refusals. Tests:
   API, a real restart of a server process, the panel in a browser.
3. [ ] Agents: the tabs "Agent" -> "Activity" and "Assistant" -> "AI agents";
   in it, how to give an agent a task in three steps, every listed agent with
   its state (ready / not installed / not connected, tested or not) and what to
   do, a model field, and the other ways (terminal `agent prompt`, connecting
   an agent program to the MCP address); the header's agent pill leads there.
   Browser test.
4. [ ] Docs, screenshots checked, v0.24.0.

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
