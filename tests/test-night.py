#!/usr/bin/env python3
"""A night's versions: what may move, what stays behind, and that the file can carry nothing else. No network."""
import argparse
import contextlib
import importlib.util
import io
import json
import pathlib
import subprocess
import tarfile
import tempfile
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("versions", ROOT / "shared/night/versions.py")
versions = importlib.util.module_from_spec(spec)
spec.loader.exec_module(versions)
bundle = versions.bundle
published = versions.load("published", ROOT / "shared/night/published.py")
exceptions = versions.load("exceptions", ROOT / "shared/night/exceptions.py")

A, B, C = "a" * 64, "b" * 64, "c" * 64
OLD, NEW = "20261230T060000Z", "20261231T105906Z"


def lock(**tools):
    out = "# @generated\n\nlockfile_version = 5\n\n"
    for name, (number, sha) in tools.items():
        place = {"tokei": '"aqua:X/tokei"'}.get(name, name)
        out += (f'[[tools.{place}]]\nversion = "{number}"\nspecifiers = ["latest"]\n\n[tools.{place}."platforms.linux-x64"]\n'
                f'checksum = "sha256:{sha}"\nurl = "https://example.org/{name}/{number}"\n\n')
    return out


def env(mise, vault, sha=A):
    return (f"# Written by update-pins.py.\nMISE_URL=https://github.com/jdx/mise/releases/download/v{mise}/mise\nMISE_SHA256={sha}\n"
            f"VAULT_URL=https://releases.hashicorp.com/vault/{vault}/vault_{vault}_linux_amd64.zip\nVAULT_SHA256={sha}\n")


