#!/bin/bash
# boot-test.sh [--updates] <image folder> [<seconds> [<GiB>]]: boot an image folder in qemu the way cove does
# (its kernel, initrd and boot_cmdline, no boot loader) and print what came up. The disk is
# not written to (-snapshot). The check runs from a unit handed in as a systemd credential, or behind
# the initrd where systemd is older than 256, so the image needs no login and no change. Works without /dev/kvm, only slower. There is
# no network and no cove host: the vsock side of cove-agent is not covered.
# With <GiB> the VM's disk is that large, and the check grows the root file system to it with
# the two commands cove-agent uses.
# --updates: another check instead, of a VM with a network: its own package manager fetches the archive's lists and takes them.
# The VM may then reach the internet through this machine, and can't be reached.
# Exit 0: reached multi-user.target with no failed unit and every check below passed.
# An arm64 image runs in an arm64 machine, on the console hvc0. The first line says whether the processor is real or emulated.
set -euo pipefail
updates=no; [[ "${1:-}" != --updates ]] || { updates=yes; shift; }
G="$(cd "${1:?usage: boot-test.sh [--updates] <image folder> [<seconds> [<GiB>]]}" && pwd)" limit="${2:-900}" gib="${3:-0}"
work="$(mktemp -d)" && [ -e "$work" ] || { echo "no temporary folder" >&2; exit 1; }
trap 'rm -rf "$work"' EXIT
emulated=1; [[ ! -w /dev/kvm ]] || emulated=0
[[ "$updates" = yes ]] || : "${COVE_VERSION:?set it to the version the image was built with}"
# For a loaded image: what its base doesn't have yet (base-lacks.sh). Only those checks are left out, and the log says so.
for name in ${BASE_LACKS:-}; do
    case "$name" in is-sandbox | few-programs | packagekit-quiet) ;; *) echo "no check can be left out by the name '$name'" >&2; exit 1 ;; esac
