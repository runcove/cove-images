#!/bin/bash
# few-programs.sh edits the start files as Fedora 44, Rocky 9 and Rocky 10 write them (these few lines), and stops, with the
# line, when a distribution writes one of them in another way.
set -euo pipefail
cd "$(dirname "$0")/.."
T="$(mktemp -d)" && [[ -d "$T" ]] || exit 1
trap 'rm -rf "$T"' EXIT
fails=0
ok() { echo "ok: $1"; }
bad() { echo "FAIL: $1"; fails=1; }
fresh() { # a new root with the distribution's lines
    R="$(mktemp -d "$T/root.XXXXXX")"; mkdir "$R/etc"
    cat > "$R/etc/profile" <<'P'
if [ -x /usr/bin/id ]; then
    USER="`/usr/bin/id -un`"
    LOGNAME=$USER
fi
HOSTNAME=$(/usr/bin/hostnamectl --transient 2>/dev/null) || \
HOSTNAME=$(/usr/bin/hostname 2>/dev/null) || \
HOSTNAME=$(/usr/bin/uname -n)
for i in /etc/profile.d/*.sh /etc/profile.d/sh.local ; do
    if [ -r "$i" ]; then
        . "$i" >/dev/null
    fi
done
P
    for f in bashrc zshrc; do
        printf '%s\n' 'if true; then' '    for i in /etc/profile.d/*.sh; do' '        if [ -r "$i" ]; then' '            . "$i"' \
            '        fi' '    done' 'fi' > "$R/etc/$f"
    done
}
fresh
if sh shared/few-programs.sh "$R" 2> "$T/said" && [[ ! -s "$T/said" ]]; then ok "the lines of today are edited"; else bad "the lines of today: $(cat "$T/said")"; fi
cp -r "$R/etc" "$T/once"
if sh shared/few-programs.sh "$R" && diff -r "$T/once" "$R/etc"; then ok "a second run changes nothing"; else bad "a second run"; fi
changed() { # <what> <file> <sed expression> <what the message must name>
    fresh; cp "$R/etc/$2" "$T/before"; sed -i "$3" "$R/etc/$2"
    ! cmp -s "$T/before" "$R/etc/$2" || { bad "$1: this test changed nothing"; return; }
    if sh shared/few-programs.sh "$R" 2> "$T/said"; then bad "$1 was let through"
    elif ! grep -q "ERROR: $R/etc/$2: $4" "$T/said"; then bad "$1 stopped for another reason: $(cat "$T/said")"
    else ok "$1 stops the build"; fi
}
loop="the loop over"
changed "another loop in profile" profile 's/^for i in .*/for i in $(ls \/etc\/profile.d\/*.sh); do/' "$loop"
changed "another loop in bashrc" bashrc 's/for i in/for script in/' "$loop"
changed "another loop in zshrc" zshrc 's/; do$/\n    do/' "$loop"
changed "no loop in profile" profile '/^for i in/,$d' "$loop"
changed "another question for the user" profile 's/`\/usr\/bin\/id -un`/$(id -un)/' "the question for the user"
changed "another question for the host" profile 's/^HOSTNAME=.*transient.*/HOSTNAME=$(\/usr\/bin\/hostnamectl hostname) || \\/' "the question for the host"
fresh; mv "$R/etc/zshrc" "$R/gone"
if sh shared/few-programs.sh "$R" 2> "$T/said"; then bad "a missing file was let through"; else ok "a missing file stops the build"; fi
exit "$fails"
