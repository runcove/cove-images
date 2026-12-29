#!/bin/bash
# Nothing of the desktop was refused by AppArmor or failed to make its sandbox (icons are read in one).
set -euo pipefail
pgrep -u cove-desktop -x xfce4-panel > /dev/null
denied="$(journalctl -b --no-pager -o cat | grep -E 'apparmor="DENIED"|bwrap: |glycin.*([Ee]rror|[Ff]ailed)' | grep -v 'rootless-test' | tail -15 || true)"
[[ -z "$denied" ]] || { echo "$denied"; exit 1; }
