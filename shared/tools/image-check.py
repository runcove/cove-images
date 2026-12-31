#!/usr/bin/env python3
"""image-check.py: refuse a finished disk that would let somebody in, or that carries a key.

Usage: image-check.py --recipe <the image's folder here> --expect <folder> [--notices <folder> [--licences <licences.tsv>] [--libraries <file>]]
                      [--lists <folder> --snapshot-host <host> --kernel-package <name>] [--build-host <name>] <disk.raw>

build.sh runs it on the disk mkosi wrote, before the disk gets its golden name. It reads the
ext4 file system itself (debugfs, no mount, no root), so it sees what ships, whatever put it
there. The image is refused when it holds:
  - an authorized_keys or authorized_keys2 file, in any case, or anything in a .ssh folder.
    cove keeps the keys an image came with, so one would open every VM made from it;
  - an SSH host key: every VM must make its own;
  - an account besides root that can log in, or a second one with uid 0. `sync` passes,
    whose shell is /bin/sync;
  - a password: root and every other account must be locked;
  - a log with something in it: it would tell about the machine the image was built on;
  - the name of that machine (--build-host, or else this one's) up to its first dot, in any file,
    binary ones too, or in a block that no file uses. Only the path is printed. A name under 8
    letters could be a word of public software, so it is an error: build in a container with a
    name of its own;
  - a file, or a folder without the sticky bit, that everybody may write to.
It is also refused:
  - when /etc/hosts has no 127.0.1.1 line, where cove-agent writes the VM's name;
  - when it holds a kernel module of ZFS (zfs or spl), which the recipe deletes;
  - when mkosi put SSH units of its own into it;
  - when AppArmor's compiled profiles are missing, or are not for the kernel of apparmor-features;
  - in an image with SELinux: when it isn't enforcing, or a file has no label;
  - when a file or link of --expect (gen-inputs.py: the emergency console, sshd, the version, the
    read-ahead rule) is missing or different;
  - with --lists, when its kernel is not the newest one of the archive's package lists; for an image of RPM
    packages, when its packages are not exactly those of that packages.lock.
With --notices the disk must also hold the notices of that folder, byte for byte, each licence text
of the pins, a copyright file for every package, the source offer and the package list,
and no .ssh for root.
The seal (seal-authorized-keys.sh) has checks of its own.

Exit 0: clean. 1: refused, a line per reason. 2: the disk could not be read, so nothing is
known about it.
"""
import argparse
import hashlib
import importlib.util
import json
import mmap
import os
import pathlib
import re
import subprocess
import sys

spec = importlib.util.spec_from_file_location("rpmdb", pathlib.Path(__file__).resolve().parent.parent / "rpm/rpmdb.py")
rpmdb = importlib.util.module_from_spec(spec)
sys.dont_write_bytecode = True
spec.loader.exec_module(rpmdb)

NO_LOGIN = {"/usr/sbin/nologin", "/sbin/nologin", "/usr/bin/nologin", "/bin/false", "/usr/bin/false"}
ZFS = re.compile(r"(.*zfs.*|spl)\.ko(\.[a-z0-9]+)?")
# Accounts of the system whose "shell" does one thing and ends. The last two are Fedora's.
NO_SHELL = {("sync", "/bin/sync"), ("shutdown", "/sbin/shutdown"), ("halt", "/sbin/halt")}
HOST_KEY = re.compile(r"ssh_host_.*key(\.pub)?")
LINE = re.compile(rb"/(\d+)/(\d{6})/(\d+)/(\d+)/(.*)/(\d*)/")


class Unreadable(Exception):
    pass


def tool(*argv, stdin=None):
    try:
        done = subprocess.run(argv, input=stdin, capture_output=True, check=False)
    except OSError as e:
        raise Unreadable(f"{argv[0]}: {e}") from e
    if done.returncode:
        raise Unreadable(f"{argv[0]}: {done.stderr.decode(errors='replace').strip()[-300:]}")
    return done.stdout