class Night(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = pathlib.Path(folder.name).resolve() / "repo"
        self.out = self.root.parent / "night.tar"
        for name, text in {
                "deb-1/mkosi.conf": f"[Distribution]\nSnapshot={OLD}\n[Content]\nHostname=x\n",
                "deb-1/image.env": 'SNAPSHOT_HOST=snapshot.debian.org\nOS_VERSION=13\n',
                "deb-1/mkosi.sandbox/etc/apt/sources.list.d/more.sources": f"Types: deb\nURIs: https://snapshot.debian.org/archive/debian/{OLD}\n",
                "ubu-1/mkosi.conf": f"Snapshot={OLD}\n", "ubu-1/image.env": "SNAPSHOT_HOST=snapshot.ubuntu.com\nOS_VERSION=26.04\n",
                "rpm-1/image.env": "FAMILY=redhat\n", "rpm-1/packages.lock": f"# Written by lock.sh. The newest packages of {OLD}\n{A}  one.rpm  one.src.rpm\n",
                "deb-2/image.env": f"BASE=deb-1\nBASE_DIGEST=sha256:{A}\nSNAPSHOT_HOST=snapshot.debian.org\nSNAPSHOT={OLD}\n",
                "shared/slim/pins/mise.lock": lock(bat=("1.0.0", A), fzf=("0.76.0", A), tokei=("12.1.2", A)),
                "shared/slim/pins/downloads.env": env("2026.12.14", "2.2.3"),
                "licences/library-exceptions.tsv": "library\tversion\n", "licences/program-sources.tsv": "x\n", "run.sh": "echo\n"}.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        self.git("init", "-q", "-b", "main")
        self.commit()
        for target in (bundle, versions):
            patch = mock.patch.object(target, "ROOT", self.root)
            patch.start()
            self.addCleanup(patch.stop)

    def git(self, *args):
        return subprocess.run(["git", "-C", self.root, "-c", "user.name=t", "-c", "user.email=t", *args], check=True, capture_output=True, text=True).stdout

    def commit(self):
        self.git("add", "-A")
        self.git("commit", "-qm", "x")

    def note(self, **more):
        note = {"label": "2027-01-02", "epoch": 1798848000, "commit": self.git("rev-parse", "HEAD").strip(), "held": [], "moved": []} | more
        (self.root / bundle.NOTE).write_text(json.dumps(note))
        return note

    def write(self, name, old, new):
        path = self.root / name
        path.write_text(path.read_text().replace(old, new))

    def refuses(self, reason, call, *args):
        with self.assertRaisesRegex(SystemExit, reason):
            call(*args)

    # The file

    def packed(self):
        self.write("deb-1/mkosi.conf", OLD, NEW)
        self.write("shared/slim/pins/mise.lock", "1.0.0", "1.1.0")
        self.note()
        bundle.pack(self.out)
        self.clean()

    def clean(self):
        self.git("checkout", "-q", ".")
        self.git("clean", "-qfd")

    def test_there_and_back(self):
        self.packed()
        first = self.out.read_bytes()
        bundle.take(self.out)
        self.assertIn(NEW, (self.root / "deb-1/mkosi.conf").read_text())
        with contextlib.redirect_stdout(io.StringIO()) as said:
            bundle.check(self.out)
        self.assertEqual(said.getvalue().split(), [bundle.hashlib.sha256(first).hexdigest(), "1798848000", "2027-01-02"])
        bundle.pack(self.out)
        self.assertEqual(self.out.read_bytes(), first)

    def test_a_checkout_that_is_not_the_file(self):
        self.packed()
        bundle.take(self.out)
        self.write("shared/slim/pins/mise.lock", "1.1.0", "1.2.0")
        self.refuses("not the commit and that file", bundle.check, self.out)
        self.clean()
        bundle.take(self.out)
        (self.root / bundle.NOTE).write_text((self.root / bundle.NOTE).read_text().replace("2027", "2028"))
        self.refuses("not the commit and that file", bundle.check, self.out)

    def test_only_versions_go_in(self):
        self.note()
        for name, old, new in (("run.sh", "echo", "curl"), ("deb-1/mkosi.conf", "Hostname=x", "Hostname=y"), ("deb-1/mkosi.conf", OLD, "$(id)"),
                               ("deb-1/mkosi.conf", "Hostname=x", f"Snapshot={NEW}"), ("ubu-1/image.env", "26.04", "24.04"),
                               ("deb-1/mkosi.sandbox/etc/apt/sources.list.d/more.sources", "debian.org/", "example.org/"),
                               ("deb-1/mkosi.conf", "[Content]\n", "[Content]\nX=1\n")):
            with self.subTest(name=name, new=new):
                self.write(name, old, new)
                self.refuses("may (not )?change|another number of lines", bundle.pack, self.out)
                self.git("checkout", "-q", ".")
        (self.root / "shared/slim/pins/new.sh").write_text("x")
        self.refuses("not a file that a night may change", bundle.pack, self.out)

    def tar(self, *entries):
        with tarfile.open(self.out, "w") as tar:
            for name, data, kind in entries:
                entry = tarfile.TarInfo(name)
                entry.size, entry.type, entry.linkname = len(data), kind, "/etc/passwd" if kind == tarfile.SYMTYPE else ""
                tar.addfile(entry, io.BytesIO(data))

    def test_a_made_up_file(self):
        note, plain = json.dumps(self.note()).encode(), tarfile.REGTYPE
        self.clean()
        pins = "shared/slim/pins/mise.lock"
        for reason, entries in {
                "a night may change": [("run.sh", b"x", plain)], "a night may change ": [("../x", b"x", plain)], "a night may change  ": [("/etc/x", b"x", plain)],
                "a night may change   ": [("shared/slim/pins/../../../run.sh", b"x", plain)], "only plain files": [(pins, b"", tarfile.SYMTYPE)],
                "each once": [(pins, b"x", plain), (pins, b"y", plain)]}.items():
            with self.subTest(entries=entries):
                self.tar((bundle.NOTE, note, plain), *entries)
                self.refuses(reason.strip(), bundle.take, self.out)
                self.assertEqual(self.git("status", "--porcelain"), "")
        self.tar((pins, b"x", plain))
        self.refuses("not for this commit", bundle.take, self.out)
        self.tar((bundle.NOTE, note.replace(b"2027-01-02", b"2027-01-02;x"), plain))
        self.refuses("right form", bundle.take, self.out)

    def test_another_commit(self):
        self.packed()
        (self.root / "run.sh").write_text("new\n")
        self.commit()
        self.refuses("not for this commit", bundle.take, self.out)

    def test_the_same_content(self):
        one = {"recipe": "x", "recipe_commit": "1", "archive_snapshot": OLD, "rootfs_sha256": A, "pins_sha256": B,
               "packages": [{"name": "a", "version": "1"}, {"name": "b", "version": "1"}], "downloads": []}
        two = one | {"recipe_commit": "2", "archive_snapshot": NEW, "rootfs_sha256": C, "packages": one["packages"][::-1]}
        self.assertEqual(bundle.content(one), bundle.content(two))
        for change in ({"packages": [{"name": "a", "version": "2"}]}, {"pins_sha256": C}, {"base": "y"}, {"kernel": "7"}, {"downloads": [{"name": "z"}]}):
            self.assertNotEqual(bundle.content(one), bundle.content(two | change), change)

    # Distribution packages

    def held(self, call, *args):
        note = {"held": []}
        call(*args[:-1], note, args[-1]) if call is versions.archive else call(*args, note)
        return note["held"]

    def test_the_archive_of_now(self):
        now = versions.datetime.datetime(2026, 12, 31, 20, tzinfo=versions.datetime.timezone.utc)
        answers = {"debian": json.dumps({"result": {"debian": [OLD, NEW]}}).encode(), "ubuntu": b"Origin: Ubuntu\nDate: Thu, 31 Dec 2026 10:59:06 UTC\n"}
        with mock.patch.object(versions, "get", lambda url: answers["debian" if "debian" in url else "ubuntu"]):
            for image in ("deb-1", "ubu-1", "deb-2"):
                self.assertEqual(self.held(versions.archive, self.root / image, now), [])
        self.assertEqual(self.git("diff", "--stat").count(" | "), 4)
        self.assertNotIn(OLD, self.git("grep", "-h", "20261", "--", "deb-1", "ubu-1", "deb-2"))
        bundle.changed()

    def test_an_archive_that_goes_back_or_is_silent(self):
        now = versions.datetime.datetime(2026, 12, 31, 20, tzinfo=versions.datetime.timezone.utc)
        for answer in (json.dumps({"result": {"debian": ["20250101T000000Z"]}}), "{}", "<html>", json.dumps({"result": {"debian": ["now"]}})):
            with mock.patch.object(versions, "get", lambda url, a=answer: a.encode()):
                held = self.held(versions.archive, self.root / "deb-1", now)
            self.assertEqual((held[0]["tool"], held[0]["stays"]), ("the packages of deb-1", OLD))
            self.assertEqual(self.git("status", "--porcelain"), "")

    def rpm(self, text):
        path = self.root / "rpm-1/packages.lock"
        before = path.read_text()
        args = argparse.Namespace(builder="b", work=self.root.parent)
        def fake(*_command):
            path.write_text("half")
            if text is None:
                raise RuntimeError("no network")
            path.write_text(text)
        with mock.patch.object(versions, "run", fake):
            held = self.held(versions.rpm_list, self.root / "rpm-1", "slim", args)
        return held, path.read_text() != before

    def test_the_list_of_rpm_packages(self):
        head = f"# Written by lock.sh. The newest packages of {NEW}\n"
        self.assertEqual(self.rpm(f"{head}{A}  one.rpm  one.src.rpm\n"), ([], False))
        self.assertEqual(self.rpm(f"{head}{B}  two.rpm  two.src.rpm\n"), ([], True))
        self.git("checkout", "-q", ".")
        for broken in (None, "", head):
            held, changed = self.rpm(broken)
            self.assertEqual((len(held), changed), (1, False), broken)

    # Tools

    def tools(self, new_lock, new_env, refuse=(), side_effect=None):
        """The pins after a night in which update-pins.py finds these, and what the note says."""
        folder = self.root / "shared/slim/pins"
        def fake(*command):
            if command[-1] == "--check":
                return
            if side_effect:
                raise side_effect
            (folder / "mise.lock").write_text(new_lock)
            (folder / "downloads.env").write_text(new_env)
        def gap(tool, _module, _work):
            return "no licence text" if tool in refuse else None
        note = {"held": [], "moved": []}
        args = argparse.Namespace(yesterday=None, grype=None, work=self.root.parent)
        with mock.patch.object(versions, "run", fake), mock.patch.object(versions, "load", lambda *_: mock.Mock(spec=["kinds"])), \
                mock.patch.object(versions, "library_gap", gap), mock.patch.object(versions, "texts"), mock.patch.object(versions, "sources"):
            versions.tools("slim", args, note)
        found = versions.tools_of(versions.read_pins(folder))
        return {t: versions.version(p) for t, p in found.items()}, {h["tool"]: h["why"] for h in note["held"]}, {m["tool"] for m in note["moved"]}

    def test_one_tool_stays_behind_alone(self):
        new = lock(bat=("1.1.0", B), fzf=("0.77.0", B), tokei=("12.1.2", A)), env("2026.12.21", "2.2.4", B)
        now, held, moved = self.tools(*new, refuse=("fzf", "vault"))
        self.assertEqual(now, {"bat": "1.1.0", "fzf": "0.76.0", "tokei": "12.1.2", "mise": "2026.12.21", "vault": "2.2.3"})
        self.assertEqual((held.keys(), moved), ({"fzf", "vault"}, {"bat", "mise"}))
        text = (self.root / "shared/slim/pins/mise.lock").read_text()
        self.assertEqual(text, lock(bat=("1.1.0", B), fzf=("0.76.0", A), tokei=("12.1.2", A)))
        self.assertIn(f"VAULT_SHA256={A}", (self.root / "shared/slim/pins/downloads.env").read_text())

    def test_older_or_with_another_checksum(self):
        _, held, moved = self.tools(lock(bat=("0.9.0", B), fzf=("0.76.0", B), tokei=("12.10.0", B)), env("2026.12.14", "2.2.3"))
        self.assertRegex(held["bat"], "older")
        self.assertRegex(held["fzf"], "another checksum")
        self.assertEqual(moved, {"tokei"})

    def test_when_nothing_can_be_found_out_all_stay(self):
        for new in ({"side_effect": RuntimeError("rate limit")}, {"new_lock": lock(bat=("1.1.0", B)), "new_env": env("2026.12.21", "2.2.4")}):
            now, held, moved = self.tools(**({"new_lock": "", "new_env": ""} | new))
            self.assertEqual((now["bat"], list(held), moved), ("1.0.0", ["every tool of slim"], set()))
            self.assertEqual(self.git("status", "--porcelain"), "")

    def test_a_licence_of_another_kind(self):
        def parts(sha):
            return {"licences.tsv": f"x\tLICENSE\t{sha}\thttps://example.org/{sha}\n"}
        texts = {A: b"MIT 2025", B: b"MIT 2026", C: b"BUSL"}
        def look(new):
            return versions.licence_changed(parts(A), parts(new), lambda d: {d.split()[0].decode()}, lambda url: texts[url.rpartition("/")[2]])
        self.assertIsNone(look(A))
        self.assertIsNone(look(B))
        self.assertRegex(look(C), "was MIT and is now BUSL")

    def test_yesterdays_pins(self):
        self.write("shared/slim/pins/mise.lock", "1.0.0", "1.1.0")
        self.note()
        bundle.pack(self.out)
        self.clean()
        self.assertEqual(list(versions.yesterdays(self.out, "slim")), ["shared/slim/pins/mise.lock"])
        (self.root / "run.sh").write_text("new\n")
        self.commit()
        self.assertEqual(len(versions.yesterdays(self.out, "slim")), 1)
        self.write("shared/slim/pins/mise.lock", "12.1.2", "12.1.3")
        self.commit()
        self.assertEqual(versions.yesterdays(self.out, "slim"), {})

    def test_the_real_pins_are_read_and_written_whole(self):
        for side in versions.SIDES.values():
            folder = ROOT / side["pins"]
            pins = versions.read_pins(folder)
            versions.write_pins(self.root, pins, pins, set())
            for file in pins:
                self.assertEqual((self.root / file).read_text(), (folder / file).read_text(), file)
            unknown = [t for t, p in versions.tools_of(pins).items() if versions.version(p) == "?"]
            self.assertEqual(unknown, [], side["pins"])



class Fake(published.Registry):
    """A registry in memory: {image: {label: manifest or index}}, and the parts by their digest."""

    def __init__(self, tags, parts=(), unsigned=()):
        super().__init__("Owner")
        self.tags, self.parts, self.unsigned = tags, dict(parts), unsigned

    def ask(self, image, path):
        kind, _, name = path.partition("/")
        if kind == "tags":
            if image not in self.tags:
                raise published.urllib.error.HTTPError(path, 404, "", {}, None)
            return json.dumps({"tags": list(self.tags[image])}).encode()
        return self.parts[name] if name in self.parts else self.tags[image][name]

    def signed(self, image, label, digest):
        return label not in self.unsigned


class Published(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(published, "images", lambda side: {"a": None, "b": None} if side == "slim" else {"a-large": "a"})
        patch.start()
        self.addCleanup(patch.stop)

    @staticmethod
    def image(versions_file, commit="c"):
        """(index, parts, digest of the versions file)"""
        parts = {}
        def put(data):
            data = data if isinstance(data, bytes) else json.dumps(data).encode()
            digest = f"sha256:{bundle.hashlib.sha256(data).hexdigest()}"
            parts[digest] = data
            return digest
        wanted = put(versions_file)
        config = put({"sources": {"recipe_commit": commit, "versions_sha256": wanted.removeprefix("sha256:")}})
        half = put({"config": {"digest": config}})
        index = json.dumps({"manifests": [{"digest": half, "platform": {"architecture": "amd64"}}]}).encode()
        put(index)
        return index, parts, wanted

    def test_the_label(self):
        tags = {"a": {"2027-01-02": b"", "2027-01-02.2": b"", "versions-2027-01-02.3": b"", "latest": b""}, "b": {"2027-01-02.10": b""}}
        self.assertEqual(published.free_label(Fake(tags), "slim", "2027-01-02"), "2027-01-02.3")
        self.assertEqual(published.free_label(Fake(tags), "slim", "2027-01-03"), "2027-01-03")
        self.assertEqual(published.free_label(Fake({}), "slim", "2027-01-03"), "2027-01-03")
        # A push while the night is still at work: another label than the night's, and a newer one.
        push = published.free_label(Fake(tags), "slim", "2027-01-03", 2)
        self.assertEqual(push, "2027-01-03.2")
        self.assertGreater(published.order(push), published.order("2027-01-03"))

    def test_the_newest(self):
        tags = {"a": {"2027-01-02.9": b"x", "2027-01-02.10": b"y", "latest": b"z"}}
        self.assertEqual(Fake(tags).newest("a"), ("2027-01-02.10", f"sha256:{bundle.hashlib.sha256(b'y').hexdigest()}"))
        self.assertIsNone(Fake(tags).newest("b"))
        with self.assertRaisesRegex(SystemExit, "not signed"):
            Fake(tags, unsigned=["2027-01-02.10"]).newest("a")

    def test_yesterdays_file(self):
        index, parts, wanted = self.image(b"the file")
        old = {"a": {"2027-01-01": b"{}"}}
        layers = lambda digest: json.dumps({"layers": [{"digest": digest}]}).encode()
        registry = Fake(old | {"b": {"2027-01-02": index, "versions-2027-01-02": layers(wanted)}}, parts)
        self.assertEqual(published.yesterday(registry, "slim"), b"the file")
        with self.assertRaisesRegex(SystemExit, "not the file its image names"):
            published.yesterday(Fake(old | {"b": {"2027-01-02": index, "versions-2027-01-02": layers("sha256:" + A)}}, parts), "slim")
        with self.assertRaisesRegex(SystemExit, "not what its digest says"):
            published.yesterday(Fake(registry.tags, parts | {wanted: b"another"}), "slim")
        self.assertIsNone(published.yesterday(Fake({}), "slim"))


class Exceptions(unittest.TestCase):
    TEXT = """# A list. All since 2026-12-29; look again by {first}.
ignore:
  # The first.
  - vulnerability: CVE-1  # GO-1
    package:
      name: one
  # The second, whose date
  # is split: look again by
  # 2027-02-01, and at every release.
  - vulnerability: CVE-2
"""

    def left(self, text, day):
        return exceptions.still(text, exceptions.datetime.date.fromisoformat(day))

    def test_each_ends_on_its_day(self):
        text = self.TEXT.format(first="2027-01-27")
        self.assertEqual(self.left(text, "2027-01-26"), (text, []))
        after, ended = self.left(text, "2027-01-27")
        self.assertEqual(ended, ["CVE-1"])
        self.assertNotRegex(after, "CVE-1|name: one")
        self.assertIn("- vulnerability: CVE-2", after)
        after, ended = self.left(text, "2027-02-01")
        self.assertEqual((ended, "ignore: []" in after, "- " in after), (["CVE-1", "CVE-2"], True, False))

    def test_told_before(self):
        soon = lambda day: {str(d): n for d, n in exceptions.soon(self.TEXT.format(first="2027-01-27"), exceptions.datetime.date.fromisoformat(day)).items()}
        self.assertEqual(soon("2027-01-12"), {})
        self.assertEqual(soon("2027-01-13"), {"2027-01-27": ["CVE-1"]})
        self.assertEqual(soon("2027-01-18"), {"2027-01-27": ["CVE-1"], "2027-02-01": ["CVE-2"]})

    def test_one_without_a_day(self):
        text = "ignore:\n  # why\n  - vulnerability: CVE-1\n"
        with self.assertRaisesRegex(SystemExit, "CVE-1 has no day"):
            self.left(text, "2027-01-01")
        kernel = "ignore:\n  - package:\n      type: linux-kernel\n"
        self.assertEqual(self.left(kernel, "2030-01-01"), (kernel, []))

    def test_the_real_lists(self):
        for name in (".grype.yaml", "shared/large/grype.yaml"):
            text = (ROOT / name).read_text()
            self.assertEqual(len(exceptions.rules(text)), text.count("\n  - "), name)
            self.left(text, "2027-01-01")


if __name__ == "__main__":
    unittest.main()
