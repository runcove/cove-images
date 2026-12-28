#!/bin/sh
# Writes sshd's whole configuration and the way the init system starts it, and checks an image
# holds exactly that.
#
#   sshd-enforce.sh render <family> [--openssh <version>] [--part <part>]
#   sshd-enforce.sh install <family> --root <dir>
#   sshd-enforce.sh verify <family> --root <dir> --user <account>
#
# <family> is debian, redhat or alpine. <dir> is the image's root ("/" inside the image); every
# path read or written is under it, its links followed as the image follows them: an absolute
# target starts again at <dir> and ".." stops at <dir>. A path through a link that dangles, or
# through more than 40 links, is refused.
#
# render prints one file (default part: config, /etc/ssh/sshd_config). Parts:
#   config    /etc/ssh/sshd_config: no Include, no Match, no % token, no HostKey line (the
#             defaults), lines 1-3 the three password-off lines cove-core's lockdown reads.
#   launcher  systemd: the full unit in /etc/systemd/system; alpine: /etc/init.d/sshd. sshd's
#             argv is literal: no environment file, no variable.
#   env       a comment-only /etc/default/ssh (debian), /etc/sysconfig/sshd (redhat) or
#             /etc/conf.d/sshd (alpine).
#   protect   alpine only: /etc/apk/protected_paths.d/cove-sshd.list, so an openssh upgrade
#             leaves an .apk-new beside cove's init script rather than replacing it.
# <version> picks the text for that OpenSSH (default: the newest range). install and verify
# read the version from the image's sshd -V. OpenSSH older than 7.5 is refused.
#
# install writes every file above, root-owned, and on systemd families: an alias link
# (debian), the multi-user.target.wants link, /dev/null masks for ssh.socket, sshd.socket,
# ssh@.service, sshd@.service, sshd-generated@.service and systemd-ssh-generator, and
# /dev/null drop-ins of the same name for each drop-in a lower directory or a service.d
# directory holds (a drop-in's name may hold any character). It removes the unit's other
# drop-ins, the units and drop-ins of those names in system.control and system.attached, the
# drop-ins those two directories hold for every service (their service.d), and cove's old
# /etc/ssh/sshd_config.d/00-cove-hardening.conf. On alpine it removes /etc/conf.d/sshd.* and
# links the script into the default runlevel.
#
# verify exits 0 only when each of those files is byte-identical to render's (a NUL byte or a
# CRLF is a difference), a regular, root-owned file that no group or other can write (alpine's
# init script exactly 0755); a directory it cannot list is refused, not read as empty; each link
# is the expected link; no other drop-in or unit of those names exists; and the image's own
# sshd, given a throwaway host key, passes -t silently and prints with -T -C user=<account> the
# values cove sets and no algorithm on the deny list. Each refusal names the path, on stderr.
#
# The check pins configuration. It cannot show that nothing else runs at boot (another unit,
# a replaced sshd binary, shell in /etc/rc.conf).
#
# Tests only, read only when <dir> is not "/" and COVE_ENFORCE_TEST is 1: COVE_ENFORCE_SSHD, a
# command run in place of the image's sshd with the same arguments; COVE_ENFORCE_OWNER, the
# uid:gid install writes and verify expects in place of 0:0. Otherwise sshd runs as
# `chroot <dir> /usr/sbin/sshd` and the owner is 0:0.

set -u
ME=sshd-enforce
die() { echo "$ME: $1" >&2; exit 2; }

DENY_CIPHERS='*-cbc,arcfour*,3des*,blowfish*,cast128*'
DENY_MACS='hmac-md5*,hmac-ripemd160*,umac-64*,*-96*,hmac-sha1*'
DENY_KEX='diffie-hellman-group1-sha1,diffie-hellman-group14-sha1,diffie-hellman-group-exchange-sha1'
DENY_KEYS='ssh-dss*,ssh-rsa,ssh-rsa-cert-v01@openssh.com'
NEWEST=99.0

# ver_ge <a> <b>: is OpenSSH version a (major.minor, digits only) at least b? No fork: install
# and verify call it often.
ver_ge() {
  _am="${1%%.*}" _an="${1#*.}" _bm="${2%%.*}" _bn="${2#*.}"
  [ "$_am" -gt "$_bm" ] || { [ "$_am" -eq "$_bm" ] && [ "$_an" -ge "$_bn" ]; }
}

