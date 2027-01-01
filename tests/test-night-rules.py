#!/usr/bin/env python3
"""What somebody could try to bring into an image with a night's versions. On the real files of this commit, each altered as an
attacker would and given to the question that `bundle.py take` asks; of each kind of change one also goes the whole way. No network."""
import functools
import importlib.util
import io
import json
import lzma
import pathlib
import re
import subprocess
import tempfile
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent
spec = importlib.util.spec_from_file_location("bundle", ROOT / "shared/night/bundle.py")
bundle = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bundle)
rules = bundle.rules

SLIM, ARM64, LARGE, LARGE_ARM64 = rules.SLIM, rules.ARM64, rules.LARGE, rules.LARGE_ARM64
LOCKS = [f"{p}mise.lock" for p in (SLIM, ARM64, LARGE, LARGE_ARM64)]
ENVS = [f"{SLIM}downloads.env", f"{ARM64}downloads.env", f"{LARGE}rust.env", f"{LARGE_ARM64}rust.env"]
PIPS = [f"{SLIM}pip.txt", f"{SLIM}uv-tools.txt", f"{LARGE}pip.txt", f"{LARGE}keyring.txt"]
TEXTS = [f"{p}libraries.txt.xz" for p in (SLIM, ARM64, LARGE, LARGE_ARM64)]
LICENCES, SOURCES = f"{SLIM}licences.tsv", "licences/program-sources.tsv"
EXCEPTIONS = ["licences/library-exceptions.tsv", "shared/large/library-exceptions.tsv"]
RPMS = sorted(str(p.relative_to(ROOT)) for p in ROOT.glob("*/packages*.lock"))
PLAIN = sorted(str(p.relative_to(ROOT)) for pattern in ("*/mkosi.conf", "*/image.env", "*/mkosi.sandbox/etc/apt/sources.list.d/*.sources") for p in ROOT.glob(pattern))
ALL = [*LOCKS, *ENVS, *PIPS, *TEXTS, LICENCES, SOURCES, *EXCEPTIONS, *RPMS, *PLAIN]
SHA = "0123456789abcdef" * 4
LATER = bundle.now().strftime("%Y%m%dT%H%M%SZ")


def up(text):
    """Every version one higher, every checksum another, every moment now: what a real night may bring."""
    text = re.sub(r"\b[0-9a-f]{64}\b", SHA, text)
    text = re.sub(rules.STAMP, LATER, text)
    return rules.TOKEN.sub(lambda m: re.sub(r"\d+$", lambda n: str(int(n[0]) + 1).zfill(len(n[0])), m[0]), text)


def up_rpm(text):
    """The same for a list of packages: another release of each."""
    text = re.sub(rules.STAMP, LATER, text)
    return re.sub(r"(?m)^\S{64}(  .*-)(\d+)([^-]*\.rpm  )", lambda m: f"{SHA}{m[1]}{int(m[2]) + 1}{m[3]}", text)


