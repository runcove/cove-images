#!/bin/sh
# seal-authorized-keys.sh — an image is sealed only when it holds no authorized key, or one
# named key of root alone. This image uses --no-root-key.
#
# Usage: seal-authorized-keys.sh [--check] <expected-key-file>
#        seal-authorized-keys.sh [--check] --no-root-key
#   --check              step 2 only: nothing in the image is removed or changed.
#   <expected-key-file>  the key's line, newline-terminated: what root's
#                        /root/.ssh/authorized_keys must hold, byte for byte.
#   --no-root-key        an image that trusts no key: no expected
#                        file, and root's authorized_keys is removed with every other one; the
#                        image is refused if any account still has one. The sshd and
#                        cloud-init checks are the same.
#   COVE_SEAL_ROOT       tests only: a directory standing for the image's root (default: the
#                        running system's /). The build runs this inside the image under
#                        mkosi and never sets it. With it set, a path whose parent
#                        directory resolves outside the directory is not removed and is refused.
#   COVE_SEAL_TIMEOUT    seconds one sshd -T run may take before it is stopped and refused
#                        (default 60).
#
# Step 1, remove: every authorized_keys and authorized_keys2 file other than root's
# authorized_keys is deleted: under each home directory in the image's /etc/passwd, and at
# each path the image's sshd resolves AuthorizedKeysFile to for that account (%u, %U, %h and
# %% expanded, a relative path taken from the home). cloud-init's stored copies of its user-data
# and its NoCloud seed go too, and so does every link that enables a cloud-init unit (cloud-*:
# systemd .wants, .requires and .upholds entries under /etc/systemd/system,
# /usr/lib/systemd/system and /lib/systemd/system, and OpenRC runlevel entries under
# /etc/runlevels).
#
# sshd works out what the config means, not this script. For each account in /etc/passwd (a
# last line with no newline included) the image's own
# /usr/sbin/sshd prints the config it would use (`sshd -T -C user=<account>,host=x,addr=x`,
# with a host key made for the run in the image's /tmp), so its Includes, Match User and Match
# Group blocks, quoting and escapes are read by sshd itself. The build runs this script inside
# the image, so / is the image's root and an
# absolute Include resolves inside the image. With COVE_SEAL_ROOT set, sshd runs under
# `chroot COVE_SEAL_ROOT` for the same reason. When the image has no directory for sshd's
# privilege separation (Debian's /run/sshd is made at service start), the run makes it and
# removes it after.
#
# Step 2, refuse: the image, outside /proc, /sys, /dev and /run, is walked for every file named
# authorized_keys or authorized_keys2 (the names sshd reads; a man page such as
# authorized_keys.5.gz is not one), and each path AuthorizedKeysFile resolves to is looked up. The
# walk matches those names exactly, so each directory it visits is also asked for both names
# through the filesystem's own lookup: in a case-insensitive directory (ext4 or tmpfs casefold, a
# vfat mount) a file named, for example, Authorized_Keys opens under them, and such a file is
# refused. A file or directory name holding a newline is refused (outside /proc, /sys and /dev),
# because the walks and sshd's log of the config files it reads are read a line at a time. The
# seal fails, naming each path, unless root's authorized_keys
# is the only one left and is a regular file holding exactly <expected-key-file>. For any
# account it also fails when sshd sets AuthorizedKeysCommand, TrustedUserCAKeys or any
# AuthorizedPrincipals* option to anything but none, sets HostbasedAuthentication yes, or sets
# PermitEmptyPasswords yes with PasswordAuthentication or KbdInteractiveAuthentication on; and
# when cloud-init is not disabled, keeps stored user-data or a seed, or has a unit enabled.
#
# The whole-config check: sshd -T reports only the Match blocks that select an account in
# /etc/passwd now, and an account can be added later (useradd, systemd-sysusers) or come from
# NSS. So the text of every config file sshd reads (each its -ddd log names) is also read line
# by line, whatever Match block a line is in, and the same settings are refused there, with
# PermitEmptyPasswords refused at any value but no whether or not password login is on. A file
# holding a NUL byte is refused (sshd joins the line it ends to the next). The names come from
# sshd's log, which escapes a backslash and every byte it does not print as is (a control byte
# other than tab, CR, LF, BS and BEL, any byte from 0x80) as a backslash form, and cuts a line at
# 1024 bytes: a decoy file at the written form would be read in place of the real one. So a config
# file whose name, as the log writes it, holds a tab, carriage return or backslash is refused, and
# so is one whose name is 900 bytes or more (OpenSSH's log cuts such a name at 984 bytes; the
# margin allows a longer log prefix in another build). Each AuthorizedKeysFile path in that text is
# expanded for every account in /etc/passwd and removed and checked like the others. A path
# holding a tab or carriage return is refused. One that is relative (taken from the home) or
# holds %u, %U or %h is refused unless sshd -T gives it to every account in /etc/passwd or it
# ends in authorized_keys or authorized_keys2 (the walk and the lookup in each directory find
# those outside /proc, /sys, /dev and /run). sshd -T prints the paths joined by spaces, so that
# comparison is made path by path only when no AuthorizedKeysFile path in the text holds
# whitespace: such a path per account, or any such path while a path per account is set, is
# refused. The limit: for an account not in /etc/passwd at seal time, such a path is not
# expanded, so a key at that account's own path is not found.
#
# It also fails, rather than guess, on what it cannot evaluate: no /usr/sbin/sshd in the image,
# an sshd -T that exits non-zero, leaves out a setting the seal reads or runs past
# COVE_SEAL_TIMEOUT, an sshd whose -ddd log names no config file it read, a config file it names
# that cannot be read (with COVE_SEAL_ROOT, its symlinks resolved inside the root), a Match block with a
# criterion other than User, Group or All (the run cannot stand for every address or host), an
# account name sshd -T cannot be asked about, a Match block sshd parsed and did not report
# evaluating (its `checking syntax for 'Match ...'` lines and its `checking match for '...'`
# lines differ in number), an sshd that does not report evaluating a canary `Match Address
# 192.0.2.1` block (its Match output is not understood), an AuthorizedKeysFile path that starts
# with ~ or holds a % token other than %u, %U, %h and %%, a walk (find) that fails, and a missing
# tool (awk, find, sort, cmp, wc, tr, rm, mkdir, mktemp, ssh-keygen, timeout; chroot and readlink
# with COVE_SEAL_ROOT).
#
# Exit 0 sealed, 1 refused, 2 usage error. POSIX sh: it runs under busybox ash too.