render_config() { # <family> <version>
  cat <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
ChallengeResponseAuthentication no
# Managed by Cove (sshd-enforce.sh): the whole of sshd's configuration. Nothing is included
# and no Match block applies; a drop-in in /etc/ssh/sshd_config.d has no effect.
Port 22
AddressFamily any
PidFile /run/sshd.pid
PermitRootLogin prohibit-password
PubkeyAuthentication yes
AuthenticationMethods publickey
AuthorizedKeysFile .ssh/authorized_keys
PermitEmptyPasswords no
HostbasedAuthentication no
IgnoreRhosts yes
TrustedUserCAKeys none
AuthorizedPrincipalsFile none
PermitUserEnvironment no
StrictModes yes
EOF
  # Alpine's sshd is built without PAM or Kerberos and warns "Unsupported option" for either
  # keyword, which verify refuses; without Kerberos support it cannot do Kerberos logins.
  [ "$1" = alpine ] || printf 'KerberosAuthentication no\nUsePAM yes\nX11Forwarding yes\n'
  printf 'Ciphers -%s\nMACs -%s\nKexAlgorithms -%s\nHostKeyAlgorithms -%s\n' \
    "$DENY_CIPHERS" "$DENY_MACS" "$DENY_KEX" "$DENY_KEYS"
  if ver_ge "$2" 8.5; then
    printf 'PubkeyAcceptedAlgorithms -%s\nCASignatureAlgorithms -ssh-rsa\n' "$DENY_KEYS"
  else
    printf 'PubkeyAcceptedKeyTypes -%s\n' "$DENY_KEYS"
  fi
  ! ver_ge "$2" 9.1 || echo 'RequiredRSASize 2048'
  printf 'AcceptEnv LANG LC_* COLORTERM WARPGATE_*\nSubsystem sftp internal-sftp\nPrintMotd no\n'
}

render_unit() { # <family>
  cat <<'EOF'
# Managed by Cove (sshd-enforce.sh). sshd reads /etc/ssh/sshd_config and nothing else: no
# environment file and no variable in its arguments.
[Unit]
Description=OpenSSH server
Documentation=man:sshd(8) man:sshd_config(5)
After=network.target auditd.service

[Service]
Type=notify
RuntimeDirectory=sshd
RuntimeDirectoryMode=0755
ExecStartPre=/usr/bin/ssh-keygen -A
ExecStartPre=/usr/sbin/sshd -t -f /etc/ssh/sshd_config
ExecStart=/usr/sbin/sshd -D -f /etc/ssh/sshd_config
ExecReload=/usr/sbin/sshd -t -f /etc/ssh/sshd_config
ExecReload=/bin/kill -HUP $MAINPID
KillMode=process
Restart=on-failure
RestartPreventExitStatus=255

[Install]
WantedBy=multi-user.target
EOF
  [ "$1" != debian ] || echo 'Alias=sshd.service'
}

render_initd() {
  cat <<'EOF'
#!/sbin/openrc-run
# Managed by Cove (sshd-enforce.sh). sshd reads /etc/ssh/sshd_config and nothing else: its
# arguments are literal, and no setting from /etc/conf.d/sshd or /etc/rc.conf reaches them.
description="OpenSSH server"
pidfile="/run/sshd.pid"
extra_started_commands="reload"

depend() {
	use logger dns
	after entropy
	need net
}

start_pre() {
	/usr/bin/ssh-keygen -A || return 1
	/usr/sbin/sshd -t -f /etc/ssh/sshd_config
}

start() {
	ebegin "Starting sshd"
	start-stop-daemon --start --exec /usr/sbin/sshd --pidfile /run/sshd.pid -- -f /etc/ssh/sshd_config
	eend $?
}

stop() {
	ebegin "Stopping sshd"
	start-stop-daemon --stop --exec /usr/sbin/sshd --pidfile /run/sshd.pid
	eend $?
}

reload() {
	ebegin "Reloading sshd"
	/usr/sbin/sshd -t -f /etc/ssh/sshd_config || { eend 1; return 1; }
	start-stop-daemon --signal HUP --exec /usr/sbin/sshd --pidfile /run/sshd.pid
	eend $?
}
EOF
}

