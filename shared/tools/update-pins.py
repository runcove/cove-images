#!/usr/bin/env python3
"""update-pins.py: pin what the slim image takes from outside the distribution's archive.

Usage: update-pins.py            (Linux x86_64, needs the network and gpg; writes slim/pins/)
       update-pins.py --arm64    the same versions for arm64; writes arm64/pins/. Run it after the first.
       update-pins.py --check    do both fit what is asked for, with the same versions? The build runs this first

For mise and its tools, uv, its Python and its tools, Vault and pip it writes one version and one sha256
each, which the build then insists on (slim/mkosi.prepare.chroot). It takes the newest
release that is older than the recipe's cooldown (COOLDOWN_HOURS in pins/choices.env), and refuses
a download whose bytes do not have the published checksum; Vault's list of checksums must be signed
with HashiCorp's key. For each it also pins the licence files
at the root of its source at that version (licences.tsv). Run licences/libraries.py after it: the
build refuses new programs without the licence texts of their libraries. Read the diff before you commit it: it is
the list of what changes in the image.
"""
import concurrent.futures
import datetime
import hashlib
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import tomllib
import urllib.request

SLIM = pathlib.Path(__file__).resolve().parent.parent / "slim"
PINS, MISE = SLIM / "pins", SLIM / "mkosi.skeleton/etc/mise/config.toml"
ARM64 = SLIM.parent / "arm64/pins"
MISE_KEY, MISE_ARM64 = "platforms.linux-x64", "platforms.linux-arm64"
# The primary key in https://www.hashicorp.com/.well-known/pgp-key.txt.
HASHICORP_KEY = "C874011F0AB405110D02105534365D9472D7468F"

# Only for GitHub's limit of questions an hour, which the machines of its workflows share. It needs no right.
TOKEN = os.environ.get("VERSIONS_TOKEN", "")


def get(url):
    headers = {"User-Agent": "cove-pins"}
    request = urllib.request.Request(url, headers=headers)
    if url.startswith("https://api.github.com/") and TOKEN:
        request.add_unredirected_header("Authorization", f"Bearer {TOKEN}")  # For this server only.
    with urllib.request.urlopen(request, timeout=120) as r:
        return r.read()


def published(sums, name):
    """The sha256 a checksum list gives for a file name."""
    found = [line.split()[0] for line in sums.decode().splitlines() if line.split()[1:] and line.split()[1].lstrip("*./") == name]
    if len(found) != 1:
        sys.exit(f"update-pins: no single checksum for {name}")
    return found[0]


def fetched(url, sha):
    data = get(url)
    if hashlib.sha256(data).hexdigest() != sha:
        raise SystemExit(f"update-pins: {url} does not have its published checksum")
    return data


def vault(version, machine="amd64"):
    """The address and sha256 of a Vault release, from the checksum list HashiCorp signed."""
    base, name = f"https://releases.hashicorp.com/vault/{version}", f"vault_{version}_linux_{machine}.zip"
    sums = get(f"{base}/vault_{version}_SHA256SUMS")
    with tempfile.TemporaryDirectory() as t:
        tmp = pathlib.Path(t)
        (tmp / "sums").write_bytes(sums)
        (tmp / "sig").write_bytes(get(f"{base}/vault_{version}_SHA256SUMS.sig"))
        (tmp / "key").write_bytes(get("https://www.hashicorp.com/.well-known/pgp-key.txt"))
        gpg = ["gpg", "--homedir", t, "--batch", "--quiet", "--no-autostart"]
        subprocess.run([*gpg, "--import", tmp / "key"], check=True, capture_output=True)
        done = subprocess.run([*gpg, "--status-fd", "1", "--verify", tmp / "sig", tmp / "sums"], check=False, capture_output=True, text=True)
    # The last word of VALIDSIG is the primary key's fingerprint, whichever subkey signed.
    signed = re.findall(r"^\[GNUPG:\] VALIDSIG .* ([0-9A-F]{40})$", done.stdout, re.M)
    if done.returncode or signed != [HASHICORP_KEY]:
        sys.exit(f"update-pins: the checksums of Vault {version} are not signed with HashiCorp's key")
    sha = published(sums, name)
    fetched(f"{base}/{name}", sha)
    return f"{base}/{name}", sha


