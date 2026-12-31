#!/bin/bash
# packages-rpm.sh <name of a list in image.env>
# packages.sh for a system with RPM packages: they come from the repository that ../../layer.sh mounts, which has exactly the
# files of the image's packages.lock. dnf checks each against the key the image has. The image's own sources stay as they are.
# shellcheck source-path=SCRIPTDIR source=common.sh
. "$(dirname "$0")/common.sh"
# shellcheck source=/dev/null
. "$RUN/image.env"
list="${1:?usage: packages-rpm.sh <list>}"
mkdir "$tmp/repos" "$tmp/cache"
printf '[stage]\nname=stage\nbaseurl=file:///run/layer-packages\ngpgcheck=1\ngpgkey=file:///etc/pki/rpm-gpg/%s\n' "$RPM_KEY" > "$tmp/repos/stage.repo"
read -r -d '' -a packages <<< "${!list:?}" || true
dnf -y --setopt=reposdir="$tmp/repos" --setopt=cachedir="$tmp/cache" --setopt=system_cachedir="$tmp/cache" \
    --setopt=install_weak_deps=False install "${packages[@]}"
# With the stage's last list everything that packages.lock names must be there, or the lock is not this recipe's.
[[ "$list" == DESKTOP_PACKAGES ]] || exit 0
for file in /run/layer-packages/*.rpm; do
    name="${file##*/}"; rpm -q "${name%.rpm}" > /dev/null || { echo "packages: ${name%.rpm} of packages.lock is not installed" >&2; exit 1; }
done
