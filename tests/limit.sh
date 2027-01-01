#!/bin/bash
# limit.sh <seconds> <command> [<argument>...]: run a test, and stop it with all it started when it isn't done by then. The last line names
# it. A test that hangs would otherwise take the whole job with it, and nobody could see which one it was.
set -euo pipefail
seconds="$1"; shift
rc=0; timeout -k 10 "$seconds" "$@" || rc=$?
[[ "$rc" != 124 && "$rc" != 137 ]] || echo "::error::not done after $seconds seconds, so it was stopped: $*"
exit "$rc"
