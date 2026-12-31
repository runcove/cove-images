#!/usr/bin/env python3
"""rpm-sources.py: the source packages of an image with RPM packages. sources.py is for the other images.

Usage: rpm-sources.py --image <name> [--record <sources.json>] <packages.tsv> --size
       rpm-sources.py --image <name> [--record <sources.json>] <packages.tsv> --out <folder>

<packages.tsv> is an image's /usr/share/doc/cove-box/packages.tsv, or licences/<image>/packages.tsv. With --record,
the list must name exactly the packages of that build record.

Each source package comes from the release, its updates, or the build system, which also has older ones (or from the
places image.env names in REPOS and REPOS_LATER), and must be
signed with the image's key (shared/rpm/check-signatures.sh, which needs rpm and gpg) and be the package its name says. Also
fetched: the sources of the programs in program-sources.tsv. --size only adds up what the servers say. --out
downloads: each source package into a folder of its own, and then sources.tsv, a line per file. A file that is there and
whole is kept, so a run that broke off can be repeated.
RPM packages don't record what is built into them from other packages (static libraries of Go and Rust, for example).
Their License field covers that software too. Its source is in the source package, or in packages of its own that are not fetched here.
Exit 0: complete. 1: a source package is missing or wrong, and there is no new sources.tsv.
"""
import argparse
import concurrent.futures
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.parse
import urllib.request

sys.dont_write_bytecode = True
import sources

ROOT = sources.HERE.parent


def settings(image):
    """image.env, as the shell reads it: name=value, with or without quotes."""
    lines = re.findall(r'^([A-Z_]+)="?([^"\n]*)"?$', (ROOT / image / "image.env").read_text(), re.M)
    return dict(lines)


def addresses(env, name, version):
    """Where a source package may be, the permanent places first."""
    version, release = version.rsplit("-", 1)
    file = f"{name}-{version}-{release}.src.rpm"
    tree = f"source/tree/Packages/{name[0].lower()}/{file}"
    if "REPOS" in env:
        return file, [urllib.parse.quote(repo.removesuffix("x86_64/os") + tree, safe=":/")
                      for repo in f"{env['REPOS']} {env['REPOS_LATER']}".split()]
    return file, [urllib.parse.quote(url, safe=":/") for url in (
        f"{env['RELEASE_REPO'].removesuffix('x86_64/os')}{tree}", f"{env['UPDATES_REPO'].removesuffix('x86_64')}{tree}",
        f"{env['BUILD_SYSTEM']}/{name}/{version}/{release}/data/signed/{env['RPM_KEY_FINGERPRINT'][-8:].lower()}/src/{file}")]


def find(urls):
    """The first address that has the file, and its size there."""
    for url in urls:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, method="HEAD"), timeout=60) as r:
                return url, int(r.headers["Content-Length"])
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
    return None


def check(image, wanted):
    """Each file {path: (name, version)} has the key's signature, and is that source package."""
    paths = [str(p) for p in wanted]
    if subprocess.run([ROOT / "shared/rpm/check-signatures.sh", ROOT / image, *paths], check=False).returncode:
        sys.exit("sources: a source package is not signed as it must be; delete it and run this again")
    for path, pair in wanted.items():
        said = subprocess.run(["rpm", "-qp", "--nosignature", "--qf", "%{NAME} %{VERSION}-%{RELEASE} %{SOURCEPACKAGE}", path],
                              check=True, capture_output=True, text=True).stdout
        if said != f"{pair[0]} {pair[1]} 1":
            sys.exit(f"sources: {path.name} is another package: {said}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("packages", type=pathlib.Path)
    ap.add_argument("--image", required=True, choices=sorted(p.parent.name for p in ROOT.glob("*/packages.lock")))
    ap.add_argument("--record", type=pathlib.Path)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--size", action="store_true")
    what.add_argument("--out", type=pathlib.Path)
    args = ap.parse_args()

    pairs, packages = sources.wanted(args.packages)
    if args.record:
        record = json.loads(args.record.read_text())
        if other := packages ^ {(p["name"], p["version"]) for p in record["packages"]}:
            sys.exit(f"sources: the list and the build record differ: {' '.join(min(other))}")
    env = settings(args.image)
    if odd := [p for p in pairs if not sources.NAME.fullmatch(p[0]) or not re.fullmatch(r"[A-Za-z0-9.+~^_]+-[A-Za-z0-9.+~^_]+", p[1])]:
        sys.exit(f"sources: an odd name: {odd[0]}")
    places = {p: addresses(env, *p) for p in pairs}
    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        found = dict(zip(pairs, pool.map(lambda p: find(places[p][1]), pairs)))
    if missing := [" ".join(p) for p, there in found.items() if not there]:
        sys.exit(f"sources: nowhere to be found: {', '.join(missing)}")
    programs = [(f"program-{r['source']}", r["version"], r["url"].rpartition("/")[2], int(r["size"]), r["sha256"], r["url"])
                for r in sources.rows(sources.PROGRAMS)]
    size = sum(there[1] for there in found.values()) + sum(p[3] for p in programs)
    total = f"{len(pairs) + len({p[:2] for p in programs})} source packages, {len(pairs) + len(programs)} files, {size} bytes"
    if args.size:
        print(f"sources: {total}")
        return

    listed = args.out / "sources.tsv"
    listed.unlink(missing_ok=True)

    def get(name, version, file, size, url, sha=None):
        path = args.out / f"{name}_{version}" / file
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.is_file() and path.stat().st_size == size:
            with open(path, "rb") as f:
                have = hashlib.file_digest(f, "sha256").hexdigest()
            if sha in (None, have):
                return name, version, file, size, have
        part = path.with_name(f".{file}.part")
        got = sources.fetch(url, part)
        if got != (size, sha or got[1]):
            part.unlink()
            sys.exit(f"sources: {file} does not have the size and checksum it should")
        part.replace(path)
        return name, version, file, *got

    with concurrent.futures.ThreadPoolExecutor(8) as pool:
        lines = list(pool.map(lambda p: get(*p, places[p][0], found[p][1], found[p][0]), pairs))
    check(args.image, {args.out / f"{n}_{v}" / file: (n, v) for n, v, file, *_ in lines})
    lines += [get(n, v, file, size, url, sha) for n, v, file, size, sha, url in programs]
    listed.write_text("source package\tversion\tfile\tsize\tsha256\n" + "".join("\t".join(map(str, line)) + "\n" for line in lines))
    print(f"sources: {total}; all there, list in {listed}")


if __name__ == "__main__":
    main()
