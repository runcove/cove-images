#!/bin/bash
# Rust for every user. rustup installs from a local copy of the release: its pinned manifest, and the parts
# fetched here by the checksums in it. The toolchain is called stable, so `rustup update` works in a VM.
# shellcheck source-path=SCRIPTDIR source=common.sh
. "$(dirname "$0")/common.sh"
# shellcheck source=/dev/null
. "$PINS/rust.env"
export HOME=/root CARGO_HOME=/usr/local/cargo RUSTUP_HOME=/usr/local/rustup
host=x86_64-unknown-linux-gnu components=(rustc cargo rust-std clippy rustfmt rust-analyzer)
mkdir "$tmp/dist"
fetch "$RUST_MANIFEST_URL" "$RUST_MANIFEST_SHA256" "$tmp/dist/channel-rust-stable.toml"
(cd "$tmp/dist" && sha256sum channel-rust-stable.toml > channel-rust-stable.toml.sha256)
python3 -I - "$tmp/dist/channel-rust-stable.toml" "$host" "${components[@]}" > "$tmp/parts" <<'P'
import sys, tomllib
manifest, host, *names = sys.argv[1:]
pkg = tomllib.load(open(manifest, "rb"))["pkg"]
for name in names:
    part = pkg.get(name) or pkg[name + "-preview"]
    print(part["target"][host]["xz_url"], part["target"][host]["xz_hash"])
P
while read -r url sha; do
    file="$tmp/${url#https://static.rust-lang.org/}"; mkdir -p "$(dirname "$file")"
    fetch "$url" "$sha" "$file"
done < "$tmp/parts"
fetch "$RUSTUP_URL" "$RUSTUP_SHA256" "$tmp/rustup-init"; chmod 755 "$tmp/rustup-init"
RUSTUP_DIST_SERVER="file://$tmp" "$tmp/rustup-init" -y --no-modify-path --profile minimal --default-toolchain stable -c clippy -c rustfmt -c rust-analyzer
"$CARGO_HOME/bin/rustup" set auto-self-update disable
[[ "$("$CARGO_HOME/bin/rustc" --version)" == "rustc $RUST_VERSION "* ]] || { echo "this is not the pinned Rust" >&2; exit 1; }
# Its makers' own licence texts and their list of the libraries in it: a copy that a VM's own `rustup update` leaves alone.
doc=/usr/share/doc/cove-tools/rust
install -d "$doc"
cp -r "$RUSTUP_HOME"/toolchains/stable-*/share/doc/. "$doc"
[[ -s "$doc/rust/COPYRIGHT.html" && -s "$doc/rust/COPYRIGHT-library.html" && -s "$doc/cargo/LICENSE-THIRD-PARTY" ]]
xz -9 "$doc"/rust/COPYRIGHT*.html
chmod -R a+rX,go-w "$RUSTUP_HOME" "$CARGO_HOME"
# Small wrappers, so that they also work without a login's environment.
for proxy in "$CARGO_HOME"/bin/*; do
    printf '%s\n' '#!/bin/sh' '# The shared Rust toolchain, see /etc/profile.d/09-cove-rust.sh.' \
        ": \"\${RUSTUP_HOME:=$RUSTUP_HOME}\"" 'export RUSTUP_HOME' \
        '# cargo finds cargo-clippy, cargo-fmt and rustc through PATH: append, never replace.' \
        ": \"\${PATH:=/usr/bin:/bin}\"" "PATH=\"\$PATH:$CARGO_HOME/bin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin\"" 'export PATH' \
        "exec $proxy \"\$@\"" > "/usr/local/bin/${proxy##*/}"
    chmod 0755 "/usr/local/bin/${proxy##*/}"
done
echo "RUSTUP_HOME=\"$RUSTUP_HOME\"" >> /etc/environment
printf '%s\n' ": \"\${RUSTUP_HOME:=$RUSTUP_HOME}\"" 'export RUSTUP_HOME' > /etc/profile.d/09-cove-rust.sh
