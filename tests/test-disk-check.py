#!/usr/bin/env python3
"""test-disk-check.py: disk-check.py passes a clean disk, finds each thing it is there to find, and never prints a found
value. The disks are small ext4 images made from a folder: no root, no mount. Needs sfdisk, mkfs.ext4, debugfs, cpio and zstd.
"""
import gzip
import hashlib
import importlib.util
import lzma
import pathlib
import random
import re
import string
import subprocess
import sys
import tempfile
import time
import unittest

sys.dont_write_bytecode = True
ROOT = pathlib.Path(__file__).resolve().parent.parent
TOOL = ROOT / "shared/tools/disk-check.py"


def load(path):
    spec = importlib.util.spec_from_file_location(pathlib.Path(path).stem.replace("-", "_"), path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


disk_check, test_rpm = load(TOOL), load(ROOT / "tests/test-rpm.py")
letters = random.Random(1)


def some(count, of=string.ascii_letters + string.digits):
    return "".join(letters.choices(of, k=count))


# Made up here, so that no file of the repository holds one. Each: what stands on the disk, and the part that must not be printed.
def pem(kind, body, end="\n"):
    return f"-----BEGIN {kind}PRIVATE " + f"KEY-----{end}{body}{end}"


BODY = some(64)
SECRETS = {
    "a private key": [(pem("", BODY), BODY), (pem("OPENSSH ", BODY), BODY), (pem("RSA ", BODY, "\\n"), BODY),
                      (pem("RSA ", f"Proc-Type: 4,ENCRYPTED\nDEK-Info: AES-128-CBC,00\n\n{BODY}"), BODY),
                      (pem("PGP ", "").replace("KEY-----", "KEY BLOCK-----") + f"Version: 1\n\n{BODY}\n", BODY)],
    "a private key in JSON": [text for key in [some(43)] for text in [
        ('{"crv":"P-256","d":"' + key + '","kid":"A:B","kty":"EC"}', key), ('{"kty": "RSA",\n "n": "a", "d": "' + key + '"}', key)]],
    "a token of GitHub": [(t, t) for t in ("gh" + "p_" + some(36), "github" + "_pat_" + some(60))],
    "a key of AWS": [(t, t) for t in ["AK" + "IA" + some(16, string.ascii_uppercase + "234567")]],
    "a token of Slack": [(t, t) for t in ["xo" + "xb-" + some(30, string.digits + "abc")]],
    "a token of Vault": [(t, t) for t in ["hv" + "s." + some(30)]],
    "a token of GitLab": [(t, t) for t in ["gl" + "pat-" + some(20)]],
    "a key of Anthropic": [(t, t) for t in ["sk-" + "ant-api03-" + some(40)]],
    "a key of age": [(t, t) for t in ["AGE-SECRET-" + "KEY-1" + some(58, string.ascii_uppercase)]],
}
HARMLESS = ["-----BEGIN PRIVATE " + "KEY-----\nand here the text goes on, as it does in a manual about keys\n", "gh" + "p_" + "x" * 36,
            '{"kty":"EC","x":"' + "a1b2" * 11 + '"}, {"d":"' + "a1b2" * 11 + '"}', "AK" + "IA" + "IOSFODNN7EXAMPLE", "a word such as ghp_ or xoxb- alone"]
WORD = "machine-of-the-test"
CAP_NET_RAW = bytes.fromhex("0100000200200000000000000000000000000000")


def initrd(folder, files, packed=True):
    """Like a real one: an archive as it is, then a compressed one."""
    folder.mkdir()
    out = b""
    for part, names in (("first", {"kernel/microcode": "m"}), ("second", files)):
        for name, text in names.items():
            (folder / part / name).parent.mkdir(parents=True, exist_ok=True)
            (folder / part / name).write_bytes(text if isinstance(text, bytes) else text.encode())
        made = subprocess.run("find . | cpio -o -H newc --quiet", shell=True, cwd=folder / part, capture_output=True, check=True).stdout
        out += subprocess.run(["zstd", "-qc"], input=made, capture_output=True, check=True).stdout if packed and part == "second" else made
    return out


class DiskCheck(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.tmp = pathlib.Path(self.folder.name)
        self.tree = self.tmp / "tree"
        self.packages = {"/usr/bin/tool": "a program\n", "/lib/tool/part": "a part of it\n"}
        self.conffiles = {"/etc/tool.conf": "a setting\n"}
        self.others = {}
        self.initrd = {"init": "start"}
        self.machine = {"/etc/passwd": "root:x:0:0:root:/root:/bin/bash\n", "/etc/shadow": "root:*:1::::::\n", "/etc/machine-id": ""}
        self.lines = []
        for folder in ("usr/bin", "usr/lib/tool", "etc", "root", "boot", "srv", "var/lib/dpkg/info"):
            (self.tree / folder).mkdir(parents=True)
        (self.tree / "lib").symlink_to("usr/lib")
        for path, text in {**self.packages, **self.conffiles, **self.machine}.items():
            (self.tree / path[1:]).write_text(text)

    def write(self, path, text):
        path = self.tree / path[1:]
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        return path

    def dpkg(self):
        md5 = {p: hashlib.md5(t.encode()).hexdigest() for p, t in {**self.packages, **self.conffiles}.items()}
        self.write("/var/lib/dpkg/info/tool:amd64.list", "".join(f"{p}\n" for p in ("/.", "/usr", "/usr/bin", *self.machine, *md5)))
        self.write("/var/lib/dpkg/info/tool:amd64.md5sums", "".join(f"{md5[p]}  {p[1:]}\n" for p in self.packages))
        self.write("/var/lib/dpkg/status", "".join(f"Package: {p}\nStatus: {s}\n\n" for p, s in self.others.items())
                   + "Package: tool\nStatus: install ok installed\nConffiles:\n" + "".join(f" {p} {md5[p]}\n" for p in self.conffiles)
                   + " /etc/gone.conf 0 obsolete\nDescription: x\n")
        if not (self.tree / "var/lib/dpkg/diversions").exists():
            self.write("/var/lib/dpkg/diversions", "")

    def check(self, *change, image="test-1-slim", first=None, tools=True):
        """Exit code and output. change: commands for debugfs, on the finished file system."""
        if (self.tree / "var/lib/dpkg").exists():
            self.dpkg()
        disk, listed, img = self.tmp / "disk", self.tmp / "list.tsv", self.tmp / "initrd.img"
        subprocess.run(["mkfs.ext4", "-q", "-F", "-b", "1024", "-d", self.tree, self.tmp / "fs", "8M"], check=True)
        disk.write_bytes(b"\0" * (1 << 20) + (self.tmp / "fs").read_bytes() + b"\0" * (1 << 20))
        subprocess.run(["sfdisk", "-q", "--label", "gpt", disk], input=b"start=2048, size=16384, type=L", check=True)
        for command in change:
            subprocess.run(["debugfs", "-w", "-R", command, f"{disk}?offset=1048576"], check=True, capture_output=True)
        listed.write_text("# what\timages\tpath\treason\n" + "".join("\t".join(line) + "\n" for line in self.lines))
        if not img.exists():
            img.write_bytes(initrd(self.tmp / "initrd", self.initrd))
        done = subprocess.run([sys.executable, TOOL, "--image", image, *(["--initrd", img] if first is None else first), "--list", listed, "--trace", WORD, disk],
                              capture_output=True, text=True, check=False, env=None if tools else {"PATH": "/none"})
        return done.returncode, done.stdout + done.stderr

    def refused(self, *reasons, change=(), never=()):
        code, out = self.check(*change)
        self.assertEqual(code, 1, out)
        for reason in reasons:
            self.assertIn(f"disk-check: REFUSED: {reason}\n", out)
        self.assertEqual(out.count("REFUSED"), len(reasons), out)
        for value in never:
            self.assertNotIn(value, out)
            self.assertNotIn(value[10:30], out)

    def allowed(self, *lines, **more):
        self.lines = lines
        code, out = self.check(**more)
        self.assertEqual((code, "WARNING" in out), (0, False), out)

    def test_clean(self):
        for number, text in enumerate(HARMLESS):
            self.write(f"/srv/{number}", text)
        self.allowed()

    def test_each_kind_of_key_in_a_file(self):
        wanted, values = [], []
        for kind, examples in SECRETS.items():
            for number, (text, value) in enumerate(examples):
                self.write(f"/srv/{kind[-3:]}{number}", f"x = '{text}'")
                wanted.append(f"'/srv/{kind[-3:]}{number}' holds {kind}")
                values.append(value)
        self.refused(*wanted, never=values)

    def test_a_key_that_was_deleted(self):
        for kind, ((text, value), *_) in SECRETS.items():
            with self.subTest(kind):
                self.write("/srv/gone", text)
                self.refused(f"'a block that no file uses' holds {kind}", change=["rm /srv/gone"], never=[value])

    def test_a_key_after_the_end_of_a_file_and_one_across_blocks(self):
        text, value = SECRETS["a private key"][0]
        self.write("/srv/cut", "a" * 100 + text)
        self.refused("'/srv/cut' holds a private key", change=["sif /srv/cut size 100"], never=[value])
        self.write("/srv/cut", "a" * 4076 + text)
        self.refused("'/srv/cut' holds a private key", never=[value])

    def test_a_key_in_a_file_that_lies_in_two_places(self):
        text, value = SECRETS["a private key"][0]
        # Every second one of these small files is deleted, and the file goes into the gaps, a block of 1 KB in each.
        # debugfs puts them there one after another; mkfs.ext4 would take them in whatever order the machine lists a folder.
        self.write("/srv/first", "a file of its own")
        (self.tmp / "key").write_bytes(b"a" * 1000 + text.encode() + b"b" * 2000)
        (self.tmp / "rest").write_bytes(b"x" * (8 << 20))
        change = [*(f"write {self.tree / 'srv/first'} /srv/{number}" for number in range(12)),
                  # The rest of the disk is taken, so the gaps are the only room there is. It is too large and ends where the disk is full.
                  f"write {self.tmp / 'rest'} /srv/rest", *(f"rm /srv/{number}" for number in range(0, 12, 2)), f"write {self.tmp / 'key'} /srv/a"]
        self.refused("'/srv/a' holds a private key", change=change, never=[value])
        disk = disk_check.image_check.Disk(str(self.tmp / "disk"))
        inode = next(inode for path, inode, _ in disk.walk() if path == "/srv/a")
        self.assertGreater(len(disk_check.extents(disk, [inode])[inode]), 1)
        # Searched as it lies, the disk does not show it: the header and the key are apart.
        self.assertFalse(text.encode() in (self.tmp / "disk").read_bytes())

    def test_a_key_in_the_file_name(self):
        name = SECRETS["a token of GitHub"][0][0]
        self.write(f"/etc/{name}", "x")
        self.refused("'/etc' holds a token of GitHub", never=[name])

    def test_a_known_key(self):
        self.write("/srv/test.pem", SECRETS["a private key"][0][0])
        self.allowed(("key", "*-slim", "/srv/*.pem", "an example"))
        # A deleted one is never allowed, and a trace needs a line of its own.
        self.lines = [("key", "*", "**", "all of it")]
        self.write("/srv/name", WORD)
        code, out = self.check("rm /srv/test.pem")
        self.assertEqual((code, out.count("REFUSED")), (1, 2), out)
        (self.tree / "srv/test.pem").unlink()
        self.allowed(("trace", "*", "/srv/name", "a program that was built on such a machine"))

    def test_what_a_careless_build_leaves(self):
        """The three together, as they would open every VM made of the image: none of them can be allowed."""
        text, value = SECRETS["a private key"][1]
        self.write("/root/build-key", text)
        self.write("/etc/ssh/ssh_host_ed25519_key", text)
        self.write("/root/.ssh/authorized_keys", "ssh-ed25519 " + some(68))
        self.lines = [(what, "*", "**", "all of it") for what in disk_check.WHATS]
        self.refused("'a block that no file uses' holds a private key", "'/etc/ssh/ssh_host_ed25519_key' is an SSH host key",
                     "'/root/.ssh/authorized_keys' may let somebody in", change=["rm /root/build-key"], never=[value])

    def test_traces(self):
        self.write("/usr/bin/tool", f"a program\nbuilt on {WORD}")
        self.packages["/usr/bin/tool"] += f"built on {WORD}"
        self.refused("'/usr/bin/tool' holds a trace of the build machine", never=[WORD])
        self.write("/srv/log", WORD)
        self.packages["/usr/bin/tool"] = "a program\n"
        self.write("/usr/bin/tool", "a program\n")
        self.refused("'a block that no file uses' holds a trace of the build machine", change=["rm /srv/log"], never=[WORD])

    def test_the_initrd(self):
        text, value = SECRETS["a private key"][0]
        for name, packed in (("a.gz", gzip.compress), ("a.xz", lzma.compress)):
            self.initrd[name] = packed(text.encode())
        self.initrd |= {"etc/key.pem": text, "etc/hostname": WORD, "etc/shadow": "root:*:1::::::\n", "etc/crypttab": "# nothing\nroot /dev/vda x\n"}
        self.refused("'the initrd: etc/key.pem' holds a private key", "'the initrd: a.gz' holds a private key", "'the initrd: a.xz' holds a private key",
                     "'the initrd: etc/hostname' holds a trace of the build machine",
                     "'the initrd: etc/crypttab' holds a password or a disk key", never=[value, WORD])

    def test_the_initrd_on_the_disk(self):
        # With gzip: zstd leaves the text of so small an archive as it is, and the word is found in the packed file as well.
        self.write("/boot/initrd.img-1", gzip.compress(initrd(self.tmp / "other", {"x": WORD}, packed=False), mtime=0))
        self.refused("'/boot/initrd.img-1: x' holds a trace of the build machine", never=[WORD])

    def test_an_initrd_that_can_not_be_read(self):
        good = initrd(self.tmp / "good", {"x": "y"})
        plain = initrd(self.tmp / "plain", {"x": "y" * 100}, packed=False)
        for name, data in (("gzip", b"\x1f\x8b" + good), ("rest", good + b"junk"), ("cut", plain[:-700]), ("empty", b""), ("none", None)):
            with self.subTest(name):
                if data is not None:
                    (self.tmp / "initrd.img").write_bytes(data)
                self.assertEqual(self.check(first=[] if data is None else None)[0], 2)

    def test_rights(self):
        for name, mode in (("a", 0o4755), ("b", 0o2755), ("c", 0o755), ("d", 0o755)):
            self.write(f"/srv/{name}", name).chmod(mode)
        (self.tmp / "cap").write_bytes(CAP_NET_RAW)
        change = [f"ea_set -f {self.tmp / 'cap'} /srv/c security.capability"]
        self.refused("'/srv/a' has the setuid bit", "'/srv/b' has the setgid bit", "'/srv/c' has the capabilities cap_net_raw=ep", change=change)
        self.lines = [("setuid", "*", "/srv/a", "x"), ("setgid", "*", "/srv/b", "x"), ("cap_net_admin=ep", "*", "/srv/c", "x")]
        self.refused("'/srv/c' has the capabilities cap_net_raw=ep", change=change)

    def test_capability_text(self):
        for value, text in (("0000000200200000000000000000000000000000", "cap_net_raw=p"), ("0100000200340000000000000000000000000000",
                            "cap_net_bind_service,cap_net_admin,cap_net_raw=ep"),
                            ("0100000200000000002000000000000000000000", "cap_net_raw=i"), ("0100000200000000000000008000000000000000", "cap_bpf=ep")):
            self.assertEqual(disk_check.capability_text(bytes.fromhex(value)), text)

    def test_files_of_packages(self):
        self.write("/usr/bin/tool", "another program\n")
        self.write("/etc/tool.conf", "another setting\n")
        (self.tree / "usr/lib/tool/part").unlink()
        self.write("/usr/share/new", "of no package, which is not reported")
        self.refused("'/usr/bin/tool' is not as its package brought it", "'/etc/tool.conf' is not as its package brought it",
                     "'/usr/lib/tool/part' is missing, a package brought it")
        self.allowed(("changed", "test-*", "/usr/bin/tool", "x"), ("changed", "x-1 test-1-slim", "/etc/*.conf", "x"),
                     ("missing", "*", "/usr/lib/tool/**", "x"))

    def test_a_link_in_place_of_a_file(self):
        (self.tree / "usr/bin/tool").unlink()
        (self.tree / "usr/bin/tool").symlink_to("part")
        self.refused("'/usr/bin/tool' is a file in its package, and something else here")

    def test_a_diverted_file(self):
        self.write("/usr/bin/tool.real", "a program\n")
        self.write("/usr/bin/tool", "of the other package\n")
        self.write("/var/lib/dpkg/info/other.list", "/usr/bin/tool\n")
        self.write("/var/lib/dpkg/info/other.md5sums", hashlib.md5(b"of the other package\n").hexdigest() + "  usr/bin/tool\n")
        self.write("/var/lib/dpkg/diversions", "/usr/bin/tool\n/usr/bin/tool.real\nother\n")
        self.others = {"other": "install ok installed"}
        self.allowed()
        moved = "dpkg-divert moved a file, and not for a package that is installed: '/usr/bin/tool /usr/bin/tool.real'"
        for others in ({}, {"another": "install ok installed"}, {"other": "deinstall ok config-files"}, {"other": "install ok half-installed"}):
            self.others = others
            self.refused(moved)
        self.allowed(("moved", "*", "/usr/bin/tool /usr/bin/tool.real", "x"))

    def test_a_diverted_configuration_file(self):
        """As the recipe moves PackageKit's file for apt: not for another package, but for the machine, which dpkg writes as ":"."""
        ours = ("moved", "*", "/etc/tool.conf /etc/tool.conf.off", "x")
        (self.tree / "etc/tool.conf").rename(self.tree / "etc/tool.conf.off")
        self.write("/var/lib/dpkg/diversions", "/etc/tool.conf\n/etc/tool.conf.off\n:\n")
        self.allowed(ours)
        self.write("/etc/tool.conf.off", "another setting\n")
        self.refused("'/etc/tool.conf.off' is not as its package brought it")
        (self.tree / "etc/tool.conf.off").unlink()
        self.refused("'/etc/tool.conf.off' is missing, a package brought it")

    def test_a_diversion_that_no_line_names(self):
        moved = "dpkg-divert moved a file, and not for a package that is installed: '/etc/tool.conf /etc/elsewhere'"
        (self.tree / "etc/tool.conf").rename(self.tree / "etc/elsewhere")
        self.write("/var/lib/dpkg/diversions", "/etc/tool.conf\n/etc/elsewhere\n:\n")
        self.refused(moved)
        self.lines = [("moved", "*", "/etc/tool.conf /etc/tool.conf.off", "x")]
        self.refused(moved)
        (self.tree / "etc/elsewhere").unlink()
        self.refused(moved, "'/etc/elsewhere' is missing, a package brought it")

    def test_a_missing_configuration_file(self):
        """Also when its content lies somewhere else, and when dpkg-divert moved another file."""
        (self.tree / "etc/tool.conf").rename(self.tree / "etc/tool.conf.off")
        self.refused("'/etc/tool.conf' is missing, a package brought it")
        self.write("/etc/other.off", "x")
        self.write("/var/lib/dpkg/diversions", "/etc/other\n/etc/other.off\n:\n")
        self.lines = [("moved", "*", "/etc/other /etc/other.off", "x")]
        self.refused("'/etc/tool.conf' is missing, a package brought it")

    def test_what_few_programs_edits_has_its_line(self):
        """They are files of packages on Fedora and Rocky, so the search would refuse the image."""
        edited = set(re.findall(r'"\$R(/etc/[^"]+)"', (pathlib.Path(__file__).resolve().parent.parent / "shared/few-programs.sh").read_text()))
        self.assertEqual(edited, {"/etc/profile", "/etc/bashrc", "/etc/zshrc"})
        for image in ("fedora-44-slim", "rocky-9-slim", "rocky-10-slim"):
            lines = [fits for what, fits, _ in disk_check.read_lists([pathlib.Path(__file__).resolve().parent.parent / "shared/disk-check.tsv"], image) if what == "changed"]
            for path in edited:
                self.assertTrue(any(fits.fullmatch(path) for fits in lines), f"{image}: {path}")

    def test_lines(self):
        self.lines = [("changed", "*", "/usr/none/**", "x"), ("changed", "other-*", "/usr/not-for-this-one", "x")]
        code, out = self.check()
        self.assertEqual((code, out.count("WARNING")), (0, 1), out)
        self.assertIn("WARNING: nothing in test-1-slim fits the line: changed /usr/none/**", out)
        for line in (("state", "*", "/x"), ("state", "*", "/x", ""), ("extra", "*", "/x", "y")):
            self.lines = [line]
            self.assertEqual(self.check()[0], 2, line)

    def test_patterns(self):
        for text, path, fits in (("/a/*", "/a/b", True), ("/a/*", "/a/b/c", False), ("/a/**", "/a/b/c", True), ("/a/**/c", "/a/b/c", True), ("/a.b", "/axb", False)):
            self.assertEqual(bool(disk_check.pattern(text).fullmatch(path)), fits, (text, path))

    def test_what_can_not_be_read(self):
        self.write("/srv/file", "x" * 9000)
        for change in (["clri <2>"], ["sif /srv/file block[0] 99999999"]):
            self.assertEqual(self.check(*change)[0], 2, change)
        subprocess.run(["rm", "-r", self.tree / "var/lib/dpkg"], check=True)
        self.assertEqual(self.check()[0], 2)

    def broken(self, change, *more):
        """Exit code, output and seconds of a search of the clean disk in which this Python has changed something first."""
        self.assertEqual(self.check()[0], 0)
        code = (f"import importlib.util, os, signal, sys, time\nspec = importlib.util.spec_from_file_location('search', {str(TOOL)!r})\n"
                f"tool = sys.modules['search'] = importlib.util.module_from_spec(spec)\nspec.loader.exec_module(tool)\n{change}\nsys.exit(tool.main())\n")
        begun = time.monotonic()
        done = subprocess.run([sys.executable, "-c", code, "--image", "test-1-slim", "--initrd", self.tmp / "initrd.img", "--list", self.tmp / "list.tsv", *more, self.tmp / "disk"],
                              capture_output=True, text=True, check=False, timeout=60)
        return done.returncode, done.stdout + done.stderr, time.monotonic() - begun

    def test_a_process_of_the_search_that_is_killed(self):
        code, out, _ = self.broken("def killed(*_): os.kill(os.getpid(), signal.SIGKILL)\ntool.read_piece = killed")
        self.assertEqual((code, out), (2, "disk-check: ERROR: one of the processes of the search was killed\n"))

    def test_an_error_while_others_are_at_work(self):
        """multiprocessing.Pool hung in about one of three such rounds."""
        change = ("def unread(*_): raise tool.Unreadable('this part')\ntool.read_files = unread\n"
                  "def much(*_): return b'x' * 300000\ntool.pieces = lambda _: [(0, 1)] * 30\ntool.read_piece = much")
        for _ in range(8):
            self.assertEqual(self.broken(change)[:2], (2, "disk-check: ERROR: this part\n"))

    def test_a_search_that_hangs_ends_as_an_error(self):
        for where in ("read_piece", "packaged"): # in one of its processes, and in itself
            code, out, took = self.broken(f"def slow(*_): time.sleep(300)\ntool.{where} = slow", "--minutes", "0.1")
            self.assertEqual((code, out), (2, "disk-check: ERROR: not done after 0.1 minutes, so the disk was not searched\n"))
            self.assertLess(took, 50)

    def test_what_every_vm_must_have_of_its_own(self):
        value, number = "$y$" + some(40), some(32)
        self.machine |= {"/etc/shadow": "root:*:1::::::\nb:!*:1::::::\nc:!unprovisioned:1::::::\n", "/etc/shadow-": f"a:!{value}:1::::::\n",
                         "/etc/gshadow": "adm:*::x\nc:!::\nd:::\n", "/etc/passwd": "root::0:0:root:/root:/bin/bash\n", "/etc/machine-id": number,
                         "/etc/ssh/ssh_host_x": "k"}
        for path, text in {**self.machine, "/srv/.ssh/id": "x", "/srv/Authorized_Keys": "", "/var/log/a/b.log": "x", "/var/log/empty": "", "/home/a/b": "x",
                           "/tmp/x": "", "/var/tmp/y": "", "/var/lib/docker/engine-id": "x", "/var/lib/containerd/z": "",
                           "/srv/.bash_history": "", "/root/.zsh_history": "", "/var/lib/systemd/some/state": "x",
                           "/var/lib/dbus/machine-id": number}.items():
            self.write(path, text)
        self.refused(*(f"{path.removesuffix(': ')!r}{':' * path.endswith(': ')} {why}" for path, why in {
            "/etc/shadow-": "holds a password, or an account without one", "/etc/passwd": "holds a password, or an account without one",
            "/etc/passwd: ": "the account 'root' is not locked",
            "/etc/machine-id": "is not there, or not empty", "/var/lib/dbus/machine-id": "is not a link to /etc/machine-id",
            "/etc/ssh/ssh_host_x": "is an SSH host key", "/srv/.ssh/id": "may let somebody in", "/srv/Authorized_Keys": "may let somebody in",
            "/var/log/a/b.log": "is a log with something in it", "/srv/.bash_history": "is what a shell or a program noted about its use",
            "/root/.zsh_history": "is what a shell or a program noted about its use", "/var/lib/systemd/some/state": "is an unexpected file in /var/lib/systemd",
            **dict.fromkeys(("/home/a", "/home/a/b", "/tmp/x", "/var/tmp/y", "/var/lib/docker/engine-id", "/var/lib/containerd/z"), "is in a folder that must be empty")}.items()), never=[value, number])

    def test_an_account_without_a_password(self):
        self.write("/etc/shadow", "root::1::::::\n")
        self.refused("'/etc/shadow' holds a password, or an account without one", "'/etc/passwd': the account 'root' is not locked")

    def test_an_account_that_can_log_in(self):
        self.write("/etc/passwd", "root:x:0:0:root:/root:/bin/bash\nsync:x:4:65534::/bin:/bin/sync\na:x:7:7::/:/usr/sbin/nologin\nb{}:x:8:8::/:/bin/sh\n")
        self.write("/etc/shadow", "root:*:1::::::\nsync:*:1::::::\na:*:1::::::\nb{}:!:1::::::\n")
        self.refused("'/etc/passwd': the account 'b{}' can log in (shell /bin/sh)")

    def test_what_everybody_may_write_to(self):
        self.write("/srv/a/file", "x").chmod(0o666)
        self.write("/srv/sticky/file", "x")
        (self.tree / "srv/a").chmod(0o777)
        (self.tree / "srv/sticky").chmod(0o1777)
        self.refused("'/srv/a' can be written by everybody", "'/srv/a/file' can be written by everybody")

    def test_no_machine_id(self):
        del self.machine["/etc/machine-id"]
        (self.tree / "etc/machine-id").unlink()
        (self.tree / "var/lib/dbus").mkdir()
        (self.tree / "var/lib/dbus/machine-id").symlink_to("/etc/machine-id")
        self.refused("'/etc/machine-id' is not there, or not empty")

    def test_what_a_list_may_allow(self):
        self.write("/var/log/some.log", "x")
        self.write("/var/lib/systemd/some/state", "x")
        self.write("/usr/lib/a/.history", "x")
        lines = [("log", "*", "/var/log/some.log", "x"), ("state", "*", "/var/lib/systemd/some/*", "x"), ("history", "*", "/usr/lib/*/.history", "x")]
        self.allowed(*lines)
        # Not one of a person.
        self.write("/root/.history", "x")
        self.lines = [*lines, ("history", "*", "**", "x")]
        self.refused("'/root/.history' is what a shell or a program noted about its use")

    def test_a_missing_tool(self):
        self.assertEqual(self.check(tools=False)[0], 2)

    def test_the_signer_of_a_package(self):
        def packet(old, version, *fields):
            made = [bytes([len(f) + 1, kind]) + f for kind, f in fields]
            body = bytes([version, 0, 1, 8]) + len(made[0]).to_bytes(2) + made[0] + len(b"".join(made[1:])).to_bytes(2) + b"".join(made[1:]) + b"x" * 9
            return b"\x89" + len(body).to_bytes(2) + body if old else b"\xc2" + bytes([len(body)]) + body
        key = bytes.fromhex("0123456789abcdef")
        for fields in (((2, b"time"), (16, key)), ((33, b"\4" + b"f" * 12 + key),)):
            for old in (True, False):
                self.assertEqual(test_rpm.rpmdb.signer({"signature_rsa": packet(old, 4, *fields)}), key.hex())
        self.assertIsNone(test_rpm.rpmdb.signer({}))
        for bad in (b"\x89\0\1\7", b"junk", packet(True, 4, (2, b"time"))):
            with self.assertRaises(ValueError):
                test_rpm.rpmdb.signer({"signature_rsa": bad})

    def test_rpm(self):
        subprocess.run(["rm", "-r", self.tree / "var/lib/dpkg", self.tree / "etc/tool.conf"], check=True)
        ghost = 1 << 6
        files = [("/usr/bin", None, 0), ("/usr/bin/tool", b"a program\n", 0), ("/usr/lib/tool", None, 0), ("/lib/tool/part", b"a part of it\n", 0),
                 ("/etc/named-only", b"", ghost), *((p, t.encode(), 0) for p, t in self.machine.items())]
        base = test_rpm.blob("tool", "1", "1", files)
        test_rpm.database(self.tree / "var/lib/rpm/rpmdb.sqlite", base)
        unsigned = "'tool' has no signature"
        self.refused(f"the package {unsigned}")
        self.write("/usr/bin/tool", "another\n")
        (self.tree / "usr/lib/tool/part").unlink()
        self.refused("'/usr/bin/tool' is not as its package brought it", "'/usr/lib/tool/part' is missing, a package brought it", f"the package {unsigned}")


if __name__ == "__main__":
    unittest.main()
