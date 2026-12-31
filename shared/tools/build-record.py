#!/usr/bin/env python3
"""build-record.py: what a box was built from, as the JSON that goes into the box's config.

Usage: build-record.py --recipe <the image's folder here> --image <folder> --lists <folder>
                       --agent <cove-agent> --agent-version <x.y.z> --recipe-commit <commit> --mkosi <version>
                       --versions-sha256 <the file of a night's versions, or empty> --pins-sha256 <sum>
                       --snapshot-host <host> --kernel-form <regular expression>

The config is part of what the image's signature covers. It names each input with its sha256: every package on the finished disk, what
the pins name (mise and its tools, uv, its Python and tools, Vault, pip), cove-agent, the
recipe's commit and the archive date the rest comes from; also the disk, kernel and initrd they became.

The packages are read from the disk, not from the build's log. Each must be in the lists apt
checked against the archive's key for the snapshot in mkosi.conf (--lists), which give its sha256.

An image is public, so the record may name nothing internal. Each value has the one form its key
allows, a download comes from a host in HOSTS, and a value that holds this machine's name, its
user, a home folder, a private address or a tracker id is refused.
Exit 0: the record is on stdout. 1: refused, a line per reason.
"""
import argparse
import getpass
import hashlib
import importlib.util
import ipaddress
import json
import pathlib
import re
import socket
import sys
import tomllib
import urllib.parse

HERE = pathlib.Path(__file__).resolve().parent.parent
PINS = HERE / "slim/pins"
HOSTS = {"github.com", "gitlab.com", "pypi.org", "releases.hashicorp.com"}
SHA, COMMIT, VERSION = r"[0-9a-f]{64}", r"[0-9a-f]{40}(\+changes)?", r"[0-9A-Za-z.+:~^_-]+"
FORMS = {
    "recipe": r"[a-z0-9-]+", "archive_snapshot": r"\d{8}T\d{6}Z",
    "recipe_commit": COMMIT, "agent_version": r"\d+\.\d+\.\d+", "sha256": SHA, "version": VERSION,
    "mkosi": r"\d+(\.\d+)*", "name": r"[A-Za-z0-9:/_.+-]+", "architecture": r"amd64|arm64|all|x86_64|aarch64|noarch", "url": r"https://[A-Za-z0-9./_%+=-]+",
    "agent_sha256": SHA, "versions_sha256": SHA, "pins_sha256": SHA, "rootfs_sha256": SHA, "kernel_sha256": SHA, "initrd_sha256": SHA,
}  # "kernel" is the image's own: --kernel-form


def own_names():
    """This machine's name and user, which no record may hold."""
    host = socket.gethostname()
    return {n.lower() for n in (host, host.split(".")[0], getpass.getuser())} - {"root", "localhost", ""}


def internal(value, names):
    """Why a value must not be published, or None."""
    low = value.lower()
    for n in names:
        if re.search(rf"(?<![a-z0-9]){re.escape(n)}(?![a-z0-9])", low):
            return "names this machine or its user"
    if re.search(r"(^|[^a-z0-9])(home|users)/", low):
        return "holds a home folder"
    for quad in re.findall(r"(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?![\d.])", value):
        try:
            if not ipaddress.ip_address(quad).is_global:
                return "holds a private address"
        except ValueError:
            pass
    if re.search(r"(?<![0-9a-f:])f[cde][0-9a-f]{2}:[0-9a-f:]+", low):
        return "holds a private address"
    if re.search(r"\.(internal|local|lan|home|corp|intranet|ts\.net)(?![a-z0-9])", low):
        return "holds an internal host name"
    # <project>-<id>.<n> and ABC-123; a file name in a URL may look like either.
    if "://" not in value and re.search(r"(?<![A-Za-z0-9])([a-z]+-[a-z0-9]{3,6}(\.\d+)+|[A-Z]{2,8}-\d+)(?![A-Za-z0-9])", value):
        return "looks like a tracker id"
    return None


def refusals(record, names):
    """A line for each value that is not in its key's form or is internal."""
    wrong = []

    def look(key, value, where, public=False):
        if isinstance(value, dict):
            for k, v in value.items():
                look(k, v, f"{where}.{k}", public)
        elif isinstance(value, list):
            for i, v in enumerate(value):
                look(key, v, f"{where}[{i}]", public)
        elif not isinstance(value, str) or key not in FORMS or not re.fullmatch(FORMS[key], value):
            wrong.append(f"{where} does not have the form of its key: {value!r}")
        elif key == "url" and urllib.parse.urlsplit(value).hostname not in HOSTS:
            wrong.append(f"{where} is not on a known public host: {value!r}")
        elif not public and (why := internal(value, names)):
            wrong.append(f"{where} {why}: {value!r}")

    for k, v in record.items():
        # A package's name and version are in the archive's own list (packages()), so public; and a
        # version such as 10.0.0.1 is no address.
        look(k, v, k, public=k == "packages")
    return wrong


def stanzas(text):
    for s in text.split("\n\n"):
        yield dict(line.split(": ", 1) for line in s.splitlines() if re.match(r"[A-Z][A-Za-z0-9-]*: ", line))


def packages(status, lists):
    """Every installed package of a dpkg status file, with the sha256 the archive's lists give."""
    known, found, wrong = {}, [], []
    for text in lists:
        for d in stanzas(text):
            if "SHA256" in d:
                known.setdefault((d["Package"], d["Version"], d["Architecture"]), set()).add(d["SHA256"])
    for d in stanzas(status):
        if not d.get("Status", "").endswith(" installed"):
            continue
        key = (d["Package"], d["Version"], d["Architecture"])
        if len(known.get(key, ())) != 1:
            wrong.append(f"package {' '.join(key)} has {len(known.get(key, ()))} checksums in the archive's lists, and one is needed")
            continue
        found.append(dict(zip(("name", "version", "architecture"), key)) | {"sha256": min(known[key])})
    if not found:
        wrong.append("the disk's package list is empty")
    return sorted(found, key=lambda p: (p["name"], p["architecture"])), wrong


