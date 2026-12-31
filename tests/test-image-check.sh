#!/bin/bash
# test-image-check.sh: image-check.py passes a clean disk and refuses each thing it is there to
# find. The disks are small ext4 images made from a folder: no root, no mount, no mkosi.
# Needs sfdisk, mkfs.ext4, debugfs and dpkg.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/../shared" && pwd)" IMAGE="$(cd "$(dirname "$0")/../ubuntu-2604-slim" && pwd)"
T="$(mktemp -d)" && [ -e "$T" ] || { echo "no temporary folder" >&2; exit 1; }
trap 'rm -rf "$T"' EXIT
bad=0
"$HERE/tools/expect.sh" "$T/expect" 1.2.3
box=()  # more arguments, for the cases below

# expect <name> <exit code> <text the output must hold> <commands that change the tree, run in it>
expect() {
    local d="$T/$1" rc=0 out
    mkdir -p "$d"/tree/{etc/ssh,root,home,usr/share/doc}; cd "$d/tree"
    printf '%s\n' 'root:x:0:0:root:/root:/bin/bash' 'daemon:x:1:1::/:/usr/sbin/nologin' \
        'sync:x:4:65534:sync:/bin:/bin/sync' > etc/passwd
    printf '%s\n' 'root:*:1::::::' 'daemon:*:1::::::' 'sync:*:1::::::' > etc/shadow
    cp -a "$T/expect/." ./
    echo '127.0.1.1 ubuntu' > etc/hosts
    mkdir -p var/cache/apparmor/x.0; cp "$IMAGE/apparmor-features" var/cache/apparmor/x.0/.features; echo p > var/cache/apparmor/x.0/ping
    # Names that are none of the check's business.
    mkdir -p var/log/sysstat tmp; touch var/log/wtmp; chmod 1777 tmp
    touch usr/share/doc/authorized_keys.5.gz etc/ssh/ssh_config "usr/share/doc/a b"
    eval "$4"
    cd "$T"
    mkfs.ext4 -q -d "$d/tree" "$d/fs" 8M
    truncate -s 10M "$d/disk"
    echo 'start=2048, size=16384, type=L' | sfdisk -q --label gpt "$d/disk"
    dd if="$d/fs" of="$d/disk" bs=512 seek=2048 conv=notrunc status=none
    [[ "$1" != broken-disk ]] || dd if=/dev/zero of="$d/disk" bs=512 seek=2048 count=16384 conv=notrunc status=none
    out="$(python3 "$HERE/tools/image-check.py" --recipe "$IMAGE" --expect "$T/expect" --build-host "${host:-machine-of-the-test}" "${box[@]}" "$d/disk" 2>&1)" || rc=$?
    if [[ "$rc" == "$2" && "$out" == *"$3"* ]]; then echo "ok    $1"; else echo "FAIL  $1: exit $rc, wanted $2 and '$3': $out"; bad=1; fi
    rm -rf "$d"
}

