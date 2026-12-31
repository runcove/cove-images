#!/usr/bin/env python3
"""list.py: every program in an image with its licence, from the image itself.

Usage: list.py [--image <name>] <folder> > packages.tsv      <folder> is the image's file tree, or a part of it
                                            with /usr/share/doc and /var/lib/dpkg/status
       list.py [--image <name>] --disk <golden.raw> > packages.tsv      (needs debugfs and about 60 MB)

<name> is the image's folder here; without it, ubuntu-2604-slim. The distribution's packages come from dpkg's list and their copyright files; what is not a package comes
from downloads.tsv beside this script, which must name every tool of the pins. A copyright file
in the machine-readable form gives the licences by name; for the others the list names the
licence texts it refers to, or says that the text has to be read. An RPM package names its licences in its License field. A package without a copyright
file, or a tool without a line, ends the run with an error. So does a source that is built into
a package (Built-Using, Static-Built-Using) and is neither a package's source nor in
built-in-sources.tsv: sources.py would not fetch it.
"""
import argparse
import pathlib
import re
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
PINS = HERE.parent / "shared/slim/pins"
RPMDBS = ("usr/lib/sysimage/rpm/rpmdb.sqlite", "var/lib/rpm/rpmdb.sqlite")  # as in shared/rpm/rpmdb.py
BUILT_IN = HERE / "ubuntu-2604-slim/built-in-sources.tsv"


def text_of(doc, name, depth=0):
    """A package's copyright file; its folder, or the file, may be a link to another package's."""
    path = doc / name / "copyright"
    try:
        return path.read_text(errors="replace")
    except OSError:
        pass
    for link in (doc / name, path):
        # debugfs writes a link as a link; one with an absolute target is followed in this tree.
        if link.is_symlink() and depth < 3:
            other = [p for p in link.readlink().parts if p not in ("..", "/", "usr", "share", "doc", "copyright")]
            if other:
                return text_of(doc, other[0], depth + 1)
    return None


def licences(text):
    if re.search(r"^Format(-Specification)?:", text, re.M):
        found = {re.sub(r"\s+", " ", m).strip().rstrip(",.") for m in re.findall(r"^Licen[cs]e:[ \t]*(\S.*)$", text, re.M)}
        # A name, not the first sentence of a text.
        found = {f for f in found if len(f) <= 60}
        if found:
            return "; ".join(sorted(found, key=lambda name: (name.lower(), name)))
    found = set(re.findall(r"/usr/share/common-licenses/([A-Za-z]+(?:-[0-9.]*[0-9])?)", text))
    for name, pattern in {"MIT": r"Permission is hereby granted, free of charge", "BSD": r"Redistribution and use in source and binary forms",
                          "ISC": r"Permission to use, copy, modify, and(/or)? distribute", "public domain": r"public domain",
                          "GPL": r"GNU General Public License"}.items():
        if re.search(pattern.replace(" ", r"\s+"), text, re.I) and not any(f.startswith(name) for f in found):
            found.add(name)
    return ("refers to: " + "; ".join(sorted(found))) if found else "see its copyright file"


def rows(tree):
    doc = tree / "usr/share/doc"
    missing = []
    sources, built = set(), set()
    for stanza in (tree / "var/lib/dpkg/status").read_text().split("\n\n"):
        field = dict(line.split(": ", 1) for line in stanza.splitlines() if re.match(r"[A-Z][A-Za-z-]*: ", line))
        if not field.get("Status", "").endswith(" installed"):
            continue
        name, version = field["Package"], field["Version"]
        source, _, source_version = field.get("Source", name).partition(" ")
        sources.add((source, source_version.strip("()") or version))
        for key in ("Built-Using", "Static-Built-Using"):
            built.update((name, *pair) for pair in re.findall(r"([^\s,]+) \(= ([^)]+)\)", field.get(key, "")))
        text = text_of(doc, name)
        if text is None:
            missing.append(name)
            continue
        yield name, version, f"{source} {source_version.strip('()') or version}", licences(text)
    if missing:
        sys.exit(f"list: no copyright file for {', '.join(missing)}")
    lines = [line.split("\t") for line in BUILT_IN.read_text().splitlines() if not line.startswith("#")]
    known = {(package, source, version) for packages, source, version, *_ in lines for package in packages.split(", ")}
    if unknown := sorted({f"{s} {v} (in {p})" for p, s, v in built - known if (s, v) not in sources}):
        sys.exit(f"list: built into a package, but not in built-in-sources.tsv: {', '.join(unknown)}")


def rpm_rows(database):
    """An RPM package names its licences itself, and all that its source package holds is in that one file."""
    sys.path.insert(0, str(HERE.parent / "shared/rpm"))
    sys.dont_write_bytecode = True
    import rpmdb
    for p in rpmdb.packages(database):
        source, version, release = p["source"].removesuffix(".src.rpm").rsplit("-", 2)
        yield p["name"], p["version"], f"{source} {version}-{release}", p["licence"] or sys.exit(f"list: {p['name']} names no licence")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", choices=sorted(p.parent.name for p in HERE.glob("*/packages.tsv")))
    ap.add_argument("--disk", action="store_true")
    ap.add_argument("path", type=pathlib.Path)
    args = ap.parse_args()
    if args.image:
        global BUILT_IN
        BUILT_IN = HERE / args.image / "built-in-sources.tsv"
    pinned = {line.split("\t")[0] for line in (PINS / "licences.tsv").read_text().splitlines()}
    known = {line.split("\t")[0] for line in (HERE / "downloads.tsv").read_text().splitlines()[1:]}
    if pinned ^ (known - {"cove-agent"}):
        sys.exit(f"list: downloads.tsv and the pins disagree on {', '.join(sorted(pinned ^ (known - {'cove-agent'})))}")
    with tempfile.TemporaryDirectory() as t:
        tree = args.path
        if args.disk:
            tree = pathlib.Path(t)
            for folder in ("usr/share", "var/lib/dpkg", "usr/lib/sysimage/rpm", "var/lib/rpm"):
                (tree / folder).mkdir(parents=True)
            start = subprocess.run(["sfdisk", "-J", args.path], check=True, capture_output=True, text=True).stdout
            offset = int(re.search(r'"start": *(\d+)', start)[1]) * 512
            for request in (f"rdump /usr/share/doc {tree}/usr/share", f"dump /var/lib/dpkg/status {tree}/var/lib/dpkg/status", *(f"dump /{db} {tree}/{db}" for db in RPMDBS)):
                subprocess.run(["debugfs", "-R", request, f"{args.path}?offset={offset}"], check=True, capture_output=True)
        rpm = next((tree / db for db in RPMDBS if (tree / db).exists() and (tree / db).stat().st_size > 0), None)
        print("package\tversion\tsource package\tlicences named in its " + ("License field" if rpm else "copyright file"))
        for row in sorted(rpm_rows(rpm) if rpm else rows(tree)):
            print("\t".join(row))


if __name__ == "__main__":
    main()
