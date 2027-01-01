#!/usr/bin/env python3
"""update-pins.py: pin what the large images' stages take from outside the distribution's archive.

Usage: update-pins.py            (Linux x86_64, needs the network and uv; writes pins/ beside it)
       update-pins.py --arm64    the same versions for arm64; writes pins/arm64/. Run it after the first.

It writes the versions, addresses and checksums that stages/runtimes.yml then insists on: mise's
tools (mise.toml), Rust, and the Python packages of the keyring and of mise's Python. It takes the
newest releases older than COOLDOWN_HOURS. mise is the base images' own version. Read the diff
before you commit it: it is the list of what changes in the image.
"""
import datetime
import hashlib
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
PINS = HERE / "pins"
COOLDOWN_HOURS = 72
RUST = "https://static.rust-lang.org"

# Only for GitHub's limit of questions an hour, which the machines of its workflows share. It needs no right.
TOKEN = os.environ.get("VERSIONS_TOKEN", "")


def get(url):
    headers = {"User-Agent": "cove-pins"}
    request = urllib.request.Request(url, headers=headers)
    if url.startswith("https://api.github.com/") and TOKEN:
        request.add_unredirected_header("Authorization", f"Bearer {TOKEN}")  # For this server only.
    with urllib.request.urlopen(request, timeout=300) as r:
        return r.read()


def fetched(url, sha):
    data = get(url)
    if hashlib.sha256(data).hexdigest() != sha:
        sys.exit(f"update-pins: {url} does not have its published checksum")
    return data


def mise_lock(platform="linux-x64", before=None):
    """mise's lock for one platform. With the lock of another one before it, every version stays as it is there."""
    base = dict(re.findall(r"^(MISE_\w+)=(.*)$", (HERE.parent / "slim/pins/downloads.env").read_text(), re.M))
    with tempfile.TemporaryDirectory() as t:
        tmp = pathlib.Path(t)
        (tmp / "mise").write_bytes(fetched(base["MISE_URL"], base["MISE_SHA256"]))
        (tmp / "mise").chmod(0o755)
        (tmp / "p").mkdir()
        (tmp / "p/mise.toml").write_bytes((HERE / "mise.toml").read_bytes())
        if before:
            (tmp / "p/mise.lock").write_text(before)
        # Its own home and settings: nothing of this machine's mise.
        subprocess.run([tmp / "mise", "lock", "--platform", platform], cwd=tmp / "p", check=True, env={
            "PATH": os.environ["PATH"], "HOME": t, "MISE_DATA_DIR": f"{t}/data", "MISE_LOCKFILE": "1",
            "MISE_TRUSTED_CONFIG_PATHS": f"{t}/p", "MISE_SYSTEM_CONFIG_DIR": f"{t}/none", "MISE_YES": "1",
            **({"GITHUB_TOKEN": TOKEN} if TOKEN else {})})
        text = (tmp / "p/mise.lock").read_text()
    lock = tomllib.loads(text)["tools"]
    asked = tomllib.loads((HERE / "mise.toml").read_text())["tools"]
    bad = sorted(set(asked) ^ set(lock)) + [n for n, es in lock.items() for e in es
                                            if not re.fullmatch("sha(256|512):[0-9a-f]+", e.get(f"platforms.{platform}", {}).get("checksum", ""))]
    if bad:
        sys.exit(f"update-pins: no version with a checksum for: {', '.join(bad)}")
    return text


def rust():
    """rustup and the manifest of one Rust release, which holds the checksum of every part of it."""
    limit = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=COOLDOWN_HOURS)).date()
    stable = tomllib.loads(get(f"{RUST}/dist/channel-rust-stable.toml").decode())
    version = stable["pkg"]["rust"]["version"].split()[0]
    major, minor, _ = map(int, version.split("."))
    if datetime.date.fromisoformat(stable["date"]) > limit:
        version = f"{major}.{minor - 1}.0"
    manifest = f"{RUST}/dist/channel-rust-{version}.toml"
    sha = hashlib.sha256(get(manifest)).hexdigest()
    if get(manifest + ".sha256").split()[0].decode() != sha:
        sys.exit("update-pins: Rust's manifest does not have its published checksum")
    rustup = tomllib.loads(get(f"{RUST}/rustup/release-stable.toml").decode())["version"]
    url = f"{RUST}/rustup/archive/{rustup}/x86_64-unknown-linux-gnu/rustup-init"
    rustup_sha = get(url + ".sha256").split()[0].decode()
    fetched(url, rustup_sha)
    return (f"# Written by update-pins.py.\nRUST_VERSION={version}\nRUST_MANIFEST_URL={manifest}\nRUST_MANIFEST_SHA256={sha}\n"
            f"RUSTUP_URL={url}\nRUSTUP_SHA256={rustup_sha}\n")


def wheels(names, python):
    """The packages and all they need, one version and its checksums each, as pip reads them."""
    return subprocess.run(["uv", "pip", "compile", "--quiet", "--no-config", "--generate-hashes", "--no-header", "--no-annotate", "--only-binary", ":all:",
                           "--python-platform", "x86_64-manylinux_2_28", "--python-version", python, "--exclude-newer", f"PT{COOLDOWN_HOURS}H", "-"],
                          input="\n".join(names), text=True, capture_output=True, check=True).stdout


def arm64():
    """arm64's downloads of the versions that pins/ names. No version moves here, and Rust's manifest is the same file."""
    before = (PINS / "mise.lock").read_text()
    lock = mise_lock("linux-arm64", before)
    here, there = ({n: [e["version"] for e in es] for n, es in tomllib.loads(t)["tools"].items()} for t in (before, lock))
    if here != there:
        sys.exit(f"update-pins: arm64 has other versions: {there}, not {here}")
    env = (PINS / "rust.env").read_text()
    url = re.search("^RUSTUP_URL=(.*)$", env, re.M)[1]
    new = url.replace("x86_64", "aarch64")
    sha = get(new + ".sha256").split()[0].decode()
    fetched(new, sha)
    folder = PINS / "arm64"
    folder.mkdir(exist_ok=True)
    (folder / "mise.lock").write_text(lock)
    (folder / "rust.env").write_text(re.sub("^RUSTUP_SHA256=.*$", f"RUSTUP_SHA256={sha}", env.replace(url, new), flags=re.M))


def main():
    if sys.argv[1:] == ["--arm64"]:
        return arm64()
    if sys.argv[1:]:
        sys.exit(__doc__)
    new = {"mise.lock": mise_lock(), "rust.env": rust(), "keyring.txt": wheels(["keyring", "keyrings.alt"], "3.12"),
           "pip.txt": wheels(["pip"], "3.12")}
    PINS.mkdir(exist_ok=True)
    for name, text in new.items():
        (PINS / name).write_text(text)


if __name__ == "__main__":
    main()
