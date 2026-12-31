#!/usr/bin/env python3
"""arm64 has its own files, x86-64 keeps what it had, and the kernel for a Mac is the plain one."""
import base64
import gzip
import importlib.util
import pathlib
import re
import struct
import subprocess
import tempfile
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

    def test_the_plain_kernel(self):
        packed = zboot(b"zstd", zstd.compress(IMAGE) + struct.pack("<I", len(IMAGE)))
        for good in (IMAGE, gzip.compress(IMAGE), packed, zboot(b"gzip", gzip.compress(IMAGE)), pe(b".linux", packed), pe(b".linux", IMAGE)):
            self.assertEqual(ki.unpacked(good), IMAGE)
        for bad in (b"", b"MZ" * 100, gzip.compress(b"x" * 100), zboot(b"lzma", b"x"), packed[:-20], pe(b".text", packed), pe(b".linux", packed)[:-9]):
            with self.assertRaises((ki.Refused, struct.error)):
                ki.unpacked(bad)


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
            for arch, cmdline in (("amd64", SHARED / "boot_cmdline"), ("arm64", SHARED / "arm64/boot_cmdline")):
                image = tmp / arch
                image.mkdir()
                for f in ("golden.raw", "vmlinuz", "initrd.img"):
                    (image / f).write_text(f)
                (image / "boot_cmdline").write_bytes(cmdline.read_bytes())
                (image / "sources.json").write_text(f'{{"packages": [{{"name": "systemd", "version": "259", "architecture": "{arch}"}}]}}')
                done = subprocess.run([ROOT / "tests/boot-test.sh", image, "9"], check=True, capture_output=True, text=True,
                                      env={"PATH": f"{t}/bin:/usr/bin:/bin", "COVE_VERSION": "1.2.3", "SEEN": f"{t}/seen"})
                self.assertRegex(done.stdout, r"^boot-test: the processor is (real, by KVM|emulated); at most 9 seconds\n")
                seen[arch] = (tmp / "seen").read_text().splitlines()
            x86, arm = seen["amd64"], seen["arm64"]
            self.assertEqual((x86[:3], arm[:3]), (["qemu-system-x86_64", "-M", "q35"], ["qemu-system-aarch64", "-M", "virt,gic-version=max"]))
            self.assertIn("-smbios", x86)
            self.assertNotIn("-smbios", arm)
            self.assertEqual((x86.count("-drive"), arm.count("-drive")), (1, 2))
            self.assertLess(len(arm[arm.index("-append") + 1]), 2048)
            words = dict(w.removeprefix("systemd.set_credential_binary=").split(":", 1) for w in arm[arm.index("-append") + 1].split() if "credential" in w)
            unit = base64.b64decode(words["systemd.extra-unit.boot-check.service"]).decode()
            self.assertIn("StandardOutput=file:/dev/ttyAMA0", unit)
            self.assertIn("/dev/vdb > /run/boot-check.sh; sh /run/boot-check.sh", unit)


if __name__ == "__main__":
    unittest.main()
