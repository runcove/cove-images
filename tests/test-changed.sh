#!/bin/bash
# .github/changed.sh on a made-up repository with two images, a and b, and a made-up registry.
set -euo pipefail
script="$(cd "$(dirname "$0")/.." && pwd)/.github/changed.sh"
T="$(mktemp -d)"; trap 'rm -rf "$T"' EXIT
bad=0 A='["a"]' B='["b"]' BOTH='["a","b"]' NONE='[]'
export GIT_CONFIG_GLOBAL=/dev/null GIT_CONFIG_SYSTEM=/dev/null
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@example.com GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@example.com
git init -q -b main "$T/r"; cd "$T/r"
mkdir -p .github/workflows a b shared/night licences/a licences/b tests
cp "$script" .github/
for f in a/image.env b/image.env b/conf shared/build.sh README.md LICENSE licences/{a,b}/{packages,built-in-sources}.tsv licences/list.py \
    tests/{boot-test,other}.sh .github/workflows/{build,publish}.yml .grype.yaml; do echo "$f" > "$f"; done
printf '# image\tlabel\treason\n' > shared/night/taken-back.tsv
commit() { git add -A; git commit -qm x; }
commit; start="$(git rev-parse HEAD)"
want() { # <what> <expected> <changed.sh's arguments>...
    local what="$1" expected="$2" got; shift 2
    got="$(.github/changed.sh "$@" 2> "$T/err")" || got="exit $?"
    if [[ "$got" == "$expected" ]]; then echo "ok: $what"; else echo "FAIL: $what: $got, expected $expected"; cat "$T/err"; bad=1; fi
}
change() { # <expected> <file>...: from the start, change these files
    git reset -q --hard "$start"
    local f; for f in "${@:2}"; do mkdir -p "$(dirname "$f")"; echo new >> "$f"; done
    commit; want "${*:2}" "$1" "$start"
}
change "$A" a/image.env
change "$B" b/conf
change "$BOTH" a/new b/new
change "$BOTH" shared/build.sh
change "$BOTH" .grype.yaml
change "$BOTH" .github/workflows/build.yml
change "$BOTH" licences/list.py
change "$BOTH" tests/boot-test.sh
change "$BOTH" a-new-file
change "$BOTH" a-new-folder/file
change "$BOTH" "shared/with a space, and"$'\n'"a line"
change "$A" licences/a/built-in-sources.tsv
change "$NONE" README.md LICENSE licences/a/packages.tsv tests/other.sh .github/workflows/publish.yml
git reset -q --hard "$start"; echo "# new" >> .github/changed.sh; commit; want ".github/changed.sh" "$NONE" "$start"
change "$A" README.md a/image.env
change '["a","b","c"]' c/image.env shared/build.sh
change '["c"]' c/image.env
# A large image, here d, is listed only with --large, and each kind has shared files of its own.
git reset -q --hard "$start"; mkdir d; echo BASE=a > d/image.env; commit; start="$(git rev-parse HEAD)"
change_large() { # <expected> <expected with --large> <file>
    change "$1" "$3"; want "$3, large" "$2" --large "$start"
}
change_large "$NONE" '["d"]' d/image.env
change_large "$NONE" '["d"]' shared/large/layer.sh
change_large "$BOTH" "$NONE" shared/slim/pins/choices.env
change_large "$BOTH" "$NONE" shared/mkosi.conf
change_large "$BOTH" "$NONE" shared/build.sh
change_large "$NONE" '["d"]' .github/workflows/build-large.yml
change_large "$NONE" '["d"]' .github/large/ansible.txt
change_large "$BOTH" "$NONE" .github/workflows/build.yml
change_large "$BOTH" '["d"]' shared/seal/seal.sh
change_large "$BOTH" '["d"]' tests/boot-test.sh
change_large "$A" "$NONE" a/conf
change_large "$NONE" "$NONE" README.md
# Without the digest of its base it can't be built, so it holds up none of the others.
printf 'BASE=a\nBASE_DIGEST=\n' > d/image.env; commit; want "d waits for its base" "$NONE" --large "$start"
printf 'BASE=a\nBASE_DIGEST=sha256:1\n' > d/image.env; commit; want "d's base is there" '["d"]' --large "$start"
git reset -q --hard "$start"; git mv b/conf a/conf; commit; want "a file moves from b to a" "$BOTH" "$start"
git reset -q --hard "$start"; git rm -qr b; commit; want "an image goes" "$NONE" "$start"
git reset -q --hard "$start"
want "nothing changed" "$NONE" HEAD
want "no such commit" "exit 1" 0123456789012345678901234567890123456789
want "no argument" "exit 1"

# The registry: a's newest image is from $new, though an older label comes last in the list.
mkdir "$T/bin"
cat > "$T/bin/curl" <<'C'
#!/bin/bash
url="${*: -1}"
case "$url" in
    *scope=repository:own/cove-a:pull) echo '{"token": "t"}' ;;
    *own/cove-a/tags/list*)
        while [ $# -gt 1 ]; do [ "$1" != -D ] || headers="$2"; shift; done
        # A list in two parts, as the registry gives a long one: the newest label is in the second.
        case "$url" in
            *last=*) echo '{"tags": ["2026-02-01.10"]}'; : > "$headers" ;;
            *) echo "$TAGS"; printf 'HTTP/2 200\r\n%s\r\n' "${LINK:-x: y}" > "$headers" ;;
        esac ;;
    *own/cove-a/manifests/2026-02-01.10) echo "{\"annotations\": {\"org.opencontainers.image.revision\": \"$NEW\"}}" ;;
    *own/cove-a/manifests/2026-02-01.9) echo "{\"annotations\": {\"org.opencontainers.image.revision\": \"$OLDER\"}}" ;;
    *) echo "curl: 403 $url" >&2; exit 22 ;;
esac
C
chmod +x "$T/bin/curl"; export PATH="$T/bin:$PATH"
export NEW="$start" TAGS='{"tags": ["2026-02-01.10", "2026-02-01.9", "2026-02-01", "sha256-ff", "latest", "2026-01-31"]}'
want "a is published and the same, b isn't there" "$B" --published Own
echo new >> a/image.env; commit; echo new >> README.md; commit
want "a changed before the last push" "$BOTH" --published own
NEW="$(git rev-parse HEAD)" TAGS='{"tags": ["2026-01-31"]}' LINK='link: </v2/own/cove-a/tags/list?last=x&n=1000>; rel="next"' want "the newest label is on the next page" "$B" --published own
printf 'a\t2026-02-01.10\twhy\nb\t2026-02-01.9\twhy\n' >> shared/night/taken-back.tsv
NEW="$(git rev-parse HEAD)" OLDER="$start" want "a's newest image was taken back: the one before counts" "$BOTH" --published own
git checkout -q shared/night/taken-back.tsv
NEW="$(git rev-parse HEAD)" want "a is published again" "$B" --published own
TAGS='{"tags": ["sha256-ff"]}' want "a has no date label" "$BOTH" --published own
TAGS='no JSON' want "the list is not readable" "$BOTH" --published own
NEW=main want "a's commit is no commit" "$BOTH" --published own
NEW=0123456789012345678901234567890123456789 want "a's commit is not here" "$BOTH" --published own
elsewhere="$(git commit-tree -m x "HEAD^{tree}")"
NEW="$elsewhere" want "a's commit is not in main's history" "$BOTH" --published own
[[ "$bad" = 0 ]] && echo "test-changed: PASS" || { echo "test-changed: FAIL"; exit 1; }
