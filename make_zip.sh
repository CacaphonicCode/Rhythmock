#!/bin/sh
# make_zip.sh - build the hand-over zip of the whole restart kit, safely.
#
#   sh make_zip.sh            # writes ../COMPLETE_MOCK_ENVIRONMENT_RESTART_KIT.zip
#   sh make_zip.sh /some/dir  # writes the zip into that directory
#
# Why a script: the zip is what the owner keeps and what the next model starts
# from, and it must NEVER contain private kit files. On the owner's PC the
# folder virtmock/pdks/private/ holds files under NDA; a plain "zip -r" would
# pack them. This script leaves them out and then checks the result.
#
# It also refuses to run when virtmock has uncommitted changes, because the
# zip carries the git history and a half-committed state confuses whoever
# continues.
set -eu
here=$(cd "$(dirname "$0")" && pwd)
name=$(basename "$here")
dest=${1:-$(dirname "$here")}
out="$dest/$name.zip"

if [ -n "$(git -C "$here/virtmock" status --porcelain)" ]; then
    echo "virtmock/ has uncommitted changes. Commit them (or undo them) first:" >&2
    git -C "$here/virtmock" status --short >&2
    exit 1
fi

# Never packed: private kits, exports from the university machine, work areas, caches.
X='*/__pycache__/* *.egg-info/* */.pytest_cache/* */.venv/* */venv/* */node_modules/*
   */virtmock/pdks/private/* */virtmock/workspace/* */virtmock/ws/* */kit_export/* */kit_export*/*
   */kit_manual/* */via_export/* */run_t*/*'

cd "$here"
rm -f virtmock.zip
set -f      # the patterns in $X are for zip, not for the shell: do not let the shell expand them
# shellcheck disable=SC2086
zip -qr virtmock.zip virtmock -x $X virtmock/pdks/private/* virtmock/workspace/* virtmock/ws/*
set +f
if [ -n "$(git status --porcelain)" ]; then
    echo "note: the outer folder has uncommitted changes (documents?). Commit them too:" >&2
    git status --short >&2
fi
cd ..
rm -f "$out"
set -f
# shellcheck disable=SC2086
zip -qr "$out" "$name" -x $X
set +f

# Check: nothing private inside (a README or .gitkeep in pdks/private/ would be fine, but none is packed).
bad=$(unzip -Z1 "$out" | grep -E '/pdks/private/.+|/kit_export[^/]*/.+|/kit_manual/.+|/via_export/.+' || true)
if [ -n "$bad" ]; then
    rm -f "$out"
    echo "ABORTED: private files would have been packed; the zip was deleted:" >&2
    echo "$bad" | head -20 >&2
    exit 1
fi
inner=$(unzip -Z1 "$here/virtmock.zip" | grep -E '^virtmock/pdks/private/.+' || true)
if [ -n "$inner" ]; then
    rm -f "$out" "$here/virtmock.zip"
    echo "ABORTED: private files in the inner virtmock.zip; both zips were deleted." >&2
    exit 1
fi
echo "wrote $out ($(du -h "$out" | cut -f1)); virtmock at commit $(git -C "$here/virtmock" log --oneline | head -1)"
echo "checked: no files from pdks/private/, kit_export/ or kit_manual/ inside"
