#!/bin/bash
# The start test leaves a check out only when the published image below a loaded one lacks the thing itself. In a small image, and
# on a base that has the thing, it is asked for, and an image without it is red.
set -euo pipefail
cd "$(dirname "$0")/.."
T="$(mktemp -d)" && [[ -d "$T" ]] || exit 1
export T
trap 'rm -rf "$T"' EXIT
fails=0
is() { # <what> <expected> <actual>
    if [[ "$2" == "$3" ]]; then echo "ok: $1"; else echo "FAIL: $1: '$3', expected '$2'"; fails=1; fi
}
NAMES="few-programs is-sandbox packagekit-quiet" digest="sha256:$(printf '%064d' 7)"
mkdir -p "$T/now/etc/cove" "$T/now/etc/profile.d" "$T/now/etc/apt/apt.conf.d" "$T/none"
echo 2027-01-01 > "$T/now/etc/cove/version"
sed -n "/^cat > \/etc\/environment <<'ENV'$/,/^ENV$/p" shared/mkosi.postinst.chroot | sed '1d;$d' > "$T/now/etc/environment"
cp shared/mkosi.extra/etc/profile.d/*.sh "$T/now/etc/profile.d/"
for name in $NAMES; do cp -r "$T/now" "$T/$name"; done
rm "$T/few-programs/etc/profile.d/09-cove-few-programs.sh"
sed -i '/^IS_SANDBOX=1$/d' "$T/is-sandbox/etc/environment"
touch "$T/packagekit-quiet/etc/apt/apt.conf.d/20packagekit"
ask() { tests/base-lacks.sh "$T/$1" deb-loaded deb-slim "$digest" 2> "$T/said" || echo failed; }
is "a folder that is no image" failed "$(ask none)"
is "no digest" failed "$(tests/base-lacks.sh "$T/now" deb-loaded deb-slim latest 2>/dev/null || echo failed)"

# The start test's own lines, each in an image that does not have the thing. In the place of the programs that they ask: env, which
# starts ssh and strace, and apt-config.
cat > "$T/image" <<'I'
bad=0
env() { case "$*" in *strace*) for _ in $(seq 22); do echo 'execve("/usr/bin/x") = 0'; done > "$T/started" ;; *) ;; esac; }
apt-config() { echo 'DPkg::Post-Invoke:: "gdbus call --dest org.freedesktop.PackageKit";'; }
I
sed -n '/^want() {/,/^}/p; /^asked() {/,/^}/p' tests/boot-test.sh >> "$T/image"
for name in $NAMES; do
    is "$name: one line of the start test" 1 "$(grep -c "^ *asked $name && want " tests/boot-test.sh)"
    : > "$T/line"
    while IFS= read -r line; do echo "$line" >> "$T/line"; ! bash -n "$T/line" 2>/dev/null || [[ "$line" == *\\ ]] || break
    done < <(sed -n "/^ *asked $name && want /,\$p" tests/boot-test.sh)
    sed -i "s|/run/started|$T/started|g" "$T/line"
    start() { base_lacks="$1" bash -uc '. "$0"; . "$1"; echo "bad=$bad"' "$T/image" "$T/line" 2>&1; }
    what="$(sed -nE '1s/^ *asked [a-z-]+ && want "([^"]*)".*/\1/p' "$T/line")"

    lacks="$(ask now)"
    is "$name: a base of today's recipe has it" " 0" "$lacks $(wc -c < "$T/said")"
    is "$name: the base has it and the image doesn't: red" "FAIL bad=1" "$(start "$lacks" | sed -n 's/^check \(FAIL\): .*/\1/p; /^bad/p' | tr '\n' ' ' | sed 's/ $//')"
    lacks="$(ask "$name")"
    is "$name: the base lacks it, and nothing else" "$name" "$lacks"
    is "$name: a warning with the image, the check and the base" "::warning title=left out::deb-loaded: the start test leaves out \"$what\", because its base deb-slim 2027-01-01 ($digest) doesn't have that yet" "$(cat "$T/said")"
    is "$name: then it is left out" "check left out: $name, which the published image below this one doesn't have yet bad=0" "$(start "$lacks" | tr '\n' ' ' | sed 's/ $//')"
    is "$name: where others lack, it is asked" bad=1 "$(start "${NAMES/$name/not-$name}" | tail -n 1)"
done

# These three by name. Another check gets out neither by being written so here nor by a name from outside.
is "the names in base-lacks.sh" "$NAMES" "$(grep -oE '\|\| lacks [a-z-]+' tests/base-lacks.sh | cut -d' ' -f3 | sort | tr '\n' ' ' | sed 's/ $//')"
is "the names in the start test" "$NAMES" "$(grep -oE '\basked [a-z-]+ ' tests/boot-test.sh | cut -d' ' -f2 | sort | tr '\n' ' ' | sed 's/ $//')"
is "another name" "no check can be left out by the name 'swap'" "$(COVE_VERSION=1 BASE_LACKS="is-sandbox swap" tests/boot-test.sh "$T" 2>&1 || true)"
# A small image's start test is never told of a base.
is "only the loaded images' workflow says what lacks" ".github/workflows/build-large.yml" "$(grep -rlE 'BASE_LACKS|base-lacks\.sh' .github | grep -v '^.github/workflows/build.yml$' | tr '\n' ' ' | sed 's/ $//')"
is "the small images' workflow only has this test" "tests/test-base-lacks.sh" "$(grep -E 'BASE_LACKS|base-lacks' .github/workflows/build.yml | tr -d ' ')"
exit "$fails"
