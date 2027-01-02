#!/bin/bash
# test-limit.sh: limit.sh lets a test through with its exit code, and ends one that hangs, with what it started and with its name.
set -euo pipefail
cd "$(dirname "$0")"
T="$(mktemp -d)" && [[ -d "$T" ]] || exit 1
trap 'rm -rf "$T"' EXIT
fail() { echo "FAIL: $*"; cat "$T/out"; exit 1; }
run() { rc=0; ./limit.sh "$@" > "$T/out" 2>&1 || rc=$?; }
run 60 sh -c 'echo "$1"; exit 3' - "a b"; [[ "$rc" = 3 && "$(cat "$T/out")" = "a b" ]] || fail "a test that is red: $rc"
run 60 true; [[ "$rc" = 0 && ! -s "$T/out" ]] || fail "a test that is green: $rc"
# It doesn't listen to the first signal, and neither does what it started.
for how in "" "trap '' TERM;"; do
    run 1 bash -c "$how sleep 300 & echo \$! > '$T/child'; wait; sleep 300"
    [[ "$rc" != 0 && "$(tail -n 1 "$T/out")" = "::error::not done after 1 seconds, so it was stopped: bash -c "* ]] || fail "a test that hangs: $rc"
    for _ in {1..50}; do  # one that was ended can take a moment to go
        state="$(sed -n "s/^State:[[:space:]]*//p" "/proc/$(cat "$T/child")/status" 2> /dev/null || true)"
        [[ -n "$state" && "$state" != Z* ]] || break
        sleep 0.1
    done
    [[ -z "$state" || "$state" = Z* ]] || fail "what it started still runs: $state"
done
echo "test-limit: PASS"
