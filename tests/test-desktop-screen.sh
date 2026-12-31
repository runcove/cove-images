#!/bin/bash
# shellcheck disable=SC2034,SC2329 # the function under test uses the variables and the stand-ins
# test-desktop-screen.sh: cove-desktop's look at who holds the screen's name, with stand-ins for what it asks.
# Xvfb alone is taken; a stranger is refused at once; a child of Xvfb that has the socket too is waited for, not taken.
set -euo pipefail
cd "$(dirname "$0")/.."
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT; me=$$
sed -n '/^screen_holds_name() {$/,/^}$/p' shared/large/stages/desktop/cove-desktop > "$T/function"
grep -q '^}$' "$T/function"
name='u_str LISTEN 0 4096 @/tmp/.X11-unix/X1 1 * 0 users:'
fails=0
check() { # <what> <exit code> <looks> <text in its message or ""> <answer of ss>...: the last answer stays
    local what="$1" want="$2" looks="$3" text="$4" rc=0; shift 4
    printf '%s\n' "$@" > "$T/answers"; : > "$T/looks"
    (
        SCREEN=x DISPLAY_NUM=1 START_TIMEOUT=1
        systemctl() { case "$*" in *MainPID*) echo "$me" ;; *) echo "{ path=/usr/bin/Xvfb ; }" ;; esac; }
        readlink() { echo /usr/bin/Xvfb; }
        root_only_writable() { true; }; ancestors_root_only_writable() { true; }; sleep() { true; }
        ss() { echo >> "$T/looks"; { sed -n "$(wc -l < "$T/looks")p" "$T/answers" | grep . || tail -n 1 "$T/answers"; } | tr '|' '\n'; }
        # shellcheck source=/dev/null
        . "$T/function"
        screen_holds_name
    ) 2> "$T/said" || rc=$?
    if [[ "$rc" = "$want" && "$(wc -l < "$T/looks")" = "$looks" && "$(< "$T/said")" == *"$text"* ]]; then echo "ok: $what"
    else echo "FAIL: $what: exit $rc after $(wc -l < "$T/looks") looks: $(cat "$T/said")"; fails=1; fi
}
alone="$name((\"Xvfb\",pid=$me,fd=6))" both="$name((\"sh\",pid=1,fd=6),(\"Xvfb\",pid=$me,fd=6))" stranger="$name((\"x\",pid=1,fd=3))"
check "Xvfb alone" 0 1 "" "$alone"
check "a child has it too for two looks" 0 3 "" "$both" "$both" "$alone"
check "a child keeps it" 1 6 "something other than" "$both"
check "a stranger" 1 1 "something other than" "$stranger"
check "a stranger with a longer pid" 1 1 "something other than" "$name((\"x\",pid=${me}1,fd=3))"
check "a stranger beside Xvfb's own" 1 1 "something other than" "$alone|$stranger"
check "a child first, then a stranger" 1 2 "something other than" "$both" "$stranger"
exit "$fails"
