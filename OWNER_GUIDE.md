# Owner's guide: what this is, in plain words

For the person who owns this project. No chip-design knowledge assumed. If a
sentence in any other document of this kit makes no sense, the explanation
should be here; if it is not, ask the model you are working with to add it.

## 1. What the project is

You wanted to find out whether AI models can do **chip layout**: take a
description of a circuit and draw the actual shapes that would be
manufactured, while obeying the factory's rules and avoiding areas they are
told to keep out of.

The real program for this work is Cadence **Virtuoso**. An AI cannot easily
be let loose in Virtuoso: it runs on a locked-down university machine, it is
licensed, and it is built for people with a mouse. So this project built a
stand-in, called **rhythmock**: a program that

* reads the same kind of kit files Virtuoso reads (layers, rules, ready-made
  logic gates);
* gives an AI a set of "tools" (draw a rectangle here, place this gate there,
  check my work) through a standard connection called an MCP server;
* checks what the AI drew, with the same kinds of checks the real tools run;
* lets you watch and edit in a web page, and lets you mark regions as
  forbidden or untouchable to see whether the AI copes.

## 2. Where it stands

**Works today, on a free practice kit (FreePDK45):** the whole chain, from a
circuit description to a checked layout; the web page; the checks; 96
automatic self-tests. Three small experiments with real AI models (Claude
Sonnet and Haiku) succeeded: connect two gates, connect them around a
forbidden region, and draw a transistor-level inverter from bare rectangles.

**Not yet shown:** that rhythmock gives the same answers as the real tools *on
your university's kit*. That needs files from the university machine, and
permission to take them (they are under a confidentiality agreement).
Everything still open is in one list: `rhythmock/docs/BACKLOG.md`.

**Honest limits.** rhythmock checks the rules that are in the kit's
"technology file". The factory's complete, official rule set lives in other
files that only the real checking program (Calibre) can run. So rhythmock is a
faithful practice ground, not a replacement for the final check. On the
practice kit it was compared against an independent rule set and agreed.

## 3. What you are being asked to do, in plain words

There are five open requests to you. None is urgent; the project keeps
working on the practice kit without them. Their point is to make rhythmock
match *your* real kit.

| # | request | in plain words | time | what it unlocks |
|---|---|---|---|---|
| 1 | "find the rule-deck path" | In Virtuoso, open the checking window and copy down the file name shown under "Rules". | 10 min | lets the collection script find the official rule files |
| 2 | "NDA clearance, then export" | Get a yes from whoever manages the confidentiality agreement; then copy the kit files to your PC. | an email, then 30 min | rhythmock can load your real kit at all |
| 3 | "reference layouts with Calibre reports" | Let the real checker examine three small layouts and save its verdicts as text files. | 1 to 2 hours | the only proof that rhythmock agrees with the real tools |
| 4 | "stream out the custom via cells" | Save the small connector shapes from Virtuoso into a file. | 15 min | the special connectors become usable; optional |
| 5 | "refresh the PDK summary" | Run the current collection script once more on the university machine (the safe mode, no kit data) and bring its text output back. The saved copy is from an older version and still uses the program's old name. | 10 min | an up-to-date description of your kit |

The exact clicks and commands for items 1 to 4, and for every file involved,
are in **`FILES_TO_COLLECT.md`**; for item 5, in `VM-PDK-Exporter.md`, "Running
it on the VM". Start there. Its section 4 gives the order.

Two rules that override everything else:

* **No kit file leaves the university machine before you have the yes.**
* **Kit files never go into an online chat.** They go to your own PC only.

## 4. How to continue with a new model

**Which kind of AI session to use**

* Work that touches the **real kit files** must happen on **your PC**, with an
  AI that runs there and reads files locally (for example Claude Code started
  inside WSL, in your copy of the Rhythmock repository). Never paste or upload kit files
  into a chat in the browser.
* Work on the **practice kit only** (new features, experiments with agents,
  documentation) can happen in any AI session that can reach your GitHub
  repository.

**Where it works:** the GitHub repository `CacaphonicCode/Rhythmock-public`.
To get a copy on a new machine: `git clone git@github.com:CacaphonicCode/Rhythmock-public.git`.
To bring an existing copy up to date: `git pull` inside it.

**What to type first** (copy this as it is):

> Read `FOR_FUTURE_MODELS.md` in this folder first and follow it. Then tell
> me, in plain language and in five sentences or fewer, what state the
> project is in and what you suggest doing next. I am not a chip designer:
> explain every term you use, give me exact commands to copy, and do not ask
> me to decide technical questions you can decide yourself.

