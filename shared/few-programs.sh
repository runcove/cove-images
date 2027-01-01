#!/bin/sh
# few-programs.sh [root-dir]: edit the distro's shell start files so that they start
# fewer programs. Run once while the image is built, after zsh is installed.
# On Fedora and Rocky, /etc/profile, /etc/bashrc and /etc/zshrc belong to packages that mark
# them as local configuration (%config(noreplace)): an update keeps these edits. Most
# files in /etc/profile.d are not marked so and an update would undo an edit there; that
# is why the list of files to leave out is in 09-cove-few-programs.sh and the loops read it.
# Debian, Ubuntu and Alpine ship none of the files left out and need no edit. Safe to run twice.
set -eu
R=${1:-}

for f in "$R/etc/profile" "$R/etc/bashrc" "$R/etc/zshrc"; do
  [ -f "$f" ] || continue
  # The loop over profile.d leaves out what 09-cove-few-programs.sh names. The list starts
  # empty, so one that came with the environment leaves nothing out.
  # shellcheck disable=SC2016 # text for the edited file, not expansions
  grep -q 'cove_profile_skip' "$f" ||
    sed -i 's|^\([[:space:]]*\)for i in /etc/profile\.d/\*\.sh.*; *do$|\1cove_profile_skip="" # cove: few-programs.sh\n&\n\1    case " ${cove_profile_skip:-} " in *" ${i##*/} "*) continue ;; esac # cove: few-programs.sh|' "$f"
done

f="$R/etc/profile"
if [ -f "$f" ] && ! grep -q '_cove_uid' "$f"; then
  # /etc/profile asks `id` for the user's name and `hostnamectl` for the host's. The kernel and
  # /etc/passwd have both; the programs stay for a user or a host name not found there.
  # shellcheck disable=SC2016
  sed -i \
    -e 's|^\([[:space:]]*\)USER="`/usr/bin/id -un`"$|\1while IFS=: read -r USER _cove_x _cove_uid _cove_x; do [ "$_cove_uid" != "$EUID" ] \|\| break; done </etc/passwd # cove: few-programs.sh\n\1[ "$_cove_uid" = "$EUID" ] \|\| USER="`/usr/bin/id -un`"\n\1unset _cove_x _cove_uid|' \
    -e 's|^HOSTNAME=\$(/usr/bin/hostnamectl --transient 2>/dev/null) .*\\$|{ read -r HOSTNAME </proc/sys/kernel/hostname \&\& [ "$HOSTNAME" != "(none)" ]; } 2>/dev/null \|\| \\\n&|' \
    "$f"
fi
