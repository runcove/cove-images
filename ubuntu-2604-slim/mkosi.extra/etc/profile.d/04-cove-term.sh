# shellcheck shell=sh
# Fall back to xterm-256color only when the passed TERM has no terminfo entry.
# Known TERMs (xterm-ghostty, xterm-kitty, alacritty, wezterm, tmux-256color,
# screen-256color, dumb) are preserved.
if ! infocmp "${TERM:-}" >/dev/null 2>&1; then
  export TERM=xterm-256color
fi
