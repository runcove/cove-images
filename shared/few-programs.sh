#!/bin/sh
# few-programs.sh [root-dir]: edit the distro's shell start files so that they start
# fewer programs. Run once while the image is built, after zsh is installed.
# On Fedora and Rocky, /etc/profile, /etc/bashrc and /etc/zshrc belong to packages that mark
# them as local configuration (%config(noreplace)): an update keeps these edits. Most
# files in /etc/profile.d are not marked so and an update would undo an edit there; that
# is why the list of files to leave out is in 09-cove-few-programs.sh and the loops read it.
# Debian and Ubuntu ship none of the files left out and need no edit: this is for Fedora and Rocky only. Safe to run twice.
# A distribution that writes one of these lines in another way stops the build here, with the line: the edit would find
# nothing, and every command over SSH would start twenty programs again without anybody being told.
set -eu
R=${1:-}

bad=0
edited() { # <file> <what> <text that the edit leaves, once> <pattern of the distribution's lines about it>
  [ "$(grep -cF "$3" "$1")" != 1 ] || return 0
  bad=1
  printf '%s\n' "few-programs: ERROR: $1: $2 is written in another way than this script knows, so the edit did not apply." \
    "few-programs: fit the pattern in few-programs.sh to it. The lines there now:" >&2
  grep -nE "$4" "$1" >&2 || echo "  (none)" >&2
}

for f in "$R/etc/profile" "$R/etc/bashrc" "$R/etc/zshrc"; do
  [ -f "$f" ] || { echo "few-programs: ERROR: $f is not there" >&2; exit 1; }
  # The loop over profile.d leaves out what 09-cove-few-programs.sh names. The list starts
  # empty, so one that came with the environment leaves nothing out.
  # shellcheck disable=SC2016 # text for the edited file, not expansions
  grep -q 'cove_profile_skip' "$f" ||
    sed -i 's|^\([[:space:]]*\)for i in /etc/profile\.d/\*\.sh.*; *do$|\1cove_profile_skip="" # cove: few-programs.sh\n&\n\1    case " ${cove_profile_skip:-} " in *" ${i##*/} "*) continue ;; esac # cove: few-programs.sh|' "$f"
done

f="$R/etc/profile"
if ! grep -q '_cove_uid' "$f"; then
  # /etc/profile asks `id` for the user's name and `hostnamectl` for the host's. The kernel and
  # /etc/passwd have both; the programs stay for a user or a host name not found there.
  # shellcheck disable=SC2016
  sed -i \
    -e 's|^\([[:space:]]*\)USER="`/usr/bin/id -un`"$|\1while IFS=: read -r USER _cove_x _cove_uid _cove_x; do [ "$_cove_uid" != "$EUID" ] \|\| break; done </etc/passwd # cove: few-programs.sh\n\1[ "$_cove_uid" = "$EUID" ] \|\| USER="`/usr/bin/id -un`"\n\1unset _cove_x _cove_uid|' \
    -e 's|^HOSTNAME=\$(/usr/bin/hostnamectl --transient 2>/dev/null) .*\\$|{ read -r HOSTNAME </proc/sys/kernel/hostname \&\& [ "$HOSTNAME" != "(none)" ]; } 2>/dev/null \|\| \\\n&|' \
    "$f"
fi

# shellcheck disable=SC2016
{
  for f in "$R/etc/profile" "$R/etc/bashrc" "$R/etc/zshrc"; do
    edited "$f" "the loop over /etc/profile.d" 'case " ${cove_profile_skip:-} " in *" ${i##*/} "*) continue ;; esac' 'profile\.d'
  done
  edited "$R/etc/profile" "the question for the user's name" '[ "$_cove_uid" = "$EUID" ] || USER=' 'USER='
  edited "$R/etc/profile" "the question for the host's name" '</proc/sys/kernel/hostname' 'HOSTNAME='
}
# What was edited is still a shell file.
bash -n "$R/etc/profile" && bash -n "$R/etc/bashrc" || bad=1
! command -v zsh >/dev/null 2>&1 || zsh -n "$R/etc/zshrc" || bad=1
exit "$bad"