done
{ echo "updates=$updates gib=$gib emulated=$emulated cove_version=${COVE_VERSION:-} base_lacks='${BASE_LACKS:-}'"; cat <<'CHECK'; } > "$work/check.sh"
tty=ttyS0; [ "$(uname -m)" != aarch64 ] || tty=hvc0
set -u
bad=0
want() { # <what> <expected> <actual>
    if [ "$2" = "$3" ]; then echo "check ok: $1 = $3"; else echo "check FAIL: $1 = $3, expected $2"; bad=1; fi
}
asked() { # <name in base-lacks.sh>
    case " $base_lacks " in *" $1 "*) echo "check left out: $1, which the published image below this one doesn't have yet"; return 1 ;; esac
}
ended() { systemd-analyze time; [ "$bad" = 0 ] && echo "BOOT-TEST: PASS" || echo "BOOT-TEST: FAIL"; }
systemctl is-system-running --wait >/dev/null
want "failed units" "" "$(systemctl --failed --plain --no-legend | awk '{print $1}' | tr '\n' ' ')"
if [ "$updates" = yes ]; then
    nic="$(ls /sys/class/net | grep -Ev '^(lo|docker|podman)' | head -n 1)"
    ip route show default | grep -q . || { ip link set "$nic" up; ip address add 198.51.100.15/24 dev "$nic"; ip route add default via 198.51.100.2; }
    echo nameserver 198.51.100.3 > /etc/resolv.conf
    thrice() { for i in 1 2 3; do "$@" && return; sleep 20; done; echo "failed three times: $*"; return 1; }
    if command -v apt-get >/dev/null; then
        # An old list or cache of the image's own could pass for today's, by a wrong time. So it has none: what is there is from after
        # the start. Two fetches are not compared: the archive changes, and its mirrors not all in the same moment.
        want "lists and caches of apt that came with the image" "" \
            "$(find /var/lib/apt/lists /var/cache/apt -type f -size +0 ! -newerct "@$(awk '/^btime/ {print $2}' /proc/stat)" -printf '%p ' || echo "can't be read")"
        # Its own timer would hold the lock.
        systemctl stop apt-daily.timer apt-daily-upgrade.timer apt-daily.service apt-daily-upgrade.service 2>/dev/null
        fetch() { apt-get -q -o APT::Update::Error-Mode=any update; }
        want "apt fetches the archive's lists" yes "$(thrice fetch >&2 && grep -H -m1 ^Date: /var/lib/apt/lists/*Release >&2 && echo yes || echo no)"
        want "apt can plan an upgrade from them" yes "$(apt-get -s dist-upgrade >/dev/null && echo yes || echo no)"
    else
        # Rocky: dnf asks one server of the distribution's which mirrors there are, and stands still when that one is down. That is no fault
        # of the image. Then, and only then, its own files are used the way they say themselves: without the list, with the address they
        # name. The packages' signatures and https stay as they are. Only this VM's files change, not the image's.
        repos=/etc/yum.repos.d
        list_is_down() { # yes only if an address that the image names is Rocky's own, and no answer comes from it or a server's error (5xx)
            # Three times: a server in trouble gives a good answer now and then.
            for repo in baseos appstream baseos appstream baseos appstream; do
                url="$(sed -nE "/^\[$repo\]/,/^\$/s/^(metalink|mirrorlist)=//p" "$repos/rocky.repo" | sed -e "s/[$]basearch/$(uname -m)/" \
                    -e "s/[$]releasever/$(rpm -E %rhel)/" -e "s/[$]rltype/$(cat /etc/dnf/vars/rltype)/")"
                case "$url" in https://mirrors.rockylinux.org/*) ;; *) echo "$repo: no list of Rocky's: '$url'"; return 1 ;; esac
                code="$(curl -s -o /dev/null -m 30 -w '%{http_code}' "$url")"; rc=$?
                echo "$url: curl ended with $rc, answer $code"
                case "$rc $code" in "7 "* | "28 "* | "0 5"??) return 0 ;; esac
            done
            return 1
        }
        second_source() {
            sed -i -E 's/^(metalink|mirrorlist)=/#&/; s/^#(baseurl=https:\/\/dl\.rockylinux\.org\/)/\1/' "$repos"/rocky*.repo
        }
        lists() { timeout 150 dnf -y --refresh makecache; }
        fetched=no
        if thrice lists >&2; then fetched=yes
        elif list_is_down >&2 && second_source && lists >&2; then
            echo "check NOTE: Rocky's server with the list of mirrors is down; the lists came from dl.rockylinux.org, the address in the image's own files"
            fetched=yes
        fi
        want "dnf fetches the archive's lists" yes "$fetched"
        # 100: there are updates. -C: from what it has just fetched, without asking again.
        dnf -y -C check-update >/dev/null; code=$?
        want "dnf takes them" yes "$([ "$code" = 0 ] || [ "$code" = 100 ] && echo yes || echo "no, it ended with $code")"
    fi
    ended; exit
fi
if [ -e /etc/redhat-release ]; then ssh=sshd net=NetworkManager; else ssh=ssh net=systemd-networkd; fi
if [ -e /etc/chrony.conf ]; then clock=chronyd; else clock=systemd-timesyncd; fi
for u in multi-user.target cove-agent.service $ssh.service $net.service cove-console.service $clock.service; do
    want "$u" active "$(systemctl is-active $u)"
done
for u in serial-getty@$tty.service $ssh.socket cloud-init-main.service cloud-init.service systemd-resolved.service systemd-time-wait-sync.service; do
    want "$u running" no "$(systemctl is-active --quiet $u && echo yes || echo no)"
done
want "kernel" "$(cd /boot && echo vmlinuz-* | sed s/^vmlinuz-//)" "$(uname -r)"
want "root" /dev/vda1 "$(findmnt -no SOURCE /)"
want "kernel.sysrq" 1 "$(sysctl -n kernel.sysrq)"
# Also after udev goes over its devices again.
udevadm trigger --action=add /dev/$tty; udevadm settle
want "/dev/$tty" "root:root 600" "$(stat -c '%U:%G %a' /dev/$tty)"
want "read-ahead of the disk" 256 "$(cat /sys/block/vda/queue/read_ahead_kb)"
want "udev rules that failed" 0 "$(journalctl -b --no-pager -o cat | grep -c 'cove.*\.rules.*\(Could not\|Failed\)')"
want "version" "$cove_version" "$(cat /etc/cove/version)"
# The system's own files start up to four. On Fedora and Rocky they would start some twenty: shared/few-programs.sh.
asked few-programs && want "programs a command over SSH and a login start" "at most 4" "$(n=$(for how in "SSH_CLIENT=x bash -c" "A=1 bash -lc"; do
    env -i HOME=/root USER=root TERM=xterm-256color PATH=/usr/sbin:/usr/bin strace -f -qq -e trace=execve -e signal=none -o /run/started env $how true > /dev/null 2>&1
    echo $(($(grep -c "execve.* = 0$" /run/started) - 2)); done | sort -n | tr "\n" " "); set -- $n; [ $1 -ge 0 ] && [ $2 -le 4 ] && echo "at most 4" || echo "$n")"