def rpm_packages(rpmdb, database, lock):
    """Every installed RPM package, with the sha256 packages.lock gives. The build took no other bytes."""
    known, found, wrong = rpmdb.lock(lock), [], []
    for p in rpmdb.packages(database):
        if sha := known.get(rpmdb.file_name(p)):
            found.append({"name": p["name"], "version": p["version"], "architecture": p["arch"], "sha256": sha})
        else:
            wrong.append(f"package {rpmdb.file_name(p)} is not in packages.lock")
    return found, wrong


def downloads(pins=PINS, arch="amd64", own_pip=False):
    """What the pins name, which the build insists on (mkosi.prepare.chroot). own_pip: pip is the system's package."""
    own, key = (pins, "platforms.linux-x64") if arch == "amd64" else (pins.parents[1] / "arm64/pins", "platforms.linux-arm64")
    env = dict(line.split("=", 1) for line in (own / "downloads.env").read_text().splitlines() if not line.startswith("#"))
    made = []
    for name in ("MISE", "UV", "PYTHON", "VAULT"):
        url = env[f"{name}_URL"]
        version = env.get(f"{name}_VERSION") or re.search(r"/v?(\d+(?:\.\d+)+)/", url)[1]
        made.append({"name": name.lower(), "version": version, "url": url, "sha256": env[f"{name}_SHA256"]})
    for f in ("uv-tools.txt",) if own_pip else ("pip.txt", "uv-tools.txt"):
        for name, version, sha in re.findall(r"^(\S+)==(\S+) --hash=sha256:(\S+)$", (pins / f).read_text(), re.M):
            made.append({"name": name, "version": version, "url": f"https://pypi.org/project/{name}/{version}/", "sha256": sha})
    for name, entries in tomllib.loads((own / "mise.lock").read_text())["tools"].items():
        for e in entries:
            p = e[key]
            made.append({"name": name, "version": e["version"], "url": p["url"], "sha256": p["checksum"].removeprefix("sha256:")})
    return made


def sha256(path):
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arch", choices=("amd64", "arm64"), default="amd64")
    for name in ("recipe", "image", "lists", "agent"):
        ap.add_argument(f"--{name}", type=pathlib.Path, required=True)
    for name in ("agent-version", "recipe-commit", "mkosi", "snapshot-host", "kernel-form"):
        ap.add_argument(f"--{name}", required=True)
    ap.add_argument("--pins-sha256", required=True)
    ap.add_argument("--versions-sha256", default="")
    ap.add_argument("--snapshot", help="for RPM packages: when packages.lock was made; --lists is that file")
    args = ap.parse_args()
    FORMS["kernel"] = args.kernel_form

    spec = importlib.util.spec_from_file_location("image_check", HERE / "tools/image-check.py")
    image_check = importlib.util.module_from_spec(spec)
    sys.dont_write_bytecode = True
    spec.loader.exec_module(image_check)
    disk = image_check.Disk(args.image / "golden.raw").fs
    if args.lists.is_file():
        rpmdb, snapshot = image_check.rpmdb, args.snapshot
        database = b"".join(image_check.tool("debugfs", "-R", f"cat {path}", disk) for path in rpmdb.PATHS)  # nothing for one that isn't there
        found, wrong = rpm_packages(rpmdb, database, args.lists)
        kernels = [f"{p['version']}.{p['architecture']}" for p in found if p["name"] == "kernel-core"]
    else:
        status = image_check.tool("debugfs", "-R", "cat /var/lib/dpkg/status", disk).decode()
        snapshot = re.search(r"^Snapshot=(.*)$", (args.recipe / "mkosi.conf").read_text(), re.M)[1]
        lists = [f.read_text() for f in sorted(args.lists.glob(f"{args.snapshot_host}_*_{snapshot}_*_Packages"))]
        found, wrong = packages(status, lists)
        kernels = [p["name"].removeprefix("linux-image-") for p in found if re.match(r"linux-image-\d", p["name"])]
    if len(kernels) != 1:
        wrong.append(f"the disk has {len(kernels)} kernels, and one is expected")

    record = {"recipe": args.recipe.resolve().name, "recipe_commit": args.recipe_commit, "mkosi": args.mkosi, "archive_snapshot": snapshot,
              "agent_version": args.agent_version, "agent_sha256": sha256(args.agent), "pins_sha256": args.pins_sha256}
    if args.versions_sha256: # the recipe is the commit with that file
        record["versions_sha256"] = args.versions_sha256
    record |= {"kernel": "".join(kernels[:1]), "kernel_sha256": sha256(args.image / "vmlinuz"),
               "initrd_sha256": sha256(args.image / "initrd.img"), "rootfs_sha256": sha256(args.image / "golden.raw"),
               "downloads": downloads(arch=args.arch, own_pip=(args.recipe / "mkosi.images/slim/pip.conf").exists()), "packages": found}
    wrong += refusals(record, own_names())
    for reason in wrong:
        print(f"build-record: REFUSED: {reason}", file=sys.stderr)
    if wrong:
        return 1
    json.dump(record, sys.stdout, indent=1)
    print(f"build-record: ok, {len(found)} packages and {len(record['downloads'])} downloads, nothing internal", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