set -u

CHECK_ONLY=false
if [ "${1:-}" = --check ]; then CHECK_ONLY=true; shift; fi
NO_ROOT_KEY=false
if [ "${1:-}" = --no-root-key ]; then NO_ROOT_KEY=true; shift; fi
EXPECTED="${1:-}"
if $NO_ROOT_KEY; then
  [ $# -eq 0 ] || { echo "seal-authorized-keys: usage: seal-authorized-keys.sh [--check] --no-root-key (no expected-key file)" >&2; exit 2; }
else
  [ -n "$EXPECTED" ] && [ -f "$EXPECTED" ] || { echo "seal-authorized-keys: usage: seal-authorized-keys.sh [--check] <expected-key-file> | [--check] --no-root-key" >&2; exit 2; }
fi
for tool in awk find sort cmp wc tr rm mkdir mktemp ssh-keygen timeout; do
  command -v "$tool" >/dev/null 2>&1 || { echo "seal-authorized-keys: refused: $tool is not installed, so the image cannot be checked" >&2; exit 1; }
done
R="${COVE_SEAL_ROOT:-}"
R="${R%/}"
ROOT_KEYS="$R/root/.ssh/authorized_keys"
# The one authorized_keys path the walks below leave alone: root's, unless a box has none.
KEEP_KEYS="$ROOT_KEYS"
$NO_ROOT_KEY && KEEP_KEYS="//no-root-key//"
PASSWD="$R/etc/passwd"
[ -f "$PASSWD" ] || { echo "seal-authorized-keys: refused: /etc/passwd is not in the image" >&2; exit 1; }
RREAL=""
if [ -n "$R" ]; then
  RREAL="$(cd -P -- "$R" 2>/dev/null && pwd -P)" && [ -n "$RREAL" ] || { echo "seal-authorized-keys: refused: COVE_SEAL_ROOT cannot be resolved" >&2; exit 1; }
  if [ -z "${COVE_SEAL_SSHD:-}" ]; then
    command -v chroot >/dev/null 2>&1 || { echo "seal-authorized-keys: refused: chroot is not installed, so sshd cannot be run in COVE_SEAL_ROOT" >&2; exit 1; }
  fi
  command -v readlink >/dev/null 2>&1 || { echo "seal-authorized-keys: refused: readlink is not installed, so config paths cannot be resolved in COVE_SEAL_ROOT" >&2; exit 1; }
fi
# COVE_SEAL_SSHD (tests only, and only read with COVE_SEAL_ROOT set): a command run in place of
# the image's sshd, given the same arguments.
SSHD_STUB=""
[ -z "$R" ] || SSHD_STUB="${COVE_SEAL_SSHD:-}"

RC=0
refuse() { printf 'seal-authorized-keys: refused: %s\n' "$1" >&2; RC=1; }
# Refuse each line of a finding: <lines> <reason>. Findings are held in variables, never written
# to a file and read back: a write that fails (temp dir full or read-only in the image) would
# drop them silently and pass the image.
refuse_each() {
  [ -n "$1" ] || return 0
  _ifs="$IFS"; IFS='
'
  set -f
  for _l in $1; do refuse "${_l}${2:+ $2}"; done
  set +f
  IFS="$_ifs"
}

# Is the directory a path's parent resolves to inside COVE_SEAL_ROOT (always, without it)?
parent_inside() { # <path>
  [ -n "$RREAL" ] || return 0
  _real="$(cd -P -- "${1%/*}" 2>/dev/null && pwd -P)"
  case "$_real" in "$RREAL"|"$RREAL"/*) return 0 ;; esac
  return 1
}

# What the run made in the image (its temp dir, sshd's privilege separation directory), removed
# on exit.
SEAL_TMP=""
PRIVSEP_MADE=""
SSHD_TIMEOUT="${COVE_SEAL_TIMEOUT:-60}"
case "$SSHD_TIMEOUT" in ''|*[!0-9]*|0) echo "seal-authorized-keys: usage: COVE_SEAL_TIMEOUT must be a whole number of seconds above 0" >&2; exit 2 ;; esac
# shellcheck disable=SC2329 # run by the EXIT trap
cleanup() {
  [ -z "$SEAL_TMP" ] || rm -rf -- "$SEAL_TMP"
  [ -z "$PRIVSEP_MADE" ] || rm -rf -- "$PRIVSEP_MADE"
}
trap cleanup EXIT
trap 'exit 1' HUP INT TERM

# One account's sshd -T run, stdout and stderr together, then a last line //rc=<status>//. A run
# that outlasts SSHD_TIMEOUT seconds (an NSS lookup that hangs) is stopped and exits 124 (GNU and
# BSD timeout) or 143 (busybox timeout, which stops it with SIGTERM).
# -ddd makes sshd log each Match line it parses ("checking syntax for 'Match <criteria>'") and
# each it evaluates ("checking match for '<criteria>'"). The config is the image's sshd_config
# unless a path (an image path) is given: the canary's.
sshd_t() { # <account> [<config>]
  _cfg="${2:-/etc/ssh/sshd_config}"
  { if [ -n "$SSHD_STUB" ]; then
      # shellcheck disable=SC2086 # the stand-in is a command and its arguments
      timeout "$SSHD_TIMEOUT" $SSHD_STUB -ddd -T -f "$_cfg" -h "$HOSTKEY" -C "user=$1,host=x,addr=x"
    elif [ -n "$R" ]; then
      timeout "$SSHD_TIMEOUT" chroot "$R" /usr/sbin/sshd -ddd -T -f "$_cfg" -h "$HOSTKEY" -C "user=$1,host=x,addr=x"
    else
      timeout "$SSHD_TIMEOUT" /usr/sbin/sshd -ddd -T -f "$_cfg" -h "$HOSTKEY" -C "user=$1,host=x,addr=x"
    fi
    echo "//rc=$?//"; } </dev/null 2>&1
}

# Read one account's sshd_t output: prints "D" (read to the end), "R <refusal>" lines,
# "K <value>" lines (each AuthorizedKeysFile value sshd -T printed, unexpanded) and
# "P <image path>" lines, the paths a key could be read from for the account (the default ~/.ssh
# names and AuthorizedKeysFile expanded). sshd's -T dump prints AuthorizedKeysFile's paths joined by single spaces, so a path
# holding a space cannot be told from two: every run of adjacent words, joined back, is checked
# as a path too.
eval_account() { # <user> <home> <uid>
  CONFIG_AKF="$CONFIG_AKF" awk -v u="$1" -v h="$2" -v i="$3" -v t="$SSHD_TIMEOUT" '
    function expand(p,   out, c, k) {
      out = ""
      for (k = 1; k <= length(p); k++) {
        c = substr(p, k, 1)
        if (c != "%") { out = out c; continue }
        c = substr(p, ++k, 1)
        if (c == "%") out = out "%"
        else if (c == "u") out = out u
        else if (c == "h") out = out h
        else if (c == "U") out = out i
        else return ""
      }
      if (out !~ /^\//) out = (habs == "/" ? "" : habs) "/" out
      return out
    }
    function match_ok(spec,   t, n, k, kw) {
      if (spec ~ /["\047\\]/) return 0
      n = split(spec, t, /[ \t]+/)
      k = 1
      while (k <= n) {
        kw = tolower(t[k])
        if (kw == "" || kw == "all") { k++; continue }
        if ((kw == "user" || kw == "group") && k < n) { k += 2; continue }
        return 0
      }
      return 1
    }
    BEGIN {
      habs = (h ~ /^\//) ? h : "/" h
      split("authorizedkeysfile authorizedkeyscommand trustedusercakeys authorizedprincipalsfile hostbasedauthentication permitemptypasswords passwordauthentication", need, " ")
      rc = ""; lasterr = ""; nsyn = 0; nmat = 0
    }
    /^\/\/rc=[0-9]+\/\/$/ { rc = substr($0, 6, length($0) - 7) + 0; next }
    /^debug[0-9]*: / {
      sub(/\r$/, "")
      if (index($0, "checking syntax for \047Match ")) nsyn++
      if (match($0, /checking match for \047/)) {
        nmat++
        spec = substr($0, RSTART + RLENGTH)
        if (match(spec, /^.*\047 user /)) spec = substr(spec, 1, RLENGTH - 7)
        if (!match_ok(spec)) print "R sshd has Match " spec ", a criterion other than User, Group or All, which the seal cannot evaluate"
      }
      next
    }
    {
      if ($0 != "") { lasterr = $0; sub(/\r$/, "", lasterr) }
      key = $1; val = substr($0, length($1) + 2); seen[key] = 1; v[key] = val
      if (key == "authorizedkeysfile") akf[++nakf] = val
      if ((key == "authorizedkeyscommand" || key == "trustedusercakeys" || key ~ /^authorizedprincipals/) && tolower(val) != "none")
        print "R sshd sets " key " " val ", a way to authorize keys other than the expected key"
      if (key == "hostbasedauthentication" && tolower(val) == "yes")
        print "R sshd sets hostbasedauthentication yes, which lets another host vouch for a user"
    }
    END {
      print "D"
      if (rc == "") { print "R sshd -T gave no exit status, so its config cannot be evaluated"; exit }
      if (rc == 124 || rc == 143) { print "R sshd -T exited " rc " (stopped after " t " seconds, or killed), so its config cannot be evaluated"; exit }
      if (rc != 0) { print "R sshd -T exited " rc " (" lasterr "), so its config cannot be evaluated"; exit }
      for (k in need) if (!(need[k] in seen)) print "R sshd -T did not print " need[k] ", so its config cannot be evaluated"
      if (nsyn != nmat) print "R sshd -T parsed " nsyn " Match blocks but reported evaluating " nmat ", so its Match output is not understood"
      if ("kbdinteractiveauthentication" in seen) kbd = v["kbdinteractiveauthentication"]
      else if ("challengeresponseauthentication" in seen) kbd = v["challengeresponseauthentication"]
      else print "R sshd -T did not print kbdinteractiveauthentication, so its config cannot be evaluated"
      if (tolower(v["permitemptypasswords"]) == "yes" && (tolower(v["passwordauthentication"]) == "yes" || tolower(kbd) == "yes"))
        print "R sshd sets permitemptypasswords yes with password or keyboard-interactive login on"
      print "P " (habs == "/" ? "" : habs) "/.ssh/authorized_keys"
      print "P " (habs == "/" ? "" : habs) "/.ssh/authorized_keys2"
      for (a = 1; a <= nakf; a++) print "K " akf[a]
      for (a = 1; a <= nakf; a++) {
        if (tolower(akf[a]) == "none") continue
        n = split(akf[a], w, / /)
        for (s = 1; s <= n; s++) {
          if (w[s] == "") continue
          if (w[s] ~ /^~/) { print "R AuthorizedKeysFile " w[s] " starts with ~, which the seal does not expand"; continue }
          if (expand(w[s]) == "") print "R AuthorizedKeysFile " w[s] " holds a % token the seal does not expand"
        }
        for (s = 1; s <= n; s++) {
          p = w[s]
          for (e = s; e <= n; e++) {
            if (e > s) p = p " " w[e]
            if (p == "" || p ~ /^~/) continue
            x = expand(p)
            if (x != "") print "P " x
          }
        }
      }
      # The AuthorizedKeysFile paths the config text names anywhere (in any Match block), one
      # word each, expanded for this account as well.
      n = split(ENVIRON["CONFIG_AKF"], w, "\n")
      for (s = 1; s <= n; s++) {
        if (w[s] == "") continue
        if (w[s] ~ /^~/) { print "R AuthorizedKeysFile " w[s] " starts with ~, which the seal does not expand"; continue }
        x = expand(w[s])
        if (x == "") print "R AuthorizedKeysFile " w[s] " holds a % token the seal does not expand"
        else print "P " x
      }
    }'
}

# Make what sshd -T needs, in this shell so cleanup sees it: a temp dir in the image's /tmp with
# a host key made for the run, and sshd's privilege separation directory when the image has none
# (sshd checks it before it prints its config). Prints a refusal when sshd cannot be run.
prepare_sshd() {
  if [ -z "$SSHD_STUB" ] && [ ! -x "$R/usr/sbin/sshd" ]; then
    SSHD_SETUP="/usr/sbin/sshd is not in the image, so its config cannot be evaluated"; return 0
  fi
  [ -d "$R/tmp" ] && SEAL_TMP="$(mktemp -d "$R/tmp/cove-seal.XXXXXX" 2>/dev/null)" && [ -e "$SEAL_TMP" ] || { SEAL_TMP=""; SSHD_SETUP="a temp directory cannot be made in the image's /tmp for sshd -T's host key, so its config cannot be evaluated"; return 0; }
  HOSTKEY="${SEAL_TMP#"$R"}/hostkey"
  ssh-keygen -q -t ed25519 -N '' -C cove-seal -f "$SEAL_TMP/hostkey" </dev/null >/dev/null 2>&1 \
    || { SSHD_SETUP="ssh-keygen cannot make a host key for sshd -T, so its config cannot be evaluated"; return 0; }
  # The probe and the canary run the canary config, so a config of the image's that sshd cannot
  # parse does not stop sshd getting as far as naming the directory it lacks.
  printf 'PasswordAuthentication no\nMatch Address 192.0.2.1\n  PermitRootLogin no\n' > "$SEAL_TMP/canary.conf" 2>/dev/null \
    || { SSHD_SETUP="the canary Match config cannot be written in the image's /tmp, so sshd's Match output cannot be checked"; return 0; }
  _dir="$(sshd_t root "${SEAL_TMP#"$R"}/canary.conf" | awk '{ sub(/\r$/, ""); k = index($0, "Missing privilege separation directory: ") } k { print substr($0, k + 40); exit }')"
  case "$_dir" in
    *..*|*'
'*) : ;; # not made; the canary below then reports the directory missing
    /?*)
      _top="$_dir"
      while [ -n "${_top%/*}" ] && [ ! -e "$R${_top%/*}" ] && [ ! -L "$R${_top%/*}" ]; do _top="${_top%/*}"; done
      # _top is the first component of _dir that does not exist: everything mkdir makes is at or
      # under it, so recording it before mkdir runs lets cleanup remove exactly what a mkdir that
      # fails partway made.
      if [ ! -e "$R$_top" ] && [ ! -L "$R$_top" ] && parent_inside "$R$_top"; then
        PRIVSEP_MADE="$R$_top"
        mkdir -p -- "$R$_dir" 2>/dev/null || :
      fi ;;
  esac
  # The canary: sshd must report evaluating a Match block it is given, or its Match output
  # (the only way the seal learns which Match criteria apply) is not understood.
  _canary="$(sshd_t root "${SEAL_TMP#"$R"}/canary.conf")"
  if printf '%s\n' "$_canary" | awk '{ sub(/\r$/, "") } index($0, "Missing privilege separation directory: ") { m = 1 } END { exit !m }'; then
    SSHD_SETUP="sshd's privilege separation directory cannot be made in the image, so its config cannot be evaluated"
  elif ! printf '%s\n' "$_canary" | awk '{ sub(/\r$/, "") } /^debug[0-9]*: / && index($0, "checking match for \047Address 192.0.2.1\047") { f = 1 } END { exit !f }'; then
    SSHD_SETUP="this sshd's Match output is not understood (a canary Match Address block was not reported as evaluated), so its config cannot be evaluated"
  fi
  return 0
}

# An image path with every symlink in it resolved inside COVE_SEAL_ROOT, with $R in front (the
# path itself without COVE_SEAL_ROOT, where / is the image's root already).
root_path() { # <image path>
  [ -n "$R" ] || { printf '%s\n' "$1"; return 0; }
  _rest="${1#/}"; _cur=""; _hops=0
  while [ -n "$_rest" ]; do
    _c="${_rest%%/*}"
    if [ "$_c" = "$_rest" ]; then _rest=""; else _rest="${_rest#*/}"; fi
    case "$_c" in ''|.) continue ;; ..) _cur="${_cur%/*}"; continue ;; esac
    if [ -L "$R$_cur/$_c" ]; then
      _hops=$((_hops + 1)); [ "$_hops" -le 40 ] || return 1
      _t="$(readlink -- "$R$_cur/$_c")" && [ -n "$_t" ] || return 1
      case "$_t" in /*) _cur="" ;; esac
      _rest="${_t#/}${_rest:+/$_rest}"
    else
      _cur="$_cur/$_c"
    fi
  done
  printf '%s\n' "$R$_cur"
}

# The whole-config check: the text of every config file sshd reads (the files its -ddd log
# names, Includes in a Match block that applies to no account among them), read line by line
# whatever Match block a line is in, so a block for an account that is not in /etc/passwd at
# seal time (one added later, or from NSS) is checked too. Prints "R <refusal>" for a file
# holding a NUL byte, with a tab, carriage return or backslash in its name or with a name of
# MAX_CONF_NAME bytes or more (sshd's log may have rewritten or cut it), AuthorizedKeysCommand,
# TrustedUserCAKeys or an AuthorizedPrincipals* option set to anything but none,
# HostbasedAuthentication or PermitEmptyPasswords set to anything but no, and an
# AuthorizedKeysFile path holding a tab or carriage return; "W <word>" for each other
# AuthorizedKeysFile path (expanded per account by eval_account); "S <file:line>" where such a path
# holds whitespace; and "Q <word><tab><file:line>" for each such path that is relative or holds
# %u, %U or %h and does not end in authorized_keys or authorized_keys2 (refused below unless
# sshd -T gives it to every account), or an "R" line for one holding whitespace. The word comes
# first and holds no tab, so the first tab ends it. A keyword is split off as sshd's strdelim()
# does (a double quote anywhere in it, Keyword=value) and values as sshd's argv_split() does
# (quotes, backslash escapes).
config_text() {
  _files="$(sshd_t root | awk '/^debug[0-9]*: / { sub(/\r$/, ""); k = index($0, "load_server_config: filename "); if (k) print substr($0, k + 29) }' | sort -u)"
  if [ -z "$_files" ]; then
    echo "R sshd -T did not name the config files it read, so the config text cannot be checked"; return 0
  fi
  # The names come from sshd's log, so each is taken as the log wrote it, and one the log may not
  # have written as it is on disk is refused, never opened: a decoy file at the written form would
  # be read in place of the real one. A tab or carriage return (the line reads above split on
  # them). A backslash: sshd's log (strnvis, VIS_SAFE|VIS_OCTAL) writes a backslash as \\ and every
  # other byte it does not pass through raw (control bytes but tab, CR, LF, BS and BEL; every byte
  # from 0x80) as \ooo, so every name it rewrote holds one. MAX_CONF_NAME bytes or more: the log
  # cuts a line at its 1024-byte buffer, which leaves a name 984 bytes (1024 less the 37-byte
  # "debug3: load_server_config: filename " and the CR LF and NUL after it), so every cut
  # name is at least that long; the bound leaves 84 bytes for a longer prefix in another build.
  # A name with no backslash is ASCII, so ${#f} counts its bytes.
  printf '%s\n' "$_files" | while IFS= read -r f; do
    case "$f" in
      *"$TAB"*|*"$CR"*|*\\*) printf 'R config file %s has a tab, carriage return or backslash in its name, which sshd'"'"'s log may have rewritten, so its text cannot be checked\n' "$f"; continue ;;
    esac
    if [ "${#f}" -ge "$MAX_CONF_NAME" ]; then
      echo "R config file $f has a name of ${#f} bytes, which sshd's log may have cut (the seal reads names under $MAX_CONF_NAME bytes), so its text cannot be checked"; continue
    fi
    if ! _hp="$(root_path "$f")" || [ ! -f "$_hp" ] || [ ! -r "$_hp" ]; then
      echo "R config file $f cannot be read, so its text cannot be checked"; continue
    fi
    # sshd reads each line as a C string, so a NUL drops the rest of the line and its newline and
    # the next line is joined on: a line split that awk does not see. Refused.
    _all="$(wc -c < "$_hp" | tr -d ' ')"
    _nonul="$(tr -d '\000' < "$_hp" | wc -c | tr -d ' ')"
    if [ -z "$_all" ] || [ "$_all" != "$_nonul" ]; then
      echo "R config file $f holds a NUL byte, which makes sshd join lines, so its text cannot be checked"; continue
    fi
    F="$f" awk '
      BEGIN { f = ENVIRON["F"] }
      # sshd strdelim(): sets KW and REST, 0 when sshd skips the line (an unclosed quote).
      function strdelim(s,   p, c, q, eq) {
        if (!match(s, /[ \t\r\n"=]/)) { KW = s; REST = ""; return 1 }
        p = RSTART; c = substr(s, p, 1)
        if (c == "\"") {
          q = index(substr(s, p + 1), "\""); if (!q) return 0
          KW = substr(s, 1, p - 1) substr(s, p + 1, q - 1); REST = substr(s, p + q + 1)
          sub(/^[ \t\r\n]*/, "", REST); return 1
        }
        eq = (c == "="); KW = substr(s, 1, p - 1); REST = substr(s, p + 1)
        sub(/^[ \t\r\n]*/, "", REST)
        if (!eq && substr(REST, 1, 1) == "=") { REST = substr(REST, 2); sub(/^[ \t\r\n]*/, "", REST) }
        return 1
      }
      # A path that names the account: relative (taken from the home) or holding %u, %U or %h.
      function per_account(p,   k, c) {
        if (p !~ /^\//) return 1
        for (k = 1; k <= length(p); k++) {
          if (substr(p, k, 1) != "%") continue
          c = substr(p, ++k, 1)
          if (c == "u" || c == "U" || c == "h") return 1
        }
        return 0
      }
      function args(s,   L, i, c, d, a, q, n) {
        split("", A); n = 0; i = 1; L = length(s)
        while (i <= L) {
          c = substr(s, i, 1)
          if (c == " " || c == "\t") { i++; continue }
          if (c == "#") break
          a = ""; q = ""
          if (c == "\"" || c == "\047") { q = c; i++ }
          for (; i <= L; i++) {
            c = substr(s, i, 1)
            if (c == "\\") {
              d = substr(s, i + 1, 1)
              if (d == "\"" || d == "\047" || d == "\\" || (q == "" && d == " ")) { i++; a = a d } else a = a c
            } else if (q == "" && (c == " " || c == "\t")) break
            else if (q == "" && (c == "\"" || c == "\047")) q = c
            else if (q != "" && c == q) q = ""
            else a = a c
          }
          A[++n] = a
        }
        return n
      }
      {
        line = $0
        # sshd strips trailing whitespace and form feeds; a leading form feed or vertical tab
        # (which sshd keeps in the keyword and fails on) is read past.
        sub(/[ \t\r\n\f]+$/, "", line)
        sub(/^[ \t\r\f\013]+/, "", line)
        if (line == "") next
        if (!strdelim(line)) next
        # A line that starts with a separator gives an empty keyword: sshd takes the next one.
        if (KW == "" && !strdelim(REST)) next
        if (KW == "" || substr(KW, 1, 1) == "#") next
        kw = tolower(KW); rest = REST
        n = args(rest); first = (n >= 1) ? tolower(A[1]) : ""
        at = "config " f " line " NR
        if (kw == "authorizedkeyscommand" || kw == "trustedusercakeys" || kw ~ /^authorizedprincipals/) {
          if (!(n == 1 && first == "none")) print "R " at " sets " kw " " rest ", a way to authorize keys other than the expected key (in whatever Match block)"
        } else if (kw == "hostbasedauthentication") {
          if (first != "no") print "R " at " sets hostbasedauthentication " rest ", which lets another host vouch for a user (in whatever Match block)"
        } else if (kw == "permitemptypasswords") {
          if (first != "no") print "R " at " sets permitemptypasswords " rest ", which lets an account with no password log in when password login is on (in whatever Match block)"
        } else if (kw == "authorizedkeysfile") {
          for (k = 1; k <= n; k++) if (tolower(A[k]) != "none" && A[k] != "") {
            if (A[k] ~ /[\t\r]/) { print "R " at " sets an AuthorizedKeysFile path holding a tab or carriage return, which the seal does not match (in whatever Match block)"; continue }
            print "W " A[k]
            ws = (A[k] ~ /[ \f\013]/)
            if (ws) print "S " at
            # A path ending in authorized_keys or authorized_keys2 is found by the walk below, or
            # by its lookup of those names in each directory, outside /proc, /sys, /dev and /run.
            if (A[k] !~ /^~/ && A[k] !~ /(^|\/)authorized_keys2?$/ && per_account(A[k])) {
              if (ws) print "R " at " sets AuthorizedKeysFile " A[k] ", a path per account holding whitespace: sshd -T prints the paths joined by spaces, so the seal cannot tell which accounts take it (in whatever Match block)"
              else print "Q " A[k] "\t" at
            }
          }
        }
      }' "$_hp" || echo "R config file $f cannot be read, so its text cannot be checked"
  done
}

