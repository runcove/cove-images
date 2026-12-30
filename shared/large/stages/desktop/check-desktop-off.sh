#!/bin/bash
# check-desktop-off [--uid UID] [--display N]: checks that nothing of the desktop is left,
# as after `cove-desktop off` and before `cove-desktop on`. Installed at
# /usr/local/libexec/cove/check-desktop-off; cove-desktop off runs it, and so does the build
# after its own on and off. UID defaults to desktop_uid in /etc/cove/desktop, N to 1.
#
# Left means any of: a process whose real or effective uid is UID; a System V shared
# memory segment, semaphore set or message queue of UID; a cove-desktop-* system unit, or
# user@UID or user-runtime-dir@UID, that is not inactive; logind still knowing user UID
# other than as closing;
# a linger file for that user; /run/user/UID or /run/cove-desktop; the screen's socket
# (/tmp/.X11-unix/XN, or its abstract-namespace twin) or lock (/tmp/.XN-lock), or a
# listener on its TCP port (6000+N); the viewer's nft table inet cove_desktop or a listener
# on port 80 or on the viewer's port (viewer_port in the marker, else 6080) owned by UID; any file of UID in /tmp, /var/tmp or /dev/shm.
#
# Prints one LEFT line per finding. Exits 0 when nothing is left, 1 when something is, and
# 2 on bad arguments or when a check could not run and nothing was found left.
set -uo pipefail
export PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin

uid='' display=1
while [ $# -gt 0 ]; do
    case $1 in
        --uid) [ $# -ge 2 ] || { echo "check-desktop-off: --uid needs a value" >&2; exit 2; }; uid=$2; shift 2 ;;
        --display) [ $# -ge 2 ] || { echo "check-desktop-off: --display needs a value" >&2; exit 2; }; display=$2; shift 2 ;;
        *) echo "usage: check-desktop-off [--uid UID] [--display N]" >&2; exit 2 ;;
    esac
done
if [ -z "$uid" ]; then
    uid=$(sed -n 's/^desktop_uid=\([0-9][0-9]*\)$/\1/p' /etc/cove/desktop 2>/dev/null)
fi
case $uid in '' | *[!0-9]*) echo "check-desktop-off: no desktop uid (--uid, or desktop_uid in /etc/cove/desktop)" >&2; exit 2 ;; esac
case $display in '' | *[!0-9]*) echo "check-desktop-off: --display must be a number" >&2; exit 2 ;; esac
name=$(getent passwd "$uid" | cut -d: -f1)

left=0 unchecked=0
found() { echo "LEFT: $*"; left=1; }
cannot() { echo "check-desktop-off: could not check $*" >&2; unchecked=1; }

# Processes.
if procs=$(ps -e -o pid=,ruid=,euid=,comm= 2>/dev/null); then
    while read -r pid ruid euid comm; do
        { [ "$ruid" = "$uid" ] || [ "$euid" = "$uid" ]; } && found "process $pid ($comm) of uid $uid"
    done <<<"$procs"
else
    cannot "processes (ps)"
fi

# System V IPC: the uid is column 8 of shm and msg, column 5 of sem.
for kind in shm:8 sem:5 msg:8; do
    f=/proc/sysvipc/${kind%%:*} col=${kind#*:}
    [ -r "$f" ] || continue
    n=$(awk -v c="$col" -v u="$uid" 'NR > 1 && $c == u' "$f" | wc -l)
    [ "$n" -eq 0 ] || found "$n System V ${kind%%:*} object(s) of uid $uid"
done

# Units.
if command -v systemctl >/dev/null 2>&1 && [ -d /run/systemd/system ]; then
    while read -r unit _ active _; do
        [ -n "$unit" ] && [ "$active" != inactive ] && found "unit $unit is $active"
    done < <(systemctl list-units --all --no-legend --plain 'cove-desktop-*' "user@$uid.service" "user-runtime-dir@$uid.service" 2>/dev/null)
    if command -v loginctl >/dev/null 2>&1; then
        # "closing" is logind keeping the user's record for its stop delay (10 s by default)
        # after the user's manager stopped: nothing of the user runs.
        state=$(loginctl show-user "$uid" -p State --value 2>/dev/null) && [ "$state" != closing ] && found "logind still has user $uid ($state)"
    fi
else
    cannot "units (no running systemd)"
fi
[ -z "$name" ] || [ ! -e "/var/lib/systemd/linger/$name" ] || found "linger file /var/lib/systemd/linger/$name"

# Runtime files and the screen's socket, lock and listeners.
for f in "/run/user/$uid" /run/cove-desktop "/tmp/.X11-unix/X$display" "/tmp/.X$display-lock"; do
    { [ -e "$f" ] || [ -L "$f" ]; } && found "$f"
done
if command -v ss >/dev/null 2>&1; then
    ss -Hlx 2>/dev/null | awk -v a="@/tmp/.X11-unix/X$display" '$5 == a {f = 1} END {exit !f}' && found "abstract socket @/tmp/.X11-unix/X$display"
    ss -Hltn "sport = :$((6000 + display))" 2>/dev/null | grep -q . && found "a TCP listener on port $((6000 + display))"
else
    cannot "listeners (ss)"
fi
# The viewer's firewall table, and anything of the desktop user's listening on port 80 or the viewer's port.
if command -v nft >/dev/null 2>&1; then
    nft list table inet cove_desktop >/dev/null 2>&1 && found "nft table inet cove_desktop"
fi
if command -v ss >/dev/null 2>&1; then
    ss -Hltnpe 'sport = :80' 2>/dev/null | grep -qw "uid:$uid" && found "a listener on port 80 owned by uid $uid"
    vport=$(sed -n 's/^viewer_port=\([1-9][0-9]*\)$/\1/p' /etc/cove/desktop 2>/dev/null | head -n1)
    vport=${vport:-6080}
    ss -Hltnpe "sport = :$vport" 2>/dev/null | grep -qw "uid:$uid" && found "a listener on the viewer's port $vport owned by uid $uid"
fi
while IFS= read -r f; do
    [ -n "$f" ] && found "file $f of uid $uid"
done < <(find /tmp /var/tmp /dev/shm -xdev -mindepth 1 -user "$uid" 2>/dev/null)

if [ "$left" -ne 0 ]; then exit 1; fi
if [ "$unchecked" -ne 0 ]; then exit 2; fi
echo "OFF: nothing of the desktop (uid $uid, display :$display) is left"
