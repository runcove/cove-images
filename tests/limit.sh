#!/bin/bash
# limit.sh <seconds> <command> [<argument>...]: run a test, and stop it with all it started when it isn't done by then. The last line names
# it. A test that hangs would otherwise take the whole job with it, and nobody could see which one it was.
set -euo pipefail
seconds="$1"; shift
# timeout has a process group of its own. Ubuntu 26.04's ends only the test itself at the second signal, so the group is ended here.
rc=0; timeout -k 10 "$seconds" "$@" <&0 & group=$!; wait "$group" || rc=$?
if [[ "$rc" = 124 || "$rc" = 137 ]]; then
    kill -KILL -- "-$group" 2> /dev/null || true
    echo "::error::not done after $seconds seconds, so it was stopped: $*"
fi
exit "$rc"