TAB="$(printf '\t')"
CR="$(printf '\r')"
# A config file name from sshd's log this long or longer may have been cut there (config_text).
MAX_CONF_NAME=900

# Every account's sshd -T run, read: "A" for each account asked about, "D" for each read to the
# end, "R<tab><account><tab><refusal>" and "P <image path>" lines.
evaluate_sshd() {
  # || [ -n "$user" ]: a last line with no newline is an account too (glibc reads it).
  while IFS=: read -r user _ uid _ _ home _ || [ -n "$user" ]; do
    [ -n "$user" ] || continue
    case "$user" in
      *[!A-Za-z0-9._@\$-]*|-*) printf 'R\t%s\t%s\n' "$user" "an account name sshd -T cannot be asked about"; continue ;;
    esac
    echo A
    sshd_t "$user" | eval_account "$user" "$home" "$uid" | while IFS= read -r l; do
      case "$l" in
        'R '*) printf 'R\t%s\t%s\n' "$user" "${l#R }" ;;
        *) printf '%s\n' "$l" ;;
      esac
    done
  done < "$PASSWD"
}

SSHD_SETUP=""
HOSTKEY=""
CONFIG_EVAL=""
CONFIG_AKF=""
prepare_sshd
if [ -n "$SSHD_SETUP" ]; then
  SSHD_EVAL="R $SSHD_SETUP"
