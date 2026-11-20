#!/bin/sh
# Rhythmock launcher for Linux, macOS and WSL. Builds or repairs the environment
# in RhythmockVirtEnv/ when needed, then runs rhythmock. See launcher.py.
#   ./rhythmock.sh flow rhythmock/examples/counter4.v --top counter4
#   ./rhythmock.sh --test          ./rhythmock.sh --rebuild
HERE=$(cd "$(dirname "$0")" && pwd)
for py in python3 python; do
    if command -v "$py" >/dev/null 2>&1; then
        exec "$py" "$HERE/launcher.py" "$@"
    fi
done
echo "rhythmock launcher: no Python found; install Python 3.10 or newer" >&2
exit 1
