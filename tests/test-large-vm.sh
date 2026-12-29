#!/bin/bash
# test-large-vm.sh <image folder> [<seconds>]: start a finished large image in qemu and run its vm-checks, the
# commands that the stages left for a real VM (one per line, "<command> # <why>"), with the scripts of
# large-vm/ beside them in /run/vm-checks. boot-test.sh
# looks at the start itself and at what every image has; this one doesn't repeat it. The disk is not
# written to. The network is qemu's own: the VM can't be reached, and nothing it does leaves this machine.
# Exit 0: every check passed, and no unit failed, before and after them.
set -euo pipefail
G="$(cd "${1:?usage: test-large-vm.sh <image folder> [<seconds>]}" && pwd)" limit="${2:-900}"
[[ -s "$G/vm-checks" ]] || { echo "$G has no vm-checks" >&2; exit 1; }
work="$(mktemp -d)" && [ -e "$work" ] || { echo "no temporary folder" >&2; exit 1; }
trap 'rm -rf "$work"' EXIT
mkdir "$work/in"; cp "$G/vm-checks" "$(dirname "$0")"/large-vm/* "$work/in/"
cat > "$work/in/run.sh" <<'CHECK'
cd "$(dirname "$0")" || exit
bad=0
failed() { # <when>
    local f; f="$(systemctl --failed --plain --no-legend | awk '{print $1}' | tr '\n' ' ')"
    if [ -z "$f" ]; then echo "check ok: no failed unit $1"; else echo "check FAIL: failed units $1: $f"; journalctl -b --no-pager -p warning | tail -30; bad=1; fi
}
systemctl is-system-running --wait > /dev/null
failed "after the start"
# The desktop wants a default route, which cove gives a VM.
if ! ip route show default | grep -q .; then
    nic="$(basename "$(find /sys/class/net -mindepth 1 -maxdepth 1 ! -name lo ! -name 'docker*' ! -name 'podman*' | sort | head -1)")"
    ip link set "$nic" up; ip address add 198.51.100.15/24 dev "$nic"; ip route add default via 198.51.100.2
fi
n=0
while IFS= read -r line; do
    n=$((n + 1))
    if out="$(timeout 180 env -i HOME=/root TERM=dumb PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin bash -c "$line" 2>&1 < /dev/null)"; then
        echo "check ok: ${line##* # }"
    else
        echo "check FAIL: ${line##* # }"; echo "$line"; tail -20 <<< "$out"; bad=1
    fi
done < vm-checks
failed "after the checks"
[ "$bad" = 0 ] && [ "$n" -gt 0 ] && echo "VM-CHECKS: PASS ($n)" || echo "VM-CHECKS: FAIL"
CHECK
tar -C "$work/in" -cf "$work/in.tar" .; truncate -s %1M "$work/in.tar"
# The checks come in as a second disk, and the unit that runs them as a systemd credential.
cat > "$work/unit" <<'UNIT'
[Unit]
DefaultDependencies=no
After=multi-user.target
[Service]
Type=exec
StandardOutput=file:/dev/ttyS1
StandardError=inherit
ExecStart=/bin/sh -c 'mkdir /run/vm-checks && tar -xf /dev/vdb -C /run/vm-checks && bash /run/vm-checks/run.sh'
ExecStopPost=/bin/systemctl poweroff --force
UNIT
accel=(-accel tcg -cpu max); [[ ! -w /dev/kvm ]] || accel=(-accel kvm -cpu host)
timeout "$limit" qemu-system-x86_64 -M q35 "${accel[@]}" -smp 4 -m 6144 -nodefaults -no-reboot \
    -display none -serial "file:$work/console" -serial "file:$work/check" -snapshot \
    -drive "file=$G/golden.raw,format=raw,if=virtio" -drive "file=$work/in.tar,format=raw,if=virtio" \
    -netdev user,id=n,restrict=on,net=198.51.100.0/24 -device virtio-net-pci,netdev=n \
    -kernel "$G/vmlinuz" -initrd "$G/initrd.img" \
    -append "$(cat "$G/boot_cmdline") systemd.wants=vm-checks.service systemd.default_device_timeout_sec=600" \
    -smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.vm-checks.service=$(base64 -w0 "$work/unit")" </dev/null \
    || echo "qemu ended with $?" >&2
tr -d '\r' < "$work/check" | tee "$work/result"
grep -q '^VM-CHECKS: PASS' "$work/result" || { echo "--- the console's end:" >&2; tail -20 "$work/console" >&2; exit 1; }
