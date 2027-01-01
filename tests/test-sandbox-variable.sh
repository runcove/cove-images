#!/bin/bash
# IS_SANDBOX=1 stands in /etc/environment, and a login shell follows that file: with the line it has the variable, without it
# has not. So one line switches it off. tests/boot-test.sh asks a command over SSH, in the finished image.
set -euo pipefail
cd "$(dirname "$0")/.."
T="$(mktemp -d)" && [[ -d "$T" ]] || exit 1
trap 'rm -rf "$T"' EXIT
fails=0
is() { # <what> <expected> <actual>
    if [[ "$2" == "$3" ]]; then echo "ok: $1"; else echo "FAIL: $1: '$3', expected '$2'"; fails=1; fi
}
# The file as the recipe writes it.
sed -n "/^cat > \/etc\/environment <<'ENV'$/,/^ENV$/p" shared/mkosi.postinst.chroot | sed '1d;$d' > "$T/as-built"
is "the recipe writes the line once" 1 "$(grep -cx 'IS_SANDBOX=1' "$T/as-built")"
is "nothing else there names it" 1 "$(grep -c IS_SANDBOX "$T/as-built")"
is "nothing else in the image sets it" shared/mkosi.extra/etc/profile.d/06-cove-claude-env.sh \
    "$(grep -rlE '^[^#]*(export|Environment=|SetEnv).*IS_SANDBOX=' shared | sort | tr '\n' ' ' | sed 's/ $//')"

sed "s|/etc/environment|$T/environment|g" shared/mkosi.extra/etc/profile.d/06-cove-claude-env.sh > "$T/login.sh"
login() { # <shell> [VARIABLE=value]: what a program sees that is started after the login file, and what the file leaves behind
    local shell="$1"; shift
    # shellcheck disable=SC2016
    env -i PATH="$PATH" "$@" "$shell" -euc '. "$0"; env | grep ^IS_SANDBOX= || echo none; echo "${cove_line-}"' "$T/login.sh" 2>&1 < /dev/null | tr '\n' ' '
}
for shell in bash sh dash zsh; do
    command -v "$shell" > /dev/null || { echo "not here: $shell"; continue; }
    cp "$T/as-built" "$T/environment"
    is "$shell: with the line" "IS_SANDBOX=1  " "$(login "$shell")"
    grep -vx 'IS_SANDBOX=1' "$T/as-built" > "$T/environment"
    is "$shell: the line is taken out" "none  " "$(login "$shell")"
    { cat "$T/environment"; echo '#IS_SANDBOX=1'; } > "$T/new"; mv "$T/new" "$T/environment"
    is "$shell: the line is a comment" "none  " "$(login "$shell")"
    cp "$T/as-built" "$T/environment"
    is "$shell: what the caller said stays" "IS_SANDBOX=0  " "$(login "$shell" IS_SANDBOX=0)"
    rm "$T/environment"
    is "$shell: no such file" "none  " "$(login "$shell")"
done
exit "$fails"
