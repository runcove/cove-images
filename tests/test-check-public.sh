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
# The released files of the guest agent are skipped, in the past too, but only with their checksums and nothing beside them.
# shellcheck disable=SC2329  # the cases below call it through eval
agent() {
    local A=cove-agent-x86_64-unknown-linux-musl f
    mkdir -p cove-agent shared
    for f in LICENSE NOTICE THIRD-PARTY-NOTICES "$A"; do echo "secretname $f" > "cove-agent/$f"; done
    for f in LICENSE NOTICE THIRD-PARTY-NOTICES "$A"; do
        case "$f" in THIRD*) echo -n THIRD_PARTY_NOTICES ;; cove*) echo -n AGENT ;; *) echo -n "$f" ;; esac
        echo "_SHA256=$(sha256sum "cove-agent/$f" | cut -d' ' -f1)"
    done > shared/agent.env
    git add .; git commit -qm agent
}
expect agent 0 'check-public: ok' agent
expect agent-changed 1 'cove-agent/NOTICE' 'agent; echo x >> cove-agent/NOTICE'
expect agent-and-more 1 'a private word' 'agent; echo secretname > cove-agent/more'
expect agent-and-ignored 1 'a private word' 'agent; echo cove-agent/more > .gitignore; echo x > cove-agent/more'
expect agent-one-missing 1 'a private word' 'agent; rm cove-agent/LICENSE; git commit -qam less'
expect agent-and-past-file 1 'cove-agent/more' 'agent; echo secretname > cove-agent/more; git add .; git commit -qm more; git rm -q cove-agent/more; git commit -qm less'
expect agent-elsewhere 1 'a private word' 'agent; mkdir other; cp cove-agent/NOTICE other/'
# The program for arm64, which only another branch has: by its checksum alone.
# shellcheck disable=SC2329  # the cases below call it through eval
arm64() { # <what the file holds in the other branch> <what the checksum is of>
    sed -i "s/ arm64_sha256=.*/ arm64_sha256=$(sha256sum <<< "$2" | cut -d' ' -f1)/" tests/check-public.sh; agent
    git switch -qc arm64; echo "$1" > cove-agent/cove-agent-aarch64-unknown-linux-musl; git add .; git commit -qm arm64; git switch -q main
}
expect agent-arm64-elsewhere 0 'check-public: ok' 'arm64 "secretname arm64" "secretname arm64"'
expect agent-arm64-changed 1 'cove-agent-aarch64' 'arm64 "secretname arm64" other'
expect agent-in-a-message 1 'message' 'agent; git commit -q --allow-empty -m "for secretname"'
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
