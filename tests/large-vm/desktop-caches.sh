#!/bin/bash
# The caches of fonts and icons that came with the image count: both go by file times, which the build sets (shared/tools/file-times.py).
# Else each program makes the fonts' anew at its start, and GTK passes over the icons'. Before the desktop is on for the first time.
set -euo pipefail
caches() { find /var/cache/fontconfig /usr/lib/fontconfig/cache -name "*.cache-*" -printf "%p %T@ %s\n" 2> /dev/null | sort; }
# What fc-cache says is no proof: it may make a cache anew on its way and call it valid then.
before="$(caches || true)"; [[ -n "$before" ]] || { echo "the image has no caches of fonts"; exit 1; }
fc-cache -s
diff <(echo "$before") <(caches || true) || { echo "these caches of fonts didn't count"; exit 1; }
n=0
for cache in /usr/share/icons/*/icon-theme.cache; do
    [[ -e "$cache" ]] || continue
    n=$((n + 1)); [[ ! "${cache%/*}" -nt "$cache" ]] || { echo "$cache is older than its folder, and GTK passes over it"; exit 1; }
done
[[ "$n" -gt 0 ]] || { echo "the image has no cache of icons"; exit 1; }
echo "$(wc -l <<< "$before") caches of fonts, $n of icons"