expect clean 0 'image-check: ok' ':'
expect root-key 1 "'/root/.ssh/authorized_keys' is an authorized-keys file" 'mkdir root/.ssh; echo k > root/.ssh/authorized_keys'
expect empty-key-file 1 'authorized-keys file' 'mkdir root/.ssh; : > root/.ssh/authorized_keys'
expect second-name 1 'authorized-keys file' 'mkdir -p home/a/.ssh; echo k > home/a/.ssh/authorized_keys2'
expect other-case 1 'authorized-keys file' 'echo k > etc/ssh/Authorized_Keys'
expect key-link 1 'authorized-keys file' 'ln -s /etc/hosts etc/ssh/authorized_keys'
expect private-key 1 'in a .ssh folder' 'mkdir root/.ssh; echo k > root/.ssh/id_ed25519'
expect newline-in-name 2 'not understood' 'mkdir "home/x
y"; echo k > "home/x
y/authorized_keys"'
expect host-key 1 'SSH host key' 'echo k > etc/ssh/ssh_host_ed25519_key'
expect host-key-elsewhere 1 'SSH host key' 'echo k > usr/share/doc/ssh_host_rsa_key.pub'
expect login-user 1 "'ubuntu' can log in" 'echo "ubuntu:x:1000:1000::/home/ubuntu:/bin/bash" >> etc/passwd; echo "ubuntu:!:1::::::" >> etc/shadow'
expect no-shell-set 1 "'svc' can log in" 'echo "svc:x:991:991::/:" >> etc/passwd; echo "svc:!:1::::::" >> etc/shadow'
expect second-root 1 "has root's uid" 'echo "toor:x:0:0::/:/usr/sbin/nologin" >> etc/passwd; echo "toor:!:1::::::" >> etc/shadow'
# shellcheck disable=SC2016 # the dollars are part of a password hash
expect locked-login-user 1 "'breakglass' can log in" 'echo "breakglass:x:990:990::/:/bin/sh" >> etc/passwd; echo "breakglass:!:1::::::" >> etc/shadow'
# shellcheck disable=SC2016
expect daemon-password 1 "'daemon' is not locked" 'sed -i "s/^daemon:\*/daemon:\$6\$x/" etc/shadow'
expect root-no-password 1 "'root' is not locked" 'sed -i "s/^root:\*/root:/" etc/shadow'
expect password-in-passwd 1 "'root' is not locked" 'sed -i "s/^root:x/root:/" etc/passwd'
expect no-shadow-line 1 "'daemon' is not locked" 'sed -i /^daemon/d etc/shadow'
expect log-left 1 "'/var/log/sysstat/sa27' is a log" 'echo host > var/log/sysstat/sa27'
expect build-host-in-log 1 "'/var/log/wtmp' names the machine" 'printf "\0\1machine-of-the-test\0" > var/log/wtmp'
expect build-host-elsewhere 1 "'/usr/share/doc/a b' names the machine" 'head -c 9000 /dev/zero > "usr/share/doc/a b"; printf "\1machine-of-the-test\2" >> "usr/share/doc/a b"'
expect build-host-as-name 1 'names the machine' 'touch home/machine-of-the-test'
host=machine-of-the-test.example.org expect build-host-before-the-dot 1 'names the machine' 'echo "from machine-of-the-test" > usr/share/doc/a'
host=build.machine-of-the-test.example.org expect build-host-short-before-the-dot 2 'too short or too common' ':'
host=ubuntu expect build-host-common 2 'too short or too common' ':'
expect writable-file 1 "'/usr/share/doc/a b' can be written by everybody" 'chmod 666 "usr/share/doc/a b"'
expect writable-folder 1 "'/home' can be written by everybody" 'chmod 777 home'
M=usr/lib/modules/7.0.0-1-generic
expect zfs-module 1 'zfs.ko.zst'"' is a kernel module of ZFS" "mkdir -p $M/ubuntu/dkms/zfs; echo m > $M/ubuntu/dkms/zfs/zfs.ko.zst"
expect spl-module 1 'spl.ko'"' is a kernel module of ZFS" "mkdir -p $M/updates; echo m > $M/updates/spl.ko"
expect mkosi-ssh 1 "SSH units of mkosi's own" 'mkdir -p usr/lib/systemd/system-preset; echo x > usr/lib/systemd/system-preset/80-mkosi-ssh.preset'
expect other-modules 0 'image-check: ok' "mkdir -p $M/kernel; echo m | tee $M/kernel/hfsplus.ko.zst > $M/kernel/line-display.ko.zst"
expect console-gone 1 'cove-console.service is not the file' 'rm etc/systemd/system/cove-console.service'
expect console-off 1 'cove-console.service is not a link' 'rm etc/systemd/system/sysinit.target.wants/cove-console.service'
expect console-shared 1 '10-cove-console.conf is not the file' 'rm "etc/systemd/system/serial-getty@ttyS0.service.d/10-cove-console.conf"'
expect sshd-changed 1 '/etc/ssh/sshd_config is not the file' 'echo "PasswordAuthentication yes" >> etc/ssh/sshd_config'
expect sshd-socket 1 'ssh.socket is not a link to /dev/null' 'rm etc/systemd/system/ssh.socket'
expect time-service-off 1 'systemd-timesyncd.service is not a link' 'rm etc/systemd/system/sysinit.target.wants/systemd-timesyncd.service'
expect time-asked-often 1 '50-cove-rarely.conf is not the file' 'echo PollIntervalMinSec=32 >> etc/systemd/timesyncd.conf.d/50-cove-rarely.conf'
expect second-time-service 1 'chrony.service is not a link to /dev/null' 'rm etc/systemd/system/chrony.service'
expect readahead-partitions 1 'readahead.rules is not the file' "sed -i 's/ENV{DEVTYPE}==\"disk\", //' etc/udev/rules.d/60-cove-virtio-readahead.rules"
expect version-dev 1 '/etc/cove/version is not the file' 'echo dev > etc/cove/version'
expect hosts-no-name 1 'no 127.0.1.1 line' 'echo 127.0.0.1 localhost > etc/hosts'
expect apparmor-not-compiled 1 'does not hold the profiles' 'rm var/cache/apparmor/x.0/ping'
expect apparmor-other-kernel 1 'does not hold the profiles' 'echo x >> var/cache/apparmor/x.0/.features'
expect no-shadow 2 'missing' 'rm etc/shadow'
expect broken-disk 2 'ERROR' ':'

