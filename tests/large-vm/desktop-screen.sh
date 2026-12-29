#!/bin/bash
# The screen is the server with the patch: its test pointer has a vertical and a horizontal scroll axis.
set -euo pipefail
exe="$(readlink "/proc/$(systemctl show -P MainPID cove-desktop-screen.service)/exe")"
[[ "$exe" = /usr/local/lib/cove-desktop/xvfb/Xvfb ]] || { echo "the screen is $exe"; exit 1; }
axes() { DISPLAY="$1" python3 -I /run/vm-checks/scroll-axes.py; }
ours="$(XAUTHORITY=/run/cove-desktop/Xauthority axes :1)"
[[ "$ours" = "horizontal vertical" ]] || { echo "scroll axes: $ours"; exit 1; }
# The distribution's own server has none, so this looks at the right thing.
/usr/bin/Xvfb :90 -screen 0 640x480x24 -nolisten tcp > /dev/null 2>&1 & other=$!
trap 'kill $other' EXIT
for _ in {1..50}; do [[ ! -S /tmp/.X11-unix/X90 ]] || break; sleep 0.2; done
[[ -z "$(axes :90)" ]] || { echo "the distribution's own server has scroll axes too"; exit 1; }
