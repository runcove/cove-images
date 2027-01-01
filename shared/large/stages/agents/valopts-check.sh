#!/bin/bash
# valopts-check.sh <agent-browser|agent-desktop> <desktop-step-in>, with the tool's --help on standard input: exit 1 if
# it has an option with a value of its own that desktop-step-in doesn't know. Such a value would be taken for the command.
# An option whose value may be left out ("--restore [name]") can't be told apart there: the ones looked at are named here.
set -euo pipefail
tool=$1 optional=" --restore "
list="$(sed -n "s/^  $tool) valopts='\(.*\)' ;;\$/\1/p" "$2")"
[[ -n "$list" ]] || { echo "$2 has no options of $tool" >&2; exit 1; }
# "  -d, --depth <n>", "--timeout <ms>", "[--app <name>]", "--restore [name]", "--name=<x>"
found="$(grep -oE "(^|[][ ,|(\`])(-[a-zA-Z], )?--?[a-zA-Z][a-z0-9-]*[ =](<[^>]+>|\[[a-z][^]]*\])" | sed -E 's/^[][ ,|(`]//')" || true
[[ "$(wc -l <<< "$found")" -ge 5 ]] || { echo "the help of $tool does not look as it did: nothing can be read from it" >&2; exit 1; }
bad=""
while read -r line; do
    [[ "$line" != *'['* || "$optional" != *" $(grep -oE -- '--[a-z0-9-]+' <<< "$line" | head -1) "* ]] || continue
    for o in $(grep -oE -- '(^| )--?[a-zA-Z][a-z0-9-]*' <<< "${line%%[<[]*}"); do [[ " $list " = *" $o "* ]] || bad+=" $o"; done
done <<< "$found"
[[ -z "$bad" ]] || { echo "$tool has options with a value that desktop-step-in doesn't know:$(tr ' ' '\n' <<< "$bad" | sort -u | tr '\n' ' ')" >&2; exit 1; }
echo "$tool: desktop-step-in knows its $(tr ' ' '\n' <<< "$(grep -oE -- '--[a-z0-9-]+' <<< "$found")" | sort -u | grep -c .) options with a value"