class Disk:
    def __init__(self, path):
        parts = json.loads(tool("sfdisk", "-J", path))["partitiontable"]["partitions"]
        if len(parts) != 1:
            raise Unreadable(f"{path} has {len(parts)} partitions, and one is expected")
        self.path, self.start = path, parts[0]["start"] * 512
        self.fs = f"{path}?offset={self.start}"
        self.sizes = {}  # by inode, of everything folders() has listed

    def folders(self, inodes):
        """{inode: [(inode, mode, name)]} for each folder. By inode, so no name is in a command."""
        script = "".join(f"ls -p <{i}>\n" for i in inodes).encode()
        found, current = {}, None
        for line in tool("debugfs", "-f", "-", self.fs, stdin=script).split(b"\n"):
            asked = re.fullmatch(rb"debugfs: +ls -p <(\d+)>", line)
            entry = LINE.fullmatch(line)
            if asked:
                current = found.setdefault(int(asked[1]), [])
            elif entry and current is not None:
                if int(entry[1]):
                    current.append((int(entry[1]), int(entry[2], 8), entry[5].decode(errors="surrogateescape")))
                    self.sizes[int(entry[1])] = int(entry[6] or 0)
            elif line.strip():
                raise Unreadable(f"a folder entry debugfs printed is not understood: {line[:200]!r}")
        for i in inodes:
            if not {".", ".."} <= {name for _, _, name in found.get(i, [])}:
                raise Unreadable(f"the folder with inode {i} could not be listed")
        return found

    def walk(self):
        """Yield (path, inode, mode) for everything on the disk."""
        level, seen = {2: ""}, {2}
        while level:
            below = {}
            for folder, entries in self.folders(list(level)).items():
                for inode, mode, name in entries:
                    if name in (".", ".."):
                        continue
                    path = f"{level[folder]}/{name}"
                    yield path, inode, mode
                    if mode & 0o170000 == 0o040000 and inode not in seen:
                        seen.add(inode)
                        below[inode] = path
            level = below

    def holding(self, word):
        """Where the bytes of word are on the disk: paths, or None for a block that no file uses."""
        size = int(re.search(rb"^Block size: +(\d+)$", tool("debugfs", "-R", "stats -h", self.fs), re.M)[1])
        blocks = set()
        with open(self.path, "rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as disk:
            at = disk.find(word)
            while at >= 0:
                blocks.add((at - self.start) // size)
                at = disk.find(word, at + 1)
        places = set()
        for block in sorted(blocks):
            inode = re.search(rb"^\d+\t(\d+)$", tool("debugfs", "-R", f"icheck {block}", self.fs), re.M) if block >= 0 else None
            names = re.findall(rb"^\d+\t(.+)$", tool("debugfs", "-R", f"ncheck {inode[1].decode()}", self.fs), re.M) if inode else []
            places |= {n.decode(errors="replace") for n in names if n != b"Pathname"} or {None}
        return places

    def raw(self, inode):
        return tool("debugfs", "-R", f"cat <{inode}>", self.fs)

    def read(self, inode):
        return self.raw(inode).decode(errors="replace")


def check_expected(disk, expect, held):
    """Each file of the folder is on the disk byte for byte, each link with the same target."""
    wanted = [p for p in expect.rglob("*") if p.is_symlink() or p.is_file()]
    if not wanted:
        raise Unreadable(f"{expect} holds nothing to compare with; see expect.sh")
    wrong = []
    for path in sorted(wanted):
        name = f"/{path.relative_to(expect)}"
        inode, mode = held.get(name, (0, 0))
        if path.is_symlink():
            target = re.search(r'^Fast link dest: "(.*)"$', tool("debugfs", "-R", f"stat <{inode}>", disk.fs).decode(), re.M) if mode & 0o170000 == 0o120000 else None
            if not target or target[1] != str(path.readlink()):
                wrong.append(f"{name} is not a link to {path.readlink()}")
        elif mode & 0o170000 != 0o100000 or disk.raw(inode) != path.read_bytes():
            wrong.append(f"{name} is not the file the recipe gives")
    return wrong


def check_kernel(status, lists, snapshot, host, package):
    """The kernel package is the newest one in the archive's lists of that moment."""
    seen = []
    for file in sorted(lists.glob(f"{host}_*_{snapshot}_*_Packages")):
        seen += re.findall(rf"^Package: {package}\n(?:.+\n)*?Version: (\S+)$", file.read_text(), re.M)
    have = re.search(rf"^Package: {package}\n(?:.+\n)*?Version: (\S+)$", status, re.M)
    if not seen or not have:
        raise Unreadable(f"{package} is not in the lists of {snapshot}, or not installed")
    newer = [v for v in seen if subprocess.run(["dpkg", "--compare-versions", v, "gt", have[1]], check=False).returncode == 0]
    return [f"the kernel is {have[1]}, and the archive has {v}" for v in sorted(set(newer))]


def check_lock(installed, lock):
    """The installed packages are exactly those of packages.lock."""
    have, want = {rpmdb.file_name(p) for p in installed}, set(rpmdb.lock(lock))
    return [f"the package {n} is not in packages.lock" for n in sorted(have - want)] + [f"the package {n} is not installed" for n in sorted(want - have)]


def check_labels(disk, inodes, config):
    """Every file has an SELinux label, and SELinux is on. inodes: {inode: path}."""
    wrong = [] if re.search(r"^SELINUX=enforcing$", config, re.M) else ["SELinux is not enforcing"]
    script = "".join(f"ea_get <{i}> security.selinux\n" for i in inodes).encode()
    asked, labels = None, {}
    for line in tool("debugfs", "-f", "-", disk.fs, stdin=script).split(b"\n"):
        if question := re.fullmatch(rb"debugfs: +ea_get <(\d+)> security.selinux", line):
            asked = int(question[1])
        elif label := re.match(rb'security\.selinux \(\d+\) = "?(\w+:\w+:\w+:s0)', line):
            labels[asked] = label[1]
    left = sorted(path for inode, path in inodes.items() if labels.get(inode, b"unlabeled_t").find(b"unlabeled_t") >= 0)
    if left:
        wrong.append(f"{len(left)} files have no SELinux label, such as {', '.join(left[:5])}")
    return wrong


def check_rpm_licences(installed, held):
    """Each package names its licence, and each licence text of a package is there."""
    wrong = [f"the package {p['name']} names no licence" for p in installed if not p["licence"]]
    for p in installed:
        for path, mode, _, flags in p["files"]:
            if flags & rpmdb.LICENCE_FILE and mode & 0o170000 == 0o100000 and path not in held:
                wrong.append(f"{path} of the package {p['name']} is missing")
    return wrong


def check_licences(disk, licences, files, libraries=None):
    """The tools' licence texts are the pinned ones, and each installed package has its copyright file."""
    wrong = []
    for line in licences.read_text().splitlines():
        name, file, sha, _ = line.split("\t")
        path = f"/usr/share/doc/cove-tools/{name.rpartition('/')[2]}/{file}"
        if path not in files or hashlib.sha256(disk.raw(files[path])).hexdigest() != sha:
            wrong.append(f"{path} is not the pinned licence text")
    path = "/usr/share/doc/cove-tools/libraries.txt.xz"
    if path not in files or disk.raw(files[path]) != (libraries or licences.parent / "libraries.txt.xz").read_bytes():
        wrong.append(f"{path} is not the pinned file")
    if "/var/lib/dpkg/status" not in files:
        return wrong
    status = disk.read(files["/var/lib/dpkg/status"])
    for stanza in status.split("\n\n"):
        if name := re.search(r"^Package: (\S+)$", stanza, re.M):
            # A package may share the folder of another one it is built with, by a link.
            if "\nStatus: install ok installed" in stanza and not {f"/usr/share/doc/{name[1]}/copyright", f"/usr/share/doc/{name[1]}"} & set(files):
                wrong.append(f"the package {name[1]} has no copyright file")
    return wrong


def check_notices(disk, notices, files):
    doc, wrong = "/usr/share/doc/cove-box/", []
    for name in ("NOTICE", "LICENSE", "THIRD-PARTY-NOTICES"):
        if doc + name not in files or disk.raw(files[doc + name]) != (notices / name).read_bytes():
            wrong.append(f"{doc}{name} is not the given file")
    wrong += [f"{doc}{n} is missing or empty" for n in ("SOURCES", "packages.tsv") if doc + n not in files or not disk.raw(files[doc + n])]
    return wrong


def check_build_host(disk, name):
    name = name.partition(".")[0]  # programs often write only this part, and the full name holds it too
    if len(name) < 8 or name.startswith("localhost"):
        raise Unreadable("the build machine's name is too short or too common to search for")
    return [f"{place!r} names the machine it was built on" if place else "a block that no file uses names the machine it was built on"
            for place in sorted(disk.holding(name.encode()), key=str)]


def open_to_all(mode):
    """May everybody write to this file, or to this folder without the sticky bit?"""
    return bool(mode & 0o002 and (mode & 0o170000 == 0o100000 or mode & 0o171000 == 0o040000))


def logins(passwd, shadow):
    """What is wrong with the accounts, given the lines of the two files: nobody but root may log in, and nobody by a password."""
    hashes, wrong = {}, []
    for line in filter(None, shadow):
        user, _, rest = line.partition(":")
        hashes.setdefault(user, []).append(rest.partition(":")[0])
    for line in filter(None, passwd):
        field = line.split(":")
        if len(field) != 7:
            wrong.append("a line of /etc/passwd does not have seven fields")
            continue
        user, password, uid, shell = field[0], field[1], field[2], field[6]
        if password != "x" or not all(h[:1] in ("!", "*") for h in hashes.get(user, [""])):
            wrong.append(f"the account {user!r} is not locked")
        if user != "root" and not uid.strip("0"):
            wrong.append(f"the account {user!r} has root's uid")
        if user != "root" and shell not in NO_LOGIN and (user, shell) not in NO_SHELL:
            wrong.append(f"the account {user!r} can log in (shell {shell or 'not set, so /bin/sh'})")
    return wrong


def check(disk, recipe, expect, notices=None, licences=None, lists=None, archive=(), libraries=None):
    wrong, accounts, files, held, compiled, inodes, database = [], {}, {}, {}, [], {}, None
    paths, rpm = set(), not (recipe / "apparmor-features").exists()
    for path, inode, mode in disk.walk():
        folder, _, name = path.rpartition("/")
        if rpm:
            paths.add(path)
            if path != "/lost+found":
                inodes.setdefault(inode, path)
            database = inode if path in rpmdb.PATHS else database
        if path.startswith("/etc/") or path == "/var/lib/dpkg/status":
            held[path] = (inode, mode)
        if path.startswith("/var/cache/apparmor/") and mode & 0o170000 == 0o100000:
            compiled.append((name, inode))
        if path in ("/etc/passwd", "/etc/shadow") and mode & 0o170000 == 0o100000:
            accounts[name] = disk.read(inode).splitlines()
        if notices and (path == "/var/lib/dpkg/status" or folder.startswith("/usr/share/doc")) and mode & 0o170000 == 0o100000:
            files[path] = inode
        if notices and folder.startswith("/usr/share/doc") and mode & 0o170000 == 0o120000:
            files[path] = inode
        if notices and path == "/root/.ssh":
            wrong.append("'/root/.ssh' is there")
        if path.startswith("/var/log/") and mode & 0o170000 == 0o100000 and disk.raw(inode):
            wrong.append(f"{path!r} is a log with something in it")
        if open_to_all(mode):
            wrong.append(f"{path!r} can be written by everybody")
        if name.lower() in ("authorized_keys", "authorized_keys2"):
            wrong.append(f"{path!r} is an authorized-keys file")
        elif folder.endswith("/.ssh"):
            wrong.append(f"{path!r} is in a .ssh folder")
        elif HOST_KEY.fullmatch(name.lower()):
            wrong.append(f"{path!r} is an SSH host key")
        elif ZFS.fullmatch(name):
            wrong.append(f"{path!r} is a kernel module of ZFS")
        elif name == "80-mkosi-ssh.preset":
            wrong.append(f"{path!r} comes with SSH units of mkosi's own")
    if len(accounts) != 2 or not any(line.startswith("root:") for line in accounts["passwd"]):
        raise Unreadable("/etc/passwd or /etc/shadow is missing, or has no root")

    wrong += check_expected(disk, expect, held)
    if "/etc/hosts" not in held or not re.search(r"^127\.0\.1\.1\s", disk.read(held["/etc/hosts"][0]), re.M):
        wrong.append("/etc/hosts has no 127.0.1.1 line for the VM's name")
    if rpm:
        if database is None:
            raise Unreadable(f"there is no {' or '.join(rpmdb.PATHS)}")
        installed = rpmdb.packages(disk.raw(database))
        wrong += check_labels(disk, inodes, disk.read(held["/etc/selinux/config"][0])) + check_rpm_licences(installed, paths)
    features = [disk.raw(inode) for name, inode in compiled if name == ".features"]
    if not rpm and (features != [(recipe / "apparmor-features").read_bytes()] or len(compiled) < 2):
        wrong.append("/var/cache/apparmor does not hold the profiles compiled for apparmor-features")
    if lists and rpm:
        wrong += check_lock(installed, lists)
    elif lists:
        wrong += check_kernel(disk.read(held["/var/lib/dpkg/status"][0]), lists, *archive)

    if notices:
        wrong += check_notices(disk, notices, files) + check_licences(disk, licences, files, libraries)

    return wrong + logins(accounts["passwd"], accounts["shadow"])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--recipe", type=pathlib.Path, required=True)
    ap.add_argument("--notices", type=pathlib.Path)
    ap.add_argument("--licences", type=pathlib.Path, default=pathlib.Path(__file__).resolve().parent.parent / "slim/pins/licences.tsv")
    ap.add_argument("--libraries", type=pathlib.Path, help="libraries.txt.xz, where it isn't the one beside licences.tsv")
    ap.add_argument("--expect", type=pathlib.Path, required=True)
    ap.add_argument("--lists", type=pathlib.Path)
    ap.add_argument("--snapshot", default="*")
    ap.add_argument("--snapshot-host")
    ap.add_argument("--kernel-package")
    ap.add_argument("--build-host", default=os.uname().nodename)
    ap.add_argument("disk")
    args = ap.parse_args()
    if args.lists and args.lists.is_dir() and not (args.snapshot_host and args.kernel_package):
        ap.error("--lists needs --snapshot-host and --kernel-package")
    try:
        disk = Disk(args.disk)
        wrong = check(disk, args.recipe, args.expect, args.notices, args.licences, args.lists,
                      (args.snapshot, args.snapshot_host, args.kernel_package), args.libraries) + check_build_host(disk, args.build_host)
    except (Unreadable, OSError, ValueError, KeyError) as e:
        print(f"image-check: ERROR: {e}", file=sys.stderr)
        return 2
    for reason in wrong:
        print(f"image-check: REFUSED: {reason}", file=sys.stderr)
    if not wrong:
        print("image-check: ok, no key, no password, no login besides root")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
