# shellcheck shell=sh
# Fall back to xterm-256color only when the passed TERM has no terminfo entry.
# Known TERMs (xterm-ghostty, xterm-kitty, alacritty, wezterm, tmux-256color,
# screen-256color, dumb) are preserved. Every command sent over SSH reads this
# file, so the usual places are looked at first: infocmp is a program to start.
_cove_known=""
case ${TERM:-} in
  "" | */* | .*) ;;
  *)
    for _cove_dir in "${TERMINFO:-/usr/share/terminfo}" "${HOME:-}/.terminfo" /etc/terminfo /lib/terminfo /usr/share/terminfo; do
      if [ -r "$_cove_dir/${TERM%"${TERM#?}"}/$TERM" ]; then _cove_known=1; break; fi
    done
    ;;
esac
if [ -z "$_cove_known" ] && ! infocmp "${TERM:-}" >/dev/null 2>&1; then
  export TERM=xterm-256color
fi
unset _cove_known _cove_dir
