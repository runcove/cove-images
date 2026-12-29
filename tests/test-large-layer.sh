#!/bin/bash
# test-large-layer.sh <image folder> <base> <work>: small stages on a base image that
# shared/large/layer.sh must take or refuse. <work> may be a build's own folder: an unpacked base
# is reused. Needs podman, ansible-playbook and an ordinary user with subordinate ids.
set -euo pipefail
HERE="$(cd "$(dirname "$0")/../shared/large" && pwd)"
IMAGE="$1" BASE="$2" WORK="$3" fails=0
mkdir -p "$WORK"
T="$(mktemp -d "$WORK/test.XXXXXX")"
trap 'rm -rf "${T:?}"' EXIT
printf 'made-up-token-%s\n' "$RANDOM$RANDOM$RANDOM" > "$T/token"

try() { # <name> <ok | text the refusal must hold> <shell line>
    local name="$1" want="$2" rc=0
    mkdir "$T/$name"
    printf -- '- hosts: layer\n  gather_facts: false\n  tasks:\n    - ansible.builtin.wait_for_connection:\n    - ansible.builtin.shell: |\n        %s\n' "$3" > "$T/$name/play.yml"
    bash "$HERE/layer.sh" --image "$IMAGE" --base "$BASE" --work "$WORK" --out "$T/$name/out" \
        --secret "token=$T/token" --stage "$T/$name/play.yml" > "$T/$name/log" 2>&1 || rc=$?
    if [[ "$want" == ok && "$rc" -eq 0 && -f "$T/$name/out/golden.raw" ]] \
        || [[ "$want" != ok && "$rc" -ne 0 && ! -e "$T/$name/out" ]] && { [[ "$want" == ok ]] || grep -q -- "$want" "$T/$name/log"; }; then
        echo "ok: $name"
    else
        echo "FAIL: $name (rc=$rc, wanted: $want)"; tail -5 "$T/$name/log"; fails=$((fails + 1))
    fi
}
S=/run/layer-secrets/token
try uses-a-secret ok "test -s $S && sha256sum < $S > /dev/null && echo done > /etc/layer-test"
try secret-in-a-file "secrets: found in /etc/layer-test" "cp $S /etc/layer-test"
try secret-in-base64 "secrets: found in /opt/x" "(printf 'user:'; cat $S) | base64 -w0 > /opt/x"
try secret-in-a-link "secrets: found in /opt/l" "ln -s \"\$(cat $S)\" /opt/l"
try other-kernel "changed the kernel" "echo x > /boot/vmlinuz-9.9.9"
try other-module "changed the kernel" "mkdir -p /usr/lib/modules/9.9.9 && echo x > /usr/lib/modules/9.9.9/x.ko"
KEY="ssh-keygen -q -t ed25519 -N '' -f /tmp/k"
try foreign-key-is-taken-out ok "useradd -m eve && mkdir -p /home/eve/.ssh && $KEY && cp /tmp/k.pub /home/eve/.ssh/authorized_keys"
start="$(sfdisk -J "$BASE/golden.raw" | python3 -c 'import json, sys; print(next(p["start"] * 512 for p in json.load(sys.stdin)["partitiontable"]["partitions"] if p["node"].endswith("raw1")))')"
in_image() { debugfs -R "stat $1" "$T/foreign-key-is-taken-out/out/golden.raw?offset=$start" 2>/dev/null | grep -q '^Inode:'; }
if in_image /home/eve/.profile && ! in_image /home/eve/.ssh/authorized_keys; then echo "ok: the key isn't in the image"
else echo "FAIL: the foreign key is in the image, or the image can't be read"; fails=$((fails + 1)); fi
# sshd's enforced settings come before a file in sshd_config.d, so that one changes nothing; before them it would.
try keys-from-elsewhere-unused ok "$KEY && cp /tmp/k.pub /etc/ssh/more-keys && echo 'AuthorizedKeysFile /etc/ssh/more-keys' > /etc/ssh/sshd_config.d/00-more.conf"
try keys-from-elsewhere "sshd-enforce" "$KEY && cp /tmp/k.pub /etc/ssh/more-keys && sed -i '1i AuthorizedKeysFile /etc/ssh/more-keys' /etc/ssh/sshd_config"
try private-key "seal refuses an image that holds a per-VM key" "mkdir -p /root/.gnupg/private-keys-v1.d && echo x > /root/.gnupg/private-keys-v1.d/x.key"
try container-image "seal: refused: /var/lib/containers" "mkdir -p /var/lib/containers/storage/overlay/0123abc/diff"
exit "$((fails > 0))"
