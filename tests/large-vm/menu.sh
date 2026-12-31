# menu.sh, to be sourced: press the desktop's menu entry "Web Browser", without a login session, as cove-desktop itself
# does it. systemd-run --machine=cove-desktop@ makes one: SELinux refuses that on Fedora, and where systemd is older
# (Debian 12) its end takes the whole desktop with it.
# shellcheck shell=bash
menu() {
    local uid run; uid="$(id -u cove-desktop)"; run="/run/user/$uid"
    env -i PATH=/usr/bin:/bin XDG_RUNTIME_DIR="$run" DBUS_SESSION_BUS_ADDRESS="unix:path=$run/bus" \
        setpriv --reuid="$uid" --regid="$(id -g cove-desktop)" --init-groups \
        systemd-run --quiet --user --collect -p KillMode=process gtk-launch xfce4-web-browser < /dev/null
}
menu_said() { # why nothing came of it
    journalctl -b --no-pager -o cat -n 60 _UID="$(id -u cove-desktop)" | cut -c1-300
    journalctl -b --no-pager -o cat -g 'avc: +denied|user@|cove-desktop' | tail -30 | cut -c1-300
}
