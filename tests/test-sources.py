#!/usr/bin/env python3
"""test-sources.py: sources.py gets every source package of a list, and refuses a missing or changed one.
The same for the sources built into packages, and list.py refuses one that has no line for it.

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
spec = importlib.util.spec_from_file_location("list", pathlib.Path(src.__file__).with_name("list.py"))
lst = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lst)
OLD = "20250101T000000Z"
BUILT = "# a comment\ninstalled packages\tsource\tversion\tlicences\tfound in\tduty\n"
DATE = "20260102T030405Z"
PROGRAMS = "# a comment\nprogram\tsource\tversion\turl\tsize\tsha256\tlicence\n"
REAL = src.PROGRAMS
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
        src.BUILT_IN = self.t / "built-in-sources.tsv"
        src.BUILT_IN.write_text(BUILT)
        src.PROGRAMS = self.t / "program-sources.tsv"
        src.PROGRAMS.write_text(PROGRAMS)

    def older(self, where=f"{OLD} questing", packages="other, two-bin"):
        """A source that is only in an older list of another series."""
        base = self.t / "archive" / OLD
        (base / "old").mkdir(parents=True)
        (base / "old/in_1.dsc").write_text("made-up in_1.dsc")
        release = "Suite: questing\nSHA256:\n"
        for component in src.COMPONENTS:
            name = f"{component}/source/Sources.xz"
            text = "Package: in\nVersion: 1\nChecksums-Sha256:\n" + line(b"made-up in_1.dsc", "in_1.dsc") + "Directory: old\n"
            data = lzma.compress(text.encode())
            (base / "dists/questing" / component / "source").mkdir(parents=True)
            (base / "dists/questing" / name).write_bytes(data)
            release += line(data, name)
        (base / "dists/questing/InRelease").write_text(release)
        src.BUILT_IN.write_text(BUILT + f"{packages}\tin\t1\tMIT\t{where}\tno\n")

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

    def test_security_archive(self):
        """Debian has its security updates in an archive of their own, and names a series by Codename."""
        base, field, suites = src.SECURITY, src.SERIES, src.SUITES
        self.addCleanup(lambda: (setattr(src, "SECURITY", base), setattr(src, "SERIES", field), setattr(src, "SUITES", suites)))
        src.SECURITY, src.SERIES = (self.t / "safe").as_uri(), "Codename"
        for old in suites:
            release = self.t / "archive" / DATE / "dists" / old / "InRelease"
            release.write_text(release.read_text().replace("Suite:", "Suite: other\nCodename:"))
        (self.t / "safe" / DATE / "dists").mkdir(parents=True)
        (self.t / "archive" / DATE / "dists/resolute-security").rename(self.t / "safe" / DATE / "dists/resolute-security")
        self.pool.rename(self.t / "safe" / DATE / "pool")
        src.SUITES = ("resolute-security",)
        self.assertIn("2 source packages, 3 files", self.run_it())

    def test_record_of_another_image(self):
        self.record.write_text(json.dumps(json.loads(self.record.read_text()) | {"recipe": "debian-13-slim"}))
        self.refused("give --image debian-13-slim")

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

    def test_built_in(self):
        self.older()
        self.assertIn("3 source packages, 4 files", self.run_it())
        self.assertEqual((self.out / "in_1/in_1.dsc").read_text(), "made-up in_1.dsc")
        self.assertIn("\nin\t1\tin_1.dsc\t", (self.out / "sources.tsv").read_text())

    def test_built_into_no_package_of_the_list(self):
        self.older(packages="other")
        self.assertIn("2 source packages, 3 files", self.run_it())

    def test_built_in_not_found(self):
        self.older(where="not found")
        self.refused("no place in an archive: in 1")

    def test_built_in_not_in_that_list(self):
        self.older()
        src.BUILT_IN.write_text(src.BUILT_IN.read_text().replace("\tin\t1\t", "\tin\t2\t"))
        self.refused(f"not in the archive of {OLD} questing: in 2")

    def program(self, sha=None):
        file = self.t / "tool-1.crate"
        file.write_text("made-up tool")
        data = file.read_bytes()
        src.PROGRAMS.write_text(PROGRAMS + f"tool\ttool\t1\t{file.as_uri()}\t{len(data)}\t{sha or hashlib.sha256(data).hexdigest()}\tEUPL-1.2\n")

    def test_program(self):
        self.program()
        self.assertIn("3 source packages, 4 files", self.run_it())
        self.assertEqual((self.out / "program-tool_1/tool-1.crate").read_text(), "made-up tool")

    def test_changed_program(self):
        self.program("0" * 64)
        self.refused("tool-1.crate does not have the size and checksum")

    def test_programs_are_those_of_the_image(self):
        pins = REAL.parent.parent / "shared/slim/pins"
        text = lzma.decompress((pins / "libraries.txt.xz").read_bytes()).decode()
        lock, downloads = (pins / "mise.lock").read_text(), (pins / "downloads.env").read_text()
        for row in src.rows(REAL):
            program, source, version = row["program"], row["source"], row["version"]
            if source == "ansi_colours":
                self.assertRegex(text, rf"(?m)^{program}\s+{source}\s+{version}\s")
            elif program == "mise":
                self.assertIn(f"/v{version}/", downloads)
            else:
                self.assertIn(f'[[tools.{program}]]\nversion = "{version}"\n', lock)


class BuiltInList(unittest.TestCase):
    def rows(self, field):
        with tempfile.TemporaryDirectory() as t:
            tree = pathlib.Path(t)
            (tree / "usr/share/doc/one").mkdir(parents=True)
            (tree / "usr/share/doc/one/copyright").write_text("public domain")
            (tree / "var/lib/dpkg").mkdir(parents=True)
            (tree / "var/lib/dpkg/status").write_text(f"Package: one\nStatus: install ok installed\nVersion: 1\n{field}\n")
            lst.BUILT_IN = tree / "built-in-sources.tsv"
            lst.BUILT_IN.write_text(BUILT + "one\tin\t1:2-1\tMIT\tx\tno\n")
            return list(lst.rows(tree))

    def test_known(self):
        for field in ("Built-Using: in (= 1:2-1), one (= 1)", "Static-Built-Using: in (= 1:2-1)"):
            self.assertEqual(len(self.rows(field)), 1)

    def test_unknown(self):
        for key in ("Built-Using", "Static-Built-Using"):
            with self.assertRaises(SystemExit) as e:
                self.rows(f"{key}: in (= 1:2-1), new (= 3)")
            self.assertIn("not in built-in-sources.tsv: new 3 (in one)", e.exception.code)


if __name__ == "__main__":
    unittest.main()