render_part() { # <family> <version> <part>
  case "$3" in
    config) render_config "$1" "$2" ;;
    launcher) if [ "$1" = alpine ]; then render_initd; else render_unit "$1"; fi ;;
    env) echo "# Managed by Cove (sshd-enforce.sh): sshd's launcher reads no settings from this file." ;;
    protect) [ "$1" = alpine ] || die "the protect part is alpine's only"
      echo '+etc/init.d/sshd' ;;
    *) die "unknown part: $3 (config, launcher, env or protect)" ;;
  esac
}

# --- the family's paths ----------------------------------------------------------------------
family_paths() { # <family>
  case "$1" in
    debian) UNIT=ssh.service; NAMES="ssh.service sshd.service"; ENVF=/etc/default/ssh; LAUNCHER=/etc/systemd/system/ssh.service ;;
    redhat) UNIT=sshd.service; NAMES=sshd.service; ENVF=/etc/sysconfig/sshd; LAUNCHER=/etc/systemd/system/sshd.service ;;
    alpine) UNIT=""; NAMES=""; ENVF=/etc/conf.d/sshd; LAUNCHER=/etc/init.d/sshd ;;
    *) die "unknown family: $1 (debian, redhat or alpine)" ;;
  esac
}
MASKS="ssh.socket sshd.socket ssh@.service sshd@.service sshd-generated@.service"
GENERATOR=/etc/systemd/system-generators/systemd-ssh-generator
PROTECT=/etc/apk/protected_paths.d/cove-sshd.list
SYS=/etc/systemd/system
# Directories whose drop-ins rank above /etc/systemd/system: removed, never neutralised.
HIGH_DIRS="/etc/systemd/system.control /etc/systemd/system.attached"
# Directories whose drop-ins a same-name /dev/null drop-in in /etc/systemd/system overrides.
LOW_DIRS="/usr/local/lib/systemd/system /usr/lib/systemd/system /lib/systemd/system"

