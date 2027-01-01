# shellcheck shell=sh
# Start (almost) no programs in the profile files the distro ships. bash reads
# /etc/profile.d for each command sent over SSH too, and on a busy host each
# program waits for a processor.
# Here shell builtins give the same variables and aliases. The files named in
# cove_profile_skip are then left out by the one line that few-programs.sh puts
# into the loop of /etc/profile, /etc/bashrc and /etc/zshrc. Whenever a value is not
# plainly known, the distro's own file runs as before. Delete this file to get the
# distro's files back.
cove_profile_skip=""

# debuginfod.sh leaves variables alone that are set: read its files here.
if [ -r /etc/profile.d/debuginfod.sh ]; then
  if [ -z "${DEBUGINFOD_URLS:-}" ]; then
    _cove_v=""
    for _cove_f in /etc/debuginfod/*.urls; do
      [ -r "$_cove_f" ] || continue
      while IFS= read -r _cove_l; do _cove_v="$_cove_v$_cove_l "; done <"$_cove_f"
      _cove_v="$_cove_v$_cove_l"
    done
    [ -z "$_cove_v" ] || export DEBUGINFOD_URLS="$_cove_v"
  fi
  if [ -z "${DEBUGINFOD_IMA_CERT_PATH:-}" ]; then
    _cove_v=""
    for _cove_f in /etc/debuginfod/*.certpath; do
      [ -r "$_cove_f" ] || continue
      while IFS= read -r _cove_l; do _cove_v="$_cove_v$_cove_l:"; done <"$_cove_f"
      _cove_v="$_cove_v$_cove_l"
    done
    [ -z "$_cove_v" ] || export DEBUGINFOD_IMA_CERT_PATH="$_cove_v"
  fi
fi

# lang.sh asks `locale` whether the locale exists and takes LANG from
# /etc/locale.conf when none was passed. Skipped when each locale passed is
# installed and locale.conf holds LANG only.
if [ -r /etc/profile.d/lang.sh ]; then
  _cove_ok=1 _cove_v=""
  if [ -n "${LC_ALL:-}${LOCPATH:-}" ] || [ "${TERM:-}" = linux ] || [ -f "${HOME:-}/.i18n" ]; then _cove_ok=""; fi
  for _cove_l in "${LANG:-}" "${LC_CTYPE:-}" "${LC_NUMERIC:-}" "${LC_TIME:-}" "${LC_COLLATE:-}" \
    "${LC_MONETARY:-}" "${LC_MESSAGES:-}" "${LC_PAPER:-}" "${LC_NAME:-}" "${LC_ADDRESS:-}" \
    "${LC_TELEPHONE:-}" "${LC_MEASUREMENT:-}" "${LC_IDENTIFICATION:-}"; do
    case $_cove_l in
      "" | C | POSIX | C.UTF-8) ;;
      */*) _cove_ok="" ;;
      *.UTF-8) [ -d "/usr/lib/locale/${_cove_l%.UTF-8}.utf8" ] || _cove_ok="" ;;
      *) _cove_ok="" ;;
    esac
  done
  if [ -n "$_cove_ok" ] && [ -f /etc/locale.conf ]; then
    while IFS= read -r _cove_l || [ -n "$_cove_l" ]; do
      case $_cove_l in
        "" | "#"*) ;;
        LANG=*)
          _cove_v=${_cove_l#LANG=}
          case $_cove_v in \"*\") _cove_v=${_cove_v#\"} _cove_v=${_cove_v%\"} ;; esac
          case $_cove_v in "" | *[!A-Za-z0-9_.@-]*) _cove_ok="" ;; esac
          ;;
        *) _cove_ok="" ;;
      esac
    done </etc/locale.conf
  fi
  if [ -n "$_cove_ok" ]; then
    [ -z "$_cove_v" ] || export LANG="${LANG:-$_cove_v}"
    cove_profile_skip="$cove_profile_skip lang.sh"
  fi
fi

# These files only set aliases, which only an interactive shell needs.
case $- in
  *i*)
    _cove_ok=1
    if [ -r /etc/GREP_COLORS ]; then
      while IFS= read -r _cove_l || [ -n "$_cove_l" ]; do
        case $_cove_l in [Cc][Oo][Ll][Oo][Rr]*[Nn][Oo][Nn][Ee]*) _cove_ok="" ;; esac
      done </etc/GREP_COLORS
    fi
    for _cove_f in "" z xz; do
      [ -r "/etc/profile.d/color${_cove_f}grep.sh" ] || continue
      cove_profile_skip="$cove_profile_skip color${_cove_f}grep.sh"
      [ -n "$_cove_ok" ] || continue
      case $_cove_f in
        "") alias grep='grep --color=auto' egrep='grep -E --color=auto' fgrep='grep -F --color=auto' ;;
        z) alias zgrep='zgrep --color=auto' zegrep='zegrep --color=auto' zfgrep='zfgrep --color=auto' ;;
        xz) alias xzgrep='xzgrep --color=auto' xzegrep='xzegrep --color=auto' xzfgrep='xzfgrep --color=auto' ;;
      esac
    done
    if [ -r /etc/profile.d/which2.sh ]; then
      if [ -n "${BASH_VERSION:-}" ]; then
        cove_profile_skip="$cove_profile_skip which2.sh"
        alias which='(alias; declare -f) | /usr/bin/which --tty-only --read-alias --read-functions --show-tilde --show-dot'
      elif [ -n "${ZSH_VERSION:-}" ]; then
        cove_profile_skip="$cove_profile_skip which2.sh"
        alias which='alias | /usr/bin/which --tty-only --read-alias --show-tilde --show-dot'
      fi
    fi
    ;;
  *) cove_profile_skip="$cove_profile_skip colorgrep.sh colorzgrep.sh colorxzgrep.sh which2.sh" ;;
esac
unset _cove_f _cove_l _cove_ok _cove_v
