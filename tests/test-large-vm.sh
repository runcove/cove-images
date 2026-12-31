#!/bin/bash
# test-large-vm.sh [--internet] <image folder> [<seconds>]: start a finished large image in qemu and run its vm-checks, the
# commands that the stages left for a real VM (one per line, "<command> # <why>"), with the scripts of
# large-vm/ beside them in /run/vm-checks. boot-test.sh
# looks at the start itself and at what every image has; this one doesn't repeat it. The disk is not
# written to. The network is qemu's own: the VM can't be reached, and nothing it does leaves this machine.
# --internet: other checks instead (large-vm/internet-checks), of what the image fetches from other makers. The VM
# may then reach the internet through this machine, and has a disk of 40 GiB.
# Exit 0: every check passed, and no unit failed, before and after them.
set -euo pipefail
internet=""; [[ "${1:-}" != --internet ]] || { internet=1; shift; }
G="$(cd "${1:?usage: test-large-vm.sh [--internet] <image folder> [<seconds>]}" && pwd)" limit="${2:-$([[ -n "$internet" ]] && echo 3600 || echo 1800)}"
[[ -s "$G/vm-checks" ]] || { echo "$G has no vm-checks" >&2; exit 1; }
work="$(mktemp -d)" && [ -e "$work" ] || { echo "no temporary folder" >&2; exit 1; }
trap 'rm -rf "$work"' EXIT
mkdir "$work/in"; cp "$G/vm-checks" "$(dirname "$0")"/large-vm/* "$work/in/"
disk="file=$G/golden.raw,format=raw" restrict=on
if [[ -n "$internet" ]]; then
    cp "$work/in/internet-checks" "$work/in/vm-checks"; touch "$work/in/internet"; restrict=off
    qemu-img create -q -f qcow2 -b "$G/golden.raw" -F raw "$work/disk.qcow2" 40G; disk="file=$work/disk.qcow2,format=qcow2"
fi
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
seconds=600 internet=""; [ ! -e emulated ] || seconds=3600
if [ -e internet ]; then
    seconds=1500 internet=1
    growpart /dev/vda 1 > /dev/null; resize2fs /dev/vda1 2> /dev/null
    nic="$(ip -o route show default | sed 's/.* dev \([^ ]*\).*/\1/;q')"
    if [ -L /etc/resolv.conf ]; then resolvectl dns "$nic" 198.51.100.3; else echo nameserver 198.51.100.3 > /etc/resolv.conf; fi
fi
n=0
while IFS= read -r line; do
    n=$((n + 1))
    if out="$(timeout "$seconds" env -i HOME=/root TERM=dumb PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin bash -c "$line" 2>&1 < /dev/null)"; then
        echo "check ok: ${line##* # }"; [ -z "$internet" ] || echo "$out"
    else
        echo "check FAIL: ${line##* # }"; echo "$line"; tail -40 <<< "$out"; bad=1
    fi
done < vm-checks
failed "after the checks"
[ "$bad" = 0 ] && [ "$n" -gt 0 ] && echo "VM-CHECKS: PASS ($n)" || echo "VM-CHECKS: FAIL"
CHECK
accel=(-accel tcg -cpu max); if [[ -w /dev/kvm ]]; then accel=(-accel kvm -cpu host); else touch "$work/in/emulated"; fi
machine=(qemu-system-x86_64 -M q35 -serial "file:$work/console" -serial "file:$work/check") tty=ttyS1 options=""
# The mark of an arm64 kernel. As in boot-test.sh: the console is a virtio one, and the first serial port is ttyAMA0.
if [[ "$(dd if="$G/vmlinuz" bs=1 skip=56 count=4 status=none | tr -d '\0')" = ARMd ]]; then
    # shellcheck disable=SC2054 # the commas are qemu's
    machine=(qemu-system-aarch64 -M virt,gic-version=max -serial "file:$work/check"
        -device virtio-serial-pci -chardev "file,id=console,path=$work/console" -device virtconsole,chardev=console) tty=ttyAMA0
fi
tar -C "$work/in" -cf "$work/in.tar" .; truncate -s %1M "$work/in.tar"
# The checks come in as a second disk, and the unit that runs them as a systemd credential.
cat > "$work/unit" <<UNIT
[Unit]
DefaultDependencies=no
After=multi-user.target
[Service]
Type=exec
StandardOutput=file:/dev/$tty
StandardError=inherit
ExecStart=/bin/sh -c 'mkdir /run/vm-checks && tar -xf /dev/vdb -C /run/vm-checks && bash /run/vm-checks/run.sh'
ExecStopPost=/bin/systemctl poweroff --force
UNIT
units=(-smbios "type=11,value=io.systemd.credential.binary:systemd.extra-unit.vm-checks.service=$(base64 -w0 "$work/unit")") initrd="$G/initrd.img" systemd=256
[[ ! -e "$G/sources.json" ]] || systemd="$(python3 -c 'import json, sys; print(*(p["version"] for p in json.load(open(sys.argv[1]))["packages"] if p["name"] == "systemd"))' "$G/sources.json")"
if [[ "$systemd" =~ ^[0-9]+ && "${BASH_REMATCH[0]}" -lt 256 ]]; then
    # It knows no credential that brings a unit: behind the initrd, as in boot-test.sh, which says how.
    units=() initrd="$work/initrd"; mkdir "$work/conf"
    cp "$work/unit" "$work/conf/vm-checks.service"
    printf 'mkdir -p /run/systemd/system\ncp /conf/vm-checks.service /run/systemd/system/\n' > "$work/conf/param.conf"
    cp "$G/initrd.img" "$initrd"; truncate -s %4 "$initrd"
    (cd "$work" && printf '%s\n' conf/* | cpio --quiet -o -H newc) >> "$initrd"
fi
if [[ "$tty" = ttyAMA0 && "$initrd" = "$G/initrd.img" ]]; then # no SMBIOS there: the same credential on the command line
    options=" systemd.set_credential_binary=systemd.extra-unit.vm-checks.service:$(base64 -w0 "$work/unit")" units=()
fi
timeout "$limit" "${machine[@]}" "${accel[@]}" -smp 4 -m 6144 -nodefaults -no-reboot \
    -display none -snapshot \
    -drive "$disk,if=virtio" -drive "file=$work/in.tar,format=raw,if=virtio" \
    -netdev user,id=n,restrict=$restrict,net=198.51.100.0/24 -device virtio-net-pci,netdev=n \
    -kernel "$G/vmlinuz" -initrd "$initrd" \
    -append "$(cat "$G/boot_cmdline") systemd.wants=vm-checks.service systemd.default_device_timeout_sec=600$options" \
    "${units[@]}" </dev/null \
    || echo "qemu ended with $?" >&2
tr -d '\r' < "$work/check" | tee "$work/result"
grep -q '^VM-CHECKS: PASS' "$work/result" || { echo "--- the console's end:" >&2; tail -20 "$work/console" >&2; exit 1; }
