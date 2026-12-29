#!/bin/bash
# An ordinary user runs a container without root, also where AppArmor limits user namespaces (Ubuntu does; that
# the limit is on there is a check of its own, so that this doesn't pass because nothing was limited).
set -euo pipefail
. /etc/os-release
limit="$(sysctl -n kernel.apparmor_restrict_unprivileged_userns 2>/dev/null || echo none)"
echo "$ID, limit: $limit"
[[ "$ID" != ubuntu || "$limit" = 1 ]] || { echo "Ubuntu's limit is not on"; exit 1; }
id rootless-test > /dev/null 2>&1 || useradd -m rootless-test
loginctl enable-linger rootless-test
for _ in {1..50}; do [[ ! -S "/run/user/$(id -u rootless-test)/bus" ]] || break; sleep 0.2; done
as() { setpriv --reuid rootless-test --regid rootless-test --init-groups env -i HOME=/home/rootless-test PATH=/usr/bin:/bin XDG_RUNTIME_DIR="/run/user/$(id -u rootless-test)" "$@"; }
# The limit is real: a program without a profile of its own can't mount in its namespace.
if [[ "$limit" = 1 ]] && as unshare -Urm mount -t tmpfs none /mnt 2> /dev/null; then echo "the limit limits nothing"; exit 1; fi
# A container of this machine's own shell: there is no network here.
mapfile -t libs < <(ldd /bin/sh | grep -o '/[^ ]*' | sed 's#^/##')
tar -chf /tmp/rootless.tar -C / bin/sh "${libs[@]}"
chmod 0644 /tmp/rootless.tar
as podman import -q /tmp/rootless.tar rootless-test > /dev/null
[[ "$(as podman run --rm --network none rootless-test /bin/sh -c 'read -r a b c < /proc/self/uid_map; echo "$a $c"')" = "0 1" ]]