def licences(name, url):
    """A line for each licence file of a download: name, file, sha256, URL, from the source at its tag."""
    if glab := re.match(r"https://gitlab\.com/(gitlab-org/cli)/-/releases/([^/]+)/", url):
        found = {"LICENSE": f"https://gitlab.com/{glab[1]}/-/raw/{glab[2]}/LICENSE"}
    else:
        repo, tag = re.match(r"https://github\.com/([^/]+/[^/]+)/releases/download/([^/]+)/", url).groups()
        found = {f["name"]: f["download_url"] for f in json.loads(get(f"https://api.github.com/repos/{repo}/contents/?ref={tag}"))
                 if f["type"] == "file" and re.match(r"(UN)?LICEN[CS]E|COPYING|NOTICE|THIRD.?PARTY", f["name"], re.I)}
    if not found:
        sys.exit(f"update-pins: {name} has no licence file in its source")
    return "".join(f"{name}\t{f}\t{hashlib.sha256(get(u)).hexdigest()}\t{u}\n" for f, u in sorted(found.items()))


def choices():
    lines = (PINS / "choices.env").read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if line and not line.startswith("#"))


def pin_env(folder):
    return dict(line.split("=", 1) for line in (folder / "downloads.env").read_text().splitlines() if not line.startswith("#"))


def mise_lock(program, platform, before=None):
    """mise's lock for one platform. With the lock of another one before it, every version stays as it is there."""
    with tempfile.TemporaryDirectory() as t:
        tmp = pathlib.Path(t)
        (tmp / "mise").write_bytes(program)
        (tmp / "mise").chmod(0o755)
        (tmp / "p").mkdir()
        (tmp / "p/mise.toml").write_bytes(MISE.read_bytes())
        if before:
            (tmp / "p/mise.lock").write_text(before)
        # Its own home and settings: nothing of this machine's mise.
        subprocess.run([tmp / "mise", "lock", "--platform", platform], cwd=tmp / "p", check=True, env={
            "PATH": os.environ["PATH"], "HOME": t, "MISE_DATA_DIR": f"{t}/data", "MISE_LOCKFILE": "1",
            "MISE_TRUSTED_CONFIG_PATHS": f"{t}/p", "MISE_SYSTEM_CONFIG_DIR": f"{t}/none", "MISE_YES": "1",
            **({"GITHUB_TOKEN": TOKEN} if TOKEN else {})})
        return (tmp / "p/mise.lock").read_text()


def fetched_tools(lock, key):
    """[(name, url)] of a lock's tools, after a look at the checksum of each download."""
    files = []
    for name, entries in tomllib.loads(lock)["tools"].items():
        for e in entries:
            kind, _, sha = e.get(key, {}).get("checksum", "").partition(":")
            if kind != "sha256":
                sys.exit(f"update-pins: {name} has no sha256 for {key}")
            files.append((name, e[key]["url"], sha))
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        for _ in pool.map(lambda f: fetched(*f[1:]), files):
            pass
    return [f[:2] for f in files]


def write_env(folder, **values):
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "downloads.env").write_text("# Written by update-pins.py.\n" + "".join(f"{k}={v}\n" for k, v in values.items()))


