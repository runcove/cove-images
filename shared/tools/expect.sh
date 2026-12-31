#!/bin/bash
# expect.sh <folder> <cove version> [<family> [<image's folder>]]: write the files and links the finished disk must hold exactly
# so, whatever a later step does. image-check.py compares: the emergency console and what keeps
# others off its line, sshd's configuration and unit, the resolvers, the read-ahead rule, the version, the one time
# service and how often it asks.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/.." && pwd)" D="${1:?usage: expect.sh <folder> <cove version>}" V="${2:?}" FAMILY="${3:-debian}" IMAGE="${4:-}"
[[ ! -e "$D" ]] || { echo "expect: $D exists already" >&2; exit 1; }
S=etc/systemd/system
for f in etc/systemd/system-preset/10-cove-console.preset etc/udev/rules.d/{60-cove-virtio-readahead,99-cove-console}.rules \
    $S/cove-console.service $S/{serial-getty@ttyS0,systemd-firstboot,systemd-homed-firstboot}.service.d/10-cove-console.conf; do
    install -D -m 0644 "$HERE/mkosi.extra/$f" "$D/$f"
done
for f in etc/resolv.conf etc/ssh/sshd_config.d/00-cove-hardening.conf; do install -D -m 0644 "$HERE/last/$f" "$D/$f"; done
ssh=ssh env=etc/default/ssh; [[ "$FAMILY" == debian ]] || ssh=sshd env=etc/sysconfig/sshd
mkdir -p "$D"/etc/{ssh,cove} "$D/${env%/*}" "$D/$S"/{sysinit,multi-user}.target.wants
render() { sh "$HERE/seal/sshd-enforce.sh" render "$FAMILY" --part "$1"; }
render config > "$D/etc/ssh/sshd_config"
render launcher > "$D/$S/$ssh.service"
render env > "$D/$env"
echo "$V" > "$D/etc/cove/version"
ln -s /etc/systemd/system/cove-console.service "$D/$S/sysinit.target.wants/cove-console.service"
ln -s "/etc/systemd/system/$ssh.service" "$D/$S/multi-user.target.wants/$ssh.service"
ln -s /dev/null "$D/$S/$ssh.socket"
if [[ -n "$IMAGE" && -e "$IMAGE/chrony.conf" ]]; then
    install -m 0644 "$IMAGE/chrony.conf" "$D/etc/chrony.conf"
    ln -s /usr/lib/systemd/system/chronyd.service "$D/$S/multi-user.target.wants/chronyd.service"
else
    install -D -m 0644 {"$HERE/mkosi.extra","$D"}/etc/systemd/timesyncd.conf.d/50-cove-rarely.conf
    ln -s /usr/lib/systemd/system/systemd-timesyncd.service "$D/$S/sysinit.target.wants/systemd-timesyncd.service"
fi
[[ "${COVE_MACHINE:-$(uname -m)}" != aarch64 ]] || bash "$HERE/arm64/setup.sh" "$D"
for unit in chrony chrony-wait; do ln -s /dev/null "$D/$S/$unit.service"; done