# --- the root --------------------------------------------------------------------------------
R="" RREAL="" OWNER=0:0 STUB="" WHY=""
set_root() { # <dir>
  [ -n "$1" ] || die "--root is required"
  RREAL="$(cd -P -- "$1" 2>/dev/null && pwd -P)" || die "--root $1 cannot be resolved"
  if [ "$RREAL" = / ]; then R="" RREAL=""; return 0; fi
  R="$RREAL"
  [ "${COVE_ENFORCE_TEST:-}" = 1 ] || return 0
  OWNER="${COVE_ENFORCE_OWNER:-0:0}"
  STUB="${COVE_ENFORCE_SSHD:-}"
}
# resolve <image path> [parent]: the path as the image resolves it, in RP (an image path, ""
# for the root itself), so "$R$RP" holds no link above its last component. Each link is
# followed one component at a time inside the root, as under chroot: an absolute target starts
# again at the root and ".." stops at the root. Nothing outside the root is read, and no link is
# followed by this machine's own lookup. With "parent" the last component is kept, not followed
# (a path about to be written, removed or read as a link). Fails, setting WHY, when a link's
# target names a path that does not exist (the link dangles) or after 40 links. With the root
# "/", RP is the path as given.
resolve() {
  if [ -z "$R" ]; then RP="$1"; return 0; fi
  _rs_todo="$1" _rs_last="" RP="" _rs_links=0 _rs_mark=-1
  if [ "${2:-}" = parent ]; then
    _rs_last="${1##*/}" _rs_todo="${1%/*}"
    case "$_rs_last" in "" | . | ..) die "resolve: $1 has no last name" ;; esac
  fi
  while [ -n "$_rs_todo" ]; do
    case "$_rs_todo" in
      */*) _rs_c="${_rs_todo%%/*}" _rs_todo="${_rs_todo#*/}" ;;
      *) _rs_c="$_rs_todo" _rs_todo="" ;;
    esac
    # _rs_mark: the length of what followed the outermost link being followed. A component is
    # part of that link's target while what is left is at least that long.
    [ "$_rs_mark" -lt 0 ] || [ "${#_rs_todo}" -ge "$_rs_mark" ] || _rs_mark=-1
    case "$_rs_c" in
      "" | .) continue ;;
      ..) RP="${RP%/*}"; continue ;;
    esac
    if [ -L "$R$RP/$_rs_c" ]; then
      _rs_links=$((_rs_links + 1))
      [ "$_rs_links" -le 40 ] || { WHY="resolves through more than 40 links"; return 1; }
      # The "." keeps a target's trailing newlines; readlink's own newline goes after it.
      _rs_t="$(readlink -- "$R$RP/$_rs_c" && echo .)" || { WHY="has a link that cannot be read"; return 1; }
      _rs_t="${_rs_t%.}" && _rs_t="${_rs_t%?}"
      [ -n "$_rs_t" ] || { WHY="resolves through a dangling link"; return 1; }
      [ "$_rs_mark" -ge 0 ] || _rs_mark="${#_rs_todo}"
      case "$_rs_t" in /*) RP="" ;; esac
      _rs_todo="$_rs_t/$_rs_todo"
    elif [ "$_rs_mark" -lt 0 ] || [ -e "$R$RP/$_rs_c" ]; then
      RP="$RP/$_rs_c"
    else
      WHY="resolves through a dangling link"; return 1
    fi
  done
  [ -z "$_rs_last" ] || RP="$RP/$_rs_last"
}

# --- install ---------------------------------------------------------------------------------
FAIL=0
ifail() { echo "$ME: install failed: $1" >&2; FAIL=1; }
# Each writer removes what is at the path, as the image resolves it, first, so nothing is
# written through a link. Sets W, the path on this machine to write.
prep() { # <image path>
  resolve "$1" parent || { ifail "$1 $WHY"; return 1; }
  W="$R$RP" _pw="$RP"
  { rm -rf -- "$W" && mkdir -p -- "${W%/*}"; } || { ifail "$1 cannot be replaced"; return 1; }
  { resolve "$1" parent && [ "$RP" = "$_pw" ]; } || { ifail "$1 resolves elsewhere once its directories are made"; return 1; }
}
put_file() { # <image path> <mode> <part>
  prep "$1" || return 0
  { render_part "$FAMILY" "$VERSION" "$3" >"$W" && chmod "$2" "$W" && chown "$OWNER" "$W"; } \
    || ifail "$1 cannot be written"
}
put_link() { # <image path> <target>
  prep "$1" || return 0
  ln -s -- "$2" "$W" || ifail "$1 cannot be linked"
}
remove() { # <image path>
  resolve "$1" parent || { ifail "$1 $WHY"; return 0; }
  rm -rf -- "$R$RP" || ifail "$1 cannot be removed"
}
# walk <image dir> <command...>: runs <command...> <name> for each entry of the directory, as the
# image resolves it (WD, its path on this machine), whatever the name holds (a space, a newline,
# a glob character): names are never split or expanded. Nothing when it is not a directory.
# Fails, running nothing and setting WHY, when resolve fails for it, or it is a directory that
# cannot be listed. The command must not call walk.
walk() {
  _wd="$1"; shift
  resolve "$_wd" || return 1
  WD="$R$RP"
  [ -d "$WD" ] || return 0
  # Listing, not only the mode bits: root reads any mode, and a listing can still fail.
  { [ -r "$WD" ] && [ -x "$WD" ] && ls -A -- "$WD" >/dev/null 2>&1; } || { WHY="cannot be listed"; return 1; }
  for _wp in "$WD"/* "$WD"/.[!.]* "$WD"/..?*; do
    # An unmatched pattern stays as itself; a real entry of that name exists.
    [ -e "$_wp" ] || [ -L "$_wp" ] || continue
    "$@" "${_wp##*/}"
  done
}
# The directories whose drop-ins /etc/systemd/system/<unit>.d shadows by name.
shadowed_dirs() {
  for _n in $NAMES service; do
    for _dir in $LOW_DIRS; do echo "$_dir/$_n.d"; done
  done
  echo "$SYS/service.d"
}

