#!/bin/bash
# A user puts his own program where first-call keeps his copies. Root must not start it: not with sudo, not with
# sudo -E or su -m, where HOME may still be the user's (Ubuntu's sudo and su don't keep it), and not when the shared copy is missing.
set -euo pipefail
# shellcheck source=tests/large-vm/real.sh
. /run/vm-checks/real.sh
u=planter ran=/run/planted/ran; useradd -m $u; install -d -m 1777 /run/planted
trap 'rm -f /etc/sudoers.d/real-test; passwd -l root > /dev/null' EXIT
echo "$u ALL=(ALL:ALL) NOPASSWD: ALL" > /etc/sudoers.d/real-test; chmod 440 /etc/sudoers.d/real-test
word="$(od -An -N12 -tx1 /dev/urandom | tr -d ' \n')"; echo "root:$word" | chpasswd
for name in crush claude firefox chromium-headless-shell; do
    # shellcheck source=/dev/null
    . "$F/pins/$name.env"; [[ -z "${LATEST:-}" ]] || VERSION=999.0
    p="/home/$u/$USERS/$name/$VERSION/$PROGRAM"; mkdir -p "${p%/*}"; LATEST=""
    printf '#!/bin/sh\nid -u >> %s\necho planted\n' "$ran" > "$p"; chmod 755 "$p"
done
chown -R "$u:" "/home/$u"
mkdir /run/kept; mv $SHARED/crush /run/kept/
[[ "$(as $u crush --version)" = planted ]] || fail "the planted program doesn't even run for its user"
rm -f $ran; rm -rf /run/kept
su_m() { echo "$word" | runuser -u $u -- env -i HOME=/home/$u USER=$u SHELL=/bin/bash TERM=dumb PATH=/usr/local/bin:/usr/bin:/bin su -m root -c "$1"; }
for how in "sudo" "sudo -E" "sudo env HOME=/home/$u" "su -m"; do
    # shellcheck disable=SC2016,SC2086 # for the shell that root gets; and words
    if [[ "$how" = "su -m" ]]; then home="$(su_m 'echo "$(id -u) $HOME"' 2> /run/planted/err)"
    else home="$(as $u $how sh -c 'echo "$(id -u) $HOME"' 2> /run/planted/err)"; fi || { cat /run/planted/err; fail "$how doesn't work"; }
    echo "$how: user id and HOME are $home $(head -c 200 /run/planted/err)"
    [[ "$home" = 0\ * ]] || fail "$how is not root"
    [[ "$how" != *HOME=* || "$home" = "0 /home/$u" ]] || fail "$how does not keep HOME"
    rm -rf $SHARED/crush # so root has to fetch this one
    for name in crush claude firefox chromium-headless-shell; do
        # shellcheck disable=SC2086
        if [[ "$how" = "su -m" ]]; then out="$(su_m "$name --version" 2> /run/planted/err)"; else out="$(as $u $how $name --version 2> /run/planted/err)"; fi \
            || { cat /run/planted/err; fail "$how $name"; }
        [[ "$out" != *planted* && ! -e $ran ]] || fail "$how $name started the user's program"
        echo "$how $name: $(tail -1 <<< "$out" | cut -c1-80)"
    done
    [[ -d $SHARED/crush ]] || fail "$how crush did not fetch the shared copy"
done
