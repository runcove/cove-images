#!/bin/sh
# seal.sh: the last changes inside the image, before its checks. Runs as root in the image.
#   - the source offer for the distribution's packages, and the list of them with exact versions;
#   - cloud-init off for good, its network configuration and its state gone;
#   - the data network card left to cove-agent;
#   - the build's leftovers gone: download caches, shell history, lock files, journals;
#   - no ~/.ssh anywhere: the image has no key of anybody;
#   - refused: a private key, or another file that must be different in every VM. Such a file
#     means a build step made it, and that step is the thing to change.
# FAMILY, SYSTEM and SOURCE_PAGE come from the image's image.env.
set -eu

# --- source offer -------------------------------------------------------------------------
# The image carries GPL software, the kernel among it. The offer names each package's source
# by its exact version. An image whose package list cannot be made is not sealed.
doc=/usr/share/doc/cove-box
mkdir -p "$doc"
printf 'binary-package\tversion\tsource-package\tsource-version\tarchitecture\n' > "$doc/packages.tsv"
# To a file first: a pipe's status is sort's, and dash has no pipefail.
if [ "${FAMILY:-debian}" = redhat ]; then
    rpm -qa --qf '%{NAME}\t%{VERSION}-%{RELEASE}\t%{SOURCERPM}\t%{ARCH}\n' | grep -v '^gpg-pubkey' \
        | sed -E 's/\t([^\t]+)-([^-\t]+-[^-\t]+)\.src\.rpm\t/\t\1\t\2\t/' > "$doc/packages.raw"
    # Each line has its five fields, and there are as many as rpm has packages.
    [ -s "$doc/packages.raw" ] && awk -F'\t' 'NF != 5 { exit 1 }' "$doc/packages.raw" \
        || { echo "seal: rpm's list is not complete, so the source offer can't be written" >&2; exit 1; }
else
dpkg-query -W -f='${binary:Package}\t${Version}\t${source:Package}\t${source:Version}\t${Architecture}\n' \
    > "$doc/packages.raw" || { echo "seal: dpkg-query failed, so the source offer can't be written" >&2; exit 1; }
fi
sort "$doc/packages.raw" >> "$doc/packages.tsv"
rm -f "$doc/packages.raw"
cat > "$doc/SOURCES" <<'EOF_SOURCES'
Source code for the distribution packages in this image

This image contains software from its distribution's package archive, including the
Linux kernel and GPL-licensed userland. /usr/share/doc/cove-box/packages.tsv lists every
installed package with its exact version and the source package and version it was built
from.

Written offer of source

For at least three years after the Cove project (runcove.dev) last distributes this image,
any third party may email source@runcove.dev to get the complete corresponding source
of the GPL- and LGPL-licensed packages listed in packages.tsv, in the exact versions
listed there, and of the GPL- and LGPL-licensed source built into these packages (their
Built-Using and Static-Built-Using fields in /var/lib/dpkg/status), on a medium
customarily used for software interchange, for no more than the cost of physically
performing the distribution.

The pointers below are a convenience; the offer above is the binding one.

The source of each is also available, for as long as the archive keeps it, from:

  @SOURCE_PAGE@   (@SYSTEM@)
  apt-get source <source-package>=<source-version>   (with deb-src enabled)

Software that did not come from the package archive (cove-agent, tools installed by
mise, and the like) is not covered by this file. /usr/share/doc/cove-tools and
/usr/share/doc/cove-box hold its licences.
EOF_SOURCES
sed -i -e "s|@SOURCE_PAGE@|${SOURCE_PAGE:?}|" -e "s|@SYSTEM@|${SYSTEM:?}|" "$doc/SOURCES"
if [ "${FAMILY:-debian}" = redhat ]; then
    sed -i -e 's|^  apt-get source .*|  dnf download --source <package>-<version>|' \
        -e 's|^listed there, and of the .*|listed there, on a medium|' -e '/^Built-Using and /d' "$doc/SOURCES"
fi

# --- cloud-init: off -----------------------------------------------------------------------
mkdir -p /etc/cloud/cloud.cfg.d
touch /etc/cloud/cloud-init.disabled
printf 'network: {config: disabled}\n' > /etc/cloud/cloud.cfg.d/99-disable-network-config.cfg
systemctl disable cloud-init-local.service cloud-init.service cloud-init-network.service \
    cloud-config.service cloud-final.service 2>/dev/null || true
