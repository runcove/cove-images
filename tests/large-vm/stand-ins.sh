#!/bin/bash
# To be read by the checks of the first-call programs. stand_ins <name...>: a server on this machine has a small
# script in each program's place, which names its version when asked, and else says how it was started and stays. While
# the file $S/wait is there, the server lets everybody wait. stand_ins_off puts everything back, also the program that
# the image has in that place.
S=/run/stand-ins F=/usr/local/libexec/cove/first-call; PINS=$F/pins
stand_ins() {
    local name PROGRAM VERSION
    mkdir -m 755 "$S" "$S/www"; cp -a "$PINS" "$S/pins"; : > "$S/requests"
    # Every user's stand-in writes here.
    chmod 1777 "$S"
    [[ ! -e /opt/cove/first-call ]] || mv /opt/cove/first-call /opt/cove/first-call.kept
    cat > "$S/server.py" <<'P'
import http.server, os, time
os.chdir("/run/stand-ins/www")
class H(http.server.SimpleHTTPRequestHandler):
    def do_GET(self):
        with open("../requests", "a") as f: f.write(self.path + "\n")
        while os.path.exists("../wait"): time.sleep(0.2)
        super().do_GET()
    def log_message(self, *a): pass
http.server.ThreadingHTTPServer(("127.0.0.1", 8099), H).serve_forever()
P
    setsid python3 -I "$S/server.py" < /dev/null > /dev/null 2>&1 & server=$!
    for name in "$@"; do
        # shellcheck source=/dev/null
        read -r PROGRAM VERSION < <(. "$PINS/$name.env"; echo "$PROGRAM" "$VERSION")
        mkdir -p "$(dirname "$S/tree/$name/$PROGRAM")"
        # first-call asks some programs for their version before it takes them (TRY).
        printf '#!/bin/bash\n[[ "$*" != --version ]] || { echo "%s (stand-in)"; exit; }\n' "$VERSION" > "$S/tree/$name/$PROGRAM"
        cat >> "$S/tree/$name/$PROGRAM" <<'P'
to="/run/stand-ins/said.$(basename "$0")"
# A mount in a namespace of its own: what a sandbox needs, and what AppArmor's limit refuses.
if unshare -Urm mount -t tmpfs none /mnt 2> /dev/null; then ns=yes; else ns=no; fi
printf 'user %s display %s namespaces %s\n%s\n' "$(id -un)" "${DISPLAY:-none}" "$ns" "$*" > "$to.new"; mv "$to.new" "$to"
[[ "$*" = *once* ]] || exec sleep 20
P
        chmod 755 "$S/tree/$name/$PROGRAM"
        tar -C "$S/tree/$name" -cf "$S/www/$name.tar" .
        printf 'KIND=tar UNPACK_TO= CURRENT= SIGNED= SIGNATURE= LATEST=\nURL=http://127.0.0.1:8099/%s.tar\nSHA256=%s\n' \
            "$name" "$(sha256sum < "$S/www/$name.tar" | cut -d' ' -f1)" >> "$PINS/$name.env"
    done
    for _ in {1..50}; do curl -fsS -o /dev/null http://127.0.0.1:8099/ 2> /dev/null && break; sleep 0.1; done
    : > "$S/requests"
}
stand_ins_off() {
    kill "$server"; rm -f "$PINS"/*; cp -a "$S/pins/." "$PINS/"; rm -rf "$S" /opt/cove/first-call
    [[ ! -e /opt/cove/first-call.kept ]] || mv /opt/cove/first-call.kept /opt/cove/first-call
}