**At the end of each session ask for:** "Run the tests, update the documents,
commit, and push to GitHub." GitHub keeps every earlier version, so nothing
needs to be saved by hand.

## 5. How to tell whether a model is doing a good job

You cannot check the chip-design content, but you can check behaviour.

Good signs:

* It tells you what it **verified** (ran, saw the result) separately from
  what it **assumes**.
* It reports the test result as a line like `142 passed` and the number does
  not go down from one session to the next.
* Before larger work it writes its plan into `rhythmock/WORK_IN_PROGRESS.md`,
  and at the end it commits and pushes its work to GitHub.
* When something does not work it says so, and says what it tried.
* It reminds you of the open requests in section 3.

Warning signs. If you see one, paste the quoted sentence back to it:

* It says something is "done" or "verified" without showing a result.
  → "Show me the command you ran and its output."
* The number of passing tests drops, or tests were "skipped" or "removed".
  → "Why did the test count change? Restore the tests."
* It asks you to upload kit files, or copies kit names or values into its
  answers or into documents inside `rhythmock/`.
  → "Stop. Re-read the rules about the private kit in FOR_FUTURE_MODELS.md."
* It wants to rewrite large parts "to clean up".
  → "Do not rewrite. Make the smallest change that solves the problem."
* It asks you a technical question you cannot answer.
  → "Decide it yourself, tell me what you chose and why, in one sentence."
* An AI reports that it finished a layout task.
  → "Show me the picture of the layout and the score output." (A model once
  reported success on a layout in which two connection plugs stuck halfway
  out of their wire; all checks passed and only the picture showed it. The
  check that missed it has been fixed since.)

## 6. What the words mean

**Kit / PDK (process design kit).** The bundle of files a chip factory gives
to designers: what layers exist, the rules, ready-made parts. Yours is
confidential (what is known about it is in `VM-PDK-Exporter.md`). The free
practice kit is called FreePDK45.

**Layer.** A chip is made of stacked patterned sheets: several metals for
wiring, and layers that form the transistors. A layout is a set of shapes,
each on one layer.

**Layout.** The drawing of the shapes. **Schematic / netlist.** The circuit
diagram, or its text form: which parts exist and what is connected to what.

**Technology file (`.tf`).** The kit's text file for Virtuoso: layers, rules,
connectors. The most important file for this project.

**Design rules.** The factory's limits: a wire at least this wide, two wires
at least this far apart, and so on.

**DRC (design rule check).** The automatic check that a layout obeys the
design rules. Result: a list of violations with their places.

**LVS (layout versus schematic).** The automatic check that the drawn layout
really is the intended circuit: the same parts, connected the same way.

**Rule deck.** The factory's official, complete rule file for the checking
program. **Sign-off** means the final official check with it.

**Calibre.** The checking program (from Siemens) your university uses for the
official DRC and LVS. **Virtuoso.** Cadence's program for drawing schematics
and layouts. **CIW.** Virtuoso's small main window with the menus File,
Tools, Options and a text log.

**GDS, "stream".** The standard exchange file for layouts. "Stream out" means
"save a layout as a GDS file". **Layer map.** The table that translates
Virtuoso's layer names into the numbers used in GDS.

**Standard cells.** Ready-made small circuits (logic gates, flip-flops) of
equal height that are placed in rows. **LEF.** A text file with each cell's
outline and connection points. **Liberty (`.lib`).** A text file saying what
each cell does. **CDL.** A netlist format; the cell library's CDL lists the
transistors inside each cell.

**Via.** A small plug connecting one metal layer to the next. "Standard" vias
are fully described in the technology file; "custom" vias are stored as tiny
layouts inside Virtuoso.

**Full custom.** Drawing a circuit from individual shapes, transistor by
transistor, instead of placing ready-made cells. Freer and harder.

**Keep-out / locked region.** An area of the layout you mark as forbidden
(nothing may be drawn there) or untouchable (what is there may not change).
This is how obstacles for the AI are made.

**Parametric cell.** A device that the kit draws itself from a few numbers
(width, length, fingers). You choose the numbers, never the shapes, because
the kit's simulation model was measured on exactly those shapes. "Flatten"
turns one into ordinary shapes; only you can do that, not an agent.

**Changed cell device.** A transistor inside a ready-made cell that is no
longer as the kit made it, because something was drawn over it. The cell's
published behaviour is then no longer true, so rhythmock refuses such drawing,
and a layout that contains it (an import, say) is never "done".

