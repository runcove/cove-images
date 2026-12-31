#!/usr/bin/env python3
"""test-build-record.py: build-record.py refuses each internal thing, and a package without a checksum.

No image and no network. The names below are made up.
"""
import copy
import importlib.util
import pathlib
import re
import sys
import unittest

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("build_record", pathlib.Path(__file__).resolve().parent.parent / "shared/tools/build-record.py")
br = importlib.util.module_from_spec(spec)
spec.loader.exec_module(br)
ENV = pathlib.Path(__file__).resolve().parent.parent / "ubuntu-2604-slim/image.env"
br.FORMS["kernel"] = re.search(r"^KERNEL_FORM='(.*)'$", ENV.read_text(), re.M)[1]

NAMES = {"buildbox-7", "alex"}
GOOD = {
    "recipe": "ubuntu-2604-slim", "recipe_commit": "a" * 40, "mkosi": "27.1", "archive_snapshot": "20260102T030405Z", "kernel": "7.0.0-15-generic",
    "downloads": [{"name": "aqua:owner/tool", "version": "1.2.3", "url": "https://github.com/owner/tool/releases/download/v1.2.3/tool-v1.2.3.tar.gz", "sha256": "b" * 64}],
    "packages": [{"name": "adduser", "version": "10.0.0.1-2", "architecture": "all", "sha256": "c" * 64}],
}


def package(name, version, extra):
    return f"Package: {name}\nVersion: {version}\nArchitecture: amd64\n{extra}\n"


class Record(unittest.TestCase):
    def refused(self, why, **change):
        record = copy.deepcopy(GOOD)
        for key, value in change.items():
            if key in ("url", "name", "version"):
                record["downloads"][0][key] = value
            else:
                record[key] = value
        got = br.refusals(record, NAMES)
        self.assertEqual(len(got), 1, got)
        self.assertIn(why, got[0])

    def test_good(self):
        self.assertEqual(br.refusals(GOOD, NAMES), [])

    def test_versions_of_rpm_packages(self):  # ^: a snapshot after the release, ~: before it
        packages = [GOOD["packages"][0] | {"version": v, "architecture": "x86_64"} for v in ("9.18.51^git20261102.973d8646-3.fc44", "2.0~rc1-1.fc44")]
        self.assertEqual(br.refusals(GOOD | {"packages": packages}, NAMES), [])

    def test_the_real_pins_are_public(self):
        made = br.downloads()
        self.assertGreater(len(made), 20)
        self.assertEqual(br.refusals({"downloads": made}, NAMES), [])
        # An image that keeps its system's pip has no other one.
        self.assertEqual([d["name"] for d in made if d not in br.downloads(own_pip=True)], ["pip"])

    def test_machine_and_user(self):
        self.refused("this machine", url="https://github.com/alex/tool.tar.gz")
        self.refused("this machine", version="1.2-Buildbox-7")

    def test_home_folder(self):
        self.refused("home folder", url="https://github.com/home/ubuntu/tool")

    def test_private_addresses(self):
        for a in ("10.1.2.3", "192.168.0.9", "172.16.5.5", "100.64.1.1", "127.0.0.1", "169.254.1.1", "fd20:ce::254", "fe80:1::2"):
            with self.subTest(a):
                self.refused("private address", version=a)

    def test_internal_host(self):
        self.refused("internal host", name="registry.corp")
        self.refused("not on a known public host", url="https://git.example.com/tool.tar.gz")
        self.refused("form of its key", url="https://github.com@git.example.com/tool.tar.gz")
        self.refused("form of its key", url="http://github.com/tool.tar.gz")

    def test_tracker_ids(self):
        for i in ("project-ab12.4", "project-ab12.4.5", "ABC-123"):
            with self.subTest(i):
                self.refused("tracker id", version=i)

    def test_free_text_and_new_keys(self):
        self.refused("form of its key", recipe="the recipe on my machine")
        self.refused("form of its key", note="x")
        self.refused("form of its key", recipe_commit="main")
        self.refused("form of its key", kernel="")

    def test_packages(self):
        status = package("a", "1", "Status: install ok installed") + "\n" + package("gone", "1", "Status: deinstall ok config-files")
        listed = package("a", "1", "SHA256: " + "d" * 64)
        self.assertEqual(br.packages(status, [listed, listed]),
                         ([{"name": "a", "version": "1", "architecture": "amd64", "sha256": "d" * 64}], []))
        for lists in ([], [package("a", "2", "SHA256: " + "d" * 64)], [listed, package("a", "1", "SHA256: " + "e" * 64)]):
            self.assertIn("one is needed", br.packages(status, lists)[1][0])
        self.assertEqual(br.packages("", [listed])[1], ["the disk's package list is empty"])


if __name__ == "__main__":
    unittest.main()