else
  CONFIG_EVAL="$(config_text)"
  CONFIG_AKF="$(printf '%s\n' "$CONFIG_EVAL" | awk 'substr($0, 1, 2) == "W " { print substr($0, 3) }')"
  SSHD_EVAL="$(evaluate_sshd)"
  # The whole-config check's refusals; and each AuthorizedKeysFile path in the text that names the
  # account (relative, or holding %u, %U or %h) unless every account's sshd -T gives it: one that
  # a Match block gives only some accounts, or none in /etc/passwd now, could be given to an
  # account added later, and would be expanded for no account here. sshd -T joins its paths with
  # spaces, so the paths are compared whole, and only while no path in the text holds whitespace.
  SSHD_EVAL="$SSHD_EVAL
$(printf '%s\n' "$CONFIG_EVAL" //sshd// "$SSHD_EVAL" | awk '
  $0 == "//sshd//" { s = 1; next }
  !s && /^R / { print; next }
  !s && /^S / { if (ws == "") ws = substr($0, 3); next }
  !s && /^Q / { t = index($0, "\t"); qw[++nq] = substr($0, 3, t - 3); qat[nq] = substr($0, t + 1); next }
  s && $0 == "A" { na++; next }
  s && /^K / { nw = split(substr($0, 3), w, / /); for (x = 1; x <= nw; x++) if (w[x] != "") has[na SUBSEP w[x]] = 1; next }
  END {
    for (j = 1; j <= nq; j++) {
      if (ws != "") {
        print "R " qat[j] " sets AuthorizedKeysFile " qw[j] ", a path per account, and " ws " sets an AuthorizedKeysFile path holding whitespace: sshd -T prints the paths joined by spaces, so the seal cannot tell whether every account in /etc/passwd takes it (in whatever Match block)"
        continue
      }
      for (a = 1; a <= na; a++) if (!((a SUBSEP qw[j]) in has)) break
      if (na == 0 || a <= na) print "R " qat[j] " sets AuthorizedKeysFile " qw[j] ", a path per account that sshd -T does not give every account in /etc/passwd (a Match block gives it to some of them or to none), so a key at it for an account added later that takes it would not be found (in whatever Match block)"
    }
  }')"
fi
# An account whose sshd -T output was not read to the end would drop its refusals: refuse.
_asked="$(printf '%s\n' "$SSHD_EVAL" | awk '$0 == "A" { n++ } END { print n + 0 }')"
_read="$(printf '%s\n' "$SSHD_EVAL" | awk '$0 == "D" { n++ } END { print n + 0 }')"
[ "$_asked" = "$_read" ] || SSHD_EVAL="$SSHD_EVAL
R sshd -T was read for $_read of $_asked accounts, so its config cannot be evaluated"
# The refusals, each once, with the accounts it holds for.
SSHD_REFUSED="$(printf '%s\n' "$SSHD_EVAL" | awk -F '\t' '
  $1 == "R" && NF >= 3 { if (!($3 in seen)) { seen[$3] = 1; order[++n] = $3; who[$3] = $2 } else who[$3] = who[$3] ", " $2; next }
  /^R / { m = substr($0, 3); if (!(m in seen)) { seen[m] = 1; order[++n] = m } }
  END { for (k = 1; k <= n; k++) print order[k] (order[k] in who ? " (accounts: " who[order[k]] ")" : "") }')"
# Every key file an account could be read from, other than root's authorized_keys, as image
# paths with $R in front.
KEY_FILES="$(printf '%s\n' "$SSHD_EVAL" | while IFS= read -r l; do
  case "$l" in 'P '*) printf '%s\n' "$R${l#P }" ;; esac
