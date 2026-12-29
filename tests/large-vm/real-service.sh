#!/bin/bash
# The service fetches everything from the makers, and then a new user fetches nothing.
set -euo pipefail
# shellcheck source=tests/large-vm/real.sh
. /run/vm-checks/real.sh
rm -rf "$SHARED"; useradd -m later; u=cove-first-call.service begin=$SECONDS
systemctl enable --now $u 2> /dev/null
for _ in {1..800}; do [[ "$(systemctl is-active $u)" != inactive ]] || break; sleep 1; done
[[ "$(systemctl show -P Result $u) $(systemctl show -P ActiveState $u)" = "success inactive" ]] || { journalctl -u $u --no-pager | tail -20; fail "the service did not finish"; }
echo "the service: $((SECONDS - begin)) s, $(du -sm "$SHARED" | cut -f1) MB"
for name in "${names[@]}"; do
    as later "$name" --version > /dev/null 2> /run/real-err || { cat /run/real-err; fail "$name"; }
    if grep "is fetched now" /run/real-err; then fail "$name was fetched again"; fi
done
[[ ! -e /home/later/.local/share/cove ]] || fail "something is in the user's home"
