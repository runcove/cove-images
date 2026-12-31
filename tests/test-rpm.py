#!/usr/bin/env python3
"""test-rpm.py: what reads an image with RPM packages: rpm's database, the list of packages, the labels and the
licences. No image, no network, no rpm. Needs mkfs.ext4, debugfs and sfdisk.
"""
import hashlib
import importlib.util
import pathlib
import sqlite3
import struct
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
ROOT = pathlib.Path(__file__).resolve().parent.parent


def load(path):
    spec = importlib.util.spec_from_file_location(pathlib.Path(path).stem.replace("-", "_"), ROOT / path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


sys.path[:0] = [str(ROOT / "licences"), str(ROOT / "shared/tools"), str(ROOT / "shared/rpm")]
import rpmdb

image_check, record, rpm_sources = (load(p) for p in (
    "shared/tools/image-check.py", "shared/tools/build-record.py", "licences/rpm-sources.py"))


def blob(name, version, release, files=(), arch="x86_64", licence="MIT", epoch=None):
    """A package as rpm's database holds it. files: (path, content or None for a folder, flags)."""
    folders = sorted({p.rpartition("/")[0] + "/" for p, _, _ in files})
    fields = [(1000, 6, [name]), (1001, 6, [version]), (1002, 6, [release]), (1014, 6, [licence]), (1022, 6, [arch]),
              (1044, 6, [f"{name}-{version}-{release}.src.rpm"])]
    if epoch:
        fields.append((1003, 4, [epoch]))
    if files:
        fields += [(1030, 3, [0o040755 if c is None else 0o100644 for _, c, _ in files]),
                   (1035, 8, ["" if c is None else hashlib.sha256(c).hexdigest() for _, c, _ in files]), (1037, 4, [f for *_, f in files]),
                   (1116, 4, [folders.index(p.rpartition("/")[0] + "/") for p, _, _ in files]),
                   (1117, 8, [p.rpartition("/")[2] for p, _, _ in files]), (1118, 8, folders), (5011, 4, [8])]
    entries, values = b"", b""
    for tag, kind, what in fields:
        if kind in (3, 4):
            values += b"\0" * (-len(values) % 4)
        entries += struct.pack(">IIII", tag, kind, len(values), len(what))
        values += struct.pack(f">{len(what)}{'H' if kind == 3 else 'I'}", *what) if kind in (3, 4) else b"".join(w.encode() + b"\0" for w in what)
    return struct.pack(">II", len(fields), len(values)) + entries + values


def database(path, *blobs):
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE Packages (hnum INTEGER PRIMARY KEY, blob BLOB)")
    db.executemany("INSERT INTO Packages (blob) VALUES (?)", [(b,) for b in blobs])
    db.commit()
    db.close()


class Rpm(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = pathlib.Path(t.name)
        self.tree = self.t / "tree"
        self.db = self.tree / rpmdb.PATH[1:]

    def test_large_scan_leaves_out_fedoras_own_files(self):
        """.github/large/judge-findings.py on a system with RPM packages; test-judge-findings.py has the other cases."""
        judge = load(".github/large/judge-findings.py")
        database(self.db, blob("a", "1", "1", [("/usr/bin", None, 0), ("/usr/bin/same", b"same", 0), ("/bin/merged", b"merged", 0), ("/usr/bin/changed", b"old", 0)]))
        (self.tree / "usr/bin").mkdir()
        (self.tree / "bin").symlink_to("usr/bin")
        for name in ("same", "merged", "changed", "added"):
            (self.tree / "usr/bin" / name).write_text(name)

        def counts(path, kind="go-module"):
            match = {"vulnerability": {"id": "X", "severity": "High", "fix": {"state": "fixed", "versions": ["2"]}},
                     "artifact": {"name": "lib", "version": "1", "type": kind, "locations": [{"path": path}]}}
            return len(judge.judge(self.tree, {"distro": {"name": "fedora"}, "matches": [match]})[0])
        self.assertEqual([counts(f"/usr/bin/{n}") for n in ("same", "merged", "changed", "added")], [0, 0, 1, 1])
        self.assertEqual(counts("/usr/bin/same", "rpm"), 1)

    def test_database(self):
        database(self.db, blob("b", "2", "1", epoch=3), blob("a", "1.0", "2.fc44", [("/usr/x", b"x", 0), ("/usr", None, 0)], "noarch"),
                 blob("gpg-pubkey", "1", "1"))
        a, b = rpmdb.packages(self.db)
        self.assertEqual((a["name"], a["version"], a["arch"], a["source"]), ("a", "1.0-2.fc44", "noarch", "a-1.0-2.fc44.src.rpm"))
        self.assertEqual([f[:2] for f in a["files"]], [("/usr/x", 0o100644), ("/usr", 0o040755)])
        self.assertEqual(rpmdb.file_name(b), "b-2-1.x86_64.rpm")

    def test_lock(self):
        lock = self.t / "packages.lock"
        lock.write_text(f"# made\n{'1' * 64}  a-1-1.x86_64.rpm  a-1-1.src.rpm\n{'2' * 64}  c-1-1.x86_64.rpm  c-1-1.src.rpm\n")
        database(self.db, blob("a", "1", "1"), blob("b", "1", "1"))
        installed = rpmdb.packages(self.db)
        self.assertEqual(image_check.check_lock(installed, lock),
                         ["the package b-1-1.x86_64.rpm is not in packages.lock", "the package c-1-1.x86_64.rpm is not installed"])
        found, wrong = record.rpm_packages(rpmdb, self.db, lock)
        self.assertEqual(found, [{"name": "a", "version": "1-1", "architecture": "x86_64", "sha256": "1" * 64}])
        self.assertEqual(wrong, ["package b-1-1.x86_64.rpm is not in packages.lock"])

    def test_licences(self):
        database(self.db, blob("a", "1", "1", [("/usr/share/licenses/a/COPYING", b"x", rpmdb.LICENCE_FILE)]), blob("b", "1", "1", licence=""))
        installed = rpmdb.packages(self.db)
        self.assertEqual(image_check.check_rpm_licences(installed, set()),
                         ["the package b names no licence", "/usr/share/licenses/a/COPYING of the package a is missing"])
        self.assertEqual(len(image_check.check_rpm_licences(installed, {"/usr/share/licenses/a/COPYING"})), 1)

    def test_labels(self):
        self.tree.mkdir()
        for name in ("good", "none", "unlabeled"):
            (self.tree / name).write_text(name)
        fs, disk = self.t / "fs", self.t / "disk"
        subprocess.run(["mkfs.ext4", "-q", "-I", "256", "-d", self.tree, fs, "8M"], check=True)
        for name, label in (("good", "etc_t"), ("unlabeled", "unlabeled_t")):
            subprocess.run(["debugfs", "-w", "-R", f"ea_set /{name} security.selinux system_u:object_r:{label}:s0", fs], check=True, capture_output=True)
        # On a machine with SELinux, mkfs.ext4 copies that machine's label.
        subprocess.run(["debugfs", "-w", "-R", "ea_rm /none security.selinux", fs], check=True, capture_output=True)
        disk.write_bytes(bytes(1 << 20) + fs.read_bytes() + bytes(1 << 20))
        subprocess.run(["sfdisk", "-q", "--label", "gpt", disk], input=b"start=2048, size=16384, type=L", check=True)
        read = image_check.Disk(disk)
        inodes = {inode: path for path, inode, mode in read.walk() if mode & 0o170000 == 0o100000}
        self.assertEqual(len(inodes), 3)
        self.assertEqual(image_check.check_labels(read, inodes, "SELINUX=enforcing\n"), ["2 files have no SELinux label, such as /none, /unlabeled"])
        good = {i: p for i, p in inodes.items() if p == "/good"}
        self.assertEqual(image_check.check_labels(read, good, "SELINUX=enforcing\n"), [])
        self.assertEqual(image_check.check_labels(read, good, "SELINUX=permissive\n"), ["SELinux is not enforcing"])

    def test_drop_package_files(self):
        database(self.db, blob("a", "1", "1", [("/usr/same", b"same", 0), ("/usr/changed", b"before", 0)]))
        for name in ("same", "changed", "own"):
            (self.tree / "usr" / name).write_text(name)
        subprocess.run([ROOT / ".github/drop-package-files.sh", self.tree], check=True, capture_output=True)
        self.assertEqual(sorted(p.name for p in (self.tree / "usr").iterdir() if p.is_file()), ["changed", "own"])

    def test_list_of_licences(self):
        database(self.db, blob("a", "1", "1", licence="MIT AND BSD-3-Clause"))
        out = subprocess.run([ROOT / "licences/list.py", "--image", "fedora-44-slim", self.tree], check=True, capture_output=True, text=True).stdout
        self.assertEqual(out.splitlines()[0].split("\t")[3], "licences named in its License field")
        self.assertEqual(out.splitlines()[1], "a\t1-1\ta 1-1\tMIT AND BSD-3-Clause")

    def test_the_older_place_of_the_database(self):
        """Rocky Linux 9 has it in /var/lib/rpm."""
        database(self.tree / rpmdb.PATHS[1][1:], blob("a", "1", "1", [("/usr/same", b"same", 0)]))
        (self.tree / "usr").mkdir()
        (self.tree / "usr/same").write_text("same")
        (self.tree / "usr/own").write_text("own")
        out = subprocess.run([ROOT / "licences/list.py", "--image", "rocky-9-slim", self.tree], check=True, capture_output=True, text=True).stdout
        self.assertEqual(out.splitlines()[1], "a\t1-1\ta 1-1\tMIT")
        subprocess.run([ROOT / ".github/drop-package-files.sh", self.tree], check=True, capture_output=True)
        self.assertEqual([p.name for p in (self.tree / "usr").iterdir() if p.is_file()], ["own"])

    def test_source_addresses(self):
        env = rpm_sources.settings("fedora-44-slim")
        file, urls = rpm_sources.addresses(env, "gcc", "16.2.1-3.fc44")
        self.assertEqual(file, "gcc-16.2.1-3.fc44.src.rpm")
        self.assertTrue(urls[0].endswith("/releases/44/Everything/source/tree/Packages/g/" + file), urls)
        self.assertTrue(urls[1].endswith("/updates/44/Everything/source/tree/Packages/g/" + file), urls)
        self.assertTrue(urls[2].endswith("/packages/gcc/16.2.1/3.fc44/data/signed/6d9f90a6/src/" + file), urls)

    def test_source_addresses_of_named_places(self):
        file, urls = rpm_sources.addresses(rpm_sources.settings("rocky-10-slim"), "Judy", "1.0.5-38.el10")
        self.assertEqual(file, "Judy-1.0.5-38.el10.src.rpm")
        self.assertEqual([u.split("/rocky/10.3/")[1] for u in urls], [f"{r}/source/tree/Packages/j/{file}" for r in ("BaseOS", "AppStream")] * 2)
        self.assertEqual([u.split("/")[3] for u in urls], ["pub", "pub", "vault", "vault"])


if __name__ == "__main__":
    unittest.main()
