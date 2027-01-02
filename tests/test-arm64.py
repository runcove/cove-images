#!/usr/bin/env python3
"""arm64 has its own files, x86-64 keeps what it had, and the kernel for a Mac is the plain one."""
import base64
import gzip
import importlib.util
import json
import pathlib
import re
import struct
import subprocess
import tempfile
import tomllib
import unittest
from compression import zstd

ROOT = pathlib.Path(__file__).resolve().parent.parent
SHARED = ROOT / "shared"
SPEC = importlib.util.spec_from_file_location("kernel_image", SHARED / "tools/kernel-image.py")
ki = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(ki)
IMAGE = b"MZ" + bytes(0x36) + b"ARM\x64" + b"kernel" * 50


def zboot(kind, packed):
    head = b"MZ\0\0zimg" + struct.pack("<II", 0x40, len(packed)) + bytes(8) + kind.ljust(32, b"\0")
    return head.ljust(0x40, b"\0") + packed


def pe(name, inner):
    head = b"MZ".ljust(0x3C, b"\0") + struct.pack("<I", 0x40)
    start = 0x40 + 24 + 40
    return head + b"PE\0\0" + struct.pack("<HH", 0xAA64, 1) + bytes(12) + struct.pack("<HH", 0, 0) \
        + struct.pack("<8sIIII", name, len(inner), 0, len(inner), start) + bytes(16) + inner


def machine(name):
    """What machine.sh sets, one per line."""
    show = 'set -eu; . "$1/tools/machine.sh" "$2"; printf "%s\\n" "$ARCH" "$AGENT_SUM" "$AGENT_FILE" "$CMDLINE" "layer:${LAYER[*]}" "mkosi:${MKOSI[*]}" "libraries:${LIBRARIES[*]}"'
    return subprocess.run(["bash", "-c", show, "-", SHARED, name], check=True, capture_output=True, text=True).stdout.replace(f"{SHARED}/", "").splitlines()


