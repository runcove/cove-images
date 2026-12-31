#!/bin/bash
# scan-kernel.sh with made-up trees and a stand-in for grype.
set -uo pipefail
here="$(cd "$(dirname "$0")/.." && pwd)"; T="$(mktemp -d)" && [ -d "$T" ] || exit 1
trap 'rm -rf "$T"' EXIT
fails=0
cat > "$T/grype" <<'G'
#!/bin/bash
# Knows one hole in Debian 13's kernels, repaired in 6.12.100, one in Fedora 44's, and one in Rocky 10.3's and 9.9's.
[[ $1 != pkg:rpm/fedora/kernel-core@1.0-1\?arch=x86_64\&distro=fedora-44\&upstream=kernel-1.0-1.src.rpm ]] || { echo '{"matches":[{}]}'; exit 0; }
[[ $1 != pkg:rpm/rocky/kernel-core@1.0-1\?arch=x86_64\&distro=rocky-@(10.3|9.9)\&upstream=kernel-1.0-1.src.rpm ]] || { echo '{"matches":[{}]}'; exit 0; }
[[ $1 != pkg:deb/ubuntu/openssl@1.0-1\?arch=amd64\&distro=ubuntu-26.04 ]] || { echo '{"matches":[{"vulnerability":{"fix":{"state":"fixed"}}}]}'; exit 0; }
[[ $1 != pkg:deb/ubuntu/openssl@1.0-1\?arch=amd64\&distro=ubuntu-30.04 ]] || { echo '{"matches":[{"vulnerability":{"fix":{"state":"not-fixed"}}}]}'; exit 0; }
[[ $1 =~ ^pkg:deb/debian/linux@6\.12\.([0-9]+)-1\?distro=debian-13$ ]] || { echo '{"matches":[]}'; exit 0; }
state=not-fixed; [ "${BASH_REMATCH[1]}" -ge 100 ] || state=fixed
echo '{"matches":[{"vulnerability":{"id":"HOLE","severity":"High","fix":{"state":"'$state'","versions":["6.12.100-1"]}}}]}'
G
chmod +x "$T/grype"
tree() { # tree <id> <version id> <kernel version or -> <status>
    rm -rf "$T/tree"; mkdir -p "$T/tree/etc" "$T/tree/var/lib/dpkg"
    printf 'PRETTY_NAME="X"\nID=%s\nVERSION_ID="%s"\n' "$1" "$2" > "$T/tree/etc/os-release"
    { printf 'Package: bash\nStatus: install ok installed\nVersion: 5.2\n\n'
      [ "$3" = - ] || printf 'Package: linux-image-6.12+deb13-amd64\nStatus: %s\nVersion: %s\n\n' "$4" "$3"; } > "$T/tree/var/lib/dpkg/status"
}
want() { # want <exit code> <word> <what>
    out="$("$here/.github/scan-kernel.sh" "$T/grype" "$T/tree" 2>&1)"; rc=$?
    if [ "$rc" = "$1" ] && grep -q "$2" <<< "$out"; then echo "ok: $3"; else echo "FAIL: $3: exit $rc: $out"; fails=1; fi
}
ok="install ok installed"
tree debian 13 6.12.122-1 "$ok"; want 0 "1 known" "a kernel without a repaired hole passes"
tree debian 13 6.12.90-1 "$ok"; want 1 "HOLE High, fixed in 6.12.100-1" "a kernel with a repaired hole stops the build"
tree debian 13 -; want 1 "no installed kernel" "no kernel package stops the build"
tree debian 13 6.12.122-1 "deinstall ok config-files"; want 1 "no installed kernel" "a removed kernel package doesn't count"
tree debian 14 6.12.122-1 "$ok"; want 1 "nothing known" "a lookup that knows nothing stops the build"
tree ubuntu 26.04 -; want 0 "own scan" "Ubuntu is left to the image's scan"
tree ubuntu 28.04 -; want 1 "is blind" "an Ubuntu that grype doesn't know stops the build"
tree ubuntu 30.04 -; want 1 "is blind" "an Ubuntu of which grype knows no repair stops the build"
tree fedora 44 -; want 0 "own scan" "Fedora is left to the image's scan"
tree fedora 45 -; want 1 "is blind" "a Fedora that grype doesn't know stops the build"
tree rocky 10.3 -; want 0 "own scan" "Rocky is left to the image's scan"
tree rocky 9.9 -; want 0 "own scan" "Rocky 9 is left to the image's scan"
tree rocky 11.0 -; want 1 "is blind" "a Rocky that grype doesn't know stops the build"
tree arch 1 -; want 1 "nobody has checked" "another system stops the build"
tree "" "" -; want 1 "nobody has checked" "an image without a name stops the build"
exit "$fails"