# The kernel against the archive's lists.
mkdir "$T/lists"
archive=(--snapshot-host snapshot.ubuntu.com --kernel-package linux-image-virtual)
printf 'Package: linux-image-virtual\nArchitecture: amd64\nVersion: %s\n\n' 7.0.0-14.14 7.0.0-56.56 > "$T/lists/snapshot.ubuntu.com_ubuntu_20260101T000000Z_x_Packages"
status() { printf '%s\n' "mkdir -p var/lib/dpkg; printf 'Package: linux-image-virtual\nStatus: install ok installed\nVersion: $1\n\n' > var/lib/dpkg/status"; }
box=("${archive[@]}" --lists "$T/lists" --snapshot 20260101T000000Z)
expect kernel-newest 0 'image-check: ok' "$(status 7.0.0-56.56)"
expect kernel-older 1 'the kernel is 7.0.0-48.48, and the archive has 7.0.0-56.56' "$(status 7.0.0-48.48)"
box=("${archive[@]}" --lists "$T/lists" --snapshot 20270101T000000Z)
expect kernel-other-lists 2 'not in the lists' "$(status 7.0.0-56.56)"

# The notices of a folder, the source offer, the resolvers, no .ssh.
L="$T/legal"; mkdir "$L"; for f in NOTICE LICENSE THIRD-PARTY-NOTICES; do echo "the $f" > "$L/$f"; done
D=usr/share/doc/cove-box
filled="mkdir $D; cp $L/* $D/; echo s | tee $D/SOURCES > $D/packages.tsv"
# One tool with a licence text, one package with a copyright file and one that links to its folder.
printf 'owner:x/tool\tLICENSE\t%s\thttps://example.com/LICENSE\n' "$(echo the tool | sha256sum | cut -d' ' -f1)" > "$T/licences.tsv"
echo libraries > "$T/libraries.txt.xz"
filled+="; mkdir -p usr/share/doc/cove-tools/tool usr/share/doc/one var/lib/dpkg; echo the tool > usr/share/doc/cove-tools/tool/LICENSE; cp $T/libraries.txt.xz usr/share/doc/cove-tools/; echo c > usr/share/doc/one/copyright; ln -s one usr/share/doc/two"
filled+="; for p in one two; do printf 'Package: %s\nStatus: install ok installed\n\n' \$p; done > var/lib/dpkg/status"
box=(--notices "$L" --licences "$T/licences.tsv")
expect box-clean 0 'image-check: ok' "$filled"
expect box-key 1 'authorized-keys file' "$filled; mkdir root/.ssh; echo k > root/.ssh/authorized_keys"
expect box-empty-ssh 1 "'/root/.ssh' is there" "$filled; mkdir root/.ssh"
expect box-other-notice 1 'NOTICE is not the given file' "$filled; echo x >> $D/NOTICE"
expect box-no-third-party 1 'THIRD-PARTY-NOTICES is not the given file' "$filled; rm $D/THIRD-PARTY-NOTICES"
expect box-no-tool-licence 1 'tool/LICENSE is not the pinned licence text' "$filled; rm usr/share/doc/cove-tools/tool/LICENSE"
expect box-other-tool-licence 1 'tool/LICENSE is not the pinned licence text' "$filled; echo x >> usr/share/doc/cove-tools/tool/LICENSE"
expect box-no-libraries 1 'libraries.txt.xz is not the pinned file' "$filled; rm usr/share/doc/cove-tools/libraries.txt.xz"
expect box-other-libraries 1 'libraries.txt.xz is not the pinned file' "$filled; echo x >> usr/share/doc/cove-tools/libraries.txt.xz"
echo of arm64 > "$T/libraries-arm64.txt.xz"
box+=(--libraries "$T/libraries-arm64.txt.xz")
expect box-given-libraries 0 'image-check: ok' "$filled; cp $T/libraries-arm64.txt.xz usr/share/doc/cove-tools/libraries.txt.xz"
expect box-not-the-given-libraries 1 'libraries.txt.xz is not the pinned file' "$filled"
box=(--notices "$L" --licences "$T/licences.tsv")
expect box-no-copyright 1 'the package one has no copyright file' "$filled; rm usr/share/doc/one/copyright"
expect box-no-doc-link 1 'the package two has no copyright file' "$filled; rm usr/share/doc/two"
expect box-no-offer 1 'SOURCES is missing or empty' "$filled; : > $D/SOURCES"
expect box-resolver 1 '/etc/resolv.conf' "$filled; echo nameserver 192.0.2.1 > etc/resolv.conf"
expect box-no-resolver 1 '/etc/resolv.conf' "$filled; : > etc/resolv.conf"
expect box-no-container-file 1 '00-cove-hardening.conf' "$filled; rm etc/ssh/sshd_config.d/00-cove-hardening.conf"

[[ "$bad" == 0 ]] && echo "test-image-check: PASS"
exit "$bad"
