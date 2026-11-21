#!/usr/bin/env bash
# Several AI agents on several tasks, from one script. An example to copy and change.
#
#   bash rhythmock/examples/agent_batch.sh          (from the Rhythmock folder)
#
# It uses your AI allowance: every `agent prompt` is a full agent run.
# Each task gets its own workspace in Rhythmock/USER-DATA/workspaces/; everything a run
# makes is in there: designs, simulations, and runs/<run>/summary.txt and
# report.txt (the full log). `rhythmock -w NAME ui` shows a workspace in the
# browser afterwards.
set -u
R="pixi run rhythmock"
STAMP=$(date +%m%d-%H%M)          # so the script can be run again without name clashes
results=()

record() { results+=("$1: $( [ "$2" = 0 ] && echo "finished, every stage passes" || echo "not finished (exit $2)")"); }

# 1. A whole design from scratch, by two models of the same agent program.
for model in opus sonnet; do
  ws="Mult4x8-$model-$STAMP"
  $R workspace new "$ws" || exit 2
  $R -w "$ws" agent init claude -m "$model" || exit 2          # fails here if Claude Code is not ready
  $R -w "$ws" agent prompt "Design a fully combinational, fully parametric AxB=R multiplier. \
Implement it as 4-bit x 8-bit to 9-bit, but keep the Verilog fully parametric."
  record "$ws" $?
done

# 2. From a given Verilog file: every file in the workspace's inputs/ is given to the agent.
ws="Counter-from-file-$STAMP"
$R workspace new "$ws" || exit 2
$R -w "$ws" inputs add rhythmock/examples/counter4.v
$R -w "$ws" agent init claude -m sonnet || exit 2
$R -w "$ws" agent prompt "Implement and validate the provided Verilog (top module counter4)."
record "$ws" $?

# 3. One stage only: the design is placed already; the agent only routes it.
ws="Counter-route-only-$STAMP"
$R workspace new "$ws" || exit 2
$R -w "$ws" flow rhythmock/examples/counter4.v --top counter4 --stop-after place
$R -w "$ws" snapshot new "placed, not routed"                  # to try again from here later
$R -w "$ws" agent init claude -m sonnet || exit 2
$R -w "$ws" agent prompt "The design counter4 is placed but not routed. Route it until DRC is clean \
and LVS matches. Do not move or add cells."
record "$ws" $?
# Another attempt from the same starting point, kept side by side with the first:
#   $R -w "$ws" snapshot diverge "placed, not routed" "$ws-retry"

echo
printf '%s\n' "${results[@]}"
