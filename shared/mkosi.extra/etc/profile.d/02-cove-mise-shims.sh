# shellcheck shell=sh
# Put mise's shims back on PATH for every login shell, interactive or not.
# 02-cove-starship.sh returns early for anything but an interactive bash.
case ":$PATH:" in
  *":/usr/local/share/mise/shims:"*) ;;
  *) export PATH="/usr/local/share/mise/shims:$PATH" ;;
esac
