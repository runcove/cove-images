#!/bin/bash
# The desktop's session: its units, its settings and the command cove-desktop. Nothing starts by itself:
# `cove-desktop on` does it, for the desktop's own user.
# shellcheck source-path=SCRIPTDIR source=../files/common.sh
. "$(dirname "$0")/common.sh"
put() { install -D -o root -g root -m "$1" "$RUN/$2" "$3"; }
put 0755 cove-desktop /usr/local/libexec/cove/cove-desktop
put 0755 check-desktop-off.sh /usr/local/libexec/cove/check-desktop-off
put 0644 cove-desktop-screen.service /etc/systemd/system/cove-desktop-screen.service
put 0644 cove-desktop-viewer.service /etc/systemd/system/cove-desktop-viewer.service
put 0644 cove-desktop-session.service /etc/systemd/user/cove-desktop-session.service
put 0644 cove-desktop-tmpfiles.conf /etc/tmpfiles.d/50-cove-desktop.conf
put 0644 cove-desktop-pipewire.conf /etc/pipewire/pipewire.conf.d/50-cove-desktop.conf
put 0644 cove-desktop-pipewire-pulse.conf /etc/pipewire/pipewire-pulse.conf.d/50-cove-desktop.conf
ln -s /usr/local/libexec/cove/cove-desktop /usr/local/bin/cove-desktop
# The screen is the server with smooth scrolling, with the same options as in the unit.
options="$(sed -n 's|^ExecStart=/usr/bin/Xvfb ||p' "$RUN/cove-desktop-screen.service")"
[[ -n "$options" && "$options" != *$'\n'* ]] || { echo "the screen's unit has no single start line" >&2; exit 1; }
mkdir -p /etc/systemd/system/cove-desktop-screen.service.d
printf '[Service]\nExecStart=\nExecStart=/usr/local/lib/cove-desktop/xvfb/Xvfb %s\n' "$options" > /etc/systemd/system/cove-desktop-screen.service.d/10-patched-xvfb.conf
# Every user may switch the desktop on and off, and nothing else.
c=/usr/local/libexec/cove/cove-desktop
echo "ALL ALL=(root) NOPASSWD: $c on, $c off, $c status" > "$tmp/sudo"
visudo -cqf "$tmp/sudo"
install -o root -g root -m 0440 "$tmp/sudo" /etc/sudoers.d/cove-desktop

# The packages switch the sound server on for every login. It is the desktop's only.
units=(pipewire.socket pipewire.service pipewire-pulse.socket pipewire-pulse.service wireplumber.service)
# Older versions of PipeWire don't have this one.
[[ ! -e /usr/lib/systemd/user/filter-chain.service ]] || units+=(filter-chain.service)
systemctl --global disable "${units[@]}"
# Fedora's presets also switch on services of packages that the desktop only brings along: for discs, RAID and real-time
# priority. D-Bus still starts the first and the last when something asks for them.
# shellcheck source=/dev/null
[[ "$(. "$RUN/image.env"; echo "${FAMILY:-debian}")" == debian ]] || systemctl disable udisks2.service mdmonitor.service raid-check.timer rtkit-daemon.service
# Without compositing a picture of the whole screen has the real windows.
mkdir -p /etc/xdg/xfce4/xfconf/xfce-perchannel-xml
cat > /etc/xdg/xfce4/xfconf/xfce-perchannel-xml/xfwm4.xml <<'X'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfwm4" version="1.0">
  <property name="general" type="empty">
    <property name="use_compositing" type="bool" value="false"/>
  </property>
</channel>
X
# Ubuntu's xfdesktop names a wallpaper of a package that isn't here. One of Xfce's own pictures takes its place.
want=/usr/share/xfce4/backdrops/xubuntu-wallpaper.png have=/usr/share/backgrounds/xfce/xfce-blue.jpg
if grep -qaF "$want" /usr/bin/xfdesktop && [[ ! -e "$want" ]]; then
    [[ -f "$have" ]] || { echo "$have is missing" >&2; exit 1; }
    mkdir -p "${want%/*}"; ln -s "$have" "$want"
fi

# The session's own defaults: no program that asks for a password, no saved sessions, no Log Out in the panel.
xdg=/usr/local/share/cove-desktop/xdg
mkdir -p "$xdg/autostart" "$xdg/xfce4/xfconf/xfce-perchannel-xml"
for p in xfce-polkit polkit-gnome-authentication-agent-1 polkit-mate-authentication-agent-1; do
    printf '[Desktop Entry]\nType=Application\nName=%s\nHidden=true\n' "$p" > "$xdg/autostart/$p.desktop"
done
cat > "$xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-session.xml" <<'X'
<?xml version="1.0" encoding="UTF-8"?>
<channel name="xfce4-session" version="1.0">
  <property name="general" type="empty">
    <property name="SaveOnExit" type="bool" value="false"/>
    <property name="AutoSave" type="bool" value="false"/>
    <property name="PromptOnLogout" type="bool" value="false"/>
  </property>
</channel>
X
panel="$xdg/xfce4/xfconf/xfce-perchannel-xml/xfce4-panel.xml"
python3 -I "$RUN/complete-panel-config.py" /etc/xdg/xfce4/panel/default.xml "$panel"
python3 -I "$RUN/check-panel-config.py" --hide-logout "$panel" "$panel"
python3 -I "$RUN/check-panel-config.py" --no-logout "$panel"
chown root:root "$panel"; chmod 0644 "$panel"
# It tells cove that a desktop is here, and the viewer's port.
printf 'desktop_uid=960\nviewer_port=6080\n' > /etc/cove/desktop

systemctl daemon-reload
systemd-analyze verify /etc/systemd/system/cove-desktop-screen.service /etc/systemd/system/cove-desktop-viewer.service
systemctl --system list-unit-files --no-legend --state=enabled | awk '{ print $1 }' | LC_ALL=C sort > "$tmp/on-after"
systemctl --global list-unit-files --no-legend --state=enabled | awk '{ print "user", $1 }' | LC_ALL=C sort >> "$tmp/on-after"
added="$(LC_ALL=C comm -13 <(LC_ALL=C sort "$RUN/on-before") <(LC_ALL=C sort "$tmp/on-after"))"
[[ -z "$added" ]] || { echo "the desktop's packages switched on: $added" >&2; exit 1; }
for c in xfce4-screensaver xscreensaver light-locker xfce4-power-manager kasmvncserver; do
    ! command -v "$c" || { echo "$c is installed, and the desktop goes without it" >&2; exit 1; }
done
/usr/local/libexec/cove/check-desktop-off