def arm64():
    """arm64's downloads of the versions that slim/pins names. No version moves here."""
    env = pin_env(PINS)
    mise_url = env["MISE_URL"].replace("linux-x64", "linux-arm64")
    base, name = mise_url.rsplit("/", 1)
    mise_sha = published(get(f"{base}/SHASUMS256.txt"), name)
    fetched(mise_url, mise_sha)
    uv_url = env["UV_URL"].replace("x86_64", "aarch64")
    uv_sha = published(get(uv_url + ".sha256"), uv_url.rsplit("/", 1)[1])
    fetched(uv_url, uv_sha)
    uv, version = uv_url.split("/")[-2], env["PYTHON_VERSION"]
    pythons = json.loads(get(f"https://raw.githubusercontent.com/astral-sh/uv/{uv}/crates/uv-python-managed/download-metadata.json"))
    python = pythons[f"cpython-{version}-linux-aarch64-gnu"]
    fetched(python["url"], python["sha256"])
    vault_url, vault_sha = vault(env["VAULT_URL"].split("/")[-2], "arm64")
    # The lock is made by x86's own mise, which runs here: it writes what it is asked for, not what it runs on.
    lock = mise_lock(fetched(env["MISE_URL"], env["MISE_SHA256"]), "linux-arm64", (PINS / "mise.lock").read_text())
    fetched_tools(lock, MISE_ARM64)
    write_env(ARM64, MISE_URL=mise_url, MISE_SHA256=mise_sha, UV_URL=uv_url, UV_SHA256=uv_sha, PYTHON_VERSION=version,
              PYTHON_URL=python["url"], PYTHON_SHA256=python["sha256"], VAULT_URL=vault_url, VAULT_SHA256=vault_sha)
    (ARM64 / "mise.lock").write_text(lock)
    check(choices())
    print(f"update-pins: wrote {ARM64}; now run licences/libraries.py --arm64 --work <folder>")


def versions(folder):
    """What a pins folder names, without addresses and checksums."""
    lock = tomllib.loads((folder / "mise.lock").read_text())["tools"]
    env = pin_env(folder)
    return {n: [e["version"] for e in es] for n, es in lock.items()} | {
        "python": env["PYTHON_VERSION"], **{n.lower(): env[f"{n}_URL"].split("/")[-2] for n in ("MISE", "UV", "VAULT")}}


def check(env):
    """Stop when a tool that is asked for has no pin that fits, or no licence text."""
    asked = tomllib.loads(MISE.read_text())["tools"]
    bad = []
    for folder, key in ((PINS, MISE_KEY), (ARM64, MISE_ARM64)):
        lock = tomllib.loads((folder / "mise.lock").read_text())["tools"]
        bad += sorted(set(asked) ^ set(lock)) + [n for n in set(asked) & set(lock) if not any(
            asked[n] in e["specifiers"] and re.fullmatch("sha256:[0-9a-f]{64}", e.get(key, {}).get("checksum", "")) for e in lock[n])]
    here, there = versions(PINS), versions(ARM64)
    bad += [f"arm64's {n}, in another version than x86's" for n in sorted(here.keys() | there.keys()) if here.get(n) != there.get(n)]
    wheels = [line.split("==")[0] for line in (PINS / "uv-tools.txt").read_text().splitlines()]
    bad += sorted(set(wheels) ^ set(env["UV_TOOLS"].strip("'").split()))
    named = {line.split("\t")[0] for line in (PINS / "licences.tsv").read_text().splitlines()}
    bad += [f"the licence of {n}" for n in sorted({*asked, *wheels, "mise", "uv", "python", "vault", "pip"} ^ named)]
    if bad:
        sys.exit(f"update-pins: no pin that fits: {', '.join(bad)}. Run update-pins.py, then update-pins.py --arm64")


