#!/bin/bash
# Every agent in the image says its pinned version, to root and to an ordinary user, and none of the others is here.
set -euo pipefail
user=agents-check; useradd --create-home "$user"; trap 'pkill -KILL -u "$user" || true; userdel -r "$user" 2>/dev/null' EXIT
for name in codex gemini goose pi agent-browser agent-desktop claude; do
    version="$(sed -n "s/^$name //p" /usr/share/doc/cove-agents/versions.txt)"
    [[ "$version" =~ ^[0-9]+(\.[0-9]+)+$ ]] || { echo "versions.txt says no version of $name" >&2; exit 1; }
    for who in root "$user"; do
        out="$(cd / && timeout 120 runuser -u "$who" -- env -i HOME="$(getent passwd "$who" | cut -d: -f6)" PATH=/usr/local/bin:/usr/bin:/bin "$name" --version 2>&1 < /dev/null)" || { echo "$name as $who: $out" >&2; exit 1; }
        grep -qwF "$version" <<< "$out" || { echo "$name as $who says $out, not $version" >&2; exit 1; }
    done
    echo "$name $version"
done
# What a tool prints goes to the check first: a pipe could hide that the tool failed.
for name in agent-browser agent-desktop; do
    help="$(cd / && timeout 60 runuser -u "$user" -- env -i HOME="$(getent passwd "$user" | cut -d: -f6)" PATH=/usr/local/bin:/usr/bin:/bin "$name" --help < /dev/null 2>&1)" \
        || { echo "$name --help: $help" >&2; exit 1; }
    bash "$(dirname "$0")/valopts-check.sh" "$name" /usr/local/libexec/cove/desktop-step-in <<< "$help"
done
for name in claude junie crush opencode chromium chromium-headless-shell firefox; do
    [[ "$(readlink -e "/usr/local/bin/$name")" = /usr/local/libexec/cove/first-call/first-call ]] || { echo "$name is not the first-call command" >&2; exit 1; }
done
found="$(find / -xdev \( -path /proc -o -path /sys -o -path /run \) -prune -o -type f \( -name claude -o -name crush -o -name opencode -o -name chrome -o -name chrome-headless-shell -o -name 'junie*' -o -name firefox -o -name firefox-bin \) ! -path '*/doc/*' ! -path '/opt/cove/first-call/claude/*' \( -perm /111 -o -size +5M \) -print)"
[[ -z "$found" && "$(ls -A /opt/cove/first-call)" = claude ]] || { echo "in the image, and must not be: $found $(ls -A /opt/cove/first-call)" >&2; exit 1; }
# Claude Code is the unchanged file that Anthropic published.
(. /usr/local/libexec/cove/first-call/pins/claude.env; echo "$SHA256  /opt/cove/first-call/claude/$VERSION/claude" | sha256sum -c --quiet -) || exit 1
[[ "$(systemctl is-enabled cove-first-call.service)" = disabled ]] || { echo "the service is switched on" >&2; exit 1; }
echo "of the first-call programs only Claude Code is here"
