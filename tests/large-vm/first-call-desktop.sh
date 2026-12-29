#!/bin/bash
# The menu entry "Web Browser" on the desktop: a window says what is fetched, from where and under which terms,
# then the browser starts; when something is wrong the window stays. And root's agent-browser opens the browser on
# the desktop, with its sandbox. Stand-ins for the browsers come from this machine: there is no internet here.
set -euo pipefail
# shellcheck source=tests/large-vm/stand-ins.sh
. /run/vm-checks/stand-ins.sh
fail() { echo "FAIL: $*"; tail -20 "$S/requests" "$S"/said.* 2>/dev/null; cat /run/windows; exit 1; }
until_ok() { local _; for _ in {1..240}; do ! "$@" > /dev/null 2>&1 || return 0; sleep 0.5; done; return 1; }
titles() { DISPLAY=:1 XAUTHORITY=/run/cove-desktop/Xauthority python3 -I /run/vm-checks/windows.py > /run/windows; }
window() { titles && grep -qF "$1" /run/windows; }
no_window() { titles && ! grep -qF "$1" /run/windows; }
no_fetch() { ! pgrep -u cove-desktop -f "first-call --get firefox"; }
menu() { systemd-run --quiet --user --machine=cove-desktop@ --collect -p KillMode=process gtk-launch xfce4-web-browser; }
cleanup() { cove-desktop off > /dev/null || true; stand_ins_off; }
trap cleanup EXIT
stand_ins firefox chromium
cove-desktop on > /dev/null
until_ok pgrep -u cove-desktop -x xfce4-panel || fail "no desktop"
until_ok titles || fail "no list of windows"

echo "-- a wrong file"
printf 'SHA256=%064d\n' 0 >> "$PINS/firefox.env"
menu; until_ok window "Fetching Firefox" || fail "no window with the message"
until_ok grep -q /firefox.tar "$S/requests" || fail "nothing was fetched"
# What the window says can't be read from here (agent-desktop gives no terminal's text): tests/test-first-call.sh does.
until_ok no_fetch || fail "the download doesn't end"
sleep 3; window "Fetching Firefox" || fail "the window did not stay when the file was wrong"
[[ ! -e "$S/said.firefox" ]] || fail "a wrong file was run"
pkill -u cove-desktop -x xfce4-terminal; until_ok no_window "Fetching Firefox" || fail "the window does not close"

echo "-- the right one"
sed -i '$d' "$PINS/firefox.env"
menu; until_ok test -s "$S/said.firefox" || fail "Firefox did not start"
grep -qx "user cove-desktop display :1 namespaces yes" "$S/said.firefox" || fail "Firefox's start"
until_ok no_window "Fetching Firefox" || fail "the message is still there"
: > "$S/requests"; rm "$S/said.firefox"
menu; until_ok test -s "$S/said.firefox" || fail "Firefox did not start again"
[[ ! -s "$S/requests" ]] || fail "it was fetched twice"

echo "-- agent-browser on the desktop"
timeout 60 agent-browser open about:blank > "$S/out" 2>&1 || true # the stand-in answers nothing
until_ok test -s "$S/said.chrome" || { cat "$S/out"; fail "agent-browser started no browser"; }
grep -qx "user cove-desktop display :1 namespaces yes" "$S/said.chrome" || fail "the browser's start"
if grep -E -- '--headless|--no-sandbox' "$S/said.chrome"; then fail "the browser is hidden or has no sandbox"; fi