cloud-init clean --logs 2>/dev/null || true

# --- the data network card belongs to cove-agent -------------------------------------------
if [ "${FAMILY:-debian}" = redhat ]; then
    rm -f /etc/NetworkManager/system-connections/*.nmconnection /etc/sysconfig/network-scripts/ifcfg-*
    printf '[main]\nno-auto-default=*\n\n[keyfile]\nunmanaged-devices=type:ethernet\n' > /etc/NetworkManager/conf.d/50-cove-ethernet.conf
    # /etc/resolv.conf is cove's, too.
    printf '[main]\ndns=none\nsystemd-resolved=false\n' > /etc/NetworkManager/conf.d/90-cove-no-dns.conf
fi
rm -f /etc/netplan/*.yaml
mkdir -p /etc/systemd/network
printf '[Match]\nName=en*\n\n[Link]\nUnmanaged=yes\n' > /etc/systemd/network/10-cove-unmanaged.network

# --- no key pair of a package --------------------------------------------------------------
# ssl-cert makes a TLS key when it is installed, so every VM would share it.
if [ -e /usr/sbin/make-ssl-cert ] || [ -e /etc/ssl/private/ssl-cert-snakeoil.key ]; then
    echo "seal: ssl-cert is installed; its key would be the same in every VM" >&2
    exit 1
fi

# --- the build's leftovers ------------------------------------------------------------------
for home in /root /etc/skel /home/*; do
    [ -d "$home" ] || continue
    rm -rf "$home/.cache/uv" "$home/.cache/mise" "$home/.cache/node-gyp" "$home/.npm"
    rm -f "$home/.bash_history" "$home/.zsh_history" "$home/.ash_history" \
        "$home/.local/share/atuin/history.db" "$home/.local/share/atuin/history.db-shm" \
        "$home/.local/share/atuin/history.db-wal"
done
# Packages for vim have it note their manuals when they are installed, without a home folder.
rm -f /.viminfo
# Every ~/.ssh: root's, new users', and that of each account and each folder under /home.
awk -F: '{ print ($6 == "" ? "/" : $6) }' /etc/passwd | while IFS= read -r home; do
    if [ -d "$home/.ssh" ]; then rm -rf "$home/.ssh"; fi
done
rm -rf /etc/skel/.ssh
for d in /home/* /home/.[!.]*; do
    if [ -d "$d/.ssh" ]; then rm -rf "$d/.ssh"; fi
done
find /root/.gnupg /etc/skel/.gnupg /home -type f \( -name '*.lock' -o -name '.#lk*' \) \
    -path '*/.gnupg/*' -delete 2>/dev/null || true
rm -f /root/.local/share/atuin/atuin-daemon.pid /root/.local/share/atuin/atuin-daemon.pid.startup.lock \
    /root/.local/share/atuin/atuin.sock /etc/skel/.local/share/atuin/atuin-daemon.pid \
    /etc/skel/.local/share/atuin/atuin.sock
rm -rf /var/log/journal/* 2>/dev/null || true


# --- nothing that must differ between VMs ---------------------------------------------------
# Checked: systemd's credential secret, and in every home atuin's key and session, SSH private
# keys (by name, or any file under ~/.ssh that holds one) and gpg private keys. What cannot be
# read or listed is refused too, so the check never passes without having looked.
NL='
'
per_vm_keys=
key_check_errors=
note_key() {
    if [ -e "$1" ] || [ -L "$1" ]; then
        case "$NL$per_vm_keys" in *"$NL$1$NL"*) ;; *) per_vm_keys="$per_vm_keys$1$NL" ;; esac
    fi
}
key_check_error() { key_check_errors="$key_check_errors$1$NL"; }
homes=
add_home() { # <path>: once, without a trailing slash
    h=$1
    # The list is one home per line, so a home whose name holds a newline would be read back
    # as two paths that do not exist and skipped: it is a check error, never added.
    case $h in
        *"$NL"*)
            key_check_error "a home whose path holds a newline ($(printf '%s' "$h" | tr '\n' '?')) was not checked"
            return 0
            ;;
    esac
    while [ "${h%/}" != "$h" ] && [ "$h" != / ]; do h=${h%/}; done
    [ -n "$h" ] || return 0
    case "$NL$homes" in *"$NL$h$NL"*) ;; *) homes="$homes$h$NL" ;; esac
}
note_key /var/lib/systemd/credential.secret
add_home /root
add_home /etc/skel
for d in /home/* "/home"/.*; do
    case ${d##*/} in . | ..) continue ;; esac
    if [ -d "$d" ]; then add_home "$d"; fi
