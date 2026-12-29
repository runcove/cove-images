#!/bin/bash
# Every agent in the image says its pinned version, to root and to an ordinary user, and none of the others is here.
set -euo pipefail
user=agents-check; useradd --create-home "$user"; trap 'pkill -KILL -u "$user" || true; userdel -r "$user" 2>/dev/null' EXIT
while read -r name version; do
    for who in root "$user"; do
        out="$(cd / && timeout 120 runuser -u "$who" -- env -i HOME="$(getent passwd "$who" | cut -d: -f6)" PATH=/usr/local/bin:/usr/bin:/bin "$name" --version 2>&1 < /dev/null)" || { echo "$name as $who: $out" >&2; exit 1; }
        grep -qwF "$version" <<< "$out" || { echo "$name as $who says $out, not $version" >&2; exit 1; }
    done
    echo "$name $version"
done <<'V'
codex 0.180.0
gemini 0.74.1
goose 1.61.1
aider 0.86.2
pi 1.12.0
agent-browser 0.41.1
agent-desktop 1.2.0
V
for name in claude junie crush opencode chromium chromium-headless-shell firefox; do
    [[ "$(readlink -e "/usr/local/bin/$name")" = /usr/local/libexec/cove/first-call/first-call ]] || { echo "$name is not the first-call command" >&2; exit 1; }
done
found="$(find / -xdev \( -path /proc -o -path /sys -o -path /run \) -prune -o -type f \( -name claude -o -name crush -o -name opencode -o -name chrome -o -name chrome-headless-shell -o -name 'junie*' -o -name firefox -o -name firefox-bin \) ! -path '*/doc/*' \( -perm /111 -o -size +5M \) -print)"
[[ -z "$found" && ! -e /opt/cove/first-call ]] || { echo "in the image, and must not be: $found" >&2; exit 1; }
[[ "$(systemctl is-enabled cove-first-call.service)" = disabled ]] || { echo "the service is switched on" >&2; exit 1; }
echo "none of the first-call programs is here"
