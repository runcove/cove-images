#!/bin/bash
# setup.sh <root>: what an arm64 image has otherwise than an x86-64 one. Runs in the image, and on the folder
# that the finished disk is compared with (tools/expect.sh), so both come from the same files.
set -euo pipefail
root="${1:?usage: setup.sh <root>}"; root="${root%/}"
S="$root/etc/systemd/system"
# The console on a Mac is hvc0. The first two must be there; a folder to compare with has no AGENTS.md.
sed -i 's/ttyS0/hvc0/g' "$S/cove-console.service" "$root/etc/udev/rules.d/99-cove-console.rules"
mv "$S/serial-getty@ttyS0.service.d" "$S/serial-getty@hvc0.service.d"
for f in "$root"/root/AGENTS.md "$root"/etc/skel/AGENTS.md; do [[ ! -e "$f" ]] || sed -i 's/ttyS0/hvc0/g' "$f"; done
# Ubuntu keeps arm64's packages on another host.
for f in "$root"/etc/apt/sources.list.d/*.sources; do
    [[ ! -e "$f" ]] || sed -i -E 's#https?://(archive|security)\.ubuntu\.com/ubuntu#http://ports.ubuntu.com/ubuntu-ports#' "$f"
done