def main():
    env = choices()
    if sys.argv[1:] == ["--check"]:
        return check(env)
    if sys.argv[1:] == ["--arm64"]:
        return arm64()
    if sys.argv[1:]:
        sys.exit(__doc__)
    limit = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=int(env["COOLDOWN_HOURS"]))

    def old_enough(stamp):
        return datetime.datetime.fromisoformat(stamp.replace("Z", "+00:00")) <= limit

    def release(repo):
        for r in json.loads(get(f"https://api.github.com/repos/{repo}/releases?per_page=60")):
            if not r["prerelease"] and not r["draft"] and old_enough(r["published_at"]):
                return r["tag_name"]
        sys.exit(f"update-pins: {repo} has no release older than the cooldown")

    def wheel(name):
        """The newest pure-Python wheel old enough, as a line of a pip requirements file."""
        releases = json.loads(get(f"https://pypi.org/pypi/{name}/json"))["releases"]
        files = [(f["upload_time_iso_8601"], v, f["digests"]["sha256"]) for v, fs in releases.items() for f in fs
                 if v.replace(".", "").isdigit() and f["filename"].endswith("-none-any.whl") and not f["yanked"]
                 and old_enough(f["upload_time_iso_8601"])]
        _, version, sha = max(files, key=lambda f: [int(n) for n in f[1].split(".")])
        return f"{name}=={version} --hash=sha256:{sha}\n"

    mise = release("jdx/mise")
    base = f"https://github.com/jdx/mise/releases/download/{mise}"
    mise_url = f"{base}/mise-{mise}-linux-x64"
    mise_sha = published(get(f"{base}/SHASUMS256.txt"), f"mise-{mise}-linux-x64")
    uv = release("astral-sh/uv")
    uv_url = f"https://github.com/astral-sh/uv/releases/download/{uv}/uv-x86_64-unknown-linux-gnu.tar.gz"
    uv_sha = published(get(uv_url + ".sha256"), uv_url.rsplit("/", 1)[1])
    fetched(uv_url, uv_sha)
    # The list built into that uv: it installs the newest 3.12 there and insists on its checksum.
    pythons = json.loads(get(f"https://raw.githubusercontent.com/astral-sh/uv/{uv}/crates/uv-python-managed/download-metadata.json"))
    python = max((p for k, p in pythons.items() if k == f"cpython-3.12.{p['patch']}-linux-x86_64-gnu"), key=lambda p: p["patch"])
    fetched(python["url"], python["sha256"])

    vault_tag = release("hashicorp/vault")
    vault_url, vault_sha = vault(vault_tag.removeprefix("v"))

    lock = mise_lock(fetched(mise_url, mise_sha), "linux-x64")
    pip, uv_tools = wheel("pip"), "".join(wheel(n) for n in env["UV_TOOLS"].strip("'").split())

    def tag(repo, version):
        return f"https://github.com/{repo}/releases/download/{version}/"

    sources = {"mise": mise_url, "uv": uv_url, "python": tag("python/cpython", f"v3.12.{python['patch']}"),
               "vault": tag("hashicorp/vault", vault_tag), "pip": tag("pypa/pip", pip.split()[0].split("==")[1])}
    for line in uv_tools.splitlines():
        name, version = line.split()[0].split("==")
        sources[name] = tag({"invoke": "pyinvoke/invoke"}[name], version)
    sources |= dict(fetched_tools(lock, MISE_KEY))

    PINS.mkdir(exist_ok=True)
    (PINS / "mise.lock").write_text(lock)
    with concurrent.futures.ThreadPoolExecutor(6) as pool:
        (PINS / "licences.tsv").write_text("".join(pool.map(lambda s: licences(*s), sorted(sources.items()))))
    (PINS / "pip.txt").write_text(pip)
    (PINS / "uv-tools.txt").write_text(uv_tools)
    write_env(PINS, MISE_URL=mise_url, MISE_SHA256=mise_sha, UV_URL=uv_url, UV_SHA256=uv_sha, PYTHON_VERSION=f"3.12.{python['patch']}",
              PYTHON_URL=python["url"], PYTHON_SHA256=python["sha256"], VAULT_URL=vault_url, VAULT_SHA256=vault_sha)
    print(f"update-pins: wrote {PINS}; now run it again with --arm64, then licences/libraries.py --work <folder>")


if __name__ == "__main__":
    main()