# Callbacks for walk (one name each).
install_confd() { case "$1" in sshd.*) remove "/etc/conf.d/$1" ;; esac; }
install_shadow() { put_link "$SYS/$_un.d/$1" /dev/null; }
install_unwant() {
  case "$1" in *.wants | *.requires)
    if resolve "$SYS/$1/$_m" parent && [ ! -L "$R$RP" ]; then :; else remove "$SYS/$1/$_m"; fi ;;
  esac
}

do_install() {
  put_file /etc/ssh/sshd_config 0644 config
  remove /etc/ssh/sshd_config.d/00-cove-hardening.conf
  put_file "$ENVF" 0644 env
  put_file "$LAUNCHER" "$( [ "$FAMILY" = alpine ] && echo 0755 || echo 0644)" launcher
  if [ "$FAMILY" = alpine ]; then
    walk /etc/conf.d install_confd || ifail "/etc/conf.d $WHY"
    put_link /etc/runlevels/default/sshd /etc/init.d/sshd
    put_file "$PROTECT" 0644 protect
    return 0
  fi
  for _n in $NAMES; do
    for _dir in $HIGH_DIRS; do remove "$_dir/$_n"; remove "$_dir/$_n.d"; done
    remove "$SYS/$_n.d"
    _un="$_n"
    for _src in $(shadowed_dirs); do
      walk "$_src" install_shadow || ifail "$_src $WHY, so its drop-ins cannot be shadowed"
    done
  done
  for _dir in $HIGH_DIRS; do remove "$_dir/service.d"; done
  [ "$FAMILY" != debian ] || put_link "$SYS/sshd.service" "$SYS/ssh.service"
  put_link "$SYS/multi-user.target.wants/$UNIT" "$SYS/$UNIT"
  for _m in $MASKS; do
    for _dir in $HIGH_DIRS; do remove "$_dir/$_m"; done
    put_link "$SYS/$_m" /dev/null
    walk "$SYS" install_unwant || ifail "$SYS $WHY"
  done
  put_link "$GENERATOR" /dev/null
}

