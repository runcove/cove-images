#!/usr/bin/env python3
"""rpmdb.py: read rpm's database (rpmdb.sqlite) without rpm, so it can be read on any machine.

Usage: rpmdb.py <rpmdb.sqlite>      print name, version-release, architecture, source package and licence of each package
       rpmdb.py --unchanged <tree>  print each file of an unpacked disk that is, byte for byte, a package's
As a module: packages(<path or bytes>).
"""
import base64
import hashlib
import pathlib
import sqlite3
import struct
import sys
import tempfile

PATH = "/usr/lib/sysimage/rpm/rpmdb.sqlite"
PATHS = (PATH, "/var/lib/rpm/rpmdb.sqlite")  # the second is that of Rocky Linux 9
TAGS = {267: "signature_dsa", 268: "signature_rsa", 278: "signatures", 1000: "name", 1001: "version", 1002: "release", 1003: "epoch", 1014: "licence", 1022: "arch", 1044: "source",
        1028: "sizes", 1030: "modes", 1035: "digests", 1037: "flags", 1116: "folder_of", 1117: "names", 1118: "folders", 5011: "digest_kind"}
LICENCE_FILE = 1 << 7  # RPMFILE_LICENSE: what a package's %license names


def header(blob):
    """One package's fields: a count of entries, the size of the values, the entries (tag, type, offset, count), the values."""
    count, size = struct.unpack(">II", blob[:8])
    values = blob[8 + 16 * count:]
    if len(values) != size:
        raise ValueError("a package in rpm's database has the wrong length")
    found = {}
    for i in range(count):
        tag, kind, offset, number = struct.unpack(">IIII", blob[8 + 16 * i:24 + 16 * i])
        if tag not in TAGS:
            continue
        if kind in (3, 4):
            found[TAGS[tag]] = list(struct.unpack_from(f">{number}{'H' if kind == 3 else 'I'}", values, offset))
        elif kind == 7:
            found[TAGS[tag]] = values[offset:offset + number]
        elif kind in (6, 8, 9):
            texts = values[offset:].split(b"\0", number)[:number]
            found[TAGS[tag]] = [t.decode(errors="surrogateescape") for t in texts]
    return found


def signer(h):
    """The ID of the key that signed a package's header, by the signature's own word, or None. Nothing is verified here:
    ../rpm/check-signatures.sh does that before the package is installed."""
    data = h.get("signature_rsa") or h.get("signature_dsa") or (base64.b64decode(h["signatures"][0]) if h.get("signatures") else b"")
    if not data:
        return None
    if data[:1] in (b"\x88", b"\x89", b"\x8a", b"\xc2"):  # a signature packet, by the old or the new form of a length
        old = {0x88: 2, 0x89: 3, 0x8a: 5}.get(data[0])
        body = data[old or (2 if data[1] < 192 else 3 if data[1] < 224 else 6):]
        if body[0] == 3:
            return body[7:15].hex()
        if body[0] == 4:
            at = 4
            for _ in range(2):  # the signed fields, then the others
                end = at + 2 + int.from_bytes(body[at:at + 2])
                at += 2
                while at < end:
                    if body[at] >= 192:
                        raise ValueError("a package's signature has a long field")
                    field = body[at + 1:at + 1 + body[at]]
                    if field[0] & 0x7f == 16:
                        return field[1:9].hex()
                    if field[0] & 0x7f == 33:
                        return field[-8:].hex()
                    at += 1 + body[at]
    raise ValueError("a package's signature is not understood")


def packages(database):
    """Every installed package but the signing keys, which rpm keeps as packages without an architecture."""
    with tempfile.TemporaryDirectory() as t:
        path = pathlib.Path(t) / "rpmdb.sqlite"
        path.write_bytes(database if isinstance(database, bytes) else pathlib.Path(database).read_bytes())
        with sqlite3.connect(path) as db:
            headers = [header(blob) for (blob,) in db.execute("SELECT blob FROM Packages")]
        db.close()
    made = []
    for h in headers:
        if h["name"] == ["gpg-pubkey"]:
            continue
        one = {k: h[k][0] for k in ("name", "arch", "licence", "source")}
        one["version"] = f"{h['version'][0]}-{h['release'][0]}"
        one["files"] = [(h["folders"][d] + n, mode, digest, flags) for d, n, mode, digest, flags in
                        zip(h.get("folder_of", []), h.get("names", []), h.get("modes", []), h.get("digests", []), h.get("flags", []))]
        one["signer"] = signer(h)
        one["sha256"] = h.get("digest_kind") == [8]
        made.append(one)
    if not made:
        raise ValueError("rpm's database has no packages")
    return sorted(made, key=lambda p: (p["name"], p["version"], p["arch"]))


def lock(path):
    """{file name of a package: sha256} of a packages.lock."""
    return {file: sha for sha, file, _ in (line.split() for line in pathlib.Path(path).read_text().splitlines() if not line.startswith("#"))}


def file_name(package):
    return f"{package['name']}-{package['version']}.{package['arch']}.rpm"


def unchanged(tree):
    for package in packages(next(p for p in (tree / name[1:] for name in PATHS) if p.exists())):
        for name, mode, digest, _ in package["files"] if package["sha256"] else ():
            path = tree / name[1:]
            if mode & 0o170000 == 0o100000 and digest and path.is_file() and not path.is_symlink():
                with open(path, "rb") as f:
                    if hashlib.file_digest(f, "sha256").hexdigest() == digest:
                        yield name[1:]


if __name__ == "__main__":
    if sys.argv[1] == "--unchanged":
        print(*unchanged(pathlib.Path(sys.argv[2])), sep="\n")
        sys.exit()
    for p in packages(sys.argv[1]):
        print(p["name"], p["version"], p["arch"], p["source"], p["licence"], sep="\t")