done | sort -u | while IFS= read -r p; do
  [ "$p" = "$KEEP_KEYS" ] || printf '%s\n' "$p"
done)"

# Every link (or file) that enables a cloud-init unit: systemd's .wants, .requires and
# .upholds entries and OpenRC's runlevel entries named cloud-*, as image paths with $R in front.
cloud_unit_links() {
  for f in "$R"/etc/systemd/system/*.wants/cloud-* "$R"/etc/systemd/system/*.requires/cloud-* \
      "$R"/etc/systemd/system/*.upholds/cloud-* \
      "$R"/usr/lib/systemd/system/*.wants/cloud-* "$R"/usr/lib/systemd/system/*.requires/cloud-* \
      "$R"/usr/lib/systemd/system/*.upholds/cloud-* \
      "$R"/lib/systemd/system/*.wants/cloud-* "$R"/lib/systemd/system/*.requires/cloud-* \
      "$R"/lib/systemd/system/*.upholds/cloud-* \
      "$R"/etc/runlevels/*/cloud-*; do
    if [ -e "$f" ] || [ -L "$f" ]; then printf '%s\n' "$f"; fi
  done
}

# Remove one path: <rm flags> <path>. With COVE_SEAL_ROOT set, a path whose parent directory
# resolves outside the root (a symlinked parent) is refused and left alone.
remove_path() {
  [ -e "$2" ] || [ -L "$2" ] || return 0
  parent_inside "$2" || { refuse "${2#"$R"} resolves outside COVE_SEAL_ROOT and was not removed"; return 0; }
  rm "$1" -- "$2"
}

