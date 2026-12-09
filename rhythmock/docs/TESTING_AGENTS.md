# Testing an AI agent program with rhythmock

For a model (or person) starting fresh on a computer where an agent program
that rhythmock has not been tested with is installed. Read
`../../FOR_FUTURE_MODELS.md` first (rules: licensed kits, git, tests).

## Why this exists

rhythmock starts any agent program listed in
`USER-DATA/agents/assistants.toml` and reads its output in the format the entry
names (`output = ...`, see `src/rhythmock/agentlog.py`). Two things can be
untested, and every run of such a program says so with a **WARNING** (at the
start of the run, at the top of `summary.txt`, `report.txt` and
`verbose-log.txt`, in `summary.json`/`report.json` as `"untested"`, as `!` in
`rhythmock report --all`, in `rhythmock assistants` and in the web UI's
AI agents tab):

1. **The program's entry**: its command, flags, permissions and connection
   have never been run with rhythmock. An entry is tested when it has
   `verified = "<version>, <date>"`. A different installed version gets a
   softer "Note".
2. **The reader for its output format**: written from the program's
   documentation, not checked against real output, so token counts and the
   reasoning log may be wrong or missing. A reader is checked when its format
   is in `VERIFIED_FORMATS` in `agentlog.py`.

State on 2026-12-09: verified (entry and reader): **Claude Code** 2.1.330
(2026-11-21), **Codex** 0.174.0 and **Antigravity** 1.5.25 (2026-12-05, by a
collaborator), and **Gemini CLI** (tested and working, reported by the owner on
2026-12-09 from another machine; its version was not recorded, so every machine
shows the soft version note). **OpenCode and Copilot CLI** are untested: entries
and readers follow their documentation only. OpenCode 2.1.4 was installed on
the owner's development PC but never run (its provider costs money); the
others were not installed there.

## Before you start

* **From a terminal, stop the page** (`pixi run ui`) first for a program
  given the run's own address (every entry in the default list): verify then
  deliberately uses another address, so a program that ignores the run's
  address finds nothing and fails, and could not reach the page's open
  workspace. (**Verify...** on the page needs no stop: the page turns agent
  calls at its address away meanwhile.) Passing it is what lets the program
  run from the page and at the same time as other runs.
* **Ask the owner** before each test run: it uses the program's AI allowance
  (a small design: about a minute and roughly 0.3-0.5 million tokens with
  Claude Haiku, mostly cached; other programs may differ).
* The program must be installed and signed in **by the owner** (never ask for
  passwords or keys, never put them in files or commands).
