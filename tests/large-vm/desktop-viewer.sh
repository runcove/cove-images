#!/bin/bash
# The viewer answers this machine's own address. From another address its unit's filter drops the
# connection, also where the firewall lets it through: on the loopback device.
set -euo pipefail
ask() { curl -sS -o /dev/null -w '%{http_code}' --noproxy '*' --max-time 4 "$@"; }
[[ "$(ask http://127.0.0.1:6080/healthz)" = 200 ]]
ip address add 192.0.2.7/32 dev lo
rc=0; ask --interface 192.0.2.7 http://192.0.2.7:6080/healthz || rc=$?
[[ "$rc" = 28 ]] || { echo "from another address curl ended with $rc, not with a timeout (28)"; exit 1; }
# The same way to a program without the filter: so it was the filter.
python3 -m http.server --bind 0.0.0.0 -d /run/vm-checks 6081 > /dev/null 2>&1 & server=$!
trap 'kill $server; ip address del 192.0.2.7/32 dev lo' EXIT
for _ in {1..20}; do ! ask --interface 192.0.2.7 http://192.0.2.7:6081/ || break; sleep 0.3; done
[[ "$(ask --interface 192.0.2.7 http://192.0.2.7:6081/)" = 200 ]]
nft list table inet cove_desktop | grep -q 'dport 6080 drop'
