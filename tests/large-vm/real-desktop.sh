#!/bin/bash
# The real browsers on the desktop: Firefox from the menu entry "Web Browser", then agent-browser's, both visible.
set -euo pipefail
# shellcheck source=tests/large-vm/real.sh
. /run/vm-checks/real.sh
trap 'cove-desktop off > /dev/null || true' EXIT
window() { DISPLAY=:1 XAUTHORITY=/run/cove-desktop/Xauthority python3 -I /run/vm-checks/windows.py | grep -F "$1"; }
wait_for() { local _; for _ in {1..90}; do ! window "$1" > /dev/null || return 0; sleep 1; done; window ""; ps -u cove-desktop -o etime,args | cut -c1-150 | tail -15; fail "no window \"$1\""; }
cove-desktop on > /dev/null
for _ in {1..60}; do pgrep -u cove-desktop -x xfce4-panel > /dev/null && break; sleep 1; done
begin=$SECONDS
systemd-run --quiet --user --machine=cove-desktop@ --collect -p KillMode=process gtk-launch xfce4-web-browser
wait_for "Mozilla Firefox"; echo "Firefox's window after $((SECONDS - begin)) s"
sandboxed cove-desktop "-contentproc.* tab"
[[ ! -e /var/lib/cove-desktop/$USERS/firefox ]] || fail "a copy of its own, although root's is there"
useradd -m -G cove-desktop-users driver
for who in root driver; do
    begin=$SECONDS
    browse $who https://example.com
    [[ "$(as $who agent-browser get title 2>&1 | tail -1)" = *"Example Domain"* ]] || fail "the wrong page"
    wait_for "Example Domain"; echo "agent-browser as $who, on the desktop: $(window "Example Domain" | head -1 | tr -s ' ' | cut -c1-200), $((SECONDS - begin)) s"
    sandboxed cove-desktop "--type=renderer"
    if pgrep -u cove-desktop -af -- '--no-sandbox|--headless'; then fail "it is hidden or has no sandbox"; fi
    # Chromium's own view of its sandbox
    browse $who chrome://sandbox
    page="$(as $who agent-browser get text body 2>&1 | tr -s ' \t\n' ' ')"; echo "chrome://sandbox: $(cut -c1-600 <<< "$page")"
    [[ "$page" = *"You are adequately sandboxed"* ]] || fail "Chromium says it isn't sandboxed"
    as $who agent-browser close > /dev/null 2>&1
done
