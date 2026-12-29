#!/bin/bash
# shellcheck disable=SC2034 # used by the scripts that read this one
# To be read by the checks with internet (test-large-vm.sh --internet).
F=/usr/local/libexec/cove/first-call SHARED=/opt/cove/first-call USERS=.local/share/cove/first-call
names=(claude junie crush opencode firefox chromium chromium-headless-shell)
limited="$(cat /proc/sys/kernel/apparmor_restrict_unprivileged_userns 2> /dev/null || echo 0)"
fail() { echo "FAIL: $*"; exit 1; }
as() { # <user> <command...>
    local u="$1"; shift
    runuser -u "$u" -- env -i HOME="$(getent passwd "$u" | cut -d: -f6)" TERM=dumb PATH=/usr/local/bin:/usr/bin:/bin bash -c 'cd; exec timeout 600 "$@"' - "$@" < /dev/null
}
# browse <user> <address>: agent-browser gives up on a browser that needs more than half a minute for its first start,
# as on a busy machine with a cold disk. The browser goes on starting, so ask again.
browse() {
    local try
    for try in 1 2 3; do
        if as "$1" agent-browser open "$2" > /run/out-ab 2>&1; then return 0; fi
        echo "agent-browser as $1, try $try: $(tail -1 /run/out-ab | cut -c1-200)"; sleep 10
    done
    fail "agent-browser as $1"
}
# sandboxed <user> <words>: every process of that user with these words on its command line is in a user namespace
# that isn't the system's, and has a seccomp filter; there is at least one, within four minutes.
sandboxed() {
    local pid n=0 _
    for _ in {1..240}; do pgrep -u "$1" -f -- "$2" > /dev/null && break; sleep 1; done
    sleep 3 # a process takes its last rights away a moment after its start
    for pid in $(pgrep -u "$1" -f -- "$2"); do
        [[ "$(readlink "/proc/$pid/ns/user")" != "$(readlink /proc/1/ns/user)" ]] || fail "$pid has no namespace of its own: $(tr '\0' ' ' < "/proc/$pid/cmdline" | cut -c1-300)"
        grep -qx $'Seccomp:\t2' "/proc/$pid/status" || fail "$pid has no seccomp filter"
        n=$((n + 1))
    done
    [[ "$n" -gt 0 ]] || { ps -u "$1" -o pid,args | cut -c1-200; fail "no process of $1 with $2"; }
    echo "$1: $n processes with \"$2\", each with a user namespace of its own and a seccomp filter"
}
