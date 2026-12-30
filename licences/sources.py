#!/usr/bin/env python3
"""sources.py: the source packages of an image, from the dated archive its packages came from.

Usage: sources.py [--image <name>] [--record <sources.json>] <packages.tsv> --size
       sources.py [--image <name>] [--record <sources.json>] <packages.tsv> --out <folder>

<name> is the image's folder here; without it, ubuntu-2604-slim.
<packages.tsv> is an image's /usr/share/doc/cove-box/packages.tsv, or licences/<image>/packages.tsv. The
date is Snapshot= in mkosi.conf; with --record it comes from the image's build record, and the
list must then name exactly the record's packages.

Also fetched: the sources that are built into those packages (dpkg's Built-Using and
Static-Built-Using), from built-in-sources.tsv in the image's folder here, which names for each the date
and series of the archive that has it. And the sources of the programs in program-sources.tsv, each checked
against the size and sha256 there.

The archive's lists of sources are checked against its signature (gpgv, the archive key of Ubuntu or Debian), and
every file against the size and sha256 in those lists. --size only adds up. --out downloads: each
source package into a folder of its own, and then sources.tsv, a line per file. A file that is there and
right is kept, so a run that broke off can be repeated.
Exit 0: complete. 1: a source package or a file is missing or wrong, and there is no new sources.tsv.
"""
import argparse
import csv
import hashlib
import json
import lzma
import pathlib
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
PROGRAMS = HERE / "program-sources.tsv"
DATE = re.compile(r"\d{8}T\d{6}Z")
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9.+~_-]*")
# For each image: the archive (Debian has its security updates in one of their own), its key, the series, the
# components, and the field of a series' signed list that holds the series' name.
ARCHIVES = {
    "ubuntu-2604-slim": ("https://snapshot.ubuntu.com/ubuntu", None, "/usr/share/keyrings/ubuntu-archive-keyring.gpg",
                         ("resolute", "resolute-updates", "resolute-security"), ("main", "universe"), "Suite"),
    "ubuntu-2404-slim": ("https://snapshot.ubuntu.com/ubuntu", None, "/usr/share/keyrings/ubuntu-archive-keyring.gpg",
                         ("noble", "noble-updates", "noble-security"), ("main", "universe"), "Suite"),
    "debian-13-slim": ("https://snapshot.debian.org/archive/debian", "https://snapshot.debian.org/archive/debian-security",
                       "/usr/share/keyrings/debian-archive-keyring.gpg",
                       ("trixie", "trixie-updates", "trixie-security"), ("main",), "Codename"),
    "debian-12-slim": ("https://snapshot.debian.org/archive/debian", "https://snapshot.debian.org/archive/debian-security",
                       "/usr/share/keyrings/debian-archive-keyring.gpg",
                       ("bookworm", "bookworm-updates", "bookworm-security"), ("main",), "Codename"),
}


def use(image):
    """Work on this image from here on."""
    global IMAGE, CONF, BUILT_IN, BASE, SECURITY, KEYS, SUITES, COMPONENTS, SERIES
    IMAGE, CONF, BUILT_IN = image, HERE.parent / image / "mkosi.conf", HERE / image / "built-in-sources.tsv"
    BASE, SECURITY, KEYS, SUITES, COMPONENTS, SERIES = ARCHIVES[image]


use("ubuntu-2604-slim")


def fetch(url, path):
    """Download to a file; return its size and sha256."""
    for attempt in range(1, 5):
        try:
            total, digest = 0, hashlib.sha256()
            with urllib.request.urlopen(url, timeout=60) as r, open(path, "wb") as f:
                while block := r.read(1 << 20):
                    total += len(block)
                    digest.update(block)
                    f.write(block)
            return total, digest.hexdigest()
        except OSError as e:
            if attempt == 4 or isinstance(e, urllib.error.HTTPError) and e.code == 404:
                sys.exit(f"sources: {url}: {e}")
            time.sleep(attempt * 5)


def signed(path):
    """The text of a signed file, only if the archive's key signed it."""
    done = subprocess.run(["gpgv", "--keyring", KEYS, "--output", "-", path], capture_output=True, check=False)
    if done.returncode:
        sys.exit(f"sources: the archive's signature is not good: {done.stderr.decode(errors='replace').strip()[-300:]}")
    return done.stdout.decode()


def stanzas(text):
    """Each stanza as {field: [its lines]}."""
    for block in text.split("\n\n"):
        fields, lines = {}, []
        for line in block.splitlines():
            if line[:1].isspace():
                lines.append(line.strip())
            elif ":" in line:
                key, _, value = line.partition(":")
                lines = fields[key] = [value.strip()]
        if fields:
            yield fields


def index(snapshot, suites=None):
    """{(source, version): (its folder's address, {file: (size, sha256)})} of these series."""
    found = {}
    with tempfile.TemporaryDirectory() as t:
        part = pathlib.Path(t, "part")
        for suite in suites or SUITES:
            root = f"{SECURITY if SECURITY and suite.endswith('-security') else BASE}/{snapshot}"
            fetch(f"{root}/dists/{suite}/InRelease", part)
            release = next(stanzas(signed(part)))
            if release[SERIES] != [suite]:
                sys.exit(f"sources: the archive gave {release[SERIES]} for {suite}")
            sums = {name: (int(size), sha) for sha, size, name in (line.split() for line in release["SHA256"][1:])}
            for component in COMPONENTS:
                name = f"{component}/source/Sources.xz"
                if fetch(f"{root}/dists/{suite}/{name}", part) != sums[name]:
                    sys.exit(f"sources: {suite}/{name} is not the file the archive signed")
                for s in stanzas(lzma.decompress(part.read_bytes()).decode()):
                    files = {name: (int(size), sha) for sha, size, name in (line.split() for line in s["Checksums-Sha256"][1:])}
                    entry = (f"{root}/{s['Directory'][0]}", files)
                    if found.setdefault((s["Package"][0], s["Version"][0]), entry)[1] != files:
                        sys.exit(f"sources: the archive has two different {s['Package'][0]} {s['Version'][0]}")
    return found


