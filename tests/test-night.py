#!/usr/bin/env python3
"""A night's versions: what may move, what stays behind, and that the file can carry nothing else. No network."""
import argparse
import concurrent.futures
import contextlib
import importlib.util
import io
import json
import pathlib
import re
import subprocess
import tarfile
import tempfile
import threading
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
TONIGHT = versions.datetime.datetime(2027, 1, 2, 1, tzinfo=versions.datetime.timezone.utc)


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
                "rpm-1/image.env": "FAMILY=redhat\n", "rpm-1/packages.lock": f"# Written by shared/rpm/lock.sh. The newest packages of {OLD}\n{A}  one-1-1.noarch.rpm  one-1-1.src.rpm\n",
                "deb-2/image.env": f"BASE=deb-1\nBASE_DIGEST=sha256:{A}\nSNAPSHOT_HOST=snapshot.debian.org\nSNAPSHOT={OLD}\n",
                "shared/slim/pins/mise.lock": lock(bat=("1.0.0", A), fzf=("0.76.0", A), tokei=("12.1.2", A)),
                "shared/slim/pins/downloads.env": env("2026.12.14", "2.2.3"),
                "licences/library-exceptions.tsv": "library\tversion\n", "shared/large/library-exceptions.tsv": "library\tversion\n", "licences/program-sources.tsv": "x\n", "shared/night/not-these.tsv": "# x\n", "run.sh": "echo\n"}.items():
            (self.root / name).parent.mkdir(parents=True, exist_ok=True)
            (self.root / name).write_text(text)
        self.git("init", "-q", "-b", "main")
        self.commit()
        for target in (bundle, versions):
            patch = mock.patch.object(target, "ROOT", self.root)
            patch.start()
            self.addCleanup(patch.stop)
        for target, what, value in ((bundle, "now", lambda: TONIGHT), (bundle, "AHEAD", 86400 * 365)): # the test's commit is of today
            patch = mock.patch.object(target, what, value)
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
                self.refuses("not change this line|another number of lines|not a file|older than|would be of", bundle.pack, self.out)
                self.git("checkout", "-q", ".")
        (self.root / "shared/slim/pins/new.sh").write_text("x")
        self.refuses("not a file that a night may change", bundle.pack, self.out)

    def tar(self, *entries):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w", format=tarfile.USTAR_FORMAT) as tar:
            for name, data, kind in sorted(entries):
                entry = tarfile.TarInfo(name)
                entry.size, entry.type, entry.linkname = len(data), kind, "/etc/passwd" if kind == tarfile.SYMTYPE else ""
                tar.addfile(entry, io.BytesIO(data))
        self.out.write_bytes(out.getvalue())

    def test_a_made_up_file(self):
        note, plain = json.dumps(self.note()).encode(), tarfile.REGTYPE
        self.clean()
        pins = "shared/slim/pins/mise.lock"
        for reason, entries in (
                *(("a night may change", [(name, b"x", plain)]) for name in ("run.sh", "../x", "/etc/x", "shared/slim/pins/../../../run.sh", "shared/slim/pins/pip.txt",
                                                                            "shared/new/pins/mise.lock", "deb-1/packages.lock", "deb-1/packages.lock\n", ".git/config", "deb-1//image.env")),
                ("only plain files", [(pins, b"", tarfile.SYMTYPE)]), ("only plain files", [(pins, b"", tarfile.LNKTYPE)]), ("each once", [(pins, b"x", plain), (pins, b"y", plain)])):
            with self.subTest(entries=entries):
                self.tar((bundle.NOTE, note, plain), *entries)
                self.refuses(reason, bundle.take, self.out)
                self.assertEqual(self.git("status", "--porcelain"), "")
        self.tar((pins, b"x", plain))
        self.refuses("not for this commit", bundle.take, self.out)
        for form, changes in {"right form": ({"label": "2027-01-02;x"}, {"label": "2027-01-02\n"}, {"epoch": "1798848000"}, {"epoch": True}, {"commit": "main"}),
                              "another day": ({"label": "2099-01-01"}, {"label": "2026-12-31"}, {"epoch": 4070908800, "label": "2099-01-01"}, {"epoch": 0, "label": "1970-01-01"})}.items():
            for change in changes:
                with self.subTest(change=change):
                    self.tar((bundle.NOTE, json.dumps(json.loads(note) | change).encode(), plain))
                    self.refuses(form, bundle.take, self.out)
        for text in (b"[]", b"x", b"\xff"):
            self.tar((bundle.NOTE, text, plain))
            self.refuses("cannot be read|right form", bundle.take, self.out)
        # The day can change between the label and the time.
        self.tar((bundle.NOTE, json.dumps(json.loads(note) | {"label": "2027-01-01.2"}).encode(), plain))
        bundle.take(self.out)

    def test_a_file_that_others_could_read_differently(self):
        self.packed()
        good = self.out.read_bytes()
        def other(**how):
            out = io.BytesIO()
            with tarfile.open(fileobj=io.BytesIO(good)) as old, tarfile.open(fileobj=out, mode="w", format=how.pop("format", tarfile.USTAR_FORMAT), **how) as new:
                for entry in old:
                    if "pax_headers" in how or how.get("format") == tarfile.PAX_FORMAT:
                        entry.pax_headers = {"comment": "x"}
                    new.addfile(entry, old.extractfile(entry))
            return out.getvalue()
        gnu = tarfile.TarInfo("shared/slim/pins/mise.lock") # a small file that says it is very large
        gnu.type, gnu.size = tarfile.GNUTYPE_SPARSE, 0
        for name, data in {"more behind the end": good + b"x" * 512, "another record": other(format=tarfile.PAX_FORMAT, pax_headers={"a": "b"}), "cut off": good[:700],
                           "sparse": gnu.tobuf(tarfile.GNU_FORMAT) + good, "packed": versions.zipfile.zlib.compress(good), "nothing": b""}.items():
            with self.subTest(name):
                self.out.write_bytes(data)
                self.refuses("as this program writes it|cannot be read|each once|only plain|not for this commit|too large", bundle.take, self.out)
                self.assertEqual(self.git("status", "--porcelain"), "")
        self.out.write_bytes(good + bytes(bundle.MOST))
        self.refuses("too large", bundle.take, self.out)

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

    def test_debian_is_asked_at_the_address_that_answers(self):
        """Without the slash before the question mark the server sends the question on to http://."""
        asked = []
        with mock.patch.object(versions, "get", lambda url: asked.append(url) or json.dumps({"result": {"debian": [NEW]}}).encode()):
            versions.archive(self.root / "deb-1", {"held": []}, versions.datetime.datetime(2026, 12, 31, 20, tzinfo=versions.datetime.timezone.utc))
        self.assertEqual([url.partition("&")[0] for url in asked], [f"https://snapshot.debian.org/mr/timestamp/?archive={a}" for a in ("debian", "debian-security")])

    def test_security_updates_have_a_moment_of_their_own(self):
        """1 January 2027: a kernel was in Debian's security archive at 05:30, five hours before the night, which took 02:38 for both."""
        now = versions.datetime.datetime(2027, 1, 1, 10, 27, tzinfo=versions.datetime.timezone.utc)
        main, kernel, young = "20270101T023834Z", "20270101T053011Z", "20270101T082749Z"
        def look(image, main, security):
            """The one moment in all files of the image, or why it stays."""
            def get(url):
                if "ubuntu" in url:
                    return b"Date: " + {"updates": main, "security": security}[re.search(r"/resolute-(\w+)/Release$", url)[1]] + b"\n"
                return json.dumps({"result": security if "archive=debian-security&" in url else {"debian": main}}).encode()
            with mock.patch.object(versions, "get", get):
                held = self.held(versions.archive, self.root / image, now)
            found = set(re.findall(r"(?m)^(?:Snapshot=|SNAPSHOT=|URIs: .*/)(\d{8}T\d{6}Z)$", "\n".join(f.read_text() for f in (self.root / image).rglob("*") if f.is_file())))
            self.git("checkout", "-q", ".")
            return held[0]["why"] if held else found
        for image in ("deb-1", "deb-2"): # a small one and a loaded one
            with self.subTest(image):
                self.assertEqual(look(image, [main], {"debian-security": [OLD, kernel]}), {kernel})
                # The same three hours for both
                self.assertEqual(look(image, [main, young], {"debian-security": [OLD, kernel, "20270101T091500Z"]}), {kernel})
                self.assertEqual(look(image, [main], {"debian-security": ["20270101T091500Z"]}), {main})
                # Nothing for a week, and the main archive is newer
                self.assertEqual(look(image, [main], {}), {main})
                self.assertEqual(look(image, [main, "20270101T060000Z"], {"debian-security": [kernel]}), {"20270101T060000Z"})
                # No answer is not the same as no update.
                for bad in ({"debian-security": ["now"]}, ["x"], None):
                    self.assertRegex(look(image, [main], bad), "Error")
        early, late = b"Thu, 31 Dec 2026 18:19:33 UTC", b"Fri, 01 Jan 2027  3:00:00 UTC"
        self.assertEqual(look("ubu-1", early, late), {"20270101T030000Z"})
        self.assertEqual(look("ubu-1", late, early), {"20270101T030000Z"})
        self.assertRegex(look("ubu-1", late, b"soon"), "Error")

    def test_an_archive_that_is_silent_goes_back_or_stands_still(self):
        def look(answer, now):
            with mock.patch.object(versions, "get", lambda url: answer.encode()):
                held = self.held(versions.archive, self.root / "deb-1", now)
            self.assertEqual(self.git("status", "--porcelain"), "")
            return held
        moment = versions.datetime.datetime.strptime(OLD, "%Y%m%dT%H%M%SZ").replace(tzinfo=versions.datetime.timezone.utc)
        for answer in ("{}", "<html>", json.dumps({"result": {"debian": ["now"]}}), json.dumps({"result": {"debian": []}})):
            held = look(answer, moment + versions.datetime.timedelta(days=1))
            self.assertEqual((held[0]["tool"], held[0]["stays"], held[0].get("failed")), ("the packages of deb-1", OLD, True))
        # An older answer than what the image has already: that stays, and is told once it is old.
        back = json.dumps({"result": {"debian": ["20250101T000000Z"]}})
        self.assertEqual(look(back, moment + versions.datetime.timedelta(days=4)), [])
        self.assertRegex(look(back, moment + versions.datetime.timedelta(days=6))[0]["why"], "nothing newer")

    def test_a_copy_of_debian_that_may_still_be_on_its_way(self):
        answer = json.dumps({"result": {"debian": ["20261231T040000Z", "20261231T100000Z", "20261231T160000Z"]}})
        self.assertEqual(versions.newest(answer, "debian", "20261231T150000Z"), "20261231T100000Z")
        self.assertEqual(versions.newest(answer, "debian", "20261230T000000Z"), "20261231T160000Z")

    def rpm(self, text):
        path = self.root / "rpm-1/packages.lock"
        before = path.read_text()
        args = argparse.Namespace(builder="b", work=self.root.parent, bases=None)
        def fake(*_command):
            path.write_text("half")
            if text is None:
                raise RuntimeError("no network")
            path.write_text(text)
        with mock.patch.object(versions, "run", fake):
            held = self.held(versions.rpm_list, self.root / "rpm-1", "slim", args)
        return held, path.read_text() != before

    def test_the_list_of_rpm_packages(self):
        head = f"# Written by shared/rpm/lock.sh. The newest packages of {NEW}\n"
        self.assertEqual(self.rpm(f"{head}{A}  one-1-1.noarch.rpm  one-1-1.src.rpm\n"), ([], False))
        self.assertEqual(self.rpm(f"{head}{B}  one-1-2.noarch.rpm  one-1-2.src.rpm\n"), ([], True))
        self.git("checkout", "-q", ".")
        # Another package is for a person to look at.
        held, changed = self.rpm(f"{head}{A}  one-1-1.noarch.rpm  one-1-1.src.rpm\n{B}  two-1-1.noarch.rpm  two-1-1.src.rpm\n")
        self.assertEqual((held[0]["why"], changed), ("ValueError: other packages than in the commit: two noarch of two", False))
        for broken in (None, "", head):
            held, changed = self.rpm(broken)
            self.assertEqual((len(held), held[0].get("failed"), changed), (1, True, False), broken)

    def test_a_server_that_has_fallen_behind(self):
        def packages(*names):
            return "".join(f"{A}  {n}.rpm  x.src.rpm\n" for n in names)
        for a, b, back in (("x-1.10-1.fc44.x86_64", "x-1.9-1.fc44.x86_64", ["x"]), ("x-1.9-1.fc44.x86_64", "x-1.10-1.fc44.x86_64", []),
                           ("x-1.0-1.x86_64", "x-1.0~rc1-1.x86_64", ["x"]), ("x-1.0-1.x86_64", "x-1.0^git1-1.x86_64", []), ("x-1.0^git1-1.noarch", "x-1.0.1-1.noarch", []),
                           ("x-1.0-3.el10_1.x86_64", "x-1.0-3.el10_1.2.x86_64", []), ("x-1.0-1.x86_64", "x-1.0a-1.x86_64", []), ("x-2-1.x86_64", "y-1-1.x86_64", []),
                           ("perl-NDBM_File-1.17-515.el10.x86_64", "perl-NDBM_File-1.17-514.el10.x86_64", ["perl-NDBM_File"])):
            self.assertEqual(versions.older(packages(a), packages(b)), back, (a, b))
        head = f"# Written by shared/rpm/lock.sh. The newest packages of {NEW}\n"
        (self.root / "rpm-1/packages.lock").write_text(head + packages("x-2-1.x86_64"))
        held, changed = self.rpm(head + packages("x-1-1.x86_64"))
        self.assertEqual((held[0]["why"], held[0]["withdrawn"], changed), ("Withdrawn: older than before: x", True, False))

    def test_a_loaded_image_adds_to_the_published_small_one(self):
        """Its list is worked out from the list of the small image it is built on, not from main's."""
        old = f"# Written by shared/large/lock-rpm.sh. The newest packages of {OLD}\n{A}  one-1-1.noarch.rpm  one-1-1.src.rpm\n"
        for name, text in {"rpm-2/image.env": f"FAMILY=redhat\nBASE=rpm-1\nSNAPSHOT={OLD}\nARM64_SNAPSHOT={OLD}\n", "rpm-2/packages.lock": old,
                           "rpm-2/packages.arm64.lock": old, "rpm-1/packages.arm64.lock": "main's\n"}.items():
            (self.root / name).parent.mkdir(exist_ok=True)
            (self.root / name).write_text(text)
        self.commit()
        bases = self.root.parent / "bases"
        (self.root.parent / "bases.lists").mkdir()
        (self.root.parent / "bases.lists/rpm-2").write_text("the published one's\n")
        (self.root.parent / "bases.lists/rpm-2.arm64").write_text("the published one's for arm64\n")
        seen = []
        def fake(*command):
            lock = "packages.arm64.lock" if command[-1] == "--arm64" else "packages.lock"
            seen.append((lock, (self.root / "rpm-1" / lock).read_text()))
            if new:
                (self.root / "rpm-2" / lock).write_text(old.replace(OLD, new[lock]).replace("one-1-1", "one-1-2"))
        new, note = {}, {"held": []}
        renew = lambda: versions.rpm_list(self.root / "rpm-2", "large", argparse.Namespace(builder="b", work=self.root.parent, bases=bases), note)
        with mock.patch.object(versions, "run", fake):
            renew()
            self.assertEqual(seen, [("packages.arm64.lock", "the published one's for arm64\n"), ("packages.lock", "the published one's\n")])
            self.assertEqual(self.git("status", "--porcelain"), "")
            # Each list's moment goes to its own line, and the rules let both through.
            new = {"packages.arm64.lock": "20261231T010000Z", "packages.lock": "20261231T020000Z"}
            renew()
        self.assertEqual(note["held"], [])
        env = (self.root / "rpm-2/image.env").read_bytes()
        self.assertIn(b"\nSNAPSHOT=20261231T020000Z\nARM64_SNAPSHOT=20261231T010000Z\n", env)
        self.assertIsNone(bundle.why_not("rpm-2/image.env", env))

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
        self.withdrawn = {h["tool"] for h in note["held"] if h.get("withdrawn")}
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
        self.assertEqual(self.withdrawn, {"bat", "fzf"})
        self.git("checkout", "-q", ".")
        (self.root / "shared/night/not-these.tsv").write_text("# what\tversion\treason\nbat\t1.1.0\tit deletes files\nfzf\t*\twait\nrpm-1\t*\tno\ndeb-1\t*\tno\ntokei\t9.9.9\tx\n")
        self.commit()
        now, held, moved = self.tools(lock(bat=("1.1.0", B), fzf=("0.77.0", B), tokei=("12.10.0", B)), env("2026.12.14", "2.2.3"))
        self.assertEqual((held, moved, now["bat"]), ({"bat": "not-these.tsv: it deletes files", "fzf": "not-these.tsv: wait"}, {"tokei"}, "1.0.0"))
        self.git("checkout", "-q", ".")
        _, held, _ = self.tools(lock(bat=("1.2.0", B), fzf=("0.76.0", A), tokei=("12.1.2", A)), env("2026.12.14", "2.2.3"))
        self.assertEqual(held, {})
        self.git("checkout", "-q", ".")
        self.assertRegex(self.held(versions.archive, self.root / "deb-1", versions.datetime.datetime.now(versions.datetime.timezone.utc))[0]["why"], "not-these.tsv: no")
        meant = self.rpm(None)[0][0]
        self.assertRegex(meant["why"], "not-these.tsv: no")
        self.assertNotIn("failed", meant) # somebody wrote it so
        self.git("checkout", "-q", ".")
        self.tools(lock(bat=("1.1.0", B), fzf=("0.76.0", A), tokei=("12.10.0", B)), env("2026.12.14", "2.2.3"), refuse=("bat",))
        self.assertEqual(self.withdrawn, set()) # it stays behind for another reason

    def not_these(self, text):
        (self.root / "shared/night/not-these.tsv").write_text(f"# what\tversion\treason\n{text}")
        (self.root / bundle.NOTE).unlink(missing_ok=True) # commit() takes everything
        self.commit()
        self.note()

    def test_the_build_looks_at_the_list_too(self):
        """The job that works the versions out runs the newest programs, so what it says about the list counts for nothing."""
        pins, downloads, conf, rpms = "shared/slim/pins/mise.lock", "shared/slim/pins/downloads.env", "deb-1/mkosi.conf", "rpm-1/packages.lock"
        self.not_these("bat\t1.1.0\tbad\nmise\t2026.12.21\tbad\nfzf\t*\twait\ndeb-1\t*\tbad\nrpm-1\t*\tbad\n")
        files = {n: (self.root / n).read_text() for n in (pins, downloads, conf, rpms)}
        def take(**changes):
            note = (self.root / "night.json").read_bytes()
            self.out.write_bytes(bundle.packed({bundle.NOTE: note, **{n: d.encode() for n, d in changes.items()}}))
            try:
                bundle.take(self.out)
            except SystemExit as e:
                return str(e)
            finally:
                self.git("checkout", "-q", ".")
            return None
        for name, text in {pins: lock(bat=("1.1.0", B), fzf=("0.76.0", A), tokei=("12.1.2", A)), downloads: env("2026.12.21", "2.2.3"), conf: files[conf].replace(OLD, NEW),
                           rpms: files[rpms].replace("1-1", "1-2").replace(A, B)}.items():
            with self.subTest(name):
                self.assertNotEqual(text, files[name])
                self.assertRegex(take(**{name: text}), "not-these.tsv: bad")
        self.assertRegex(take(**{pins: lock(bat=("1.0.0", A), fzf=("0.77.0", B), tokei=("12.1.2", A))}), "fzf is in not-these.tsv: wait")
        # Another version of the same tool goes in, and so does the commit's own file.
        self.assertIsNone(take(**{pins: lock(bat=("1.2.0", B), fzf=("0.76.0", A), tokei=("12.1.3", B)), downloads: env("2026.12.22", "2.2.3")}))
        self.assertIsNone(take(**files))
        # Main's own pins have it: nothing is brought in, so the night goes on, and somebody is told.
        self.not_these("bat\t1.0.0\tbad\ntokei\t1.0.0\tx\n")
        self.assertIsNone(take(**files))
        self.assertIsNone(take(**{pins: lock(bat=("1.1.0", B), fzf=("0.76.0", A), tokei=("12.1.2", A))}))
        self.assertEqual(bundle.still_there(["shared/slim/pins"]), [["bat", "1.0.0", "bad"]])
        # Last night's file has it: main's pins count.
        self.not_these("")
        self.write(pins, "1.0.0", "1.1.0")
        bundle.pack(self.out)
        self.git("checkout", "-q", ".")
        (self.root / "night.json").unlink()
        self.not_these("bat\t1.1.0\tbad\n")
        versions.yesterdays(self.out, "slim")
        self.assertEqual((self.root / pins).read_text(), files[pins])

    def test_a_line_that_would_do_nothing_stops_the_night(self):
        for line in ("bat\tv1.1.0\tbad", "bat 1.1.0 bad", "bat\t1.1.0", "bat\t1.1.0\t ", "bta\t1.1.0\tbad", "aqua:x/tokei\t1.1.0\tbad", "deb-1\t1.1.0\tbad", "deb-9\t*\tbad", "bat\t 1.1.0\tbad", "bat\t1\tbad"):
            with self.subTest(line):
                self.not_these(line + "\n")
                self.refuses("not-these.tsv", bundle.not_these)
                self.refuses("not-these.tsv", bundle.why_not, "shared/slim/pins/mise.lock", b"x")

    def test_the_agents_names_are_known(self):
        folder = self.root / bundle.AGENTS
        folder.mkdir(parents=True)
        (folder / "pins.json").write_text(json.dumps({"goose": {"version": "1.61.1"}, "firefox": {"version": "162.0"}}))
        (folder / "package.json").write_text(json.dumps({"dependencies": {p: "0.180.0" for p in bundle.agent_pins.NPM.values()}}))
        self.not_these("goose\t1.62.0\tbad\ncodex\t0.180.0\tbad\n")
        self.assertEqual(bundle.still_there([]), [["codex", "0.180.0", "bad"]])
        self.assertEqual(bundle.still_there(["shared/large/pins", "shared/large/pins/arm64"]), [["codex", "0.180.0", "bad"]])
        self.assertEqual(bundle.still_there(["shared/slim/pins"]), [])
        self.not_these("gose\t1.62.0\tbad\n")
        self.refuses("no tool and no image", bundle.not_these)

    def test_what_is_withdrawn_is_told_first(self):
        held = [{"tool": f"t{n}", "stays": "1", "refused": "2", "why": "no text"} for n in range(12)] + [{"tool": "gone", "stays": "2", "refused": "1", "why": "older\n::x", "withdrawn": True}]
        with mock.patch.dict(versions.os.environ, {"GITHUB_ACTIONS": "true"}), contextlib.redirect_stdout(io.StringIO()) as said:
            versions.tell(held)
        lines = said.getvalue().splitlines()
        self.assertEqual((len(lines), lines[0]), (10, "::warning title=withdrawn::gone stays at 2, not 1: older ::x"))
        self.assertRegex(lines[9], "title=held::4 more: t8, t9, t10, t11")

    def test_packages_that_could_not_be_renewed_are_an_error(self):
        """Between ten tools that wait, and on GitHub only as an annotation: the other images still go out."""
        held = [{"tool": f"t{n}", "stays": "1", "refused": "2", "why": "no text"} for n in range(12)]
        held += self.rpm(None)[0] + [{"tool": "gone", "stays": "2", "refused": "1", "why": "older", "withdrawn": True}]
        said = io.StringIO()
        with mock.patch.dict(versions.os.environ, {"GITHUB_ACTIONS": "true"}), contextlib.redirect_stdout(said), contextlib.redirect_stderr(io.StringIO()):
            versions.tell(held)
        lines = said.getvalue().splitlines()
        self.assertRegex(lines[0], "^::warning title=withdrawn::gone")
        self.assertEqual(lines[1], "::error title=packages not renewed::the packages of rpm-1 stays at the list it had, not renewed: RuntimeError: no network")
        self.assertRegex(lines[2], "^::warning title=held::t0 ")

    def test_a_loaded_image_whose_small_one_has_no_list_is_an_error(self):
        """The whole command: the bases' file names only the images whose small one has its versions file in the registry."""
        bases, said = self.root.parent / "bases", io.StringIO()
        bases.write_text("")
        words = ["versions.py", "large", "--work", str(self.root.parent / "work"), "--out", str(self.out), "--bases", str(bases)]
        with mock.patch.object(versions.sys, "argv", words), mock.patch.object(versions, "tools"), mock.patch.object(bundle, "still_there", lambda _folders: []), \
                mock.patch.dict(versions.os.environ, {"GITHUB_ACTIONS": "true"}), contextlib.redirect_stdout(said), contextlib.redirect_stderr(io.StringIO()):
            versions.main()
        self.assertEqual(said.getvalue(), "::error title=packages not renewed::the packages of deb-2 stays at the list it had, not renewed: "
                                          "its small image's versions file is not in the registry\n")

    def test_the_loaded_list_needs_no_more_rights(self):
        """One of rpm's plugins asks for a namespace, which the night's container may not have: then there would be no list."""
        text = (ROOT / "shared/large/lock-rpm.sh").read_text()
        self.assertEqual([("--noplugins" in line) for line in text.splitlines() if "--justdb" in line], [True])

    def test_when_nothing_can_be_found_out_all_stay(self):
        for new in ({"side_effect": RuntimeError("rate limit")}, {"new_lock": lock(bat=("1.1.0", B)), "new_env": env("2026.12.21", "2.2.4")}):
            now, held, moved = self.tools(**({"new_lock": "", "new_env": ""} | new))
            self.assertEqual((now["bat"], list(held), moved), ("1.0.0", ["every tool of slim"], set()))
            self.assertEqual(self.git("status", "--porcelain"), "")

    def test_the_loaded_images_arm64_pins_move_along(self):
        """Both halves of an image have the same versions: arm64's list follows, and what has no licence text there stays on both."""
        folder = self.root / "shared/large/pins"
        (folder / "arm64").mkdir(parents=True)
        files = folder / "mise.lock", folder / "arm64/mise.lock"
        for f in files:
            f.write_text(lock(bat=("1.0.0", A), fzf=("0.76.0", A)))
        self.git("add", "-A")
        self.commit()
        def night(gaps, broken=False):
            def fake(*command):
                if command[-1] == "--arm64":
                    if broken:
                        raise RuntimeError("no arm64 build of bat")
                    files[1].write_text(files[0].read_text().replace(B, C))
                else:
                    files[0].write_text(lock(bat=("1.1.0", B), fzf=("0.77.0", B)))
            def licences(command, real=subprocess.run, **how):
                if command[0] == "git":
                    return real(command, **how)
                self.assertIn("--arm64", command)
                here = [g for g in gaps if g[1] in files[0].read_text()]
                return argparse.Namespace(returncode=int(bool(here)), stderr="".join(f"libraries:   {g[0]}: no text\n" for g in here))
            note = {"held": [], "moved": []}
            with mock.patch.object(versions, "run", fake), mock.patch.object(versions, "load", lambda *_: mock.Mock(spec=["kinds"])), \
                    mock.patch.object(versions, "library_gap", lambda *_: None), mock.patch.object(versions, "texts"), \
                    mock.patch.object(versions, "git_restore"), mock.patch.object(versions.subprocess, "run", licences):
                versions.tools("large", argparse.Namespace(yesterday=None, grype=None, work=self.root.parent), note)
            return {h["tool"] for h in note["held"]}, [dict(re.findall(r'(?m)^\[\[tools\.(\w+)\]\]\nversion = "(.+)"', f.read_text())) for f in files]
        self.assertEqual(night([("fzf", "0.77.0")]), ({"fzf"}, [{"bat": "1.1.0", "fzf": "0.76.0"}] * 2))
        self.note()
        bundle.pack(self.out) # it takes the file in that folder
        self.clean()
        self.assertEqual(night([], broken=True), ({"every tool of large"}, [{"bat": "1.0.0", "fzf": "0.76.0"}] * 2))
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

    def test_yesterdays_versions(self):
        """What can't be renewed tonight stays as it was last night. It never falls back to main's older state."""
        pins, conf, rpms = "shared/slim/pins/mise.lock", "deb-1/mkosi.conf", "rpm-1/packages.lock"
        main = {n: (self.root / n).read_text() for n in (pins, conf, rpms)}
        self.write(pins, "1.0.0", "1.1.0")
        self.write(conf, OLD, NEW)
        self.write(rpms, "1-1", "1-2")
        night = {n: (self.root / n).read_text() for n in main}
        self.note()
        bundle.pack(self.out)
        def start():
            self.clean()
            versions.yesterdays(self.out, "slim")
            return {n for n, text in night.items() if (self.root / n).read_text() == text}
        self.assertEqual(start(), set(main))
        with mock.patch.object(versions, "get", side_effect=OSError("down")):
            held = self.held(versions.archive, self.root / "deb-1", versions.datetime.datetime.now(versions.datetime.timezone.utc))
        self.assertEqual((held[0]["stays"], (self.root / conf).read_text()), (NEW, night[conf]))
        self.assertEqual(self.rpm(None)[1], False)
        self.assertEqual((self.root / rpms).read_text(), night[rpms])
        self.clean()
        (self.root / "run.sh").write_text("new\n")
        self.commit()
        self.assertEqual(start(), set(main))
        # Where a person has changed main since, main's counts, and only there.
        self.clean()
        self.write(pins, "12.1.2", "12.1.3")
        self.commit()
        self.assertEqual(start(), {conf, rpms})
        self.clean()
        self.write(rpms, "1-1", "1-3")
        self.commit()
        self.assertEqual(start(), {conf})

    def test_the_real_lists(self):
        """Each line does something, and main's own pins have nothing that no night may take."""
        with mock.patch.object(bundle, "ROOT", ROOT), mock.patch.object(bundle, "committed", lambda name: (ROOT / name).read_bytes() if (ROOT / name).is_file() else None):
            self.assertEqual(bundle.still_there([]), [], "not-these.tsv names what main's own pins have: put the version before there")
        published.taken_back()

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

    def __init__(self, tags, parts=(), unsigned=(), keep=None):
        super().__init__("Owner", keep)
        self.there, self.parts, self.unsigned = tags, dict(parts), unsigned

    def ask(self, image, path):
        kind, _, name = path.partition("/")
        if kind == "tags":
            if image not in self.there:
                raise published.urllib.error.HTTPError(path, 404, "", {}, None)
            # As the registry does it: some at once, the oldest first.
            last = (re.search("last=(.*)", name) or [0, ""])[1]
            every = list(self.there[image])
            start = every.index(last) + 1 if last else 0
            self.following = re.match("<(.*)>", f"</v2/x/tags/list?last={every[start + 1]}>") if start + 2 < len(every) else None
            return json.dumps({"tags": every[start:start + 2]}).encode()
        if name not in self.parts and name not in self.there[image]:
            raise published.urllib.error.HTTPError(path, 404, "", {}, None)
        return self.parts[name] if name in self.parts else self.there[image][name]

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
        """Always above the day's highest, and a night and a push never take the same one."""
        day, before = "2027-01-02", {"2027-01-01.9": b""}
        for there, night, push in (((), day, f"{day}.2"), ([day], f"{day}.3", f"{day}.2"), ([f"{day}.2"], f"{day}.3", f"{day}.4"), ([day, f"{day}.2"], f"{day}.3", f"{day}.4"),
                                   ([f"{day}.3"], f"{day}.5", f"{day}.4"), ([f"{day}.10", f"{day}.9"], f"{day}.11", f"{day}.12"),
                                   # An image that failed after its versions file.
                                   ([f"versions-{day}"], f"{day}.3", f"{day}.2"), ([f"versions-{day}.4", day], f"{day}.5", f"{day}.6")):
            tags = {"a": before | {"latest": b""} | dict.fromkeys(there[:1], b""), "b": before | dict.fromkeys(there[1:], b"")}
            with self.subTest(there=there):
                self.assertEqual((published.free_label(Fake(tags), "slim", day), published.free_label(Fake(tags), "slim", day, 2)), (night, push))
                for label in (night, push):
                    self.assertTrue(all(published.order(label) > published.order(t.removeprefix("versions-")) for t in there))
        self.assertEqual(published.free_label(Fake({}), "slim", day), day)

    def test_the_newest(self):
        tags = {"a": {"2027-01-02.9": b"x", "2027-01-02.10": b"y", "latest": b"z"}}
        self.assertEqual(Fake(tags).newest("a"), ("2027-01-02.10", f"sha256:{bundle.hashlib.sha256(b'y').hexdigest()}"))
        self.assertIsNone(Fake(tags).newest("b"))
        with self.assertRaisesRegex(SystemExit, "not signed"):
            Fake(tags, unsigned=["2027-01-02.10"]).newest("a")

    def test_a_loaded_image_is_built_on_a_new_one(self):
        """An old small image has a good signature too."""
        digest = lambda data: f"sha256:{bundle.hashlib.sha256(data).hexdigest()}"
        registry = Fake({"a": {"2027-01-01": b"1", "2027-01-02": b"2", "2027-01-02.2": b"3", "2027-01-03": b"4", "latest": b"1", "versions-2027-01-04": b"5"}})
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(published, "ROOT", pathlib.Path(folder)):
            self.back(folder)
            for data, good in ((b"1", False), (b"2", True), (b"3", True), (b"4", True), (b"5", False), (b"x", False)):
                (pathlib.Path(folder) / "a-large/image.env").write_text(f"FAMILY=debian\nBASE=a\nBASE_DIGEST={digest(data)}\n")
                if good:
                    published.recent(registry, "a-large")
                else:
                    with self.assertRaisesRegex(SystemExit, "none of the newest"):
                        published.recent(registry, "a-large")

    def back(self, folder, *rows, images=("a", "b", "a-large")):
        for image in images:
            (pathlib.Path(folder) / image).mkdir(exist_ok=True)
            (pathlib.Path(folder) / image / "image.env").touch()
        (pathlib.Path(folder) / "shared/night").mkdir(parents=True, exist_ok=True)
        (pathlib.Path(folder) / "shared/night/taken-back.tsv").write_text("# image\tlabel\treason\n" + "".join("\t".join(r) + "\n" for r in rows))

    def test_a_night_that_was_taken_back(self):
        """It is passed over everywhere, its label is not given out again, and "latest" goes back once."""
        day = "2027-01-02"
        digest = lambda data: f"sha256:{bundle.hashlib.sha256(data).hexdigest()}"
        index, parts, wanted = self.image(b"the good file")
        layers = json.dumps({"layers": [{"digest": wanted}]}).encode()
        there = {"2027-01-01": index, "versions-2027-01-01": layers, day: b"bad", f"versions-{day}": layers}
        registry = Fake({"a": there, "a-large": there | {"latest": b"bad"}}, parts)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(published, "ROOT", pathlib.Path(folder)):
            self.back(folder)
            self.assertEqual((registry.newest("a")[0], published.go_back(registry)), (day, {"move": [], "stuck": []}))
            self.back(folder, ("a", day, "why"), ("a-large", day, "why"))
            self.assertEqual(registry.newest("a"), ("2027-01-01", digest(index)))
            self.assertEqual(published.yesterday(registry, "slim"), b"the good file")
            self.assertEqual(published.free_label(registry, "slim", day), f"{day}.3")
            self.assertEqual(published.go_back(registry), {"move": [{"image": "a-large", "label": "2027-01-01", "digest": digest(index), "from": digest(b"bad")}], "stuck": []})
            registry.there["a-large"] = there | {"latest": index}
            self.assertEqual(published.go_back(registry), {"move": [], "stuck": []})
            for row in (("a", day), ("c", day, "why"), ("a", "latest", "why"), ("a", day, " ")):
                self.back(folder, row)
                with self.assertRaisesRegex(SystemExit, "taken-back.tsv"):
                    registry.newest("a")

    def test_an_image_with_nothing_to_go_back_to_holds_up_no_other(self):
        bad, good = {"2027-01-02": b"bad", "latest": b"bad"}, {"2027-01-01": b"good"}
        every = {"none": "a", "ok": "a", "unsigned": "a", "silent": "a", "ok-2": "a"}
        registry = Fake({"none": bad, "ok": bad | good, "unsigned": bad | {"2027-01-01.3": b"?"}, "ok-2": bad | good}, unsigned=["2027-01-01.3"]) # "silent" is not there
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(published, "ROOT", pathlib.Path(folder)), mock.patch.object(published, "images", lambda side: every):
            self.back(folder, *((image, "2027-01-02", "why") for image in every), images=every)
            found = published.go_back(registry)
        self.assertEqual([m["image"] for m in found["move"]], ["ok", "ok-2"])
        self.assertEqual({s["image"]: re.search("no good image|not signed|404", s["why"])[0] for s in found["stuck"]}, {"none": "no good image", "unsigned": "not signed", "silent": "404"})

    def test_a_bad_night_does_not_come_back_through_another_image(self):
        """All images of a night have one file. So one line in the list passes over it, and over what started from it."""
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(published, "ROOT", pathlib.Path(folder)):
            git = lambda *args: subprocess.run(["git", "-C", folder, "-c", "user.name=t", "-c", "user.email=t", *args], check=True, capture_output=True, text=True).stdout.strip()
            def commit(*rows):
                self.back(folder, *rows)
                git("add", "-A")
                git("commit", "-qm", "x", "--allow-empty")
                return git("rev-parse", "HEAD")
            git("init", "-q")
            before, parts, there = commit(), {}, {"a": {}, "b": {}, "a-large": {}}
            def publish(label, file, commit_, *images):
                index, more, wanted = self.image(file, commit_)
                parts.update(more)
                for image in images:
                    there[image] |= {label: index, f"versions-{label}": json.dumps({"layers": [{"digest": wanted}]}).encode()}
            def start(side="slim"):
                with contextlib.redirect_stderr(io.StringIO()):
                    return published.yesterday(Fake(there, parts), side)
            publish("2027-01-01", b"good", before, "a", "b")
            publish("2027-01-01", b"large", before, "a-large")
            publish("2027-01-02", b"bad", before, "a", "b")
            publish("2027-01-02", b"large 2", before, "a-large") # the same label, another night's file
            self.assertEqual((start(), start("large")), (b"bad", b"large 2"))
            row = ("a", "2027-01-02", "why")
            commit(row)
            self.assertEqual((start(), start("large")), (b"good", b"large 2"))
            # A push and a night from the bad file, before anybody knew: each with a label of its own.
            publish("2027-01-02.2", b"bad, after a push", before, "b")
            publish("2027-01-03", b"bad, a night later", before, "a", "b")
            self.assertEqual(start(), b"good")
            # The first one made with the line in the list counts again, also once another line comes that is newer than it.
            after = git("rev-parse", "HEAD")
            publish("2027-01-04", b"repaired", after, "b")
            self.assertEqual(start(), b"repaired")
            commit(row, ("b", "2027-01-05", "why"))
            publish("2027-01-05", b"bad again", after, "a", "b")
            self.assertEqual(start(), b"repaired")
            # And the other way round: a line for a loaded image changes nothing for the small ones.
            commit(row, ("b", "2027-01-05", "why"), ("a-large", "2027-01-02", "why"), ("a-large", "2027-01-04", "why"))
            self.assertEqual((start(), start("large")), (b"repaired", b"large"))

    def test_a_file_of_the_other_side_brings_nothing_in(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = pathlib.Path(folder.name) / "repo"
        for name, text in {"x-slim/image.env": f"FAMILY=ubuntu\nSNAPSHOT={OLD}\n", "x-loaded/image.env": f"FAMILY=ubuntu\nBASE=x-slim\nSNAPSHOT={OLD}\n", "shared/night/not-these.tsv": "# x\n"}.items():
            (root / name).parent.mkdir(parents=True)
            (root / name).write_text(text)
        for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t", "commit", "-qm", "x"]):
            subprocess.run(["git", "-C", root, *args], check=True)
        with mock.patch.object(bundle, "ROOT", root), mock.patch.object(versions, "ROOT", root):
            old = {n: (root / n).read_bytes() for n in ("x-slim/image.env", "x-loaded/image.env")}
            note = {"label": "2027-01-02", "epoch": 1798848000, "commit": bundle.git("rev-parse", "HEAD").decode().strip()}
            (root.parent / "night.tar").write_bytes(bundle.packed({bundle.NOTE: json.dumps(note).encode(), **{n: d.replace(OLD.encode(), b"20261231T000000Z") for n, d in old.items()}}))
            for side, ours in (("slim", "x-slim/image.env"), ("large", "x-loaded/image.env")):
                versions.yesterdays(root.parent / "night.tar", side)
                self.assertEqual({n for n, d in old.items() if (root / n).read_bytes() != d}, {ours})
                bundle.git("checkout", "-q", ".")

    def test_which_images_have_it(self):
        digest = lambda data: f"sha256:{bundle.hashlib.sha256(data).hexdigest()}"
        parts = {}
        def image(*records):
            def put(value):
                data = json.dumps(value).encode()
                parts[digest(data)] = data
                return digest(data)
            index = {"manifests": [{"digest": put({"config": {"digest": put({"sources": r})}}), "platform": {"architecture": a}} for r, a in zip(records, ("amd64", "arm64"))]}
            put(index)
            return json.dumps(index).encode()
        bat = lambda v, **more: {"downloads": [{"name": "bat", "version": v}], "packages": [], **more}
        ssl = {"binary-package": "libssl3", "source-package": "openssl", "version": "3.5.1"}
        bad = image(bat("1.1.0"))
        there = {"a": {"2027-01-01": image(bat("1.1.0")), "2027-01-02": bad, "2027-01-02.2": image(bat("1.0.0"), bat("1.1.0")), "2027-01-03": image(bat("1.0.0")), "latest": bad},
                 "b": {"2027-01-02": image(bat("1.0.0", packages=[{"name": "openssl", "version": "3.5.1"}]))},
                 "a-large": {"2027-01-02": image(bat("1.1.0", base=f"a@{digest(bad)}", packages=[ssl])), "2027-01-03": image(bat("1.0.0", base="a@sha256:0", packages=[ssl]))}}
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(published, "ROOT", pathlib.Path(folder)):
            self.back(folder)
            look = lambda *asked, **how: published.having(Fake(there, parts, **how), "2027-01-02", *asked)
            self.assertEqual(look("bat", "1.1.0"), ([("a", "2027-01-02.2"), ("a", "2027-01-02"), ("a-large", "2027-01-02")], []))
            self.assertEqual(look("openssl", "3.5.1")[0], [("b", "2027-01-02"), ("a-large", "2027-01-03"), ("a-large", "2027-01-02")])
            self.assertEqual(look("a", "2027-01-02")[0], [("a", "2027-01-02"), ("a-large", "2027-01-02")])
            self.assertEqual(look("bat", "9"), ([], []))
            found, silent = look("bat", "1.1.0", unsigned=["2027-01-02.2"])
            self.assertEqual((len(found), len(silent)), (2, 1))
            # What was read once isn't asked for again, and a kept file that isn't what its name says doesn't count.
            keep = pathlib.Path(folder, "kept")
            keep.mkdir()
            wanted = look("bat", "1.1.0", keep=keep)
            kept = {p.name: p.read_bytes() for p in keep.iterdir()}
            self.assertTrue(kept)
            for n, d in kept.items():
                self.assertEqual(digest(d), f"sha256:{n}")
            with mock.patch.dict(parts, clear=True):
                self.assertEqual(look("bat", "1.1.0", keep=keep), wanted)
            for p in keep.iterdir():
                p.write_bytes(b"{}")
            self.assertEqual(look("bat", "1.1.0", keep=keep), wanted)
            self.assertEqual(look("bat", "1.1.0", keep=keep / "missing"), wanted)

    def test_questions_at_the_same_time(self):
        """Each gets its own list to the end, though the registry gives it in pieces."""
        there = {image: {f"{image}-{n}": b"" for n in range(40)} for image in "abcdefgh"}
        meet = threading.Barrier(8, timeout=20)
        class Together(Fake):
            def ask(self, image, path):
                data = super().ask(image, path)
                meet.wait()
                return data
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            self.assertEqual(list(pool.map(Together(there).tags, there)), [list(tags) for tags in there.values()])

    def test_more_labels_than_the_registry_gives_at_once(self):
        days = [f"2027-01-{d:02}" for d in range(1, 30)]
        self.assertEqual(Fake({"a": dict.fromkeys(days, b"x")}).labels("a"), days[::-1])

    def test_the_list_of_the_small_image(self):
        tar = published.io.BytesIO()
        with published.tarfile.open(fileobj=tar, mode="w") as t:
            entry = published.tarfile.TarInfo("b/packages.lock")
            entry.size = 5
            t.addfile(entry, published.io.BytesIO(b"night"))
        index, parts, wanted = self.image(tar.getvalue())
        layers = json.dumps({"layers": [{"digest": wanted}]}).encode()
        self.assertEqual(published.rpm_list(Fake({"b": {"2027-01-02": index, "versions-2027-01-02": layers}}, parts), "b"), b"night")
        # Not in the file: then it was as in the image's commit.
        commit = subprocess.run(["git", "-C", ROOT, "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
        with published.tarfile.open(fileobj=(tar := published.io.BytesIO()), mode="w"):
            pass
        index, parts, wanted = self.image(tar.getvalue(), commit)
        layers = json.dumps({"layers": [{"digest": wanted}]}).encode()
        name = "fedora-44-slim"
        found = published.rpm_list(Fake({name: {"2027-01-02": index, "versions-2027-01-02": layers}}, parts), name)
        self.assertEqual(found, (ROOT / name / "packages.lock").read_bytes())
        found = published.rpm_list(Fake({name: {"2027-01-02": index, "versions-2027-01-02": layers}}, parts), name, "packages.arm64.lock")
        self.assertEqual(found, (ROOT / name / "packages.arm64.lock").read_bytes())

    def test_a_base_without_its_versions_file(self):
        """Only the loaded image on that small one stays behind."""
        index, parts, _ = self.image(b"x")
        registry = Fake({"a": {"2027-01-02": index}, "b": {"2027-01-02": index}}, parts)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(published, "ROOT", pathlib.Path(folder)), mock.patch.object(published, "Registry", lambda _: registry), \
                mock.patch.object(published, "images", lambda side: {"a-large": "a", "b-large": "b"}), contextlib.redirect_stderr(io.StringIO()) as said:
            self.back(folder)
            (pathlib.Path(folder) / "a/packages.lock").touch() # b is of a family without such a list
            with mock.patch.object(published.sys, "argv", ["x", "bases", "o", f"{folder}/bases"]):
                published.main()
            self.assertRegex((pathlib.Path(folder) / "bases").read_text(), r"\Ab-large sha256:\w+\n\Z")
        self.assertRegex(said.getvalue(), "not in the registry.*a-large is not renewed")

    def test_yesterdays_file(self):
        index, parts, wanted = self.image(b"the file")
        old = {"a": {"2027-01-01": b"{}"}}
        layers = lambda digest: json.dumps({"layers": [{"digest": digest}]}).encode()
        registry = Fake(old | {"b": {"2027-01-02": index, "versions-2027-01-02": layers(wanted)}}, parts)
        self.assertEqual(published.yesterday(registry, "slim"), b"the file")
        # A file that is gone or another one: the next newest image counts, and somebody is told.
        for there in ({}, {"versions-2027-01-02": layers("sha256:" + A)}):
            broken = {"b": {"2027-01-02": index} | there}
            with contextlib.redirect_stderr(io.StringIO()) as said:
                self.assertEqual(published.yesterday(Fake({"a": {"2027-01-01": index, "versions-2027-01-01": layers(wanted)}} | broken, parts), "slim"), b"the file")
                self.assertIsNone(published.yesterday(Fake(broken, parts), "slim"))
            self.assertRegex(said.getvalue(), "cove-b:.*2027-01-02.*next newest image counts")
        with self.assertRaisesRegex(SystemExit, "not what its digest says"):
            published.yesterday(Fake(registry.there, parts | {wanted: b"another"}), "slim")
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

    def test_one_that_fits_nothing(self):
        text = """# A list; look again by 2027-01-27.
ignore:
  - vulnerability: CVE-1  # GO-1
    include-aliases: true
    package:
      name: one
      version: v1.0
      location: "**/bin/one"
  - vulnerability: CVE-1
    package:
      name: one
      version: v2.0
      location: "**/bin/one"
  - vulnerability: CVE-2  # only in rocky-* fedora-*
    package:
      name: two
      type: rpm
"""
        # As grype writes them: a finding under its other name, with empty fields, beside a rule of grype's own.
        rule = lambda flaw, **package: {"vulnerability": flaw, "namespace": "", "package": {"name": "", "version": "", "language": "", "location": "", "type": "", **package}}
        one = rule("CVE-1", name="one", version="v1.0", location="**/bin/one")
        report = lambda *used: {"descriptor": {"name": "grype"}, "matches": [], "ignoredMatches": [{"vulnerability": {"id": "GO-1"}, "appliedIgnoreRules": [{"vulnerability": "", "fix-state": "unknown"}, r]} for r in used]}
        unused = lambda image, day, *used: exceptions.unused(text, report(*used), image, exceptions.datetime.date.fromisoformat(day))
        second, two = "CVE-1 one v2.0 **/bin/one", "CVE-2 two rpm"
        self.assertEqual(unused("debian-13-slim", "2027-01-01", one), [second])
        self.assertEqual(unused("rocky-9-slim", "2027-01-01", one), [second, two])
        self.assertEqual(unused("rocky-9-slim", "2027-01-01", one, rule("CVE-2", name="two", type="rpm")), [second])
        self.assertEqual(unused("rocky-9-slim", "2027-01-27"), [], "one that has ended is not in grype's list")
        nothing = {"descriptor": {"name": "grype"}, "matches": []}
        self.assertEqual(exceptions.unused(text, nothing, "debian-13-slim", exceptions.datetime.date(2027, 1, 1)), ["CVE-1 one v1.0 **/bin/one", second])
        with self.assertRaisesRegex(SystemExit, "no report of grype"):
            exceptions.unused(text, {"matches": []}, "debian-13-slim", exceptions.datetime.date(2027, 1, 1))

    def test_npms_own_tar(self):
        """Only the findings that were judged, each by its number, and only the tar in npm itself. One that is raised later counts."""
        text = (ROOT / "shared/large/grype.yaml").read_text()
        lines, found = text.split("\n"), []
        for numbers, name, day in exceptions.rules(text):
            rule = "\n".join(lines[n] for n in numbers)
            if "name: tar\n" in rule:
                found.append(name)
                self.assertRegex(name, r"^GHSA(-[a-z0-9]{4}){3}$")
                self.assertIn('location: "**/installs/node/*/lib/node_modules/npm/node_modules/tar/package.json"', rule)
                self.assertEqual(day, exceptions.datetime.date(2027, 1, 30))
        self.assertEqual((len(found), len(set(found))), (22, 22))

    def test_every_scan_looks_for_those(self):
        images = [path.parent.name for path in ROOT.glob("*/image.env")] + [path.name for path in ROOT.glob("*-slim")]
        for name in (".grype.yaml", "shared/large/grype.yaml"):
            for only in exceptions.re.findall("# only in (.+)", (ROOT / name).read_text()):
                for one in only.split():
                    self.assertTrue(exceptions.fnmatch.filter(images, one), f"{name}: no image is called {one}")
        for name, scans in (("build.yml", 2), ("build-large.yml", 1)):
            text = (ROOT / ".github/workflows" / name).read_text()
            self.assertEqual((text.count('scan-folder.sh "$RUNNER_TEMP/bin" "$STATE/tree"'), text.count("exceptions.py --unused")), (scans, scans), name)

    def test_the_real_lists(self):
        for name in (".grype.yaml", "shared/large/grype.yaml"):
            text = (ROOT / name).read_text()
            self.assertEqual(len(exceptions.rules(text)), text.count("\n  - "), name)
            self.left(text, "2027-01-01")


if __name__ == "__main__":
    unittest.main()