# What sshd and PAM give a command, before any shell reads a file of its own. SELinux lets a service's ssh-keygen write to .ssh, and not
# to /run. The folder has to have its label before. The disk is a copy, and the key is gone again after the question.
key=/root/.ssh/boot-test-key; mkdir -p -m 700 /root/.ssh; restorecon -R /root/.ssh 2>/dev/null
ssh-keygen -q -t ed25519 -N "" -f $key; cat $key.pub >> /root/.ssh/authorized_keys
chmod 600 /root/.ssh/authorized_keys; restorecon -R /root/.ssh 2>/dev/null
asked is-sandbox && want "IS_SANDBOX for a command over SSH" "IS_SANDBOX=1" "$(env -u IS_SANDBOX ssh -F none -i $key -o BatchMode=yes -o StrictHostKeyChecking=no \
    -o UserKnownHostsFile=/dev/null -o LogLevel=ERROR root@127.0.0.1 'tr "\0" "\n" < /proc/$$/environ | grep ^IS_SANDBOX=' 2>&1)"
rm -f $key $key.pub /root/.ssh/authorized_keys
want "swap" /dev/zram0 "$(swapon --noheadings --show=NAME)"
want "vault runs" yes "$(vault version 2>&1 | grep -q "^Vault v[0-9]" && echo yes || echo no)"
want "machine-id length" 32 "$(tr -d '\n' < /etc/machine-id | wc -c)"
want "ssh host keys made" yes "$(ls /etc/ssh/ssh_host_ed25519_key >/dev/null 2>&1 && echo yes || echo no)"
want "sshd, signing in by GSSAPI" "gssapiauthentication no" "$(/usr/sbin/sshd -T 2>&1 | grep "^gssapiauthentication ")"
want "resolvers of a VM that is given none" "1.1.1.1 1.0.0.1 " "$(awk '$1 == "nameserver" {print $2}' /etc/resolv.conf | tr '\n' ' ')"
want "the file cove's container builds need" "root:root 644" "$(stat -c '%U:%G %a' /etc/ssh/sshd_config.d/00-cove-hardening.conf)"
if [ $ssh = ssh ]; then
    asked packagekit-quiet && want "calls of apt to the masked PackageKit" 0 "$(apt-config dump | grep -c org.freedesktop.PackageKit)"
    want "/etc/shadow" root:shadow "$(stat -c %U:%G /etc/shadow)"
    # The image brings them compiled. One that AppArmor takes for older than its source is compiled anew and written there,
    # with its source's time: when the file itself was changed tells it.
    compiled="$(find /var/cache/apparmor -type f ! -name .features | wc -l)"
    want "AppArmor" active "$(systemctl is-active apparmor.service)"
    want "AppArmor's compiled profiles, all loaded" yes "$([ "$compiled" -gt 0 ] && [ "$(wc -l < /sys/kernel/security/apparmor/profiles)" -ge "$compiled" ] && echo yes || echo no)"
    want "AppArmor profiles compiled anew at the start" "" "$(find /var/cache/apparmor -type f -newerct "$(uptime -s)" | tr '\n' ' ')"
else
    want "/etc/shadow" "root:root 0" "$(stat -c '%U:%G %a' /etc/shadow)"
    want "SELinux" Enforcing "$(getenforce)"
    # In the journal, as there is no audit service.
    want "what SELinux refused" "" "$(journalctl -b --no-pager -o cat | grep -a 'avc: *denied' | sort -u | head -20)"
    want "files without a right SELinux label" "" "$(restorecon -Rnv /etc /usr /var /root /boot 2>&1 | head -20)"
    want "types of the agent and of sshd" "unconfined_service_t sshd_t " "$(for u in cove-agent sshd; do ps -o label= -p "$(systemctl show -p MainPID --value $u)" | cut -d: -f3; done | tr '\n' ' ')"
    # That makes an initrd. Up to half of the work is packing it, which nothing here looks at: emulated, it stays unpacked.
    [ "$emulated" = 0 ] || echo 'compress="cat"' > /etc/dracut.conf.d/zz-boot-test.conf
    want "a kernel put in place by the system" yes "$(k=$(uname -r); mv /boot/vmlinuz-$k /boot/k && kernel-install add $k /usr/lib/modules/$k/vmlinuz && cmp -s /boot/k /boot/vmlinuz-$k && echo yes || echo no)"
