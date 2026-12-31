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
# SELinux: enforcing, as Fedora has it, with the one rule the guest agent needs. finish.sh labels the files.
semodule -N -i "$SRCDIR/shared/rpm/cove-agent.cil"
