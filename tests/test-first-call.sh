#!/bin/bash
# test-first-call.sh: the programs that are fetched on their first call, against a stand-in server on this machine.
# Needs no internet and no root: python3, curl, gpg, gpgv, unzip, and unshare for the part as root.
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
T="$(mktemp -d)"; export HOME="$T/home" GNUPGHOME="$T/gpg"
trap 'kill "$server" 2>/dev/null; gpgconf --kill all 2>/dev/null; chmod -R u+w "$T"; rm -rf "$T"' EXIT
mkdir -p "$HOME" "$T/lib/pins" "$T/www"; mkdir -m 700 "$GNUPGHOME"
cp "$HERE/../shared/large/stages/agents/first-call/first-call" "$T/lib/"
echo "SYSTEM=$T/system" > "$T/lib/pins/places"
cat > "$T/server.py" <<'P'
import http.server, os, sys, time
os.chdir(sys.argv[1])
class H(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        open("../requests", "a").write(self.path + "\n")
        if self.path == "/slow":  # half of the file, then nothing
            self.send_response(200); self.send_header("Content-Length", "2000"); self.end_headers()
            self.wfile.write(b"x" * 1000); self.wfile.flush(); time.sleep(60); return
        if self.path == "/cut":  # half of the file, then the connection ends
            self.send_response(200); self.send_header("Content-Length", "2000"); self.end_headers()
            self.wfile.write(b"x" * 1000); return
        time.sleep(0.5); super().do_GET()
    def log_message(self, *a): pass
s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
open("../port", "w").write(str(s.server_port)); s.serve_forever()
P
python3 -I "$T/server.py" "$T/www" & server=$!
for _ in $(seq 50); do [[ ! -s "$T/port" ]] || break; sleep 0.1; done
W="http://127.0.0.1:$(cat "$T/port")"
gpg -q --batch --passphrase '' --quick-gen-key good; gpg -q --batch --passphrase '' --quick-gen-key other
gpg --export good > "$T/lib/pins/good.gpg"
# shellcheck disable=SC2016
printf '#!/bin/sh\necho "tool runs: $*"\n' > "$T/www/tool"
gpg -q --batch -u good --detach-sign -o "$T/www/tool.sig" "$T/www/tool"
gpg -q --batch -u other --detach-sign -o "$T/www/tool.bad" "$T/www/tool"
sum="$(sha256sum < "$T/www/tool" | cut -d' ' -f1)"
pin() { # <name> <address> <sha256> [more]
    printf 'TITLE=Tool MAKER=Maker VERSION=1 SIZE="1 KB" KIND=program PROGRAM=tool\nURL=%s SHA256=%s TERMS=https://terms.example\n%s\n' "$2" "$3" "${4:-}" > "$T/lib/pins/$1.env"
    ln -sf "$T/lib/first-call" "$T/$1"
}
mine="$HOME/.local/share/cove/first-call" n=0
ok() { n=$((n + 1)); echo "ok $n: $*"; }
fail() { echo "FAIL: $*"; cat "$T/err"; exit 1; }
empty() { [[ -z "$(find "$mine/$1" "$T/system/$1" -mindepth 1 ! -name lock 2>/dev/null)" ]]; }
refused() { # <name> <words>
    local rc=0; "$T/$1" > "$T/out" 2> "$T/err" || rc=$?
    [[ "$rc" -ne 0 && ! -s "$T/out" ]] || fail "$1 ended with $rc"
    grep -q "$2" "$T/err" || fail "$1 does not say: $2"
    empty "$1" || fail "$1 left something"
}
pin good "$W/tool" "$sum" "SIGNATURE=$W/tool.sig KEY=good.gpg"
[[ "$("$T/good" a "b c" 2> "$T/err")" = "tool runs: a b c" ]] || fail "good case"
{ grep -qF "$W/tool" "$T/err" && grep -q https://terms.example "$T/err"; } || fail "no address or terms"
: > "$T/requests"; [[ "$("$T/good" 2>&1)" = "tool runs: " && ! -s "$T/requests" ]] || fail "second call"
ok "fetched with address and terms, then run; the second call fetches nothing"
pin sum "$W/tool" "${sum//[0-9]/0}"; refused sum "wrong checksum"; ok "wrong checksum"
pin sig "$W/tool" "$sum" "SIGNATURE=$W/tool.bad KEY=good.gpg"; refused sig "signature is wrong"; ok "wrong signature"
pin nosig "$W/tool" "$sum" "SIGNATURE=$W/none KEY=good.gpg"; refused nosig "could not fetch"; ok "missing signature"
echo '{"checksum": "0000"}' > "$T/www/list"; gpg -q --batch -u good --detach-sign -o "$T/www/list.sig" "$T/www/list"
pin list "$W/tool" "$sum" "SIGNED=$W/list SIGNATURE=$W/list.sig KEY=good.gpg"; refused list "does not name this file"; ok "signed list without the file"
pin off "http://127.0.0.1:1/tool" "$sum"; refused off "internet connection"
pin off "$W/tool" "$sum"; [[ "$("$T/off" 2> "$T/err")" = "tool runs: " ]] || fail "retry"; ok "no network, and the next call works"
pin cut "$W/cut" "$sum"; refused cut "could not fetch"; ok "connection cut halfway"
pin slow "$W/slow" "$sum"; setsid "$T/slow" 2> "$T/err" & sleep 1.5
kill -KILL -- "-$!"; wait "$!" 2>/dev/null || true
[[ -n "$(find "$mine/slow" -name 'new.*')" ]] || fail "nothing was under way"
[[ ! -e "$mine/slow/1" ]] || fail "half a program"
pin slow "$W/tool" "$sum"; [[ "$("$T/slow" 2> "$T/err")" = "tool runs: " ]] || fail "after the kill"
[[ -z "$(find "$mine/slow" -name 'new.*')" ]] || fail "leftovers"; ok "killed halfway, and the next call works and tidies up"
pin two "$W/tool" "$sum"; : > "$T/requests"
"$T/two" > "$T/a" 2> "$T/err" & a=$!; "$T/two" > "$T/b" 2>> "$T/err"; wait "$a"
[[ "$(cat "$T/a" "$T/b" | sort -u)" = "tool runs: " && "$(grep -c /tool "$T/requests")" = 1 ]] || fail "two at once"; ok "two at once: one download, both run"
pin root "$W/tool" "$sum"; unshare -r "$T/root" > /dev/null 2> "$T/err" || fail "as root"
[[ -x "$T/system/root/1/tool" && ! -e "$mine/root" ]] || fail "root's place"
: > "$T/requests"; [[ "$("$T/root" 2>&1)" = "tool runs: " && ! -s "$T/requests" ]] || fail "root's copy"; ok "root installs for everybody"
chmod 555 "$T/system"; pin user "$W/tool" "$sum"; "$T/user" > /dev/null 2> "$T/err" || fail "as a user"
[[ -x "$mine/user/1/tool" && ! -e "$T/system/user" ]] || fail "a user's place"; ok "a user installs for himself only"
echo "PASS: $n checks"