# --- step 1: remove (not with --check) -----------------------------------------------------
if ! $CHECK_ONLY; then
  _list="$KEY_FILES"
  while IFS= read -r p; do
    [ -n "$p" ] && remove_path -f "$p"
  done <<EOF
$_list
EOF
  for d in instance instances seed; do remove_path -rf "$R/var/lib/cloud/$d"; done
  _list="$(cloud_unit_links)"
  while IFS= read -r p; do
    [ -n "$p" ] && remove_path -f "$p"
  done <<EOF
$_list
EOF
fi

# --- step 2: refuse ------------------------------------------------------------------------
FIND_FAILED="//find-failed//"
FIND_OUT="$(find "${R:-/}" \( -path "$R/proc" -o -path "$R/sys" -o -path "$R/dev" -o -path "$R/run" \) -prune \
    -o \( -name authorized_keys -o -name authorized_keys2 \) -print || echo "$FIND_FAILED")"
case "$FIND_OUT" in
  *"$FIND_FAILED"*) refuse "the walk for authorized_keys files failed, so the image cannot be checked" ;;
esac
FOUND="$(printf '%s\n' "$FIND_OUT" | sort | while IFS= read -r p; do
  [ "$p" = "$FIND_FAILED" ] || [ "$p" = "$KEEP_KEYS" ] || echo "${p#"$R"}"
