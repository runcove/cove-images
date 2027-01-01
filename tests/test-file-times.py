#!/usr/bin/env python3
"""test-file-times.py: shared/tools/file-times.py, and who calls it. Two trees with
the same content, made on different days, give the same disk. No image, no root, no mount. Needs sfdisk, mke2fs, debugfs and e2fsck.
"""
import contextlib
import hashlib
import importlib.util
import io
import os
import pathlib
import py_compile
import re
import struct
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / "shared/tools/file-times.py"
spec = importlib.util.spec_from_file_location("file_times", TOOL)
file_times = importlib.util.module_from_spec(spec)
spec.loader.exec_module(file_times)
MADE, DAY = file_times.MADE, 86400
SNAPSHOT, MOMENT = "20261226T100000Z", 1798279200
PACKAGED = MOMENT - 20 * DAY  # younger than MADE
UUID = "0b6a3c1e-7d2f-4f6e-9a51-2c8d7e4b9f10"


def by(content):
    return file_times.by_content(hashlib.sha256(content.encode() if isinstance(content, str) else content).digest())


class FileTimes(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = pathlib.Path(folder.name)

    def tree(self, name, built):
        """A system's tree as a build of this moment leaves it."""
        tree = self.top / name
        for path, text, when in (("usr/bin/tool", "a tool\n", built), ("usr/bin/packaged", "from a package\n", PACKAGED),
                                 ("usr/lib/new/built.py", "x = 1\n", built), ("usr/lib/old/packaged.py", "y = 1\n", PACKAGED),
                                 ("usr/share/fonts/a/a.ttf", "a font\n", PACKAGED), ("usr/share/fonts/b/b.ttf", "a font\n", PACKAGED)):
            file = tree / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(text)
            os.utime(file, (built, when))
        (tree / "usr/bin/link").symlink_to("tool")
        os.link(tree / "usr/bin/tool", tree / "usr/bin/second-name")
        os.utime(tree / "usr/bin/link", (built, built), follow_symlinks=False)
        for source in ("usr/lib/new/built.py", "usr/lib/old/packaged.py"):
            made = py_compile.compile(tree / source, dfile="/" + source, doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP)
            os.utime(made, (built, built))
        for folder, _, _ in os.walk(tree, topdown=False):
            os.utime(folder, (built, built))
        os.utime(tree / "usr/share/fonts/b", (PACKAGED, PACKAGED))
        return tree

    def step(self, *args):
        with contextlib.redirect_stdout(io.StringIO()) as said:
            file_times.tree_step(str(args[1]), MOMENT)
        return said.getvalue()

    def disk(self, tree):
        """As seal.sh writes it."""
        disk = self.top / f"{tree.name}.raw"
        with open(disk, "wb") as f:
            f.truncate(18 << 20)
        subprocess.run(["sfdisk", "-q", "--label", "gpt", disk], input=f"label-id: {UUID}\nstart=2048, size=32768, uuid={UUID}\n", text=True, check=True)
        subprocess.run(["mke2fs", "-q", "-t", "ext4", "-F", "-b", "4096", "-U", UUID, "-E",
                        f"offset=1048576,hash_seed={UUID},lazy_itable_init=1,root_owner=0:0", "-d", tree, disk, "4096"],
                       env=os.environ | {"E2FSPROGS_FAKE_TIME": str(MADE)}, check=True)
        subprocess.run([sys.executable, "-I", TOOL, "disk", disk, SNAPSHOT], env=os.environ | {"E2FSPROGS_FAKE_TIME": str(MADE)}, check=True, capture_output=True)
        subprocess.run(["e2fsck", "-fn", f"{disk}?offset=1048576"], check=True, capture_output=True)
        return disk

    def times(self, disk, path):
        said = subprocess.run(["debugfs", "-R", f"stat {path}", f"{disk}?offset=1048576"], capture_output=True, text=True, check=True).stdout
        return {name: int(value, 16) for name, value in re.findall(r"^ *([a-z]+time): 0x([0-9a-f]+)", said, re.M)}

    def compiled(self, tree, name):
        return next((tree / name).glob("__pycache__/*.pyc"))

    def test_two_days_one_disk(self):
        disks = []
        for name, built in (("monday", MOMENT + 3 * DAY), ("tuesday", MOMENT + 4 * DAY + 77)):
            tree = self.tree(name, built)
            self.step("tree", tree)
            disks.append(self.disk(tree))
        self.assertEqual(disks[0].read_bytes(), disks[1].read_bytes())
        every = {"ctime", "atime", "mtime", "crtime"}
        for path, when in {"/": MADE, "/usr/bin": MADE, "/usr/bin/tool": by("a tool\n"), "/usr/bin/second-name": by("a tool\n"), "/usr/bin/link": MADE,
                           "/lost+found": MADE, "<8>": MADE, "/usr/bin/packaged": PACKAGED, "/usr/lib/old/packaged.py": PACKAGED}.items():
            self.assertEqual(self.times(disks[1], path), dict.fromkeys(every, when), path)

    def test_without_it_the_days_differ(self):
        # The test above can see a difference.
        made = [self.tree("monday", MOMENT + 3 * DAY), self.tree("tuesday", MOMENT + 4 * DAY)]
        self.assertNotEqual(*(self.compiled(t, "usr/lib/new").read_bytes() for t in made))
        self.assertNotEqual(*(self.disk(t).read_bytes() for t in made))

    def test_compiled_python_stays_valid(self):
        tree = self.tree("t", MOMENT + DAY)
        old = self.compiled(tree, "usr/lib/old").read_bytes()
        unchecked = py_compile.compile(tree / "usr/lib/new/built.py", cfile=tree / "usr/lib/new/hash.pyc", invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
        stale = tree / "usr/lib/new/__pycache__/stale.cpython-1.pyc"
        (tree / "usr/lib/new/stale.py").write_text("z = 1\n")
        os.utime(tree / "usr/lib/new/stale.py", (MOMENT + DAY, MOMENT + DAY))
        stale.write_bytes(b"abcd" + bytes(4) + struct.pack("<II", MOMENT + 5, 6))
        (tree / "usr/lib/new/alone.pyc").write_bytes(b"abcd" + bytes(4) + struct.pack("<II", MOMENT + DAY, 6))
        before = {f: f.read_bytes() for f in (pathlib.Path(unchecked), stale, tree / "usr/lib/new/alone.pyc")}
        self.assertIn("1 compiled Python files, 0 compiled profiles, 3 folders", self.step("tree", tree))
        self.assertEqual(self.compiled(tree, "usr/lib/old").read_bytes(), old)
        self.assertEqual({f: f.read_bytes() for f in before}, before, "another kind, a wrong one and one without source stay")
        # Python itself takes it, once the source has its time.
        os.utime(tree / "usr/lib/new/built.py", (by("x = 1\n"),) * 2)
        said = subprocess.run([sys.executable, "-v", "-B", "-c", "import built"], cwd=tree / "usr/lib/new", env={"PYTHONPATH": "."}, capture_output=True, text=True, check=True).stderr
        self.assertRegex(said, r"built\.cpython-\d+\.pyc matches")

    def test_same_size_other_content(self):
        seen = []
        for name, text in (("one", "version 1\n"), ("two", "version 2\n")):
            tree = self.tree(name, MOMENT + DAY)
            (tree / "usr/bin/tool").write_text(text)
            self.step("tree", tree)
            disk = self.disk(tree)
            seen.append(self.times(disk, "/usr/bin/tool")["mtime"])
            self.assertEqual(seen[-1], by(text))
            self.assertEqual(self.times(disk, "/usr/lib/new/built.py")["mtime"], by("x = 1\n"))
        self.assertNotEqual(*seen)
        self.assertTrue(all(MADE <= when < MADE + file_times.SPAN < MOMENT for when in seen))

    def test_content_is_read_right_from_the_disk(self):
        tree = self.tree("t", MOMENT + DAY)
        contents = {"empty": b"", "one-block": b"x" * 4096, "long": os.urandom(3_000_001), "zeros": bytes(70_000),
                    "ends-in-zeros": b"a" + bytes(99_999), "holes": b"".join(os.urandom(4096) + bytes(8192) for _ in range(200))}
        for name, content in contents.items():
            (tree / name).write_bytes(content)
        disk = self.disk(tree)
        # "holes" has more pieces than an inode holds, so they are listed in a block of their own.
        self.assertIn("ETB", subprocess.run(["debugfs", "-R", "stat /holes", f"{disk}?offset=1048576"], capture_output=True, text=True, check=True).stdout)
        self.assertEqual({n: self.times(disk, f"/{n}")["mtime"] for n in contents}, {n: by(c) for n, c in contents.items()})

    def test_the_list(self):
        tree = self.tree("t", MOMENT + DAY)
        (tree / "long").symlink_to("x" * 200)
        said = subprocess.run([sys.executable, "-I", TOOL, "list", self.disk(tree)], capture_output=True, text=True, check=True).stdout.splitlines()
        lines = {line.split("\t")[0]: line.split("\t")[1:] for line in said}
        sha = lambda text: hashlib.sha256(text.encode()).hexdigest()
        self.assertEqual(lines["b'/usr/bin/tool'"], ["100644", "7", str(by("a tool\n")), sha("a tool\n")])
        self.assertEqual(lines["b'/usr/bin/second-name'"], lines["b'/usr/bin/tool'"])
        self.assertEqual((lines["b'/usr/bin/link'"][3], lines["b'/long'"][3]), (sha("tool"), sha("x" * 200)))
        self.assertEqual(lines["b'/usr/bin'"][3], "-")
        self.assertEqual(len(said), len(list(tree.rglob("*"))) + 1, "every file, and lost+found")

    def test_folders_of_fonts(self):
        tree = self.tree("t", MOMENT + DAY)
        self.step("tree", tree)
        self.assertEqual([int((tree / "usr/share/fonts" / d).stat().st_mtime) for d in ("", "a", "b")], [MADE, MADE, PACKAGED])

    def test_folders_of_fonts_behind_links(self):
        """fontconfig goes by the time of the folder a link leads to, which may be outside the fonts' own."""
        tree, outside = self.tree("t", MOMENT + DAY), self.top / "outside"
        absolute = pathlib.Path(f"{tree}{outside}")
        for folder in (tree / "usr/share/poppler/relative", absolute, outside):
            folder.mkdir(parents=True)
            os.utime(folder, (MOMENT + DAY, MOMENT + DAY))
        fonts = tree / "usr/share/fonts"
        for name, to in (("relative", "../poppler/relative"), ("absolute", str(outside)), ("circle", "."), ("self", "self"), ("nowhere", "/no/such/folder")):
            (fonts / name).symlink_to(to)
        os.utime(fonts / "b", ns=(PACKAGED * 10**9 + 5, PACKAGED * 10**9 + 5))
        self.step("tree", tree)
        when = lambda folder: folder.stat().st_mtime_ns / 10**9
        self.assertEqual((when(fonts), when(tree / "usr/share/poppler/relative"), when(absolute)), (MADE, MADE, MADE))
        self.assertEqual(when(outside), MOMENT + DAY, "the same path of this machine is left alone")
        self.assertEqual((fonts / "b").stat().st_mtime_ns, PACKAGED * 10**9)

    def test_profiles_are_not_older_than_their_sources(self):
        tree = self.tree("t", MOMENT + DAY)
        for path, when in (("etc/apparmor.d/a", PACKAGED), ("etc/apparmor.d/own", MOMENT + DAY), ("var/cache/apparmor/1.0/a", MOMENT + DAY)):
            (tree / path).parent.mkdir(parents=True, exist_ok=True)
            (tree / path).write_text("x")
            os.utime(tree / path, (when, when))
        self.step("tree", tree)
        self.assertEqual(int((tree / "var/cache/apparmor/1.0/a").stat().st_mtime), PACKAGED)
        self.assertEqual(self.times(self.disk(tree), "/var/cache/apparmor/1.0/a")["mtime"], PACKAGED)

    def test_wrong_calls(self):
        for args in ((), ("tree", "x"), ("disk", "x", "yesterday"), ("other", "x", SNAPSHOT)):
            self.assertNotEqual(subprocess.run([sys.executable, "-I", TOOL, *args], capture_output=True, check=False).returncode, 0, args)

    def test_who_uses_it(self):
        seal, build = (ROOT / "shared/large/seal.sh").read_text(), (ROOT / "shared/build.sh").read_text()
        # The fonts' caches after their folders; the times after the last writer of the disk.
        for text, order in ((seal, ['"${file_times[@]}" tree "$R"', "in_tree fc-cache -s -r", "mke2fs -q", 'labels.py" --none', '"${file_times[@]}" disk "$new"']),
                            (build, ["mkosi -C", 'file-times.py" disk "$OUT/$IMG.raw" "$snapshot"', "image-check.py", 'mv "$OUT/$IMG.raw"'])):
            places = [text.index(words) for words in order]
            self.assertEqual(places, sorted(places))
        self.assertIn('--created "$created"', build)
        self.assertIn('file-times.py" tree "$BUILDROOT" "${COVE_SNAPSHOT:?}"', (ROOT / "shared/mkosi.finalize").read_text())
        for text in (seal, (ROOT / "shared/large/unpack-disk.sh").read_text(), (ROOT / "shared/slim/mkosi.conf").read_text()):
            self.assertIn(str(MADE), text)
        # Each image names the moment where its build reads it, and a night writes the new one into the same lines.
        for env in ROOT.glob("*/image.env"):
            text, folder = env.read_text(), env.parent
            if re.search("(?m)^BASE=", text):
                self.assertRegex(text, r"(?m)^SNAPSHOT=\d{8}T\d{6}Z$", folder.name)
            elif lock := re.search("(?m)^RPM_LOCK=(.+)$", text):
                self.assertRegex((folder / lock[1]).read_text().split("\n")[0], r"^#.* \d{8}T\d{6}Z$", folder.name)
            elif "FAMILY=redhat" not in text:
                self.assertRegex((folder / "mkosi.conf").read_text(), r"(?m)^Snapshot=\d{8}T\d{6}Z$", folder.name)


if __name__ == "__main__":
    unittest.main()
