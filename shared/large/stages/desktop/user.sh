#!/bin/bash
# The desktop's own user and group, both cove-desktop with one fixed id. Made before the desktop's packages, so
# no package's user takes that id. useradd and groupadd fail when the name or the id is taken.
# shellcheck source-path=SCRIPTDIR source=../files/common.sh
. "$(dirname "$0")/common.sh"
groupadd --system --gid 960 cove-desktop
useradd --system --uid 960 --gid 960 --no-create-home --home-dir /var/lib/cove-desktop --shell /usr/sbin/nologin --comment "cove desktop" cove-desktop
install -d -m 0700 -o 960 -g 960 /var/lib/cove-desktop
# What is switched on now: session.sh compares.
systemctl --system list-unit-files --no-legend --state=enabled | awk '{ print $1 }' | LC_ALL=C sort > "$RUN/on-before"
systemctl --global list-unit-files --no-legend --state=enabled | awk '{ print "user", $1 }' | LC_ALL=C sort >> "$RUN/on-before"
