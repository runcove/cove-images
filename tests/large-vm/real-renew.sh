#!/bin/bash
# first-call --renew claude, from Anthropic itself. The image's version may still be the newest one, so its copy is
# made to look like an old version first.
set -euo pipefail
# shellcheck source=tests/large-vm/real.sh
. /run/vm-checks/real.sh
top=$SHARED/claude pin=$F/pins/claude.env old=2.0.0 err=/run/renew-err
# shellcheck source=/dev/null
image="$(. "$pin"; echo "$VERSION")"
cp -p "$pin" /run/claude.env; trap 'cp -p /run/claude.env "$pin"' EXIT
mv "$top/$image" "$top/$old"; sed -i "s/ VERSION=$image / VERSION=$old /" "$pin"
useradd -m renewer
if as renewer first-call --renew claude 2> "$err"; then fail "a user renewed root's copy"; fi
[[ -x "$top/$old/claude" && ! -e /home/renewer/$USERS/claude ]] || fail "a user changed something"
begin=$SECONDS; as root first-call --renew claude 2> "$err" || { cat "$err"; fail "root can't renew it"; }
new="$(find "$top" -mindepth 1 -maxdepth 1 -type d -printf '%f\n')"
[[ "$new" =~ ^[0-9.]+$ && "$new" != "$old" ]] || { cat "$err"; fail "after renewing, $top has: $new"; }
[[ -z "$(find "$top" \( ! -user root -o -perm /022 \) ! -type l)" ]] || fail "somebody else can change it"
for who in renewer root; do
    [[ "$(as "$who" claude --version)" = "$new "* ]] || fail "$who does not get $new"
done
echo "Claude Code: $new fetched in $((SECONDS - begin)) s; the image has $image"