**Well tap, filler, antenna cell.** Cells with no logic that a real layout
still needs (electrical grounding, gap filling, protection during
manufacturing).

**SPICE / simulation.** Calculating how a circuit behaves electrically.
rhythmock can do it on the practice kit; on your kit it would need the
confidential transistor models, which the project does not export.

**Verilog.** A text language for describing digital circuits. **Synthesis.**
Translating Verilog into a circuit made of the kit's cells.

**MCP server.** A standard way to give an AI model a set of tools. rhythmock
is one: its tools are "draw", "place", "check" and so on. **Agent.** An AI
model that works by calling such tools step by step.

**SKILL.** The scripting language built into Virtuoso; files end in `.il`.

**VM (here: the university machine).** The university computer where Virtuoso and
the kit live. You reach it only by copy and paste. **The file-transfer helper.** Your helper
script that turns files into pasteable text and back. **WSL.** Linux running
inside Windows on your PC; where rhythmock is developed and run.

**NDA.** The confidentiality agreement covering the kit.

**git, commit.** The history of all changes to the project, kept inside the
folder. A commit is one saved step with a note. **GitHub, push.** GitHub is
the website that keeps a copy of the project with its whole history; your
repository there is private. Pushing sends new commits to it.

**Saved version, unsaved changes.** Rhythmock writes every edit to the
design straight away, so the web UI and an AI agent see each other's work.
Saving is separate: **Save** keeps the design as it is now as a numbered
version (with a label if you like). "Unsaved changes" means the design
differs from its last saved version; **Revert** returns to it, and **Undo**
reverses single changes.

**Tests ("142 passed").** Small automatic checks that rhythmock still works.
They are run before every commit. The count should only go up.

**`pdk.toml`.** The settings file that tells rhythmock where a kit's files are
and what its layers are called. One exists for the practice kit; a
half-filled one for your kit is in `USER-DATA/kit_records/` on your PC (git
never uploads that folder).

**`rhythmock doctor`.** A command that examines a kit's settings and says, in
sentences, what is missing and how to fix it.

## 7. Which document is for whom

| document | for | what it is |
|---|---|---|
| `OWNER_GUIDE.md` | you | this file |
| `FILES_TO_COLLECT.md` | you | every file and fact to get from the university machine, step by step |
| `REMINDERS.md` | you and the model | the five open requests, kept short |
| `FOR_FUTURE_MODELS.md` | the model | rules, checklists, how to work and how to supervise other models |
| `README.md` | anyone | what the project is, where it stands, which file is which |
| `VM-PDK-Exporter.md` | the model | the collection script and what is known about your kit |
| `rhythmock/docs/BACKLOG.md` | the model | everything left to do, with steps |
| `rhythmock/HANDOFF.md`, `RESTART_GUIDE.md`, `README.md` | the model | technical state, setup, usage |
| `rhythmock/WORK_IN_PROGRESS.md` | the model | what is being worked on right now |

## 8. Questions you may have

**The browser says "unable to connect" to http://127.0.0.1:8800.** rhythmock
is not listening yet (or not running). After `pixi run ui`, wait until the
terminal shows `rhythmock: web UI ready: open http://127.0.0.1:8800 in your
browser`, then reload the page. Usually that takes a second or two; the first
start after an update or after the computer restarts can take about a minute,
while pixi prepares things and shows nothing. If the terminal says `port 8800
is in use`, an earlier rhythmock is still running somewhere: use that one, or
stop it (Ctrl+C in its terminal) and start again.

**How do I switch to another workspace, make a new one, or add a kit in the
web UI?** Click the folder button at the top left (it shows the open
workspace and its kit). The panel lists your workspaces (**Open** switches to
one), makes a new one (empty or a copy, with the kit you choose), shows the
open workspace's kit (it can change only while the workspace is empty), lists
the kits with a **Check** button that says what each one is missing, and makes
a new kit's folder with its labeled folders. Switching restarts rhythmock in
the other workspace; the page follows by itself after a few seconds.

**Where do I see what the AI did, and undo it, in the web UI?** In the same
panel (the folder button at the top left). "AI runs in this workspace" lists
every run, whether it was started from the page or with `agent prompt`: which
AI, how long, how many steps, how many tokens, and whether the design ended up
done; its **Summary**, **Full log** and **Reasoning** buttons show the run's
files. "Snapshots of this workspace" takes a snapshot, **Restore** puts the
designs back as they were (it saves the current state first, so that can be
undone too), and **New workspace from it** tries again from there while keeping
the current work.

