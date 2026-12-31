#!/bin/bash
# "Everything beforehand": the service is off until somebody switches it on, then it starts after the network,
# holds up neither the start nor a login, and fetches every program for all users. Stand-ins, without internet.
set -euo pipefail
# shellcheck source=tests/large-vm/stand-ins.sh
. /run/vm-checks/stand-ins.sh
fail() { echo "FAIL: $*"; journalctl -b --no-pager -u cove-first-call | tail -20; exit 1; }
cleanup() { systemctl disable --now cove-first-call 2> /dev/null; stand_ins_off; userdel -rf beforehand 2> /dev/null; }
trap cleanup EXIT
u=cove-first-call.service
[[ "$(systemctl is-enabled $u)" = disabled && "$(systemctl is-active $u)" = inactive ]] || fail "it is on"
mapfile -t names < <(cd "$PINS"; for f in *.env; do echo "${f%.env}"; done)
[[ "${#names[@]}" = 7 ]] || fail "${#names[@]} programs"
stand_ins "${names[@]}"
useradd -m beforehand
[[ " $(systemctl show -P After $u) " = *" network-online.target "* ]] || fail "it doesn't wait for the network"
for before in systemd-user-sessions.service ssh.service ssh.socket sshd.service systemd-logind.service; do
    [[ " $(systemctl show -P After "$before") " != *" $u "* ]] || fail "$before waits for it"
done

touch "$S/wait" # a maker that doesn't answer
begin=$SECONDS; timeout 20 systemctl enable --now $u 2> /dev/null || fail "switching it on waits for the downloads"
for _ in {1..50}; do [[ ! -s "$S/requests" ]] || break; sleep 0.2; done
[[ -s "$S/requests" ]] || fail "it fetches nothing"
timeout 20 runuser -l beforehand -c true || fail "a login waits for it"
[[ "$(systemctl is-active $u)" = active ]] || fail "it is not under way"
echo "switched on and logged in within $((SECONDS - begin)) s, while a maker didn't answer"
rm "$S/wait"
for _ in {1..150}; do [[ "$(systemctl is-active $u)" != inactive ]] || break; sleep 0.2; done
[[ "$(systemctl show -P Result $u) $(systemctl show -P ActiveState $u)" = "success inactive" ]] || fail "it did not finish"
: > "$S/requests"
for name in "${names[@]}"; do
    timeout 30 runuser -l beforehand -c "$name once" 2> "$S/err" || { cat "$S/err"; fail "$name does not run"; }
done
[[ ! -s "$S/requests" && ! -e /home/beforehand/.local/share/cove ]] || fail "a user fetched something again"
[[ -z "$(find /opt/cove/first-call \( ! -user root -o -perm /022 \) ! -type l)" ]] || fail "somebody else can change it"
if grep -h ^user "$S"/said.chrome* "$S/said.firefox" | grep -v "namespaces yes"; then fail "a browser has no sandbox"; fi
# The limit still holds for a program in a place that a user can write to.
if [[ "$(sysctl -n kernel.apparmor_restrict_unprivileged_userns 2> /dev/null)" = 1 ]]; then
    install -d -o beforehand /home/beforehand/chrome-linux64
    runuser -u beforehand -- cp /opt/cove/first-call/chromium/*/chrome-linux64/chrome /home/beforehand/chrome-linux64/chrome
    rm -f "$S/said.chrome"; runuser -l beforehand -c "chrome-linux64/chrome once"
    grep -q "namespaces no" "$S/said.chrome" || fail "a user's own program has user namespaces"
fi
