#!/bin/bash
# Each first-call program comes from its maker: for an ordinary user into his home (a browser under AppArmor's limit
# into the shared place), then for root into the shared place.
set -euo pipefail
# shellcheck source=tests/large-vm/real.sh
. /run/vm-checks/real.sh
useradd -m real; err=/run/real-err
for who in real root; do
    for name in "${names[@]}"; do
        begin=$SECONDS top=$SHARED/$name
        # shellcheck source=/dev/null
        [[ "$who" = root || ( "$limited" = 1 && -n "$(. "$F/pins/$name.env"; echo "${SANDBOX:-}")" ) ]] || top=/home/real/$USERS/$name
        [[ "$who" = root || ! -e "$top" ]] || fail "$top is there already"
        out="$(as "$who" "$name" --version 2> "$err")" || { cat "$err"; fail "$name as $who"; }
        dir="$(find "$top" -mindepth 1 -maxdepth 1 -type d -name '[0-9]*')"
        [[ -n "$dir" && "$dir" != *$'\n'* ]] || { cat "$err"; fail "$name as $who is not in $top"; }
        [[ -z "$(find "$SHARED/$name" \( ! -user root -o -perm /022 \) ! -type l 2> /dev/null)" ]] || fail "somebody else can change root's $name"
        echo "$name as $who: $(tail -1 <<< "$out" | cut -c1-100), $(du -sm "$dir" | cut -f1) MB in $dir, $((SECONDS - begin)) s"
    done
done
v="$(basename "$(find "$SHARED/firefox" -mindepth 1 -maxdepth 1 -type d)")"
# shellcheck source=/dev/null
lowest="$(. "$F/pins/firefox.env"; echo "$VERSION")"
[[ -n "$lowest" && "$(printf '%s\n' "$lowest" "$v" | sort -V | head -1)" = "$lowest" ]] || fail "Firefox $v is below $lowest"
