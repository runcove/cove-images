#!/usr/bin/env python3
"""Two mistakes that a Fedora machine doesn't show, looked for in every script that runs in an image or its VM.

Debian and Ubuntu have the programs for root in /usr/sbin only, Fedora has them in /usr/bin too: after a PATH without sbin they are not
found there. And SELinux, on Fedora and Rocky, lets the ssh-keygen that a service starts write to .ssh, but not to /run or /tmp."""
import pathlib
import re
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
ADMIN = ("runuser|chroot|useradd|userdel|usermod|groupadd|groupdel|adduser|addgroup|chpasswd|sysctl|sshd|visudo|ldconfig|service|nft|iptables|modprobe|lsmod|"
         "swapon|swapoff|mkfs|blkid|losetup|dpkg-reconfigure|update-initramfs|dracut|restorecon|setenforce|getenforce|ip|ss")
# env -i ... PATH=<no sbin> ..., then the next program: what env itself starts, or timeout, setsid or nice before it.
BARE = re.compile(rf"\benv -i\b(?:(?!\bPATH=).)*\bPATH=(?![^\s\"']*sbin)\S+(?:\s+\w+=(?:\"[^\"]*\"|\S)*)*\s+(?:(?:timeout|setsid|nice)\s+(?:-\S+\s+)*(?:\d\w*\s+)?)*({ADMIN})\s")
KEY = re.compile(r"\bssh-keygen\b[^;|&]*\s-f\s+([^\s;]+)")


def scripts():
    """What runs in the image while it is built, and what runs in its VM."""
    for folder in ("shared", "tests/large-vm"):
        yield from (p for p in (ROOT / folder).rglob("*") if p.is_file() and not p.is_symlink() and "__pycache__" not in p.parts)
    yield ROOT / "tests/boot-test.sh"


def lines(path):
    """The lines, each with those that a backslash joins to it, without remarks."""
    text = path.read_text(errors="replace").replace("\\\n", " ")
    return [line for line in text.splitlines() if not line.lstrip().startswith("#")]


class BothFamilies(unittest.TestCase):
    def test_programs_for_root_are_found(self):
        found = [f"{p.relative_to(ROOT)}: {line.strip()[:160]}" for p in scripts() for line in lines(p) if BARE.search(line)]
        self.assertEqual(found, [], "after a PATH without /usr/sbin")

    def test_a_key_in_the_vm_goes_where_selinux_allows_it(self):
        for path in (ROOT / "tests/boot-test.sh", *(ROOT / "tests/large-vm").iterdir()):
            text = path.read_text()
            for name in KEY.findall(text):
                place = re.search(rf"^{name[1:]}=(\S+?);?\s", text, re.M)[1] if name.startswith("$") else name
                self.assertRegex(place, r"^/root/\.ssh/", path.name)

    def test_the_rule_itself(self):
        for bad in ('env -i HOME="$(getent passwd "$user" | cut -d: -f6)" PATH=/usr/local/bin:/usr/bin:/bin timeout 60 runuser -u "$user" -- x',
                    "env -i PATH=/usr/bin:/bin useradd x", "env -i PATH=/usr/bin A=1 B=\"2 3\" nice -n 5 chroot /x y"):
            self.assertRegex(bad, BARE)
        for good in ('timeout 60 runuser -u "$user" -- env -i HOME=/x PATH=/usr/bin:/bin "$name" --help', "env -i PATH=/usr/sbin:/usr/bin runuser -u x",
                     "env -i PATH=/usr/bin:/bin bash -c x"):
            self.assertNotRegex(good, BARE)


if __name__ == "__main__":
    unittest.main()
