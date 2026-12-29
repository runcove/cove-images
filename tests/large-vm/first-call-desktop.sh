#!/bin/bash
# The menu entry "Web Browser" on the desktop: a window says what is fetched, from where and under which terms,
# then the browser starts; when something is wrong the window stays. And root's agent-browser opens the browser on
# the desktop, with its sandbox. Stand-ins for the browsers come from this machine: there is no internet here.
set -euo pipefail
# shellcheck source=tests/large-vm/stand-ins.sh
. /run/vm-checks/stand-ins.sh
fail() { echo "FAIL: $*"; tail -20 "$S/requests" "$S"/said.* 2>/dev/null; agent-desktop list-windows | head -c 1500; exit 1; }
until_ok() { local _; for _ in {1..80}; do ! "$@" > /dev/null 2>&1 || return 0; sleep 0.5; done; return 1; }
window() { agent-desktop list-windows > /run/windows && grep -qF "$1" /run/windows; }
no_window() { agent-desktop list-windows > /run/windows && ! grep -qF "$1" /run/windows; }
says() { # <words>: in the terminal, whose text a snapshot only has a reference to
    local ref; agent-desktop snapshot --app xfce4-terminal > "$S/snapshot" || return 1
    ref="$(jq -r 'first(.. | objects | select(.role == "textfield" and .name == "Terminal") | .ref_id)' "$S/snapshot")"
    agent-desktop get "$ref" > "$S/text" && grep -qF "$1" "$S/text"
}
menu() { systemd-run --quiet --user --machine=cove-desktop@ --collect -p KillMode=process gtk-launch xfce4-web-browser; }
cleanup() { cove-desktop off > /dev/null || true; stand_ins_off; }
trap cleanup EXIT
stand_ins firefox chromium
cove-desktop on > /dev/null
until_ok pgrep -u cove-desktop -x xfce4-panel || fail "no desktop"
until_ok agent-desktop list-windows || fail "no list of windows"

echo "-- a wrong file"
printf 'SHA256=%064d\n' 0 >> "$PINS/firefox.env"
menu; until_ok window "Fetching Firefox" || fail "no window with the message"
until_ok grep -q /firefox.tar "$S/requests" || fail "nothing was fetched"
sleep 3; window "Fetching Firefox" || fail "the window did not stay when the file was wrong"
[[ ! -e "$S/said.firefox" ]] || fail "a wrong file was run"
for words in "is not in this image" "from   http" "terms  " "wrong checksum" "Press Enter to close"; do
    until_ok says "$words" || { head -c 1500 "$S/text"; fail "the window does not say: $words"; }
done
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
[[ -s "$S/said.chrome" ]] || { cat "$S/out"; fail "agent-browser started no browser"; }
grep -qx "user cove-desktop display :1 namespaces yes" "$S/said.chrome" || fail "the browser's start"
if grep -E -- '--headless|--no-sandbox' "$S/said.chrome"; then fail "the browser is hidden or has no sandbox"; fi