fi
if [ "$gib" -gt 0 ]; then
    growpart /dev/vda 1 && resize2fs /dev/vda1
    # ext4 keeps a few percent for itself.
    want "root file system over 90% of $gib GiB" yes "$([ "$(df --output=size -BM / | tail -1 | tr -dc 0-9)" -gt $((gib * 922)) ] && echo yes || echo no)"
fi
ended
CHECK
# From the build record, as is the version of systemd below.
arm64=0
[[ ! -e "$G/sources.json" ]] || arm64="$(python3 -c 'import json, sys; print(int(any(p.get("architecture") in ("arm64", "aarch64") for p in json.load(open(sys.argv[1]))["packages"])))' "$G/sources.json")"
line=/dev/ttyS1 start="echo $(base64 -w0 "$work/check.sh") | base64 -d > /run/boot-check.sh"
if [[ "$arm64" == 1 ]]; then
    # Without firmware an arm64 machine has no SMBIOS, and its command line holds 2048 characters: too few for
    # the check, which comes on a second disk.
    line=/dev/ttyAMA0 start="head -c $(stat -c %s "$work/check.sh") /dev/vdb > /run/boot-check.sh"
fi
cat > "$work/unit" <<UNIT
[Unit]
DefaultDependencies=no
After=multi-user.target
[Service]
# Not oneshot: the check waits until every start job is done, so it must not be one itself.
Type=exec
# A serial port of its own: the emergency console hangs up ttyS0 when it starts, and would end the check.
StandardOutput=file:$line
StandardError=inherit
ExecStart=/bin/sh -c '$start; sh /run/boot-check.sh'
ExecStopPost=/bin/systemctl poweroff --force
UNIT
printf 'type=11,value=io.systemd.credential.binary:systemd.extra-unit.boot-check.service=%s' \
    "$(base64 -w0 "$work/unit")" > "$work/smbios"
processor="real, by KVM" accel=(-accel kvm -cpu host) units=(-smbios "$(cat "$work/smbios")") initrd="$G/initrd.img"
if [[ ! -w /dev/kvm ]]; then
    # Emulated, udev alone takes longer to start than the image waits for /dev/zram0: wait
    # longer, by a drop-in handed in the same way. With KVM the image's own limit is tested.
    accel=(-accel tcg -cpu max) processor=emulated
    printf '[Unit]\nJobRunningTimeoutSec=600\n' > "$work/slow"
    printf 'type=11,value=io.systemd.credential.binary:systemd.unit-dropin.dev-zram0.device~99-slow=%s' \
        "$(base64 -w0 "$work/slow")" > "$work/smbios-slow"
    units+=(-smbios "$(cat "$work/smbios-slow")")
fi
# From the build record; a folder without one is taken for a newer image.
systemd=256
[[ ! -e "$G/sources.json" ]] || systemd="$(python3 -c 'import json, sys; print(*(p["version"] for p in json.load(open(sys.argv[1]))["packages"] if p["name"] == "systemd"))' "$G/sources.json")"
if [[ "$systemd" =~ ^[0-9]+ && "${BASH_REMATCH[0]}" -lt 256 ]]; then
    # It knows no credential that brings a unit. The kernel takes a second archive behind the initrd, and
    # initramfs-tools reads conf/param.conf from it after its steps: that puts the same files into /run.
    # In dracut's initrd a hook does it, before the change to the real root.
    units=() initrd="$work/initrd"
    mkdir "$work/conf"
    cp "$work/unit" "$work/conf/boot-check.service"
    [[ ! -e "$work/slow" ]] || cp "$work/slow" "$work/conf/99-slow.conf"
    cat > "$work/conf/param.conf" <<'PARAM'
