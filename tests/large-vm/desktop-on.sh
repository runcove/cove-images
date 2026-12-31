#!/bin/bash
# The desktop is switched on by an ordinary user, and its window manager, panel and sound server run.
set -euo pipefail
useradd -m desktop-test
setpriv --reuid desktop-test --regid desktop-test --init-groups env -i HOME=/home/desktop-test PATH=/usr/local/bin:/usr/bin:/bin cove-desktop on
cove-desktop status | tee /dev/stderr | grep -qx 'desktop: on'
for p in xfwm4 xfce4-panel xfdesktop pipewire wireplumber; do
    for _ in {1..60}; do pgrep -u cove-desktop -x "$p" > /dev/null && continue 2; sleep 0.5; done
    echo "$p doesn't run"; ps -u cove-desktop -o comm=; exit 1
done