**How do I choose which layers the picture shows?** Tick or untick them in the
**Layers** list on the left (**All** / **None** at the top; the arrow folds the
list away). Your choice is remembered in your browser. The list follows the
chip from its top (the highest metal) down to the silicon (the wells); layers
that are only drawing aids, not made on the chip, are listed apart as markers.

**How do I see which layers a design actually uses?** In the same list, each
layer has two numbers on the right, "in view / chip": how many shapes
(rectangles and other outlines) of that layer are in the part of the chip the
picture shows right now, and how many the whole chip has. They follow you as
you zoom and move. A layer the design does not use at all is greyed and has a
dash. Shapes inside placed cells are counted too; text labels are not.
Hiding a layer does not change its numbers.

**Where is the Verilog of the design I have open, and can I change it?** On
the **Design** tab, at the top: "Verilog of this design". Edit the text and
press **Apply: rebuild the schematic**. The page asks first, because the
schematic is made again from the text and the layout starts over (tick "keep
the layout" to leave it as it is); **Undo** brings both back. What you type
stays until you apply it or press **Discard my edits**, whatever else changes
meanwhile. A design that was not made from Verilog (from a netlist, a layout,
or by hand) has an empty box with a note saying so; you can paste Verilog in
and apply it. The box below it, "New design", is only for making another
design; the grey text in it is an example.

**How do I get back an earlier Verilog?** Every Verilog a design was rebuilt
from is kept, numbered (1 is the original). Under the Verilog box, choose one
in "earlier versions" and press **Put this version in the box**, then
**Apply**. The list shows only once there are two or more versions.

**How do I check that a layout really does what its Verilog says?** In the
**Check** tab, "Layout against Verilog": leave the fields empty to use the
design's own Verilog, or give a Verilog file, then press **Check**. The answer
says "matches the Verilog: proven", "does not match" (with the inputs that show
it), or why it cannot decide. It is a real proof, not a sample, except for two
cases named in `rhythmock/docs/TEST_BATTERY.md`. Agents have the same check
(`verify_against_verilog`).

**How do I measure how well AI agents do across many designs?** With the
test battery: 28 Verilog test cases, each run by the agent programs and models
you choose and graded by rhythmock against the original Verilog. In the web
page: AI agents tab, **Test battery**, **New test battery...**: tick the groups
of cases, add one row per agent program with its models and effort levels,
press **List the runs** to see what would run, then **Start...**. It runs in the
background (also when the page is closed); **Show** follows it, **Stop** stops
it, **Carry on** finishes it later. In a terminal the same is
`pixi run test-battery --cases 1 --use "Claude Code: sonnet, opus @ low, high" --dry-run`
(drop `--dry-run` to run it). Every run uses your AI allowance. Several runs can
go at the same time ("runs at the same time", `--parallel`), and each run's CPU
time is counted, with your computer's CPU model. Codex, Gemini, Antigravity,
OpenCode and Copilot get each run's own address too, but rhythmock trusts that
only after it has passed a verify once (AI agents tab: choose it, **Verify...**;
a few minutes on its AI allowance); until then they run one at a time and not
while the page runs. Results: `USER-DATA/test-battery/`, with simple charts (how
many runs were correct per agent and model, every case against every setup,
minutes, CPU time and tokens per run),
which **Show** also displays, together with where every file is. Everything about it, in plain words:
`rhythmock/docs/TEST_BATTERY.md`.

**Can I move or rename the project folder?** Yes, any time, with nothing to
do afterwards. The installed programs live outside the folder, in pixi's own
storage, and the first `pixi run ...` after a move sets up a fresh copy by
itself (a minute or so). FasterCap and Magic, if you built them, rebuild
themselves the first time they are used, if they need to. The only rule: the
folder's path must not contain a space (FasterCap and Magic cannot be built
there). Copies made for an old location stay in pixi's storage
(`~/.cache/rattler/cache/envs/rhythmock-...`); delete old ones if you need the
space.

**How do I move around the picture?** The mouse wheel zooms at the pointer.
Drag with the right (or middle) mouse button, or hold Space and drag, to move
the view; a sideways scroll on a touchpad moves it sideways. **Fit** shows the
whole design again.