def wanted(path):
    """The list's (source, version) pairs, and its (package, version) pairs."""
    sources, packages = set(), set()
    with open(path, newline="") as f:
        for row in csv.DictReader(f, delimiter="\t", quoting=csv.QUOTE_NONE):
            if "source-package" in row:
                pair, package = (row["source-package"], row["source-version"]), row["binary-package"].partition(":")[0]
            else:
                pair, package = tuple(row["source package"].split(" ")), row["package"]
            if len(pair) != 2 or not NAME.fullmatch(pair[0]) or not pair[1]:
                sys.exit(f"sources: no source package in the line of {package}")
            sources.add(pair)
            packages.add((package, row["version"]))
    if not sources:
        sys.exit(f"sources: {path} names no package")
    return sorted(sources), packages


def rows(path):
    """The rows of a list with comments."""
    lines = [line for line in path.read_text().splitlines() if not line.startswith("#")]
    return list(csv.DictReader(lines, delimiter="\t", quoting=csv.QUOTE_NONE))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("packages", type=pathlib.Path)
    ap.add_argument("--image", choices=sorted(ARCHIVES), default=IMAGE)
    ap.add_argument("--record", type=pathlib.Path)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--size", action="store_true")
    what.add_argument("--out", type=pathlib.Path)
    args = ap.parse_args()
    if args.image != IMAGE:
        use(args.image)

    sources, packages = wanted(args.packages)
    snapshot = re.search(r"^Snapshot=(.*)$", CONF.read_text(), re.M)[1]
    if args.record:
        record = json.loads(args.record.read_text())
        if record.get("recipe", IMAGE) != IMAGE:
            sys.exit(f"sources: the build record is that of {record['recipe']}; give --image {record['recipe']}")
        snapshot = record["archive_snapshot"]
        if other := packages ^ {(p["name"], p["version"]) for p in record["packages"]}:
            sys.exit(f"sources: the list and the build record differ: {' '.join(min(other))}")
    if not DATE.fullmatch(snapshot):
        sys.exit("sources: the snapshot is not a date of the archive")

    archive = index(snapshot)
    if missing := [" ".join(s) for s in sources if s not in archive]:
        sys.exit(f"sources: not in the archive of {snapshot}: {', '.join(missing)}")
    found = {s: archive[s] for s in sources}
    names, older = {package for package, _ in packages}, {}
    for row in rows(BUILT_IN):
        pair = row["source"], row["version"]
        if pair in found or names.isdisjoint(row["installed packages"].split(", ")):
            continue
        date, _, suite = row["found in"].partition(" ")
        if not (NAME.fullmatch(pair[0]) and DATE.fullmatch(date) and NAME.fullmatch(suite)):
            sys.exit(f"sources: built into a package, but with no place in an archive: {' '.join(pair)}")
        if (date, suite) not in older:
            older[date, suite] = index(date, (suite,))
        if pair not in older[date, suite]:
            sys.exit(f"sources: not in the archive of {date} {suite}: {' '.join(pair)}")
        found[pair] = older[date, suite][pair]
    lines = [(s, v, name, *entry) for (s, v), (_, files) in sorted(found.items()) for name, entry in sorted(files.items())]
    urls = {(s, v, name): f"{folder}/{name}" for (s, v), (folder, files) in found.items() for name in files}
    for row in rows(PROGRAMS):
        key = f"program-{row['source']}", row["version"], row["url"].rpartition("/")[2]
        lines.append((*key, int(row["size"]), row["sha256"]))
        urls[key] = row["url"]
    total = f"{len({line[:2] for line in lines})} source packages, {len(lines)} files, {sum(line[3] for line in lines)} bytes, archive of {snapshot}"
    if args.size:
        print(f"sources: {total}")
        return

    listed = args.out / "sources.tsv"
    listed.unlink(missing_ok=True)
    for source, version, name, size, sha in lines:
        # From a signed list; still, no name may lead out of the folder.
        if not NAME.fullmatch(name):
            sys.exit(f"sources: {source} has a file with an odd name: {name!r}")
        # A version may have a colon, which not every file system takes.
        folder = args.out / f"{source}_{version.replace(':', '%3a')}"
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / name
        if path.is_file() and path.stat().st_size == size:
            with open(path, "rb") as f:
                if hashlib.file_digest(f, "sha256").hexdigest() == sha:
                    continue
        part = folder / f".{name}.part"
        if fetch(urls[source, version, name], part) != (size, sha):
            part.unlink()
            sys.exit(f"sources: {name} does not have the size and checksum of its list")
        part.replace(path)
    listed.write_text("source package\tversion\tfile\tsize\tsha256\n" + "".join("\t".join(map(str, line)) + "\n" for line in lines))
    print(f"sources: {total}; all there, list in {listed}")


if __name__ == "__main__":
    main()