class Arm64(unittest.TestCase):
    def test_x86_has_what_it_had(self):
        # No file, no argument for mkosi and no pin more than before there was arm64.
        self.assertEqual(machine("x86_64"), ["amd64", "AGENT", "cove-agent-x86_64-unknown-linux-musl", "boot_cmdline", "layer:", "mkosi:", "libraries:"])
        self.assertEqual(machine("aarch64"), ["arm64", "AGENT_ARM64", "cove-agent-aarch64-unknown-linux-musl", "arm64/boot_cmdline",
                                              "layer:shared/arm64", "mkosi:--sandbox-tree=arm64/sandbox", "libraries:--arm64"])
        for file in ("slim/mkosi.prepare.chroot", "mkosi.postinst.chroot"):
            for line in (SHARED / file).read_text().splitlines():
                if "shared/arm64" in line:
                    self.assertIn('[[ "$(uname -m)" != aarch64 ]] || ', line, file)
        self.assertIn("console=ttyS0", (SHARED / "boot_cmdline").read_text())
        self.assertEqual((SHARED / "arm64/boot_cmdline").read_text(), "console=hvc0 root=/dev/vda1 rw panic=1\n")

    def test_debian_12_has_its_console_from_the_initrd_on(self):
        """Its kernel has virtio_console as a module: two files for initramfs-tools, on arm64 only."""
        layer = ROOT / "debian-12-slim/mkosi.images/slim"
        files = layer / "arm64/usr/share/initramfs-tools"
        self.assertEqual([w for w in (files / "modules.d/cove-console").read_text().splitlines() if w[:1] != "#"], ["virtio_console"])
        # mkinitramfs reads the second one too, and must not lose its own output by it.
        done = subprocess.run(["sh", "-ec", '. "$1"; echo still here', "-", files / "conf.d/cove-console"], check=True, capture_output=True, text=True)
        self.assertEqual((done.stdout, done.stderr), ("still here\n", ""))

    def test_the_console_and_the_archive(self):
        with tempfile.TemporaryDirectory() as t:
            found = {}
            for name in ("x86_64", "aarch64"):
                to = pathlib.Path(t, name)
                subprocess.run([SHARED / "tools/expect.sh", to, "1.2.3"], check=True, env={"PATH": "/usr/bin:/bin:/usr/sbin", "COVE_MACHINE": name})
                found[name] = {str(p.relative_to(to)): p.read_bytes() for p in to.rglob("*") if p.is_file() and not p.is_symlink()}
            changed = {n.replace("ttyS0", "hvc0"): b.replace(b"ttyS0", b"hvc0") for n, b in found["x86_64"].items()}
            self.assertEqual(changed, found["aarch64"])
            self.assertNotEqual(found["x86_64"], found["aarch64"])
            root = pathlib.Path(t, "x86_64")
            sources = root / "etc/apt/sources.list.d/ubuntu.sources"
            sources.parent.mkdir(parents=True)
            sources.write_bytes((ROOT / "ubuntu-2604-slim/mkosi.extra/etc/apt/sources.list.d/ubuntu.sources").read_bytes())
            subprocess.run([SHARED / "arm64/setup.sh", root], check=True)
            self.assertEqual(set(re.findall("^URIs: (.*)$", sources.read_text(), re.M)), {"http://ports.ubuntu.com/ubuntu-ports"})

    def test_every_slim_image(self):
        """Each has an arm64 build: from the same archive, with the kernel and, for RPM, the list of packages of that type."""
        show = 'set -eu; . "$1/image.env"; printf "%s\n" "${ARM64:-}" "$KERNEL_PACKAGE" "$KERNEL_FORM" "$APT_HOSTS" "${RPM_LOCK:-}" "${RELEASE_REPO:-} ${UPDATES_REPO:-} ${UPDATES_ARCHIVE:-} ${REPOS:-} ${REPOS_LATER:-}"'
        slim = sorted(ROOT.glob("*-slim"))
        self.assertEqual(len(slim), 7)
        for image in slim:
            x86, arm = (subprocess.run(["bash", "-c", show, "-", image], check=True, capture_output=True, text=True,
                                       env={"PATH": "/usr/bin:/bin", "COVE_MACHINE": m}).stdout.splitlines() for m in ("x86_64", "aarch64"))
            with self.subTest(image.name):
                self.assertEqual((x86[0], arm[0]), ("yes", "yes"))
                if arm[4]:
                    self.assertEqual((x86[4], arm[4]), ("packages.lock", "packages.arm64.lock"))
                    self.assertEqual([t.replace("x86_64", "aarch64") for t in x86[:4] + x86[5:]], arm[:4] + arm[5:])
                    self.assertNotIn("x86_64", "".join(arm))
                    lock = (image / arm[4]).read_text().splitlines()
                    self.assertRegex(lock[0], r"^# Written by shared/rpm/lock\.sh\. .* \d{8}T\d{6}Z$")
                    self.assertEqual({line.split()[1].rsplit(".", 2)[1] for line in lock[1:]}, {"aarch64", "noarch"})
                    # The same packages in the same versions, but for what only one type has.
                    here, there = ({f.rsplit(".", 2)[0] for f in (line.split()[1] for line in (image / n).read_text().splitlines()[1:])} for n in (arm[4], x86[4]))
                    self.assertGreater(len(here & there) / len(there), 0.9)
                elif image.name.startswith("debian"):
                    self.assertEqual((x86[1], arm[1]), ("linux-image-amd64", "linux-image-arm64"))
                    parts = {p.name: p.read_text() for p in (image / "mkosi.images/slim/mkosi.conf.d").iterdir()}
                    more = {"arm64": "SkeletonTrees=arm64\n"} if image.name == "debian-12-slim" else {}  # its console, see below
                    self.assertEqual(parts, {f"kernel-{a}.conf": f"[Match]\nArchitecture={m}\n\n[Content]\nPackages=linux-image-{a}\n{more.get(a, '')}"
                                             for a, m in (("amd64", "x86-64"), ("arm64", "arm64"))})
                    self.assertNotIn("linux-image-amd64\n", (image / "mkosi.images/slim/mkosi.conf").read_text())
                else:
                    self.assertEqual((x86[3], arm[3]), ("archive.ubuntu.com security.ubuntu.com", "ports.ubuntu.com"))

    def test_every_loaded_image(self):
        """What its image.env says for arm64 is what its slim image says: the seal refuses an apt source that APT_HOSTS doesn't name."""
        show = 'set -eu; . "$1/image.env"; printf "%s\\n" "$KERNEL_PACKAGE" "$KERNEL_FORM" "$APT_HOSTS" "${RPM_LOCK:-}" "$SNAPSHOT"'
        loaded = sorted(ROOT.glob("*-loaded"))
        self.assertEqual(len(loaded), 5)
        for image in loaded:
            def says(folder, machine):
                return subprocess.run(["bash", "-c", show, "-", folder], check=True, capture_output=True, text=True,
                                      env={"PATH": "/usr/bin:/bin", "COVE_MACHINE": machine, "SNAPSHOT": "none"}).stdout.splitlines()
            for machine in ("x86_64", "aarch64"):
                with self.subTest(image.name, machine=machine):
                    here = says(image, machine)
                    self.assertEqual(here[:4], says(ROOT / image.name.replace("-loaded", "-slim"), machine)[:4])
                    if here[3]:
                        lock = (image / here[3]).read_text().splitlines()
                        self.assertEqual(lock[0], f"# Written by shared/large/lock-rpm.sh. The newest packages of {here[4]}")
                        self.assertEqual({line.split()[1].rsplit(".", 2)[1] for line in lock[1:]}, {machine, "noarch"})

    def test_the_loaded_images_pins(self):
        """What the loaded images fetch for arm64: the same versions as for x86, from addresses for arm64."""
        large = SHARED / "large"
        here, there = (tomllib.loads((large / "pins" / f).read_text())["tools"] for f in ("arm64/mise.lock", "mise.lock"))
        self.assertEqual({n: e[0]["version"] for n, e in here.items()}, {n: e[0]["version"] for n, e in there.items()})
        for name, entries in here.items():
            self.assertRegex(entries[0]["platforms.linux-arm64"]["url"], "arm64|aarch64", name)
            self.assertRegex(entries[0]["platforms.linux-arm64"]["checksum"], "^sha(256|512):[0-9a-f]+$", name)
        def said(*files, names):
            text = "".join(f.read_text() for f in files) + "\n" + f'for v in {names}; do printf "%s\\n" "${{!v:-}}"; done'
            return subprocess.run(["bash", "-euc", text], check=True, capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"}).stdout.splitlines()
        for f in ("rust.env", "cosign.env"):
            x86, arm = (said(*files, names="RUST_VERSION RUST_MANIFEST_URL RUST_MANIFEST_SHA256 RUSTUP_URL RUSTUP_SHA256 COSIGN_URL COSIGN_SHA256")
                        for files in ([large / "pins" / f], [large / "pins" / f, large / "pins/arm64" / f]))
            self.assertEqual([t.replace("x86_64", "aarch64").replace("amd64", "arm64") for t in x86 if not re.fullmatch("[0-9a-f]{64}", t)],
                             [t for t in arm if not re.fullmatch("[0-9a-f]{64}", t)], f)

    def test_the_cosign_of_the_machine(self):
        """.github/cosign.sh fetches the program for the processor it runs on, and checks it against that one's checksum."""
        with tempfile.TemporaryDirectory() as t:
            tmp = pathlib.Path(t)
            (tmp / "curl").write_text('#!/bin/bash\nwhile [[ "$1" != -o ]]; do shift; done\necho "${@: -1}" > "$SEEN"\n: > "$2"\n')
            (tmp / "sha256sum").write_text('#!/bin/bash\ncut -d" " -f1 >> "$SEEN"\n')
            for f in ("curl", "sha256sum"):
                (tmp / f).chmod(0o755)
            for machine, pin in (("x86_64", "cosign.env"), ("aarch64", "arm64/cosign.env"), ("riscv64", None)):
                seen = tmp / machine
                done = subprocess.run(["bash", ROOT / ".github/cosign.sh", tmp / "cosign"], check=False, capture_output=True, text=True,
                                      env={"PATH": f"{tmp}:/usr/bin:/bin", "COVE_MACHINE": machine, "SEEN": str(seen)})
                self.assertEqual((done.returncode == 0, seen.exists()), (bool(pin), bool(pin)), done.stderr)
                if pin:
                    said = dict(line.split("=", 1) for line in (SHARED / "large/pins" / pin).read_text().splitlines() if line.startswith("COSIGN_"))
                    self.assertEqual(seen.read_text().split(), [said["COSIGN_URL"], said["COSIGN_SHA256"]], machine)

    def test_the_plain_kernel(self):
        packed = zboot(b"zstd", zstd.compress(IMAGE) + struct.pack("<I", len(IMAGE)))
        for good in (IMAGE, gzip.compress(IMAGE), packed, zboot(b"gzip", gzip.compress(IMAGE)), pe(b".linux", packed), pe(b".linux", IMAGE)):
            self.assertEqual(ki.unpacked(good), IMAGE)
        for bad in (b"", b"MZ" * 100, gzip.compress(b"x" * 100), zboot(b"lzma", b"x"), packed[:-20], pe(b".text", packed), pe(b".linux", packed)[:-9]):
            with self.assertRaises((ki.Refused, struct.error)):
                ki.unpacked(bad)


    def test_the_loaded_images_vm_test(self):
        """test-large-vm.sh starts the machine that the kernel is for; again a stand-in for qemu says that every check passed."""
        with tempfile.TemporaryDirectory() as t:
            tmp, seen = pathlib.Path(t), {}
            (tmp / "bin").mkdir()
            for name in ("x86_64", "aarch64"):
                (tmp / f"bin/qemu-system-{name}").write_text(
                    '#!/bin/bash\nprintf "%s\\n" "${0##*/}" "$@" > "$SEEN"\nfor a; do [[ "$a" != file:* ]] || echo "VM-CHECKS: PASS (1)" > "${a#file:}"; done\n')
                (tmp / f"bin/qemu-system-{name}").chmod(0o755)
            for name, kernel, systemd in (("x86", b"MZ" * 40, 259), ("arm", IMAGE, 259), ("older", IMAGE, 252)):
                image = tmp / name
                image.mkdir()
                for f, data in (("golden.raw", b"disk"), ("vmlinuz", kernel), ("initrd.img", b"initrd"), ("vm-checks", b"true # x\n"), ("boot_cmdline", b"root=/dev/vda1\n"),
                                ("sources.json", b'{"packages": [{"name": "systemd", "version": "%d"}]}' % systemd)):
                    (image / f).write_bytes(data)
                subprocess.run([ROOT / "tests/test-large-vm.sh", image, "9"], check=True, capture_output=True, env={"PATH": f"{t}/bin:/usr/bin:/bin", "SEEN": f"{t}/seen"})
                seen[name] = (tmp / "seen").read_text().splitlines()
            self.assertEqual([seen[n][0] for n in ("x86", "arm", "older")], ["qemu-system-x86_64"] + ["qemu-system-aarch64"] * 2)
            unit = lambda text: base64.b64decode(re.search("vm-checks.service[=:]([A-Za-z0-9+/=]+)", text)[1]).decode()
            line = {n: a[a.index("-append") + 1] for n, a in seen.items()}
            self.assertIn("file:/dev/ttyS1", unit(next(a for a in seen["x86"] if a.startswith("type=11"))))
            self.assertIn("file:/dev/ttyAMA0", unit(line["arm"]))
            self.assertNotIn("-smbios", seen["arm"])
            for name in ("x86", "older"):
                self.assertNotIn("set_credential_binary", line[name])
            self.assertLess(len(line["arm"]), 1900)
            self.assertEqual(seen["arm"][seen["arm"].index("-initrd") + 1], str(tmp / "arm/initrd.img"))
            self.assertNotEqual(seen["older"][seen["older"].index("-initrd") + 1], str(tmp / "older/initrd.img"))

    def test_the_start_test(self):
        """Which machine it starts, and with what, by a stand-in for qemu that says every check passed."""
        with tempfile.TemporaryDirectory() as t:
            tmp = pathlib.Path(t)
            (tmp / "bin").mkdir()
            stand_in = '#!/bin/bash\nprintf "%s\\n" "${0##*/}" "$@" > "$SEEN"\nfor a; do [[ "$a" != file:* ]] || echo "BOOT-TEST: PASS" > "${a#file:}"; done\n'
            for name in ("x86_64", "aarch64"):
                (tmp / f"bin/qemu-system-{name}").write_text(stand_in)
                (tmp / f"bin/qemu-system-{name}").chmod(0o755)
            seen = {}
            both = SHARED / "boot_cmdline", SHARED / "arm64/boot_cmdline"
            for name, arch, systemd, cmdline in (("amd64", "amd64", 259, both[0]), ("arm64", "arm64", 259, both[1]),
                                                 ("rpm", "aarch64", 257, both[1]), ("older", "aarch64", 252, both[1]),
                                                 ("loaded", None, 259, both[0])):  # whose record names no package's type
                image = tmp / name
                image.mkdir()
                for f in ("golden.raw", "vmlinuz", "initrd.img"):
                    (image / f).write_text(f)
                (image / "boot_cmdline").write_bytes(cmdline.read_bytes())
                package = {"name": "systemd", "version": str(systemd)} | ({"architecture": arch} if arch else {})
                (image / "sources.json").write_text(json.dumps({"packages": [package]}))
                done = subprocess.run([ROOT / "tests/boot-test.sh", image, "9"], check=True, capture_output=True, text=True,
                                      env={"PATH": f"{t}/bin:/usr/bin:/bin", "COVE_VERSION": "1.2.3", "SEEN": f"{t}/seen"})
                self.assertRegex(done.stdout, r"^boot-test: the processor is (real, by KVM|emulated); at most 9 seconds\n")
                seen[name] = (tmp / "seen").read_text().splitlines()
            x86, arm = seen["amd64"], seen["arm64"]
            self.assertEqual((x86[:3], arm[:3]), (["qemu-system-x86_64", "-M", "q35"], ["qemu-system-aarch64", "-M", "virt,gic-version=max"]))
            self.assertIn("-smbios", x86)
            self.assertEqual(seen["loaded"][:3], x86[:3])
            self.assertNotIn("-smbios", arm)
            self.assertEqual((x86.count("-drive"), arm.count("-drive")), (1, 2))
            self.assertLess(len(arm[arm.index("-append") + 1]), 2048)
            # RPM's name for the type is another one. An older systemd gets its unit behind the initrd, not on the command line.
            rpm, older = seen["rpm"], seen["older"]
            self.assertEqual((rpm[0], older[0]), ("qemu-system-aarch64",) * 2)
            self.assertIn("set_credential_binary", rpm[rpm.index("-append") + 1])
            self.assertNotIn("set_credential_binary", older[older.index("-append") + 1])
            self.assertEqual((rpm[rpm.index("-initrd") + 1], older[older.index("-initrd") + 1] == str(tmp / "older/initrd.img")), (str(tmp / "rpm/initrd.img"), False))
            # The kernel's early lines are asked for, but not as a console, which would hide that hvc0 is missing.
            line = arm[arm.index("-append") + 1].split()
            self.assertEqual(line[0], "earlycon")
            self.assertNotIn("console=ttyAMA0", line)
            self.assertNotIn("earlycon", x86[x86.index("-append") + 1])
            # They are printed only where the test failed: no result, or a machine that didn't end by itself.
            for result, code, passed in (("PASS", 0, True), ("PASS", 124, False), ("", 0, False)):
                (tmp / "bin/qemu-system-aarch64").write_text(
                    '#!/bin/bash\nfor a; do [[ "$a" != file:* ]] || printf "[    1.5] early line\\r\\n%s\\n" '
                    f'"{result and "BOOT-TEST: " + result}" > "${{a#file:}}"; done; exit {code}\n')
                done = subprocess.run([ROOT / "tests/boot-test.sh", tmp / "arm64", "9"], capture_output=True, text=True,
                                      env={"PATH": f"{t}/bin:/usr/bin:/bin", "COVE_VERSION": "1.2.3"})
                self.assertEqual((done.returncode == 0, "early line" in done.stdout), (passed, not passed), done.stdout + done.stderr)
            words = dict(w.removeprefix("systemd.set_credential_binary=").split(":", 1) for w in arm[arm.index("-append") + 1].split() if "credential" in w)
            unit = base64.b64decode(words["systemd.extra-unit.boot-check.service"]).decode()
            self.assertIn("StandardOutput=file:/dev/ttyAMA0", unit)
            self.assertIn("/dev/vdb > /run/boot-check.sh; sh /run/boot-check.sh", unit)


if __name__ == "__main__":
    unittest.main()