done)"
refuse_each "$FOUND" "is an authorized-keys file; only root's /root/.ssh/authorized_keys may remain"

# The walk matches the names exactly. A case-insensitive directory (ext4 or tmpfs casefold, a vfat
# mount) opens a file named, for example, Authorized_Keys under the name authorized_keys, so each
# directory the walk visits is asked for both names through the filesystem's own lookup, and a
# name it opens that the walk did not list is refused.
DIRS_OUT="$(find "${R:-/}" \( -path "$R/proc" -o -path "$R/sys" -o -path "$R/dev" -o -path "$R/run" \) -prune \
    -o -type d -print || echo "$FIND_FAILED")"
case "$DIRS_OUT" in
  *"$FIND_FAILED"*) refuse "the walk for directories failed, so the image cannot be checked" ;;
esac
FOLDED="$(printf '%s\n' "$DIRS_OUT" | while IFS= read -r d; do
  [ -n "$d" ] && [ "$d" != "$FIND_FAILED" ] || continue
  for n in authorized_keys authorized_keys2; do
    if [ -e "${d%/}/$n" ] || [ -L "${d%/}/$n" ]; then printf '%s\n' "${d%/}/$n"; fi
  done
done)"
FOLDED="$(printf '%s\n' "$FIND_OUT" //lookup// "$FOLDED" | KEEP_KEYS="$KEEP_KEYS" R="$R" awk '
  $0 == "//lookup//" { s = 1; next }
  !s { listed[$0] = 1; next }
  $0 != "" && !($0 in listed) && $0 != ENVIRON["KEEP_KEYS"] { print substr($0, length(ENVIRON["R"]) + 1) }')"
