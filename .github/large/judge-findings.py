#!/usr/bin/env python3
"""judge-findings.py <tree> <report.json> [<left-out.json>]: may the image pass, by grype's report on its unpacked disk?

No, when a high or critical finding with a fix is left. grype has already taken out what the two lists of exceptions name.
This takes out the findings inside files that belong to the distribution: its own programs carry libraries, and grype
compares those with the libraries' makers, not with what the distribution repaired. The distribution's packages themselves
are checked against the distribution's own data, and a finding there always counts.

A file belongs to the distribution only when an installed package's own list (dpkg's, or rpm's database) has it and it still has
that list's checksum. So no folder is left out: a file the build added, or changed, counts. Each finding left out goes into the third
file, and the log has them by program.
"""
import collections
import hashlib
import importlib.util
import json
import os
import pathlib
import re
import sys

spec = importlib.util.spec_from_file_location("rpmdb", pathlib.Path(__file__).resolve().parent.parent.parent / "shared/rpm/rpmdb.py")
rpmdb = importlib.util.module_from_spec(spec)
spec.loader.exec_module(rpmdb)


def listed(tree):
    """{file: checksums} from the lists of the installed packages, each file under its real folder's name."""
    if (tree / rpmdb.PATH[1:]).is_file():
        return listed_by_rpm(tree)
    info = tree / "var/lib/dpkg"
    files, folders = collections.defaultdict(set), {}
    for block in (info / "status").read_text(errors="replace").split("\n\n"):
        field = dict(re.findall(r"^(Package|Status|Architecture): (.*)$", block, re.M))
        if not field.get("Status", "").endswith(" ok installed"):
            continue
        for name in (field["Package"], f"{field['Package']}:{field['Architecture']}"):
            sums = info / f"info/{name}.md5sums"
            for line in sums.read_text(errors="surrogateescape").splitlines() if sums.is_file() else ():
                digest, _, path = line.partition("  ")
                folder, _, file = path.rpartition("/")
                if folder not in folders:
                    folders[folder] = os.path.realpath(tree / folder)
                files[f"{folders[folder]}/{file}"].add(digest)
    return files


def listed_by_rpm(tree):
    files, folders = collections.defaultdict(set), {}
    for package in rpmdb.packages(tree / rpmdb.PATH[1:]):
        for path, mode, digest, _ in package["files"] if package["sha256"] else ():
            folder, _, file = path[1:].rpartition("/")
            if folder not in folders:
                folders[folder] = os.path.realpath(tree / folder)
            if mode & 0o170000 == 0o100000 and digest:
                files[f"{folders[folder]}/{file}"].add(digest)
    return files


def distribution_file(tree, files, path):
    real = os.path.realpath(tree / path.lstrip("/"))
    if real not in files or not os.path.isfile(real):
        return False
    with open(real, "rb") as f:
        # dpkg's sums are MD5, rpm's SHA-256: the length says which.
        kind = "sha256" if len(next(iter(files[real]))) == 64 else "md5"
        return hashlib.file_digest(f, kind).hexdigest() in files[real]


def judge(tree, report):
    """(the findings that count, those left out)"""
    tree = pathlib.Path(os.path.realpath(tree))
    if not (report.get("distro") or {}).get("name") or not isinstance(report.get("matches"), list):
        sys.exit("judge-findings: grype did not recognise the distribution, so its packages were not checked")
    files, known = listed(tree), {}
    if not files:
        sys.exit("judge-findings: no list of a package's files")
    count, out = [], []
    for match in report["matches"]:
        flaw, package = match["vulnerability"], match["artifact"]
        if flaw["severity"] not in ("High", "Critical") or flaw["fix"]["state"] != "fixed":
            continue
        paths = [place["path"] for place in package["locations"]]
        for path in paths:
            if path not in known:
                known[path] = distribution_file(tree, files, path)
        left_out = package["type"] not in ("deb", "rpm") and paths and all(known[path] for path in paths)
        (out if left_out else count).append(match)
    return count, out


def main():
    if len(sys.argv) not in (3, 4):
        sys.exit(__doc__)
    count, out = judge(sys.argv[1], json.loads(pathlib.Path(sys.argv[2]).read_text()))
    if sys.argv[3:]:
        pathlib.Path(sys.argv[3]).write_text(json.dumps(out))
    print(f"Left out, inside the distribution's own unchanged files: {len(out)}")
    programs = collections.Counter(match["artifact"]["locations"][0]["path"] for match in out)
    for path, number in sorted(programs.items()):
        print(f"  {number:4} {path}")
    print(f"High or critical, with a fix, and no exception: {len(count)}")
    for match in count:
        flaw, package = match["vulnerability"], match["artifact"]
        print(f"  {flaw['severity']} {flaw['id']} {package['name']} {package['version']} (repaired in {', '.join(flaw['fix']['versions'])})"
              f" {' '.join(place['path'] for place in package['locations'])}")
    sys.exit(1 if count else 0)


if __name__ == "__main__":
    main()
