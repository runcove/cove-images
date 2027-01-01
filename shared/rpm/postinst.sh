# postinst.sh: read by ../mkosi.postinst.chroot, first, for a system with RPM packages.
# shellcheck shell=bash
# Fedora says in its presets which units are on, and its packages leave it to them. Asked for once here; the units of
# this recipe come after it, and cloud-init is switched off again by the seal.
systemctl preset-all >/dev/null 2>&1
systemctl --global preset-all >/dev/null 2>&1
mapfile -t units < "$SRCDIR/shared/rpm/mask.list"
systemctl mask "${units[@]}" >/dev/null
# Where Fedora's zsh doesn't look: its /etc/zprofile reads /etc/profile by itself.
rm -f /etc/zsh/zprofile
sed -i 's/sudo apt update && sudo apt full-upgrade/sudo dnf upgrade/' /root/AGENTS.md /etc/skel/AGENTS.md
grep -q 'sudo dnf upgrade' /root/AGENTS.md
# Not every such system has all of the tools this file names.
for name in neovim ncdu kitty-terminfo; do
    rpm -q "$name" >/dev/null || sed -i "/^Installed: /s/ $name\\b//" /root/AGENTS.md /etc/skel/AGENTS.md
done
# Where pip is the system's package, the system's updates bring a newer one.
[[ ! -e "$SRCDIR/image/mkosi.images/slim/pip.conf" ]] || sed -i 's/^uv, its Python, pip, /uv, its Python, /' /root/AGENTS.md /etc/skel/AGENTS.md
# Its shells read /etc/profile.d for each command sent over SSH too, and the files there start some twenty programs.
sh "$SRCDIR/shared/few-programs.sh"
# SELinux: enforcing, as Fedora has it, with the one rule the guest agent needs. finish.sh labels the files.
semodule -N -i "$SRCDIR/shared/rpm/cove-agent.cil"