**How do I ask an AI for help while I work in the web UI?** Open the
**AI agents** tab (or click the "agent" badge at the top). It lists every AI
program rhythmock knows, whether it is installed and ready here, and whether it
has been tested with rhythmock; press **Use** next to one, type the task
(optionally pick a model in the **model** menu: the models that program
offers, or "other..." to type a name; and an **effort** level, how hard it
thinks, where the program has one) and press **Run**. Its reasoning and steps
appear below, and any change it makes shows up in the picture (Undo
takes it back). Which AI programs appear there is up to you. Out of the box it
lists six common ones (Claude Code, Codex, Gemini CLI, Antigravity, OpenCode,
Copilot), from the default list that comes with rhythmock. **Add an agent...**
sets up another one from the page: its name, the command that starts it, and
optionally the option that picks a model or an effort level. **Edit the
list...** lets you change or remove entries (the list is checked before it is
saved), and **Back to the default list** undoes your changes. Your changes are
kept in your own list, `USER-DATA/agents/assistants.toml`; the default list is
never changed. The tab says which list is in use;
press **Check** to see which are installed on this computer and whether each
is connected to rhythmock, with the one command to run if it is not. **Test**
asks the chosen one a tiny question to prove it can really use rhythmock (it
uses a little of that AI's allowance). Any other provider works too: add an
entry for it.

**Can the AI ask me before it changes something?** Yes: tick **Ask me before
agents change designs** in the AI agents tab. Every change an AI agent wants
to make (from the AI agents tab or from any other program) then waits in a
yellow box at the bottom left of the page until you press Allow or Deny.
Looking and checking never wait. If you do not answer within 10 minutes the
change is refused. The AI programs' own permission questions cannot appear in
the page, so `assistants.toml` lets each one use rhythmock's tools without
asking it, and rhythmock asks you instead.

**How do I let an AI do a whole design by itself?** In a terminal in the
Rhythmock folder:

    pixi run rhythmock agent prompt -a claude -m opus "your request"

It makes a new workspace, gives your request to the AI (here Claude Code with
the Opus model), and works without asking you anything. The terminal shows
the web address to watch it in, and one short line per step. At the end it
prints a summary, one line per stage (Verilog simulation, schematic
simulation, DRC, LVS, layout simulation, saved). To give it a file to work
from, add `-f ./MyFile.v`. Ctrl+C stops the AI early and still gives the
summary.

**Where is everything from a run?** In the run's workspace, a folder in
`USER-DATA/workspaces/` inside the Rhythmock folder (git ignores it): the designs (each with its
simulations), `inputs/` (the files the AI was given), and `runs/`, one folder
per request with `summary.txt` (the short version, with how many tokens the
AI used), `report.txt` (the full log: what the AI was told, everything it
did, and every step it took, with the details and any error messages) and
`verbose-log.txt` (the AI's own account: its reasoning between steps, what it
said, and every action with its result in full). Each run's folder is complete
by itself: it also holds the AI's design steps (`activity.jsonl`), the designs
it worked on as they ended (`designs/`) and the files it was given (`inputs/`),
and the paths written in it are relative to it, so you can copy just that
folder (or a whole test battery's folder) to another computer and read it
there. `pixi run rhythmock -w NAME
report` prints the full log of the latest run, `report --verbose` the AI's
account, and `report --all` one line per run with its tokens, to compare AIs.

**How many tokens did a run use, and can I see what the AI was thinking?**
Both are in every run's files (see above), for whole designs and for small
tasks alike, as long as the AI program reports them: the entries in
`USER-DATA/agents/assistants.toml` are set up for that. A "token" is the unit
AI companies count and charge by (roughly three quarters of a word). Most of
a run's tokens are usually "read from cache": the AI re-reading the same
instructions and earlier steps, which costs much less. Claude Code shows its
thinking as short summaries, not word for word.

**What does "untested" mean next to an AI program?** That it has not been
tried with rhythmock yet: so far only Claude Code has. You can still use the
others, but each of their runs carries a WARNING, because their results and
token counts are not confirmed. To test one, on a computer where it is
installed and signed in, ask a model to follow
`rhythmock/docs/TESTING_AGENTS.md`, or run `pixi run rhythmock agent verify -a
NAME --record` yourself (it uses a little of that program's allowance).

**How do I set up several AI tasks with a script, and undo an AI's work?**
Give each task its own named workspace, then use `-w NAME` in front of any
command:

    pixi run rhythmock workspace new Mult4x8
    pixi run rhythmock -w Mult4x8 inputs add ./Multiplier.v
    pixi run rhythmock -w Mult4x8 snapshot new "Pre-Agent Snapshot"
    pixi run rhythmock -w Mult4x8 agent init claude -m opus
    pixi run rhythmock -w Mult4x8 agent prompt "Implement and validate the provided Verilog"

`agent init` checks that the AI program is installed and remembers it for that
workspace; it stops with an error if it is not. A **snapshot** is a copy of the
workspace's designs and files that you can go back to: `snapshot restore
"Pre-Agent Snapshot"` undoes everything since, and `snapshot diverge
"Pre-Agent Snapshot" NewName` starts a second workspace from it, leaving the
first as it is. `agent prompt` takes a snapshot by itself before each run, so
you can always undo one. `rhythmock/examples/agent_batch.sh` is an example
script: two AI models on the same design, one from a Verilog file, and one
that only does the wiring of a design that is already placed.

**How do I choose which kit a piece of work uses?** A kit (the "process design
kit": the rules, layers and ready-made cells of one chip factory's process) is
one folder in `USER-DATA/ProcessDesignKit/`. `freepdk45` is the free practice kit that
comes with the project (`gf180mcu` is a second free one); the real kit goes in a
folder of its own there, which git never uploads (it ignores every folder there
except the free kits). See the
kits with `pixi run rhythmock pdk list`, and pick one when you make a
workspace: `pixi run rhythmock workspace new MyWork --pdk mykit`. The
workspace remembers it, so every later command, the web page and the AI all
use that kit. You can switch with `pdk use` only while the workspace is still
empty; a design drawn with one kit would make no sense in another.

**Where is my own data?** All of it is in `USER-DATA/` in the Rhythmock
folder: your workspaces, the kits, your list of AI programs and your notes
about the real kit. Git never uploads that folder (except its READMEs, the
example AI-program list and the free practice kit), so back it up yourself if
it matters to you.

**How do I add a new kit?** `pixi run rhythmock pdk new mykit` makes a folder
for it in `USER-DATA/ProcessDesignKit/` with one labeled folder per kind of
file: `technology/` (the technology file and layer map), `design_rules/` (rule
decks), `cell_library/` (the ready-made cells), `device_models/` (transistor
models for simulation) and `reference/` (manuals and notes). Each has a README
saying what goes in it. Those folders *are* the kit: copy each file into its
folder and rhythmock uses it from there, nothing else to do. Then `pixi run
rhythmock --pdk mykit doctor` says in plain words what is still missing (the
few settings that cannot be found by looking, like the names of the supply
pins, go into the kit's `pdk.toml`).

**Can a script do everything the AI can?** Yes: `pixi run rhythmock tool
NAME ...` runs any of the AI's tools (`tool --list` shows all of them), so a
script can do a whole design from scratch, or only one step to set up a task
for an AI.

**Can I let the AI run to the end without permission questions?** That is
how it is set up: the entries in `assistants.toml` let each AI program use
rhythmock's tools without asking, and rhythmock itself only asks if you tick
"Ask me before agents change designs". The AI programs also have switches
that allow *everything* (running any command on your computer); rhythmock
does not use them, because a design task needs only rhythmock's tools.

**What if an AI is not allowed to do something, or is not connected?** The
AI program usually does not report that as an error. rhythmock watches what
actually reached it instead: under the answer it lists the calls the AI made,
and if there were none it says so and suggests Check and Test.

**I changed a design in the web UI by accident. How do I get back?** The
header at the top of the page always says whether the design has unsaved
changes ("3 unsaved changes since version 1"). **Undo** (Ctrl+Z) takes back
one change at a time, including an agent's; **Revert** goes straight back to
the last saved version; the "History and saved versions" panel lists every
change with who made it. Edits are written to the design at once, because
that is how the page and an agent share it, but only **Save** makes a version
to come back to. Designs made with `rhythmock flow` start out saved as
version 1.

**Do I have to do the five requests?** No. Without them the project stays a
working practice environment on the free kit. They are needed only for "the
exact same rules as my real environment".

**What if the collection script fails?** Use `FILES_TO_COLLECT.md`; it
assumes the script does not exist.

**Can I break anything on the university machine by following these steps?**
The steps only read files and save copies into your own folder. Drawing the
practice layout happens in a library of your own. Nothing in the kit is
changed.

**What does "finished" look like?** `rhythmock doctor` reports no failures for
your kit, the comparison reports for the three reference layouts say AGREE
(or every difference is explained), and an AI can be given a layout task on
your kit and its result checked. The steps are part A of the backlog.

**What should I ask a model to work on while I wait for permission?** Part B
of the backlog: longer AI experiments on the practice kit, and a tool that
draws transistors so the AI needs fewer steps.