* `pixi run rhythmock assistants` must call it `ready`. If not, its entry's
  `install` and `setup` lines say what to do (for most programs, connecting it
  to rhythmock once: `<program> mcp add ...`; the address is
  `http://127.0.0.1:8765/mcp` while rhythmock's server runs).

## Steps

1. **Run the test**: on the page, AI agents tab, choose the program and press
   **Verify...** (it runs the command below in the background and shows its
   progress and checks; while it runs, the page's own server turns agent tool
   calls away, so the test cannot change the open workspace, and counts them:
   a call there means the program ignored its run's own address). Or, from the
   Rhythmock folder, with the page stopped:

        pixi run rhythmock agent verify -a "Codex" --record

   It tests the program the way it is used (since v0.52.0: a program that
   passed the older, smaller test failed in its first test battery twice).
   Everything goes into `USER-DATA/agents/verify/verify-<program>-<time>/`:
   1. *its menus*: the model list rhythmock reads from it must be real names;
   2. *a test battery run* of one small case (`and_or`), through the test
      battery's own code (a separate agent run with the case's files, and from
      the page, the page's address handling), graded like any battery run;
   3. *a short request with a model and an effort level from rhythmock's
      menus*, as a test battery passes them (`--each-model`: every listed
      model, one short run each; `-m` / `-e` choose them);
   4. *continuing its own conversation* of step 2, as a paused test-battery
      run is continued: the program is started again in the same folder with
      its entry's `resume_args` and the conversation id it reported, and asked,
      without tools, what it made. It passes when it names the design and calls
      no tool (a new conversation could only find out with a tool).

   It prints the `tail -f` command for the run, and then checks:
   * the program exited normally;
   * it reached rhythmock and used its tools (at least 3 calls);
   * it finished the design (every stage passes);
   * the design is graded correct: proven to do what the case's `design.v` says;
   * it accepts the model and effort level chosen from rhythmock's menus;
   * its output was read in the declared format;
   * its rhythmock tool calls appear in its output (the reader sees its actions);
   * it reported its token use;
   * (not required) its reasoning appears;
   * (not required) it continues its own conversation: without it, a paused
     test-battery run of it starts over instead of continuing.

   The finished design opens with the command printed at the end
   (`pixi run rhythmock --workspace ".../design/workspace" ui`).

   With `--record` (always, from the page), a pass is kept in
   `USER-DATA/agents/verified.toml` (`"Codex" = "<version>, <date>"`), read
   with whichever agent list is in use, so it survives going back to the
   default list. Exit code 0 = verified, 1 = not. What step 4 found is kept in
   the same file, under `[resume]` (`"Codex" = "works: <version>, <date>"` or
   `"fails (...), <date>"`); a test battery reads it to decide whether a paused
   run of that program continues or starts over.

2. **If a check fails**, look in the run folder it printed:
   * *exited with an error / no rhythmock calls*: the command or its flags are
     wrong for this version, the program asks permission for MCP tools in
     non-interactive mode (find its flag that allows the rhythmock tools
     only, as the other entries do), or it is not connected. `report.txt`
     shows what it printed; `verbose-log.txt` lines without a symbol are
     output that was not in the expected format (often error messages).
   * *output not read in the format*: the JSON flag is missing from the
     command, or the program prints something else. `verbose-log.jsonl` keeps
     every line; lines that are not JSON are `"kind": "note"` events.
   * *tool calls not seen / no token use*: the reader in `agentlog.py`
     (`_codex_json`, `_gemini_stream_json`, `_opencode_json`, or the
     best-effort `_json_lines`) does not match this version's JSON. Read the
     `"raw"` field of the events in `verbose-log.jsonl`, find the program's
     event names, tool-call fields and usage fields, and change the reader.
     Keep accepting the old names too (versions differ); never guess a field
     you have not seen.
   * *design not finished*: that is about the model, not the integration.
     Try a stronger model (`-m ...`); the integration checks can still pass.

3. **Make the reader verified** (only after it worked on real output):
   * add a test to `tests/test_agentlog.py` with hand-written lines in the
     *shape* you saw. Do not paste real output into the repository: it holds
     session IDs, local paths, account details (Claude Code's records name
     MCP servers and credential expiry), and the owner's design work. Copy
     only the field names and made-up values;
   * add the format to `VERIFIED_FORMATS` in `agentlog.py`
     (`"codex-json": "Codex <version>, <date>"`).

4. **Make the entry verified in the repository**: `--record` wrote only
   `USER-DATA/agents/verified.toml` (git ignores it). Copy the stamp as a
   `verified = "..."` line, and any fixed command or flags, into the entry in
   `USER-DATA/agents/assistants.default.toml` (tracked), and update the "What
   was tried" comment at its top.

5. **Tests and docs**: `pixi run pytest -q tests/test_agentlog.py
   tests/test_agent_run.py`, then the full suite. Update `README.md`
   ("Tokens and reasoning, for any AI program"), this file's "State",
   `HANDOFF.md` (a short entry with what was verified) and tick the program in
   `docs/BACKLOG.md` item B10.

6. **Git**: a branch, the plan in `WORK_IN_PROGRESS.md` first, commits that
   state the goal, a PR (see `FOR_FUTURE_MODELS.md`).

## Program notes (from their documentation; unconfirmed)

* **Codex**: `codex exec --skip-git-repo-check --json "{prompt}"` (without the
  flag it refuses to start outside a git repository, and a run's own folder is
  often a temporary one: seen with codex-cli 0.174.0); events `thread.started`,
  `item.completed` (`agent_message`, `reasoning`, `mcp_tool_call`,
  `command_execution`), `turn.completed` with `usage`. Connect once:
  `codex mcp add rhythmock --url <address>`. Unknown: whether exec mode asks
  before MCP tools.
* **Gemini CLI**: `gemini -p "{prompt}" --output-format stream-json`; events
  `init`, `message` (assistant text in `delta` pieces), `tool_use`,
  `tool_result`, `result` with `stats`. Token field names differ between
  sources (snake_case or camelCase); the reader accepts both.
* **OpenCode**: `opencode run --format json "{prompt}"`; events `text`,
  `reasoning`, `tool_use` (with `state`), `step_finish` with `tokens` and
  `cost`. Whether its `tokens.input` includes cached tokens is not confirmed
  (the reader assumes it does not).
* **Antigravity CLI** (Gemini CLI's successor): `agy -p "{prompt}" --output-format
  stream-json`. It is connected once, at the fixed address (8765): it has no
  flag or variable for its MCP settings, and a run's own `.agents/mcp_config.json`
  loses to a server of the same name in its global settings ("the server that
  is already running keeps it"; seen 2026-12-05 with 1.5.25, whose calls went to
  the page while the page verified it). Its tests started from the page (Verify,
  test battery) borrow the page's address: the page passes every call on to the
  run's own server (`agent_pause.py`); from a terminal, stop the page first. Its
  output: one `init`, then `step_update` events (`step_index`, `state`
  ACTIVE / DONE, `step_type` user_input / agent_response / tool / checkpoint,
  `text_delta` pieces, `tool_info` with `name`, `parameters`, `output` or
  `error`, per-step `usage`), then one `result` (`status`, `response`, `usage`
  with `input_tokens`, `output_tokens`, `thinking_tokens`, `cache_read_tokens`,
  `total_tokens`). Read by `antigravity-stream-json`. No reasoning text is
  documented in its output. A run by another user (1.5.20, 2026-11-30) with
  the generic `json-lines` reader worked but failed verification (0 of 19 tool
  calls seen): that reader does not understand these nested events. Its real
  output (1.5.25, 2026-12-05) calls every MCP tool through one tool of its own,
  `call_mcp_tool`, with `parameters` `{"ServerName": "rhythmock", "ToolName":
  "pdk_info", "Arguments": {...}}`; the reader takes the name from those (it
  also accepts a tool named `rhythmock/x`, `rhythmock.x`, `mcp_rhythmock_x`,
  `mcp__rhythmock__x` or a bare `x`, in case another version does that). Connecting MCP servers: `~/.gemini/config/mcp_config.json` with
  `serverUrl`; tools needing approval are "soft-denied" in headless mode.
* **Copilot CLI**: `copilot -p "{prompt}" --output-format json` (JSONL, no
  published schema): read with the best-effort `json-lines` reader. Once real
  output is seen, it may deserve a reader of its own.
* **Claude Code** (verified): headless mode leaves reasoning text out unless
  `--thinking-display summarized` is given (then summaries, as on its
  screen). The final `result` record holds the token totals; the
  per-message numbers in the stream are partial.

## Models and effort levels, per program

How each program is given a model and an effort level, and where the page's
menus get their lists (`assistants.toml`: `model_args`, `models`,
`models_command`, `effort_args`, `effort_in_model`, `efforts`). Read in the
programs' own documentation on 2026-11-30; "checked" means tried here.

| program | model | list of models | effort level |
|---|---|---|---|
| Claude Code | `--model`; fable, opus, sonnet, haiku (each checked with a one-word run) | no command; the four names are listed | `--effort` low, medium, high, xhigh, max (its `--help`; used in the test battery pilot) |
| Codex | `-m` | `codex debug models`, "the raw model catalog Codex sees"; its format is not documented, so one name per line and JSON are both read; in JSON only each model's own `slug`/`id`/`model`/`name`, never what is nested in a model (a 2026-12-05 battery got "standard" from inside the catalog and Codex refused it: "not supported when using Codex with a ChatGPT account") | no option; `-c model_reasoning_effort="LEVEL"` (`-c` is documented for `codex exec`, the key in its config reference). Levels "such as low, medium, high, xhigh, max, or ultra"; "available levels depend on the model" |
| Antigravity CLI | `--model` with a slug from `agy models` (e.g. gemini-4-hydrogen-medium) | `agy models` (name and description per line are read) | `--effort` low, medium, high, xhigh, max ("depending on the model") |
| Gemini CLI | `-m`; aliases auto, pro, flash, flash-lite (or a full name) | no command (only the interactive `/model` dialog) | none per run: thinking is set only in `settings.json` (`thinkingConfig`). Its docs say it was replaced by Antigravity CLI on 2026-06-18 |
| Copilot CLI | `--model`; `auto` lets Copilot choose | no command (the interactive `/model` shows the names your plan has) | `--effort` (or `--reasoning-effort`) low, medium, high, xhigh, max |
| OpenCode | `-m provider/model` | `opencode models` (checked) | part of the model's name: `provider/model#LEVEL` (checked: a model without that level answers "Variant unavailable for ...: high"). Which levels exist depends on the model |

Sources: [Codex configuration reference](https://developers.openai.com/codex/config-reference),
[Codex CLI reference](https://developers.openai.com/codex/cli/reference),
[Gemini CLI model selection](https://geminicli.com/docs/cli/model),
[Gemini CLI reference](https://geminicli.com/docs/cli/cli-reference),
[Gemini CLI generation settings](https://geminicli.com/docs/cli/generation-settings/),
[Copilot CLI command reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-command-reference),
[Copilot CLI programmatic reference](https://docs.github.com/en/copilot/reference/copilot-cli-reference/cli-programmatic-reference),
[OpenCode models](https://opencode.ai/docs/models), [OpenCode CLI](https://opencode.ai/docs/cli),
[Antigravity CLI headless mode](https://antigravity.google/docs/cli/headless),
[Antigravity MCP](https://antigravity.google/docs/mcp).
Codex, Gemini CLI and Copilot CLI are not installed here: their lines follow
their documentation and are unconfirmed until a real run (Test in the page,
or `rhythmock agent verify`).
