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
        if self.path == "/tool": time.sleep(0.5)  # so that two calls at once do meet
        super().do_GET()
    def log_message(self, *a): pass
s = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
open("../port", "w").write(str(s.server_port)); s.serve_forever()
P
python3 -I "$T/server.py" "$T/www" & server=$!
for _ in $(seq 50); do [[ ! -s "$T/port" ]] || break; sleep 0.1; done
W="http://127.0.0.1:$(cat "$T/port")"
gpg -q --batch --passphrase '' --quick-gen-key good; gpg -q --batch --passphrase '' --quick-gen-key other
gpg --export good > "$T/lib/pins/good.gpg"
print() { gpg --with-colons --list-keys "$1" | sed -n 's/^fpr:*\([0-9A-F]*\):$/\1/p' | head -1; }
good="FINGERPRINT=$(print good)"; other="FINGERPRINT=$(print other)"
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
[[ "${BASH_SOURCE[0]}" = "$0" ]] || return 0 # test-first-call-renew.sh reads only what is above
pin good "$W/tool" "$sum" "SIGNATURE=$W/tool.sig KEY=good.gpg $good"
[[ "$("$T/good" a "b c" 2> "$T/err")" = "tool runs: a b c" ]] || fail "good case"
{ grep -qF "$W/tool" "$T/err" && grep -q https://terms.example "$T/err"; } || fail "no address or terms"
: > "$T/requests"; [[ "$("$T/good" 2>&1)" = "tool runs: " && ! -s "$T/requests" ]] || fail "second call"
ok "fetched with address and terms, then run; the second call fetches nothing"
[[ "$(stat -c %a "$mine/good/lock")" = 600 ]] || fail "others can open the lock, and hold it"
ok "nobody else can open the lock"
pin sum "$W/tool" "${sum//[0-9]/0}"; refused sum "wrong checksum"; ok "wrong checksum"
pin sig "$W/tool" "$sum" "SIGNATURE=$W/tool.bad KEY=good.gpg $good"; refused sig "signature is wrong"; ok "wrong signature"
pin nosig "$W/tool" "$sum" "SIGNATURE=$W/none KEY=good.gpg $good"; refused nosig "could not fetch"; ok "missing signature"
echo '{"checksum": "0000"}' > "$T/www/list"; gpg -q --batch -u good --detach-sign -o "$T/www/list.sig" "$T/www/list"
pin list "$W/tool" "$sum" "SIGNED=$W/list SIGNATURE=$W/list.sig KEY=good.gpg $good"; refused list "does not name this file"; ok "signed list without the file"
pin off "http://127.0.0.1:1/tool" "$sum"; refused off "internet connection"
pin off "$W/tool" "$sum"; [[ "$("$T/off" 2> "$T/err")" = "tool runs: " ]] || fail "retry"; ok "no network, and the next call works"
pin cut "$W/cut" "$sum"; refused cut "could not fetch"; ok "connection cut halfway"
pin slow "$W/slow" "$sum"; setsid "$T/slow" 2> "$T/err" &
# Until the download is under way: a busy machine takes longer to start it. The server holds it for a minute.
for _ in $(seq 300); do [[ -z "$(find "$mine/slow" -name 'new.*' 2> /dev/null)" ]] || break; sleep 0.1; done
kill -KILL -- "-$!"; wait "$!" 2>/dev/null || true
[[ -n "$(find "$mine/slow" -name 'new.*')" ]] || fail "nothing was under way"
[[ ! -e "$mine/slow/1" ]] || fail "half a program"
pin slow "$W/tool" "$sum"; [[ "$("$T/slow" 2> "$T/err")" = "tool runs: " ]] || fail "after the kill"
[[ -z "$(find "$mine/slow" -name 'new.*')" ]] || fail "leftovers"; ok "killed halfway, and the next call works and tidies up"
pin firefox "$W/tool" "$sum"; ln -s "$T/lib/first-call" "$T/x-www-browser"
[[ "$("$T/x-www-browser" 2> "$T/err")" = "tool runs: " ]] || fail "x-www-browser"; ok "the desktop's name for the browser is Firefox"
pin two "$W/tool" "$sum"; : > "$T/requests"
"$T/two" > "$T/a" 2> "$T/err" & a=$!; "$T/two" > "$T/b" 2>> "$T/err"; wait "$a"
[[ "$(cat "$T/a" "$T/b" | sort -u)" = "tool runs: " && "$(grep -c /tool "$T/requests")" = 1 ]] || fail "two at once"; ok "two at once: one download, both run"
pin root "$W/tool" "$sum"; unshare -r "$T/root" > /dev/null 2> "$T/err" || fail "as root"
[[ -x "$T/system/root/1/tool" && ! -e "$mine/root" ]] || fail "root's place"
: > "$T/requests"; [[ "$("$T/root" 2>&1)" = "tool runs: " && ! -s "$T/requests" ]] || fail "root's copy"; ok "root installs for everybody"
# The caller is root, and HOME is that of a user who put something there.
mkdir -p "$mine/planted/1" "$T/bin"; printf '#!/bin/sh\necho planted\n' | tee "$mine/planted/1/tool" "$T/bin/curl" > /dev/null; chmod 755 "$mine/planted/1/tool" "$T/bin/curl"
printf 'output = "%s/curlrc-was-read"\n' "$T" > "$HOME/.curlrc"
# shellcheck disable=SC2016 # for the shell that must not read it
echo 'touch "$HOME/bash-env-was-read"' > "$HOME/env"
pin planted "$W/tool" "$sum"
got="$(BASH_ENV="$HOME/env" TAR_OPTIONS=--version PATH="$T/bin:$PATH" unshare -r "$T/planted" 2> "$T/err")" || fail "root with a user's HOME"
[[ "$got" = "tool runs: " && -x "$T/system/planted/1/tool" ]] || fail "root ran $got"
[[ ! -e "$T/curlrc-was-read" && ! -e "$HOME/bash-env-was-read" ]] || fail "root read a user's settings"
[[ "$("$T/planted" 2> "$T/err")" = "tool runs: " ]] || fail "the shared copy comes first"
rm "$HOME/.curlrc"; ok "root with a user's HOME runs only the shared copy, and reads nothing there"
chmod 555 "$T/system"; pin user "$W/tool" "$sum"; "$T/user" > /dev/null 2> "$T/err" || fail "as a user"
[[ -x "$mine/user/1/tool" && ! -e "$T/system/user" ]] || fail "a user's place"; ok "a user installs for himself only"
# The maker's current version, by his signed list
release() { # <version in the address> <version in the list> [key]
    local d="$T/www/r/$1/linux"; mkdir -p "$d"; printf '{"NOW":"%s"}\n' "$1" > "$T/www/now"
    printf '#!/bin/sh\necho "version %s"\n' "$2" > "$T/tool"; chmod 755 "$T/tool"; tar -C "$T" -cJf "$d/tool-$2.tar.xz" tool
    { echo "$(sha256sum < "$d/tool-$2.tar.xz" | cut -d' ' -f1)  linux/tool-$2.tar.xz"; echo "${sum}  update/linux/tool-9.9.tar.xz"; } > "$T/www/r/$1/SUMS"
    rm -f "$T/www/r/$1/SUMS.asc"; gpg -q --batch -u "${3:-good}" --armor --detach-sign -o "$T/www/r/$1/SUMS.asc" "$T/www/r/$1/SUMS"
}
latest() { # <name> [more]
    pin "$1" "" "" "KIND=tar VERSION=162.0 LATEST=$W/now LATEST_KEY=NOW RELEASES=$W/r LIST=SUMS FILE_BEFORE=linux/tool- FILE_AFTER=.tar.xz KEY=good.gpg $good NO_UPDATER=d/policies.json ${2:-}"
}
chmod 755 "$T/system"
release 161.0.2 161.0.2; latest old; refused old "nothing below 162.0 is accepted"; ok "an old list, rightly signed"
release 163.0 161.0.2; latest liar; refused liar "is of version 161.0.2"; ok "an old list under a new address"
release 163.0 163.0 other; latest key; refused key "signature on the list of checksums is wrong"; ok "a list signed with another key"
release 163.0 163.0; latest finger "$other"; refused finger "signature on the list"; ok "a key without the expected fingerprint"
echo "$sum  linux/tool-163.0.tar.xz" >> "$T/www/r/163.0/SUMS"; latest changed; refused changed "signature on the list"; ok "a list changed after it was signed"
release 163.0 163.0; echo x >> "$T/www/r/163.0/linux/tool-163.0.tar.xz"; latest file; refused file "wrong checksum"; ok "another file than the list names"
release 162.0.2 162.0.2; latest new; [[ "$("$T/new" 2> "$T/err")" = "version 162.0.2" ]] || fail "a newer version"
grep -q "updates itself" "$T/err" && [[ ! -e "$mine/new/162.0.2/d" ]] || fail "a user's own copy has no updater"
release 162.0.10 162.0.10; : > "$T/requests"
[[ "$("$T/new" 2> "$T/err")" = "version 162.0.2" && ! -s "$T/requests" ]] || fail "it asked again"
"$T/lib/first-call" --renew new > /dev/null 2> "$T/err"; [[ "$("$T/new")" = "version 162.0.10" && ! -e "$mine/new/162.0.2" ]] || fail "renewed"
ok "a newer version is taken, stays, and is renewed when asked"
unshare -r "$T/new" > "$T/out" 2> "$T/err"; grep -q "first-call --renew new" "$T/err" || fail "root isn't told how to renew"
grep -q DisableAppUpdate "$T/system/new/162.0.10/d/policies.json" || fail "root's copy asks for updates"; ok "root's copy: no updater, and how to renew it"
chmod 755 "$T/system"; printf 'SYSTEM=%s\nlimited=1\nSUDO=(unshare -r)\n' "$T/system" > "$T/lib/pins/places"
pin browser "$W/tool" "$sum" SANDBOX=1; "$T/browser" > /dev/null 2> "$T/err" || fail "a browser under the limit"
[[ -x "$T/system/browser/1/tool" && ! -e "$mine/browser" ]] || fail "a browser's place"; grep -q "AppArmor" "$T/err" || fail "no reason"
pin other "$W/tool" "$sum"; "$T/other" > /dev/null 2> "$T/err" || fail "another program under the limit"
[[ -x "$mine/other/1/tool" && ! -e "$T/system/other" ]] || fail "another program's place"
echo 'SUDO=(false)' >> "$T/lib/pins/places"; pin denied "$W/tool" "$sum" SANDBOX=1; refused denied "run this once as root"
ok "where user namespaces are limited, root fetches a browser, and only that"
echo "PASS: $n checks"
