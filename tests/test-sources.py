#!/usr/bin/env python3
"""test-sources.py: sources.py gets every source package of a list, and refuses a missing or changed one.

A small made-up archive in a folder; no network. Only gpgv's check of the signature is replaced.
"""
import contextlib
import hashlib
import importlib.util
import io
import lzma
import json
import pathlib
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("sources", pathlib.Path(__file__).resolve().parent.parent / "licences/sources.py")
src = importlib.util.module_from_spec(spec)
spec.loader.exec_module(src)
DATE = "20260102T030405Z"
IMAGE = "binary-package\tversion\tsource-package\tsource-version\tarchitecture\none:amd64\t1-1\tone\t1-1\tamd64\ntwo-bin\t5\ttwo\t1:2-1\tall\n"
REPOSITORY = "package\tversion\tsource package\tlicences named in its copyright file\none\t1-1\tone 1-1\tMIT\ntwo-bin\t5\ttwo 1:2-1\tGPL\n"


def line(data, name):
    return f" {hashlib.sha256(data).hexdigest()} {len(data)} {name}\n"


class Sources(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.t = pathlib.Path(t.name)
        self.pool = self.t / "archive" / DATE / "pool"
        self.pool.mkdir(parents=True)
        src.BASE, src.signed = (self.t / "archive").as_uri(), lambda path: path.read_text()
        src.time.sleep = lambda _: None
        texts = {}
        for package, version, component, names in (("one", "1-1", "main", ["one_1.orig.tar.xz", "one_1-1.dsc"]), ("two", "1:2-1", "universe", ["two_2-1.dsc"])):
            for name in names:
                (self.pool / name).write_text(f"made-up {name}")
            texts[component] = f"Package: {package}\nVersion: {version}\nFiles:\n 0 1 x\nChecksums-Sha256:\n" + "".join(
                line((self.pool / n).read_bytes(), n) for n in names) + "Directory: pool\n"
        for suite in src.SUITES:
            release = f"Suite: {suite}\nSHA256:\n"
            for component in src.COMPONENTS:
                name = f"{component}/source/Sources.xz"
                data = lzma.compress(texts[component].encode())
                path = self.t / "archive" / DATE / "dists" / suite / name
                path.parent.mkdir(parents=True)
                path.write_bytes(data)
                release += line(data, name)
            (self.t / "archive" / DATE / "dists" / suite / "InRelease").write_text(release)
        self.record = self.t / "sources.json"
        self.record.write_text(json.dumps({"archive_snapshot": DATE, "packages": [{"name": "one", "version": "1-1"}, {"name": "two-bin", "version": "5"}]}))
        self.out = self.t / "out"

    def run_it(self, text=IMAGE, *what):
        listed = self.t / "packages.tsv"
        listed.write_text(text)
        sys.argv = ["sources.py", "--record", str(self.record), str(listed), *(what or ("--out", str(self.out)))]
        with contextlib.redirect_stdout(io.StringIO()) as said:
            src.main()
        return said.getvalue()

    def refused(self, why, text=IMAGE):
        with self.assertRaises(SystemExit) as e:
            self.run_it(text)
        self.assertIn(why, str(e.exception.code))
        self.assertFalse((self.out / "sources.tsv").exists())

    def test_complete(self):
        for text in (IMAGE, REPOSITORY):
            self.assertIn("2 source packages, 3 files", self.run_it(text))
            rows = [row.split("\t") for row in (self.out / "sources.tsv").read_text().splitlines()]
            self.assertEqual([r[:3] for r in rows[1:]], [["one", "1-1", "one_1-1.dsc"], ["one", "1-1", "one_1.orig.tar.xz"], ["two", "1:2-1", "two_2-1.dsc"]])
            for source, version, name, size, sha in rows[1:]:
                data = (self.out / f"{source}_{version.replace(':', '%3a')}" / name).read_bytes()
                self.assertEqual((len(data), hashlib.sha256(data).hexdigest()), (int(size), sha))

    def test_size(self):
        total = sum(f.stat().st_size for f in self.pool.iterdir())
        self.assertIn(f"3 files, {total} bytes", self.run_it(IMAGE, "--size"))
        self.assertFalse(self.out.exists())

    def test_missing_package(self):
        self.record.write_text(self.record.read_text().replace('"5"', '"6"'))
        self.refused("not in the archive of 20260102T030405Z: two 1:3-1", IMAGE.replace("two-bin\t5", "two-bin\t6").replace("1:2-1", "1:3-1"))

    def test_missing_file(self):
        self.run_it()
        (self.out / "one_1-1/one_1-1.dsc").unlink()
        (self.pool / "one_1-1.dsc").unlink()
        self.refused("one_1-1.dsc")

    def test_changed_file(self):
        (self.pool / "one_1.orig.tar.xz").write_text("made-up one_1.orig.tar.xy")
        self.refused("does not have the size and checksum")

    def test_changed_file_on_disk(self):
        self.run_it()
        path = self.out / "two_1%3a2-1/two_2-1.dsc"
        path.write_text("made-up two_2-1.dsd")
        self.run_it()
        self.assertEqual(path.read_text(), "made-up two_2-1.dsc")

    def test_changed_list(self):
        path = self.t / "archive" / DATE / "dists/resolute/main/source/Sources.xz"
        path.write_bytes(lzma.compress(b"Package: one\n"))
        self.refused("is not the file the archive signed")

    def test_other_record(self):
        self.refused("the list and the build record differ", IMAGE.replace("one:amd64\t1-1", "one:amd64\t1-2"))


if __name__ == "__main__":
    unittest.main()
