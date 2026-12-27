#!/bin/bash
# test-check-public.sh: check-public.sh refuses an internal name wherever a repository can hold one.
# The repositories are made here, and the private words are made up.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$(mktemp -d)" && [ -d "$T" ] || exit 1
trap 'rm -rf "$T"' EXIT
export HOME="$T" GIT_CONFIG_NOSYSTEM=1
bad=0
# In two parts, so that this file passes the check itself.
HOST=git.example.cor; HOST+=p
printf '%s\n' '# a comment' 'secretname' 'public-author: Secretname Smith <smith@example.com>' > "$T/words"

# expect <name> <exit code> <text the output must hold> <commands in the repository>
expect() {
    local d="$T/$1" rc=0 out
    git init -q -b main "$d"; cd "$d"
    git config user.name 'Secretname Smith'; git config user.email smith@example.com
    mkdir tests; cp "$HERE/check-public.sh" tests/; echo hello > file
    git add .; git commit -qm first
    eval "$4"
    out="$(tests/check-public.sh "$T/words" 2>&1)" || rc=$?
    if [[ "$rc" == "$2" && "$out" == *"$3"* ]]; then echo "ok    $1"; else echo "FAIL  $1: exit $rc, wanted $2 and '$3': $out"; bad=1; fi
}
commit='git commit -q --allow-empty -m second'
expect clean 0 'check-public: ok' ':'
expect author 1 'a private word' "$commit --author 'Secretname Jones <jones@example.com>'"
expect committer 1 'a private word' "GIT_COMMITTER_EMAIL=smith@secretname.example.com $commit"
expect author-host 1 'an internal host name' "$commit --author 'A <a@$HOST>'"
expect address-in-file 1 'an e-mail address' "echo 'a@${HOST%.*}.org' > file"
expect message 1 'a private word' 'git commit -q --allow-empty -m "for secretname"'
expect public-author-in-file 1 'a private word' 'echo "Secretname Smith <smith@example.com>" > file'
expect past-file 1 'a private word' 'echo secretname > file; git commit -qam second; echo hello > file; git commit -qam third'
expect other-branch 1 'a private word' "git switch -qc other; git commit -q --allow-empty -m 'for secretname'; git switch -q main"
expect branch-name 1 'a private word' 'git branch secretname'
expect tag-name 1 'a private word' 'git tag secretname'
expect tag-message 1 'a private word' 'git tag -a v1 -m "for secretname"'
expect tagger 1 'a private word' "GIT_COMMITTER_NAME='Secretname Jones' git tag -a v1 -m one"
expect tag-of-lost-commit 1 'a private word' "git switch -qc other; git commit -q --allow-empty -m 'for secretname'; git tag v1; git switch -q main; git branch -qD other"
expect clean-tag 0 'check-public: ok' 'git tag -a v1 -m one'
# The refused text itself is never printed: the log may be public.
place() { # <name> <the place the output must name> <commands>
    expect "$1" 1 "$2" "$3"
    if (cd "$T/$1" && tests/check-public.sh "$T/words" 2>&1 || true) | grep -qi secretname; then echo "FAIL  $1: the text is in the output"; bad=1; fi
}
place says-file 'file:1' 'echo secretname > file'
place says-commit ': file' 'echo secretname > file; git commit -qam second; echo hello > file; git commit -qam third'
place says-message ': message' 'git commit -q --allow-empty -m "for secretname"'
place says-author ': author' "$commit --author 'Secretname Jones <jones@example.com>'"
place says-branch 'the name of a branch or tag' 'git branch secretname'
place says-tag-message 'the message of a tag' 'git tag -a v1 -m "for secretname"'
place says-tagger 'the tagger of a tag' "GIT_COMMITTER_NAME='Secretname Jones' git tag -a v1 -m one"
[[ "$bad" == 0 ]] && echo "test-check-public: PASS"
exit "$bad"