done
if [ -f /etc/passwd ] && [ -r /etc/passwd ]; then
    pw_status=0
    { while IFS=: read -r pw_name _ _ _ _ pw_home _ || [ -n "$pw_name" ]; do
        add_home "$pw_home"
        pw_name=
    done; } < /etc/passwd || pw_status=$?
    [ "$pw_status" -eq 0 ] || key_check_error "/etc/passwd could not be read (status $pw_status), so its homes were not checked"
else
    key_check_error "/etc/passwd is missing or unreadable, so its homes were not checked"
fi
homes_checked=0
while IFS= read -r home; do
    [ -n "$home" ] && [ -d "$home" ] || continue
    homes_checked=$((homes_checked + 1))
    for f in "$home/.local/share/atuin/key" "$home/.local/share/atuin/session" \
        "$home/.gnupg/secring.gpg" "$home"/.ssh/id_* "$home"/.gnupg/private-keys-v1.d/*; do
        case $f in *.pub) continue ;; esac
        note_key "$f"
    done
    if [ ! -d "$home/.ssh" ]; then
        # Absent is clean. Anything else that is not a directory (a regular file, a link to
        # nothing or to a file) can't be looked into, so it is a check error, never skipped.
        if [ -e "$home/.ssh" ] || [ -L "$home/.ssh" ]; then
            key_check_error "$home/.ssh is not a directory or a link to one, so it was not checked"
        fi
        continue
    fi
    # The listing below is read back one name per line, so a file or directory under ~/.ssh whose
    # own name holds a newline would be read back as other paths: it is a check error, and the
    # listing is not trusted. A find that fails here is a check error too.
    nl_names=$(find -H "$home/.ssh" -name "*$NL*" -print) || {
        key_check_error "$home/.ssh could not be searched for names holding a newline, so its files were not checked"
        continue
    }
    if [ -n "$nl_names" ]; then
        key_check_error "a name under $home/.ssh holds a newline, so its files were not checked"
        continue
    fi
    ssh_files=$(find -H "$home/.ssh" ! -type d -print) || {
        key_check_error "$home/.ssh could not be listed, so its files were not checked"
        continue
    }
    while IFS= read -r f; do
        [ -n "$f" ] || continue
        # Only a regular file, or a link to one, is read: grep on a FIFO or a device (a link
        # to /dev/zero) would block or never end, so anything else is a check error.
        if [ ! -f "$f" ]; then
            key_check_error "$f is not a regular file or a link to one, so it was not checked"
            continue
        fi
        grep_status=0
        grep -qF -e 'PuTTY-User-Key-File-' -e 'PRIVATE KEY' "$f" || grep_status=$?
        case $grep_status in
            0) note_key "$f" ;;
            1) ;;
            *) key_check_error "$f could not be read (grep status $grep_status), so it may hold a private key" ;;
        esac
    done <<EOF
$ssh_files
EOF
done <<EOF
$homes
EOF
echo "seal: checked $homes_checked homes for per-VM key files" >&2
if [ -n "$per_vm_keys$key_check_errors" ]; then
    while IFS= read -r f; do
        [ -z "$f" ] || echo "seal: $f is in the image; every VM made from it would hold the same key" >&2
    done <<EOF
$per_vm_keys
EOF
    while IFS= read -r e; do
        [ -z "$e" ] || echo "seal: $e" >&2
    done <<EOF
$key_check_errors
EOF
    if [ -n "$per_vm_keys" ]; then
        echo "seal: the seal refuses an image that holds a per-VM key file; remove it where the build makes it" >&2
    fi
    if [ -n "$key_check_errors" ]; then
        echo "seal: the seal fails when the per-VM key check can't read what it must look at" >&2
    fi
    exit 1
fi
