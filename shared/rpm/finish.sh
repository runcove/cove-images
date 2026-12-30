#!/bin/bash
# finish.sh: called last by ../mkosi.finalize, when every file is written: SELinux's label for each file, by the image's own policy
# and tools. A file without one can't be read by a confined program. ../tools/image-check.py reads the labels again from the disk.
set -euo pipefail
type="$(sed -n 's/^SELINUXTYPE=\([a-z]*\)$/\1/p' "$BUILDROOT/etc/selinux/config")"
grep -qx 'SELINUX=enforcing' "$BUILDROOT/etc/selinux/config" || { echo "finish: SELinux is not enforcing in this image" >&2; exit 1; }
# -F: also the user and the role, and files that have a label. The kernel's file systems and /run are not part of the disk.
mkosi-chroot setfiles -F -T 0 -e /proc -e /sys -e /dev -e /run -e /work "/etc/selinux/${type:?no SELINUXTYPE}/contexts/files/file_contexts" /
# Something is mounted over these while the command above runs, so it did not see them.
for d in proc sys dev run tmp var/tmp etc/resolv.conf; do
    chcon -h "$(mkosi-chroot matchpathcon -n "/$d")" "$BUILDROOT/$d"
done