class Rules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder = tempfile.TemporaryDirectory()
        cls.addClassCleanup(folder.cleanup)
        cls.root, cls.out = pathlib.Path(folder.name).resolve() / "repo", pathlib.Path(folder.name) / "night.tar"
        for name in [*ALL, bundle.LIST]:
            (cls.root / name).parent.mkdir(parents=True, exist_ok=True)
            (cls.root / name).write_bytes((ROOT / name).read_bytes())
        for args in (["init", "-q"], ["add", "-A"], ["-c", "user.name=t", "-c", "user.email=t", "commit", "-qm", "x"]):
            subprocess.run(["git", "-C", cls.root, *args], check=True)
        patch = mock.patch.object(bundle, "ROOT", cls.root)
        patch.start()
        cls.addClassCleanup(patch.stop)
        # git is asked once for each file.
        patch = mock.patch.object(bundle, "committed", functools.cache(bundle.committed))
        patch.start()
        cls.addClassCleanup(patch.stop)
        cls.commit = bundle.git("rev-parse", "HEAD").decode().strip()

    def take(self, files):
        """What `take` says to these files: None when it took them."""
        now = bundle.now()
        note = {"label": now.strftime("%Y-%m-%d"), "epoch": int(now.timestamp()), "commit": self.commit, "held": [], "moved": []}
        self.out.write_bytes(bundle.packed({bundle.NOTE: json.dumps(note).encode(), **files}))
        try:
            bundle.take(self.out)
        except SystemExit as e:
            self.assertEqual(bundle.git("status", "--porcelain"), b"", "something was written")
            return str(e)
        bundle.git("checkout", "-q", ".")
        bundle.git("clean", "-qfd")
        return None

    def old(self, name):
        return (self.root / name).read_text()

    def refused(self, name, *ways):
        """Each way is (what is replaced once, by what) or a whole new text, and none gets in."""
        for number, way in enumerate(ways):
            with self.subTest(name=name, way=way if isinstance(way, tuple) else way[-120:]):
                text = way
                if isinstance(way, tuple):
                    text, count = re.subn(way[0], lambda _, new=way[1]: new, self.old(name), count=1, flags=re.M)
                    self.assertEqual(count, 1, "the test itself finds nothing to replace")
                self.assertNotEqual(text, self.old(name))
                self.assertIsNotNone(bundle.why_not(name, text.encode()))
                if not number:
                    self.assertIsNotNone(self.take({name: text.encode()}))

    def test_every_file_is_known_here(self):
        self.assertEqual(set(rules.FILES) - set(ALL), set())
        self.assertTrue(all(rules.may_change(name) for name in ALL))
        self.assertTrue(RPMS and PLAIN)

    def test_a_real_night_goes_in(self):
        files = {n: up(self.old(n)).encode() for n in [*ENVS, *PIPS, LICENCES]} | {n: up_rpm(self.old(n)).encode() for n in RPMS}
        # A tool that the recipe asks for in one version has that one at night too.
        files |= {n: "".join(up(part) if '["latest"]' in part else part for part in re.split(r"(?m)^(?=\[\[)", self.old(n))).encode() for n in LOCKS}
        files |= {n: text.encode() for n in PLAIN if (text := re.sub(rules.STAMP, LATER, self.old(n))) != self.old(n)}
        files[SOURCES] = re.sub(r"(?m)^(?!#)(\w+\t[\w-]+\t)(\S+)\t(.+?)\2\.crate\t", lambda m: f"{m[1]}{up(m[2])}\t{m[3]}{up(m[2])}.crate\t", self.old(SOURCES)).encode()
        for name in EXCEPTIONS: # the last one is not needed any more
            files[name] = "".join(self.old(name).splitlines(keepends=True)[:-1]).encode()
        for name, data in files.items():
            with self.subTest(name):
                self.assertIsNone(bundle.why_not(name, data))
                self.assertNotEqual(data, self.old(name).encode())
        self.assertIsNone(self.take(files))
        self.assertIsNone(self.take({n: self.old(n).encode() for n in [*LOCKS, *ENVS, *RPMS]}))

    def test_no_command_gets_into_what_a_shell_reads(self):
        for name in ENVS:
            key = re.search(r"(?m)^(\w+)_URL=", self.old(name))[1]
            self.refused(name, *((rf"^{key}_SHA256=.*", f"{key}_SHA256={bad}") for bad in (
                "$(id)", "`id`", "x;id", "x id", "x\nid", "x&&id", "x|id", "'x'", '"x"', "x\\", "x\r", "", "~", "{a,b}", "<(id)", SHA + " id", SHA.upper(), SHA + SHA)),
                self.old(name) + "id\n", self.old(name) + "PATH=/tmp\n", self.old(name) + "LD_PRELOAD=/x\n", self.old(name) + f"{key}_SHA256={SHA}\n", self.old(name) + "# x\n",
                "# x\n" + self.old(name), self.old(name).rstrip("\n"), self.old(name).replace("\n", "\r\n"), "", re.sub(r"(?m)^.*_SHA256=.*\n", "", self.old(name), count=1),
                "export " + self.old(name), self.old(name).replace(f"{key}_URL=", f" {key}_URL="), "\ufeff" + self.old(name))

    def test_no_other_place(self):
        """Another host, owner, project, file, or a detour there; for each address in each file."""
        for name in [*LOCKS, *ENVS, LICENCES, SOURCES]:
            text = self.old(name)
            for url in sorted(set(re.findall(r"https://[^\s\"]+", text))):
                if url.startswith("https://api.github.com/"):
                    continue
                host, *parts = url.removeprefix("https://").split("/")
                bad = {url.replace("https://", "http://"), url.replace(host, "example.org"), url.replace(host, f"{host}.example.org"), url.replace(host, f"{host}@example.org"),
                       url.replace(host, f"{host}:8443"), f"https://example.org/?{url}", url + "?x", url + "#x", url + "/../x", url.replace("https://", "https://x@"),
                       url.replace(host, host.upper()), url.rsplit("/", 1)[0] + "/other"}
                bad |= {f"https://{host}/" + "/".join([*parts[:i], new, *parts[i + 1:]]) for i, part in enumerate(parts) for new in ("x", f"{part}x", f"x{part}", f"../{part}", "..", "", f"{part}/{part}", part + "%2f")}
                # All of them by the rule for an address, and some in their file, which shows that the rule is asked for this one.
                for number, other in enumerate(sorted(bad)):
                    self.assertNotEqual(other, url)
                    if name != SOURCES:
                        with self.assertRaises(rules.No, msg=other):
                            rules.address(url, other, "x")
                    if number % 20 == 0 or name == SOURCES:
                        self.assertIsNotNone(bundle.why_not(name, text.replace(url, other, 1).encode()), (name, other))
            # And one of each through the whole way.
            self.assertIsNotNone(self.take({name: text.replace(url, url.replace(host, "example.org"), 1).encode()}))

    def test_no_other_tool_of_mise(self):
        for name in LOCKS:
            text = self.old(name)
            first = re.search(r"(?ms)^\[\[tools\..*?(?=^\[\[)", text)[0]
            self.refused(name,
                         (r'^backend = ".*"', 'backend = "github:evil/tool"'), (r'^specifiers = \[.*\]', 'specifiers = ["latest", "9"]'), (r'^checksum = "sha256:', 'checksum = "md5:'),
                         (r'^checksum = ".*"\n', ""), (r'^checksum = ".*"', f'checksum = "sha256:{SHA}"'), (r'^url_api = "https://api.github.com/repos/[^/]+', 'url_api = "https://api.github.com/repos/evil'),
                         (r'^lockfile_version = .*', "lockfile_version = 9"), (r"gitlab-org%2Fcli", "evil%2Fcli") if "gitlab-org%2Fcli" in text else (r"^version", "versions"), (r'^url = ', 'url = "https://github.com/evil/x/releases/download/v1.0.0/x"\nurl = '),
                         (r'^checksum = ', 'post_install = "id"\nchecksum = '), (r'^checksum = ', '"url" = "https://example.org/x"\nchecksum = '), (r'^backend = ', 'options = { postinstall = "id" }\nbackend = '),
                         (r'"platforms\.[a-z0-9-]+"\]', '"platforms.linux-x64-evil"]'), (r'^version = ".*"', 'version = "99.0.0"'), (r'^version = ".*"', 'version = "0.0.1"'), (r'^version = ".*"', 'version = "latest"'),
                         text + first, text.replace(first, "", 1), text + '\n[[tools.evil]]\nversion = "1.0.0"\nbackend = "github:evil/x"\nspecifiers = ["latest"]\n', text + "\n[settings]\nexperimental = true\n",
                         text + "# x\n", text.replace("\n", "\r\n"), text.replace("\n", " # x\n", 3), text.replace('"\n', '"""\n', 1), "", "x")
            self.refused(name, (r'^checksum = ', 'checksum_source = "https://example.org/x"\nchecksum = ') if "checksum_source" not in text else
                         (r'^checksum_source = ".*"', 'checksum_source = "https://example.org/x"'))
            if "provenance" in text:
                self.refused(name, (r'^provenance = ".*"\n', ""), (r'^provenance = ".*"', 'provenance = "none"'))

    def test_no_other_package_of_pip(self):
        for name in PIPS:
            text = self.old(name)
            self.refused(name, text + f"evil==1.0.0 --hash=sha256:{SHA}\n", "--index-url https://example.org/simple\n" + text, text + "--extra-index-url https://example.org/simple\n",
                         "-r /etc/passwd\n" + text, text + "-e git+https://example.org/x\n", text + text, "", (r"^[a-z]+", "evil"), ("==", ">="), ("==", " @ https://example.org/x.whl#"),
                         (r"==[0-9.]+", "==0.0.1"), (r"==[0-9.]+", "==99.0rc1"), (r"==[0-9.]+", "==99..0"), (r"==[0-9.]+", "==99."), (r" (?:\\\n +)?--hash=sha256:[0-9a-f]{64}", " --hash=md5:00"), (r"--hash=sha256:[0-9a-f]{64}", f"--hash=sha256:{SHA}"),
                         (r"--hash=sha256:[0-9a-f]{64}", f"--hash=sha256:{SHA} --config-settings=x=y"), (r"(?<===)([0-9.]+)", "1.0; python_version > '3'"),
                         text.replace("\n", "\r\n"), text + "# x\n", text.rstrip("\n"), re.sub(r"\A.*?\n(?! )", "", text, count=1, flags=re.S))

    def test_no_text_lands_elsewhere(self):
        """The build writes each text to <folder>/<tool>/<file>, as root."""
        row = self.old(LICENCES).splitlines()[2].split("\t")
        ways = [(r"^bat\tLICENSE-MIT\t", f"bat\t{file}\t") for file in ("../../../../../etc/cron.d/x", "/etc/x", "..", ".", ".bashrc", "a/b", "", "LICENSE MIT", "LICENSE-APACHE", "$(id)", "-x")]
        # An address that fits the name, as well.
        ways += ["\n".join(self.old(LICENCES).splitlines()[:2] + ["\t".join([row[0], file, row[2], row[3].replace(row[1], file)])] + self.old(LICENCES).splitlines()[3:]) + "\n"
                 for file in ("../../../../../etc/cron.d/x", "..", "a/b", ".x")]
        self.refused(LICENCES, *ways, (r"^bat\t", "../bat\t"), (r"^bat\t", "evil\t"), (r"^bat\tLICENSE-MIT\t[0-9a-f]+", f"bat\tLICENSE-MIT\t{SHA}"), (r"^bat\tLICENSE-MIT\t[0-9a-f]+", "bat\tLICENSE-MIT\tx"),
                     # github shows what is in anybody's copy of a project under the project's own name too, by its commit.
                     (r"/sharkdp/bat/v[0-9.]+/LICENSE-MIT", f"/sharkdp/bat/{SHA[:40]}/LICENSE-MIT"), (r"/sharkdp/bat/v[0-9.]+/", "/sharkdp/bat/refs/pull/1/head/"),
                     self.old(LICENCES) + f"evil\tx\t{SHA}\thttps://example.org/x\n", self.old(LICENCES) * 2, "", re.sub(r"(?m)^btop\t.*\n", "", self.old(LICENCES)))
        # A maker may add a text, beside the others.
        more = f"btop\tNOTICE\t{SHA}\thttps://raw.githubusercontent.com/aristocratos/btop/v1.4.6/NOTICE\n"
        self.assertIsNone(self.take({LICENCES: (self.old(LICENCES) + more).encode()}))

    def test_no_other_package_of_the_distribution(self):
        for name in RPMS:
            text = self.old(name)
            row = text.splitlines()[1]
            file = row.split("  ")[1]
            self.refused(name, text + f"{SHA}  evil-1-1.noarch.rpm  evil-1-1.src.rpm\n", text.replace(row + "\n", "", 1), text + row + "\n", text.replace(row, row.replace(file, f"../../{file}"), 1),
                         text.replace(row, row.replace(file, f"/{file}"), 1), text.replace(row, row.replace(file, "-o"), 1), text.replace(row, row + "  https://example.org/x", 1), re.sub(r"  (\S+\.src\.rpm)", r"  evil-\1", text, count=1), text.replace(row, f"{row} $(id)", 1),
                         text.replace(row, f"'{row}'", 1), text.replace(row, re.sub(r"-[^-]+-([^-]+\.rpm)", r"-0.0.1-\1", row, count=1), 1), text.replace(row, re.sub(r"\.(x86_64|aarch64|noarch)\.rpm", ".i686.rpm", row), 1),
                         text.replace("\n", "\r\n"), text.replace("# Written", "# x\n# Written"), text + "# x\n", text + "\n", text.splitlines()[0] + "\n", "", text.rstrip("\n"),
                         (rules.STAMP, "20200101T000000Z"), (rules.STAMP, "20990101T000000Z"), text.replace(row, re.sub(r"-\d", "-" + "9" * 5000, row, count=1), 1))

    def test_nothing_but_the_moment_in_a_settings_file(self):
        for name in PLAIN:
            text = self.old(name)
            self.refused(name, text + "X=1\n", text.replace("\n", "\nX=1\n", 1), text.replace("\n", "\r\n"), "", text + " ")
            for line in text.splitlines():
                if re.search(rules.STAMP, line):
                    self.refused(name, *(text.replace(line, new, 1) for new in (
                        re.sub(rules.STAMP, "20200101T000000Z", line), re.sub(rules.STAMP, "20990101T000000Z", line), re.sub(rules.STAMP, "$(id)", line), line + " ", line + "$(id)", line.replace("=", " =", 1) + "x",
                        re.sub(r"snapshot\.debian\.org|^\w+=", "example.org", line))))
                elif "=" in line and not line.startswith(("#", "BASE_DIGEST=")):
                    self.assertIsNotNone(bundle.why_not(name, text.replace(line, f"{line}x", 1).encode()), (name, line))
                elif line.startswith("BASE_DIGEST="):
                    self.refused(name, *(text.replace(line, f"BASE_DIGEST={new}", 1) for new in ("", "latest", "sha256:x", f"sha256:{SHA};id", f"sha512:{SHA}")))

    def test_the_other_lists(self):
        for name in EXCEPTIONS:
            text = self.old(name)
            row = text.splitlines(keepends=True)[1]
            self.refused(name, text + "evil\t1.0.0\t\t\tfree\n", text.replace(row, row.replace("\t", "\tx", 1), 1), text + row, row + text, "", text.replace("\n", "\r\n"))
        text = self.old(SOURCES)
        row = text.splitlines(keepends=True)[-1]
        self.refused(SOURCES, text + row, text.replace(row, "", 1), text.replace(row, row.replace("\t", "x\t", 1), 1), (r"\t[0-9a-f]{64}\t", f"\t{SHA}\t"), (r"https://static.crates.io/crates/bat/", "https://static.crates.io/crates/evil/"),
                     text.replace("# The source", "# A source"))

    def test_the_packed_texts(self):
        packing = functools.partial(lzma.compress, preset=0)
        for name in TEXTS:
            packed = (self.root / name).read_bytes()
            whole = lzma.decompress(packed)
            text = whole[:whole.index(b"\nLIBRARIES: ") + 50_000] # all that is looked at, and quick to pack
            old = packing(text)
            self.assertIsNone(rules.why_not(name, old, packing(text + b"more\n"), LATER))
            for why, data in {"no xz": b"x", "two": old + old, "more": old + b"x", "cut off": old[:-50], "nothing": b"", "another form": lzma.compress(text, format=lzma.FORMAT_ALONE, preset=0),
                              "for a terminal": packing(text + b"\x1b]0;x\x07"), "another program": packing(re.sub(rb"(PROGRAMS: .*\n)", rb"\1evil\tv1\tx\t1\n", text, count=1)),
                              "a program twice": packing(text + b"\nPROGRAMS: x\n"), "no list": packing(b"hello")}.items():
                with self.subTest(name=name, why=why):
                    self.assertIsNotNone(rules.why_not(name, old, data, LATER))
        self.assertIsNone(self.take({TEXTS[0]: packing(lzma.decompress((self.root / TEXTS[0]).read_bytes()) + b"more\n")}))
        self.assertIsNotNone(self.take({TEXTS[0]: b"x"}))
        # 128 MB of nothing in 20 KB.
        bomb = lzma.LZMACompressor(preset=0)
        data = b"".join(bomb.compress(bytes(1 << 24)) for _ in range(8)) + bomb.flush()
        self.assertRegex(self.take({TEXTS[0]: data}), "far too much")

    def test_what_no_night_may_touch(self):
        for name in ("shared/build.sh", f"{SLIM}choices.env", f"{LARGE}cosign.env", f"{LARGE}agents/libraries.txt.xz", f"{LARGE}agents/package-lock.json", ".github/workflows/publish.yml", "shared/night/rules.py",
                     f"{SLIM}x.txt", "x/packages.lock", "debian-13-slim/packages.lock", "ubuntu-2604-slim/mkosi.sandbox/etc/apt/sources.list.d/x.sources", "../x", "/etc/x"):
            with self.subTest(name):
                self.assertRegex(self.take({name: b"x"}), "not a file that a night may change")

    def test_a_very_large_file(self):
        """It is not even looked at, and a pattern does not look back and forth over a long line of the size that is."""
        for name in (LOCKS[0], ENVS[0], PIPS[0], LICENCES, SOURCES, EXCEPTIONS[0], RPMS[0], PLAIN[0]):
            self.assertRegex(bundle.why_not(name, self.old(name).encode() * 100 + b"#" * 30_000), "far larger")
            for text in ("a", "1.", "a-", "\n", "\t", " \\\n"):
                begun = time.monotonic()
                self.assertIsNotNone(bundle.why_not(name, (text * (20_000 // len(text))).encode()))
                why = bundle.why_not(name, (self.old(name) + text * (20_000 // len(text))).encode())
                self.assertTrue(why or (name, text) == (LOCKS[0], "\n"), (name, text)) # empty lines say nothing to mise
                self.assertLess(time.monotonic() - begun, 20, (name, text))


if __name__ == "__main__":
    unittest.main()
