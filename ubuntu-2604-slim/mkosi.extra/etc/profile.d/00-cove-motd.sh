#!/bin/bash
# Cove MOTD — display system info on interactive login via fastfetch
[[ $- == *i* ]] && command -v fastfetch >/dev/null 2>&1 && fastfetch --config /etc/cove/fastfetch.jsonc
