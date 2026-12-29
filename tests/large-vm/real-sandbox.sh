#!/bin/bash
# The browsers' own sandboxes, seen from outside (namespaces, seccomp) and as the browsers themselves see them.
set -euo pipefail
# shellcheck source=tests/large-vm/real.sh
. /run/vm-checks/real.sh
end() { pkill -KILL -u real || true; pkill -KILL -f /opt/cove/first-call/firefox || true; sleep 1; }
trap end EXIT
if grep -qx ID=ubuntu /etc/os-release; then
    [[ "$limited" = 1 ]] || fail "AppArmor's limit on user namespaces is off"
    if as real unshare -Urm mount -t tmpfs none /mnt 2> /dev/null; then fail "the limit doesn't limit"; fi
    echo "AppArmor's limit on user namespaces is on"
fi
for name in chromium chromium-headless-shell; do
    as real $name --headless --user-data-dir=/home/real/p-$name --remote-debugging-port=0 https://example.com > /run/out-$name 2>&1 &
    sandboxed real "--type=renderer"
    if pgrep -u real -af -- --no-sandbox; then fail "$name runs without its sandbox"; fi
    end
done
as real chromium --headless --user-data-dir=/home/real/p-dump --virtual-time-budget=5000 --dump-dom chrome://sandbox 2> /dev/null \
    | sed 's/<[^>]*>/ /g' | tr -s ' \n' ' ' | grep -oE 'Layer 1 Sandbox.*' | cut -c1-500 | tee /run/sandbox-page
grep -q "You are adequately sandboxed" /run/sandbox-page || fail "Chromium says it isn't sandboxed"

cat > /run/ask-firefox.py <<'P'
# Ask a Firefox started with --marionette what it knows about itself.
import json, socket, time
for _ in range(90):
    try: s = socket.create_connection(("127.0.0.1", 2828), 60); break
    except OSError: time.sleep(1)
f = s.makefile("rb"); n = 0
def read():
    size = b""
    while (c := f.read(1)) != b":": size += c
    return json.loads(f.read(int(size)))
def call(name, args):
    global n; n += 1
    m = json.dumps([0, n, name, args]).encode(); s.sendall(b"%d:%s" % (len(m), m)); r = read()
    if r[2]: raise SystemExit(f"{name}: {r[2]}")
    return r[3]
read(); call("WebDriver:NewSession", {}); call("Marionette:SetContext", {"value": "chrome"})
print(json.dumps(call("WebDriver:ExecuteScript", {"args": [], "script": """
  const i = k => Services.sysinfo.getProperty(k);
  return {version: Services.appinfo.version, updater: Services.policies.isAllowed("appUpdate"),
    namespaces: i("hasUserNamespaces"), seccomp: i("hasSeccompBPF"), content: i("canSandboxContent"),
    level: Cc["@mozilla.org/sandbox/sandbox-settings;1"].getService(Ci.mozISandboxSettings).effectiveContentSandboxLevel};"""})["value"]))
P
own=(); [[ "$limited" = 1 ]] || own=(own)
for copy in "${own[@]}" shared; do
    prog="$(find "$([[ $copy = own ]] && echo /home/real/$USERS || echo $SHARED)/firefox" -path '*/firefox/firefox' -type f)"
    as real mkdir "p-$copy"
    as real "$prog" --headless --no-remote --profile "/home/real/p-$copy" --marionette --remote-allow-system-access https://example.com > "/run/out-$copy" 2>&1 &
    said="$(timeout 180 python3 -I /run/ask-firefox.py)" || { tail -5 "/run/out-$copy"; fail "Firefox ($copy copy) doesn't answer"; }
    echo "Firefox, $copy copy: $said"
    jq -e --argjson up "$([[ $copy = own ]] && echo true || echo false)" '.updater == $up and .namespaces and .seccomp and .content and .level >= 4' <<< "$said" > /dev/null || fail "Firefox's own view"
    sandboxed real "-contentproc.* tab"
    end
done

for who in real root; do
    u=$who; [[ $who = real ]] || u=cove-browser
    as $who agent-browser open https://example.com > /run/out-ab 2>&1 || { cat /run/out-ab; fail "agent-browser as $who"; }
    title="$(as $who agent-browser get title 2>&1 | tail -1)"; [[ "$title" = *"Example Domain"* ]] || fail "agent-browser as $who says: $title"
    sandboxed $u "--type=renderer"
    if pgrep -u $u -af -- --no-sandbox; then fail "agent-browser as $who has no sandbox"; fi
    as $who agent-browser close > /dev/null 2>&1; echo "agent-browser as $who, hidden: $title"
done