refuse_each "$FOLDED" "opens as an authorized-keys file under a name the walk did not list (a case-insensitive directory); only root's /root/.ssh/authorized_keys may remain"

# A name holding a newline would be read as two lines by the walks above and in sshd's log of the
# config files it reads (one such file would not be read): refused. Unlike the walks above, this
# one does not skip /run: a config file sshd reads may sit there, so /run is walked too.
NL='
'
NL_OUT="$(find "${R:-/}" \( -path "$R/proc" -o -path "$R/sys" -o -path "$R/dev" \) -prune \
    -o -name "*${NL}*" -print || echo "$FIND_FAILED")"
case "$NL_OUT" in
  *"$FIND_FAILED"*) refuse "the walk for names holding a newline failed, so the image cannot be checked" ;;
  ?*) refuse "a file or directory name in the image holds a newline, so the image cannot be walked line by line" ;;
esac

NAMED="$(printf '%s\n' "$KEY_FILES" | while IFS= read -r p; do
  [ -n "$p" ] || continue
  if [ -e "$p" ] || [ -L "$p" ]; then echo "${p#"$R"}"; fi
done)"
refuse_each "$NAMED" "is a key file an account could be authorized from (a default ~/.ssh name or a path sshd resolves AuthorizedKeysFile to) and was not removed"

if $NO_ROOT_KEY; then
  if [ -e "$ROOT_KEYS" ] || [ -L "$ROOT_KEYS" ]; then
    refuse "/root/.ssh/authorized_keys is in the image, and a box ships no key"
  fi
else
  if [ ! -f "$ROOT_KEYS" ] || [ -L "$ROOT_KEYS" ]; then
    refuse "/root/.ssh/authorized_keys is not a regular file"
  elif ! cmp -s "$ROOT_KEYS" "$EXPECTED"; then
    refuse "/root/.ssh/authorized_keys is not exactly the expected key"
  fi
  if [ "$(wc -l < "$EXPECTED" | tr -d ' ')" != 1 ]; then
    refuse "the expected key file is not exactly one line"
  fi
fi

refuse_each "$SSHD_REFUSED" ""

[ -e "$R/etc/cloud/cloud-init.disabled" ] || refuse "/etc/cloud/cloud-init.disabled is missing, so a first boot could apply user-data"
for d in instance instances seed; do
  [ -e "$R/var/lib/cloud/$d" ] && refuse "/var/lib/cloud/$d is still in the image"
done
UNITS="$(cloud_unit_links | while IFS= read -r p; do echo "${p#"$R"}"; done)"
refuse_each "$UNITS" "enables a cloud-init unit"

if [ "$RC" -eq 0 ] && $NO_ROOT_KEY; then
  if $CHECK_ONLY; then echo "seal-authorized-keys: checked: no account has an authorized key"; else echo "seal-authorized-keys: sealed: no account has an authorized key"; fi
elif [ "$RC" -eq 0 ]; then
  if $CHECK_ONLY; then
    echo "seal-authorized-keys: checked: root's authorized_keys is the expected key alone"
  else
    echo "seal-authorized-keys: sealed: root's authorized_keys is the expected key alone"
  fi
fi
exit "$RC"