mkdir -p /run/systemd/system/dev-zram0.device.d
cp /conf/boot-check.service /run/systemd/system/
[ ! -e /conf/99-slow.conf ] || cp /conf/99-slow.conf /run/systemd/system/dev-zram0.device.d/
PARAM
    more=()
    if grep -q '"name": "dracut"' "$G/sources.json"; then
        more=(conf usr/lib/dracut/hooks/pre-pivot/90-boot-check.sh)
        install -D -m 0755 "$work/conf/param.conf" "$work/${more[1]}"
    fi
    # Each archive begins at a multiple of four bytes.
    cp "$G/initrd.img" "$initrd"
    truncate -s %4 "$initrd"
    (cd "$work" && printf '%s\n' "${more[@]}" conf/* | cpio --quiet -o -H newc) >> "$initrd"
fi
disk="file=$G/golden.raw,format=raw"
if [[ "$gib" -gt 0 ]]; then
    qemu-img create -q -f qcow2 -b "$G/golden.raw" -F raw "$work/disk.qcow2" "${gib}G"
    disk="file=$work/disk.qcow2,format=qcow2"
fi
echo "boot-test: the processor is $processor; at most $limit seconds"
machine=(qemu-system-x86_64 -M q35 -serial stdio -serial "file:$work/check") options=""
if [[ "$arm64" == 1 ]]; then
    # The first serial port is ttyAMA0, and the console is a virtio one, as on a Mac.
    # shellcheck disable=SC2054 # the commas are qemu's
    machine=(qemu-system-aarch64 -M virt,gic-version=max -serial "file:$work/check"
        -device virtio-serial-pci -chardev stdio,id=console -device virtconsole,chardev=console)
    # What x86 gets by SMBIOS: the same credentials on the command line. The slower limit has a name with "~".
    # An older systemd has them behind the initrd already.
    [[ "$initrd" != "$G/initrd.img" ]] || options=" systemd.set_credential_binary=systemd.extra-unit.boot-check.service:$(grep -v '^#' "$work/unit" | base64 -w0)"
    units=()
    [[ -z "$options" || ! -e "$work/slow" ]] || options+=" systemd.set_credential_binary=systemd.unit-dropin.dev-zram0.device~99-slow:$(base64 -w0 "$work/slow")"
    truncate -s %512 "$work/check.sh"
fi
# An arm64 kernel's lines from before it has its console go to the first serial port: earlycon only prints. A
# "console=ttyAMA0" would be a working console, and hide that the image's own is missing.
early=""; [[ "$arm64" == 0 ]] || early="earlycon "
append="$early$(cat "$G/boot_cmdline") systemd.wants=boot-check.service systemd.default_device_timeout_sec=600$options"
[[ "$arm64" == 0 || ${#append} -lt 2048 ]] || { echo "the command line is too long: ${#append}" >&2; exit 1; }
drives=(-drive "$disk,if=virtio")
[[ "$updates" = no ]] || drives+=(-netdev "user,id=n,net=198.51.100.0/24" -device "virtio-net-pci,netdev=n")
[[ "$arm64" == 0 ]] || drives+=(-drive "file=$work/check.sh,format=raw,if=virtio,readonly=on")
ended=0
timeout "$limit" "${machine[@]}" "${accel[@]}" -smp 4 -m 3072 -nodefaults -no-reboot \
    -display none -snapshot "${drives[@]}" \
    -kernel "$G/vmlinuz" -initrd "$initrd" \
    -append "$append" \
    "${units[@]}" </dev/null | stdbuf -o0 tr -d '\r' || ended=$?
[[ -e "$work/check" ]] || : > "$work/check"
tr -d '\r' < "$work/check" > "$work/serial"
# The kernel's lines begin with their time.
grep -av '^\[ *[0-9]*\.[0-9]*\]' "$work/serial" | tee "$work/result" || true
if [[ "$ended" != 0 ]] || ! grep -q '^BOOT-TEST: PASS$' "$work/result"; then
    echo "boot-test: failed; the machine ended with $ended (124: it was stopped after $limit seconds)"
    if [[ "$arm64" == 1 ]]; then
        echo "The kernel's last lines on the first serial port:"
        grep -a '^\[ *[0-9]*\.[0-9]*\]' "$work/serial" | tail -n 80 || true
    fi
    exit 1
fi
