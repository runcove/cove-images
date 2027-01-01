#!/bin/bash
# test-browser-run.sh: what stages/agents/browser-run says to another browser than the image's: refused before the run from the
# environment, the command line and a config file, and found among the running processes. Needs no browser.
set -euo pipefail
RUN="$(cd "$(dirname "$0")/../shared/large/stages/agents" && pwd)/browser-run" n=0
T="$(mktemp -d)"; trap 'rm -rf "${T:?}"' EXIT
ok() { n=$((n + 1)); echo "ok $n: $*"; }
fail() { echo "FAIL: $*"; cat "$T/log"; exit 1; }
mkdir -p "$T"/{home/.agent-browser,proc/sys/user,proc/sys/kernel}; echo 1000 > "$T/proc/sys/user/max_user_namespaces"
printf '#!/bin/sh\necho started "$@"\n' > "$T/browser"; chmod 755 "$T/browser"
run() { env -i PATH="$PATH" HOME="$T/home" COVE_BROWSER_RUN_TEST=1 COVE_BROWSER_RUN_PROC="$T/proc" COVE_BROWSER_RUN_WAIT=0 COVE_BROWSER_RUN_CONFIG="$T/none" \
    "${set[@]}" sh "$RUN" "$T/browser" "$@" > "$T/log" 2>&1; }
refused() { # <words> <argument...>
    local want="$1"; shift
    ! run "$@" || fail "not refused: ${set[*]} $*"
    grep -q "$want" "$T/log" && ! grep -q "^started" "$T/log" || fail "it started, or does not say: $want"
}
set=(); cfg="$T/home/.agent-browser/config.json"
for a in "open x" "-p browserbase open x" "--engine chrome open x"; do
    # shellcheck disable=SC2086
    run $a || fail "$a"; grep -q "^started $a" "$T/log" || fail "$a did not start"
done
ok "chrome, and a provider that is a service elsewhere, start"
for e in firefox lightpanda obscura; do
    refused "engine other than chrome" --engine "$e" open x; refused "engine other than chrome" open x "--engine=$e"
    set=("AGENT_BROWSER_ENGINE=$e"); refused "engine other than chrome" open x; set=()
done
for p in "-p ladybird" "--provider ladybird" "--provider=ladybird" "-p Ladybird"; do
    # shellcheck disable=SC2086
    refused "provider ladybird" $p open x
done
set=(AGENT_BROWSER_PROVIDER=ladybird); refused "provider ladybird" open x; set=()
ok "another engine and ladybird are refused from the command line and the environment"
echo '{"provider": "ladybird"}' > "$cfg"; refused "names ladybird" open x
echo '{"engine": "firefox"}' > "$cfg"; refused "sets engine" open x
echo '{"provider": "browserbase"}' > "$cfg"; run open x || fail "a service's provider in the config file"
rm "$cfg"
ok "and from a config file"

process() { # <pid> <parent> <daemon?> <argument...>
    local d="$T/proc/$1" parent="$2" daemon="$3"; shift 3
    mkdir -p "$d"; printf 'PPid:\t%s\nUid:\t4242\t4242\t4242\t4242\n' "$parent" > "$d/status"; printf '%s\0' "$@" > "$d/cmdline"
    if [[ "$daemon" = yes ]]; then printf 'AGENT_BROWSER_DAEMON=1\0' > "$d/environ"; else : > "$d/environ"; fi
}
check() { env -i PATH="$PATH" COVE_BROWSER_RUN_TEST=1 COVE_BROWSER_RUN_PROC="$T/proc" COVE_BROWSER_RUN_WAIT=0 sh "$RUN" --check-browsers 4242 > "$T/log" 2>&1; }
process 900001 1 yes /x/agent-browser
process 900002 900001 yes ffmpeg -i x
check || fail "ffmpeg is taken for a browser"
for other in "/usr/lib64/firefox/firefox --headless --remote-debugging-port 0 -no-remote about:blank" "/home/a/renamed --remote-debugging-port 0 -no-remote about:blank" \
    "/opt/ladybird/bin/ladybird-driver --port 4444" "/opt/ladybird/bin/WebDriver --port 4444" "lightpanda serve --host 127.0.0.1 --port 1" "/home/a/renamed serve --host 127.0.0.1 --port 1"; do
    # shellcheck disable=SC2086
    process 900002 900001 yes $other
    ! check || fail "not found: $other"
    grep -q "process 900002 .*another engine than chrome" "$T/log" || fail "it does not name the process: $other"
done
process 900001 1 no /usr/bin/bash
process 900002 900001 no /usr/lib64/firefox/firefox -no-remote
check || fail "a browser that agent-browser did not start is judged"
ok "a running one is found when agent-browser started it, under another name too, and no other program is"
echo "PASS: $n checks"