# --- verify ----------------------------------------------------------------------------------
RC=0
refuse() { echo "$ME: refused: $1" >&2; RC=1; }
# A rendered part's file: regular, owned as expected, no group or other write, same bytes.
check_file() { # <image path> <part> [<exact mode>]
  resolve "$1" parent || { refuse "$1 $WHY"; return 0; }
  _p="$R$RP"
  if [ -L "$_p" ] || [ ! -f "$_p" ]; then refuse "$1 is not a regular file"; return 0; fi
  _st="$(stat -c '%u %a' -- "$_p")" || { refuse "$1 cannot be read"; return 0; }
  [ "${_st% *}" = "${OWNER%%:*}" ] || refuse "$1 is owned by uid ${_st% *}, not ${OWNER%%:*}"
  [ $((0${_st#* } & 022)) -eq 0 ] || refuse "$1 is writable by its group or others (mode ${_st#* })"
  [ -z "${3:-}" ] || [ "${_st#* }" = "$3" ] || refuse "$1 has mode ${_st#* }, not $3"
  render_part "$FAMILY" "$VERSION" "$2" | cmp -s -- - "$_p" || refuse "$1 differs from cove's text"
}
check_link() { # <image path> <target>
  resolve "$1" parent || { refuse "$1 $WHY"; return 0; }
  _t="$(readlink -- "$R$RP" 2>/dev/null)" && [ -L "$R$RP" ] || { refuse "$1 is not a link to $2"; return 0; }
  [ "$_t" = "$2" ] || refuse "$1 links to $_t, not $2"
}
check_absent() { # <image path> <what>
  resolve "$1" parent || { refuse "$1 $WHY"; return 0; }
  if [ -e "$R$RP" ] || [ -L "$R$RP" ]; then refuse "$1 exists ($2)"; fi
}

# Callbacks for walk (one name each).
verify_dropin() { # in /etc/systemd/system/<unit>.d: only /dev/null links
  _t="$(readlink -- "$WD/$1" 2>/dev/null)"
  [ -L "$WD/$1" ] && [ "$_t" = /dev/null ] || refuse "$_vd/$1 is a drop-in other than a /dev/null link"
}
verify_shadow() { # a drop-in elsewhere: its name must be shadowed in /etc/systemd/system/<unit>.d
  resolve "$_vd/$1" parent || { refuse "$_vd/$1 $WHY"; return 0; }
  [ -L "$R$RP" ] || refuse "$_vd/$1 is not a /dev/null link, so a drop-in of that name elsewhere applies"
}
verify_confd() {
  case "$1" in sshd.*) refuse "/etc/conf.d/$1 exists (OpenRC reads it for sshd)" ;; esac
}

verify_systemd() {
  for _n in $NAMES; do
    for _dir in $HIGH_DIRS; do
      check_absent "$_dir/$_n" "it overrides cove's unit"
      check_absent "$_dir/$_n.d" "its drop-ins override cove's unit"
    done
    _vd="$SYS/$_n.d"
    resolve "$_vd" parent || { refuse "$_vd $WHY"; continue; }
    if [ -L "$R$RP" ]; then refuse "$_vd is a link"; continue; fi
    walk "$_vd" verify_dropin || refuse "$_vd $WHY"
    for _src in $(shadowed_dirs); do
      walk "$_src" verify_shadow || refuse "$_src $WHY"
    done
  done
  for _dir in $HIGH_DIRS; do check_absent "$_dir/service.d" "its drop-ins apply to every service"; done
  [ "$FAMILY" != debian ] || check_link "$SYS/sshd.service" "$SYS/ssh.service"
  check_link "$SYS/multi-user.target.wants/$UNIT" "$SYS/$UNIT"
  for _m in $MASKS; do
    check_link "$SYS/$_m" /dev/null
    for _dir in $HIGH_DIRS; do check_absent "$_dir/$_m" "it overrides the mask"; done
  done
  check_link "$GENERATOR" /dev/null
}

verify_alpine() {
  walk /etc/conf.d verify_confd || refuse "/etc/conf.d $WHY"
  check_link /etc/runlevels/default/sshd /etc/init.d/sshd
  check_file "$PROTECT" protect
}

# sshd as the image runs it.
run_sshd() {
  if [ -n "$STUB" ]; then "$STUB" "$@"
  elif [ -n "$R" ]; then chroot "$R" /usr/sbin/sshd "$@"
  else /usr/sbin/sshd "$@"; fi
}
# The version sshd -V prints (sshd's usage banner carries it too), as major.minor.
sshd_version() {
  run_sshd -V 2>&1 </dev/null | awk '{ if (match($0, /OpenSSH_[0-9]+\.[0-9]+/)) { print substr($0, RSTART + 8, RLENGTH - 8); exit } }'
}

TMPD="" MADE=""
cleanup() {
  [ -z "$TMPD" ] || rm -rf -- "$TMPD"
  [ -z "$MADE" ] || rmdir -- "$MADE" 2>/dev/null
}

# Values sshd -T must print for what cove sets. "?" before a key: checked only when printed
# (built without PAM, Kerberos or GSSAPI, or a version that names it otherwise).
EXPECT='passwordauthentication no
?kbdinteractiveauthentication no
?challengeresponseauthentication no
pubkeyauthentication yes
authenticationmethods publickey
authorizedkeysfile .ssh/authorized_keys
permitemptypasswords no
hostbasedauthentication no
ignorerhosts yes
trustedusercakeys none
authorizedprincipalsfile none
authorizedkeyscommand none
authorizedprincipalscommand none
permituserenvironment no
strictmodes yes
?kerberosauthentication no
?gssapiauthentication no'

check_sshd() { # <account>
  _rk="$1"
  resolve /tmp || { refuse "/tmp $WHY"; return 0; }
  TMPD="$(mktemp -d "$R$RP/$ME.XXXXXX" 2>/dev/null)" && [ -e "$TMPD" ] || { refuse "/tmp: a temp directory for sshd's throwaway host key cannot be made"; return 0; }
  ssh-keygen -q -t ed25519 -N '' -C "$ME" -f "$TMPD/key" </dev/null >/dev/null 2>&1 \
    || { refuse "ssh-keygen cannot make a throwaway host key"; return 0; }
  _key="${TMPD#"$R"}/key"
  _t="$(run_sshd -t -f /etc/ssh/sshd_config -h "$_key" 2>&1 </dev/null)"; _rc=$?
  # sshd checks its privilege separation directory before anything else; an image's /run is
  # empty, so make it for the run.
  # sshd ends a line it writes to stderr with CRLF: the CR is not part of the path.
  _dir="$(printf '%s\n' "$_t" | awk '{ sub(/\r$/, ""); k = index($0, "Missing privilege separation directory: ") } k { print substr($0, k + 40); exit }')"
  case "$_dir" in
    /*) case "$_dir" in *..* | *[!A-Za-z0-9/._-]*) ;; *)
      if resolve "$_dir" parent && [ ! -e "$R$RP" ] && [ ! -L "$R$RP" ] && mkdir -- "$R$RP" 2>/dev/null; then
        MADE="$R$RP"
        _t="$(run_sshd -t -f /etc/ssh/sshd_config -h "$_key" 2>&1 </dev/null)"; _rc=$?
      fi ;; esac ;;
  esac
  [ "$_rc" -eq 0 ] || { refuse "sshd -t exited $_rc on /etc/ssh/sshd_config: $(printf '%s' "$_t" | head -n 3 | tr '\n' ' ')"; return 0; }
  [ -z "$_t" ] || refuse "sshd -t printed output on /etc/ssh/sshd_config: $(printf '%s' "$_t" | head -n 3 | tr '\n' ' ')"
  _dump="$(run_sshd -T -f /etc/ssh/sshd_config -h "$_key" -C "user=$_rk,host=cove-seal.invalid,addr=192.0.2.1" 2>/dev/null </dev/null)" \
    || { refuse "sshd -T exited non-zero on /etc/ssh/sshd_config"; return 0; }
  _rsa=""; ! ver_ge "$VERSION" 9.1 || _rsa=2048
  _ca=""; ! ver_ge "$VERSION" 8.5 || _ca=casignaturealgorithms
  _bad="$(printf '%s\n' "$_dump" | awk -v expect="$EXPECT" -v rsa="$_rsa" -v ca="$_ca" \
      -v krb="$( [ "$FAMILY" = alpine ] || echo 1)" -v c="$DENY_CIPHERS" -v m="$DENY_MACS" -v k="$DENY_KEX" -v h="$DENY_KEYS" '
    function glob(p) { gsub(/[.+^$(){}|\[\]\\]/, "\\\\&", p); gsub(/\*/, ".*", p); gsub(/\?/, ".", p); return "^" p "$" }
    function deny(key, list, n, pats, vals, i, j) {
      if (!(key in got)) { print "sshd -T did not print " key; return }
      n = split(list, pats, ","); split(got[key], vals, ",")
      for (j in vals) for (i = 1; i <= n; i++) if (vals[j] ~ glob(pats[i])) print "sshd -T offers " key " " vals[j] ", which is on the deny list"
    }
    { sub(/\r$/, ""); key = $1; val = substr($0, length($1) + 2)
      # Not a ?: with got[key] on the left: mawk and busybox awk make the element first.
      if (key in got) got[key] = got[key] " " val; else got[key] = val }
    END {
      n = split(expect, lines, "\n")
      if (rsa != "") lines[++n] = "requiredrsasize " rsa
      # Required off alpine, whose sshd has no Kerberos (as usepam below).
      if (krb != "") lines[++n] = "kerberosauthentication no"
      # Each version prints one name or both for keyboard-interactive login; never neither.
      if (!("kbdinteractiveauthentication" in got) && !("challengeresponseauthentication" in got))
        print "sshd -T printed neither kbdinteractiveauthentication nor challengeresponseauthentication"
      if (!("permitrootlogin" in got) || (got["permitrootlogin"] != "prohibit-password" && got["permitrootlogin"] != "without-password"))
        print "sshd -T prints permitrootlogin " got["permitrootlogin"] ", not prohibit-password"
      for (i = 1; i <= n; i++) {
        opt = sub(/^\?/, "", lines[i]); split(lines[i], kv, " ")
        if (!(kv[1] in got)) { if (!opt) print "sshd -T did not print " kv[1]; continue }
        if (got[kv[1]] != kv[2]) print "sshd -T prints " kv[1] " " got[kv[1]] ", not " kv[2]
      }
      deny("ciphers", c); deny("macs", m); deny("kexalgorithms", k); deny("hostkeyalgorithms", h)
      deny(("pubkeyacceptedalgorithms" in got) ? "pubkeyacceptedalgorithms" : "pubkeyacceptedkeytypes", h)
      if (ca != "") deny(ca, "ssh-rsa")
    }')"
  if [ -n "$_bad" ]; then
    _ifs="$IFS"; IFS='
'
    for _l in $_bad; do refuse "$_l"; done
    IFS="$_ifs"
  fi
  # UsePAM: yes where cove writes it; on alpine, no when this sshd has PAM at all.
  if [ "$FAMILY" != alpine ]; then
    printf '%s\n' "$_dump" | grep -qx 'usepam yes' || refuse "sshd -T does not print usepam yes"
  elif printf '%s\n' "$_dump" | grep -qx 'usepam yes'; then
    refuse "sshd -T prints usepam yes"
  fi
}

do_verify() { # <account>
  for _tool in cmp stat readlink ls awk mktemp ssh-keygen; do
    command -v "$_tool" >/dev/null 2>&1 || { refuse "$_tool is not installed, so the image cannot be checked"; return 0; }
  done
  if [ -z "$STUB" ]; then
    { resolve /usr/sbin/sshd && [ -x "$R$RP" ]; } || { refuse "/usr/sbin/sshd is not in the image"; return 0; }
    [ -z "$R" ] || command -v chroot >/dev/null 2>&1 || { refuse "chroot is not installed, so the image's sshd cannot be run"; return 0; }
  fi
  VERSION="$(sshd_version)"
  [ -n "$VERSION" ] || { refuse "sshd -V printed no OpenSSH version"; return 0; }
  ver_ge "$VERSION" 7.5 || { refuse "OpenSSH $VERSION is older than 7.5"; return 0; }
  check_file /etc/ssh/sshd_config config
  check_file "$ENVF" env
  if [ "$FAMILY" = alpine ]; then check_file "$LAUNCHER" launcher 755; else check_file "$LAUNCHER" launcher; fi
  if [ "$FAMILY" = alpine ]; then verify_alpine; else verify_systemd; fi
  check_sshd "$1"
}

# --- arguments -------------------------------------------------------------------------------
[ "$#" -ge 2 ] || die "usage: $ME render|install|verify <family> [options] (see the head of this file)"
CMD="$1" FAMILY="$2"; shift 2
family_paths "$FAMILY"
VERSION="$NEWEST" PART=config ROOT="" ACCOUNT=""
while [ "$#" -gt 0 ]; do
  [ "$#" -ge 2 ] || die "$1 needs a value"
  case "$CMD:$1" in
    render:--openssh) VERSION="$2" ;;
    render:--part) PART="$2" ;;
    install:--root | verify:--root) ROOT="$2" ;;
    verify:--user) ACCOUNT="$2" ;;
    *) die "$CMD does not take $1" ;;
  esac
  shift 2
done
case "$VERSION" in *[!0-9.]* | .* | *. | *.*.* | [!0-9]*) die "--openssh $VERSION is not a version such as 9.6" ;; *.*) ;; *) die "--openssh $VERSION is not a version such as 9.6" ;; esac

case "$CMD" in
  render)
    ver_ge "$VERSION" 7.5 || die "OpenSSH $VERSION is older than 7.5"
    render_part "$FAMILY" "$VERSION" "$PART" ;;
  install)
    set_root "$ROOT"
    VERSION="$(sshd_version)"
    [ -n "$VERSION" ] || { echo "$ME: install failed: sshd -V printed no OpenSSH version" >&2; exit 1; }
    ver_ge "$VERSION" 7.5 || { echo "$ME: install failed: OpenSSH $VERSION is older than 7.5" >&2; exit 1; }
    do_install
    exit "$FAIL" ;;
  verify)
    case "$ACCOUNT" in "" | -* | *[!A-Za-z0-9._-]*) die "verify needs --user <account>" ;; esac
    set_root "$ROOT"
    trap cleanup EXIT
    trap 'exit 1' HUP INT TERM
    do_verify "$ACCOUNT"
    exit "$RC" ;;
  *) die "unknown command: $CMD (render, install or verify)" ;;
esac
