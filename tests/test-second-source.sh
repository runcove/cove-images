#!/usr/bin/env bash
# The check "Updates in a VM" may take Rocky's package lists from the second address only when Rocky's server with the list of mirrors is
# down, and only the way Rocky's own files say. The lines of boot-test.sh that decide it run here, with a stand-in for dnf, curl and rpm.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)" work="$(mktemp -d)" bad=0
trap 'rm -rf "${work:?}"' EXIT
mkdir "$work/bin" "$work/repos" "$work/vars"
sed -n '/^        repos=\/etc\/yum\.repos\.d$/,/^        want "dnf fetches/p' "$here/boot-test.sh" > "$work/part"
[[ "$(grep -c . "$work/part")" -gt 15 ]] || { echo "test-second-source: boot-test.sh doesn't have these lines any more" >&2; exit 1; }
sed -i -e "s#/etc/yum\.repos\.d#$work/repos#; s#/etc/dnf/vars#$work/vars#" "$work/part"
# dnf gets the lists from the source that the file names, if that one answers: CURL and DIRECT say so. badlist: an answer dnf can't use.
cat > "$work/bin/dnf" <<'X'
#!/usr/bin/env bash
echo "dnf $*" >> "$WORK/calls"
if grep -qE '^(metalink|mirrorlist)=' "$WORK/repos/rocky.repo"; then [[ "$CURL" = "0 200" && ! -e "$WORK/badlist" ]]; else grep -q '^baseurl=' "$WORK/repos/rocky.repo" && [[ "$DIRECT" = yes ]]; fi
X
cat > "$work/bin/curl" <<'X'
#!/usr/bin/env bash
echo "curl ${*: -1}" >> "$WORK/calls"
[[ ! -e "$WORK/flaps" || "$(grep -c ^curl "$WORK/calls")" -ge 4 ]] || { printf 200; exit 0; }
printf '%s' "${CURL#* }"; exit "${CURL% *}"
X
printf '#!/bin/sh\necho 10\n' > "$work/bin/rpm"; printf '#!/bin/sh\necho x86_64\n' > "$work/bin/uname"; printf '#!/bin/sh\n' > "$work/bin/sleep"
chmod +x "$work"/bin/*; : > "$work/vars/rltype"
image() { # <the list's name> <its host>: Rocky's file as it ships, both forms seen in rocky-repos 10.3
    for repo in baseos appstream; do
        # shellcheck disable=SC2016 # dnf's own variables
        printf '[%s]\nname=x\n%s=https://%s/%s?arch=$basearch&repo=%s-$releasever$rltype\n#baseurl=https://dl.rockylinux.org/$contentdir/$releasever/%s/$basearch/os/\ngpgcheck=1\nenabled=1\n\n' "$repo" "$1" "$2" "$1" "$repo" "$repo"
    done > "$work/repos/rocky.repo"
}
try() { # <what> <expected: yes or no> <expected: NOTE or nothing> <what curl ends with and the answer> <the second address answers>
    : > "$work/calls"; cp "$work/repos/rocky.repo" "$work/before"
    # shellcheck disable=SC2016 # for the other script
    { echo 'thrice() { for i in 1 2 3; do "$@" && return; sleep 20; done; return 1; }; want() { echo "fetched=$3"; }'; cat "$work/part"; } > "$work/run.sh"
    out="$(WORK="$work" PATH="$work/bin:$PATH" CURL="$4" DIRECT="$5" sh -u "$work/run.sh" 2>/dev/null)" || true
    note=""; ! grep -q '^check NOTE: ' <<< "$out" || note=NOTE
    if [[ "$(tail -n 1 <<< "$out")" = "fetched=$2" && "$note" = "$3" ]]; then echo "ok   $1"; else echo "FAIL $1: $out"; bad=1; fi
}
same() { if cmp -s "$work/before" "$work/repos/rocky.repo"; then echo "ok     its files stay as they are"; else echo "FAIL   its files were changed"; bad=1; fi; }
L=mirrors.rockylinux.org
image metalink $L; try "the list answers" yes "" "0 200" yes; same
if grep -q ^curl "$work/calls"; then echo "FAIL   nobody needs to ask curl"; bad=1; fi
for down in "0 503" "0 500" "28 000" "7 000"; do for form in metalink mirrorlist; do image $form $L; try "$form down ($down): the second address" yes NOTE "$down" yes; done; done
if diff <(sed -E 's/^#(baseurl)/\1/; s/^mirrorlist/#&/' "$work/before") "$work/repos/rocky.repo"; then echo "ok     nothing else in the file changes, gpgcheck stays"; else echo "FAIL   something else changed"; bad=1; fi
if [[ "$(grep -m 1 ^curl "$work/calls")" = "curl https://$L/mirrorlist?arch=x86_64&repo=baseos-10" ]]; then echo "ok     curl asks the image's own address"; else echo "FAIL   curl asked $(cat "$work/calls")"; bad=1; fi
: > "$work/flaps"; image metalink $L; try "down, with a good answer now and then: the second address" yes NOTE "0 503" yes; rm "$work/flaps"
image metalink $L; try "both are down" no "" "0 503" no
# What can be the image's own fault stays a failure.
for fault in "0 404" "0 200" "0 403" "6 000" "35 000" "60 000"; do
    image metalink $L; : > "$work/badlist"; try "the image's own fault (an answer of $fault): a failure" no "" "$fault" yes; same
done
rm "$work/badlist"
image metalinc $L; try "no list in the image's file: a failure" no "" "0 503" yes; same
image metalink mirrors.example.org; try "a list of somebody else's is down: a failure" no "" "0 503" yes; same
image metalink $L; sed -i '/^#baseurl/d' "$work/repos/rocky.repo"; try "no second address in the image's files: a failure" no "" "0 503" yes
image metalink $L; sed -i 's/dl\.rocky/dl.other/' "$work/repos/rocky.repo"; try "another second address: a failure" no "" "0 503" yes
[[ "$bad" = 0 ]] && echo "test-second-source: all passed"
exit "$bad"
