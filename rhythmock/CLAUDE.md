# Notes for coding agents

This folder is part of the Rhythmock repository. **Read `../FOR_FUTURE_MODELS.md` first and
follow it:** it holds the rules (confidential kit, git, tests, delivery), the reading order and
the checklists. Then `WORK_IN_PROGRESS.md` (is something half-finished?) and `docs/BACKLOG.md`
(what is left, with steps).

    pip install -e ".[dev]"     # Python >= 3.10 (or let ../rhythmock.sh build ../RhythmockVirtEnv/)
    python -m pytest -q         # must stay green; read the last line before committing
    rhythmock flow examples/counter4.v --top counter4
