#!/usr/bin/env python3
"""file-times.py tree <tree> <moment> | disk <disk.raw> <moment> | list <disk.raw>: what a build made gets a time from its content, and not that of its day.

Else the same tools look like new files in every image, and a build in layers on top of it keeps them all again. <moment> is
the one that the image's packages are from, such as 20261226T100000Z: a file from before it came out of a package or an archive,
with its time, and keeps it. All others get MADE, and a file up to half a year more, by its checksum. So what is the same in two
images has the same time in both, and what changed has another one, also where its size is the same: rsync, git and others look at
nothing else. Later and not earlier: GTK's icon caches and npm's list of packages count only if they are not older than their folders.

tree: first, as the tree's root user. Some files hold or follow the time of another one:
      - Python's compiled files hold that of their source, which is written into them as it will be;
      - AppArmor's compiled profiles count only if no profile is younger, so they get the youngest one's time;
      - fontconfig's caches hold that of their folders, and of those that a link among the fonts leads to (Debian's poppler-data).
        These get their time here, and the caller runs fc-cache after it.
disk: last, when nothing else writes to the disk. Each file's four times become the one it was last changed.
list: changes nothing. A line for each file: its path, mode, size, time and the sha256 of its content, to compare two builds.

Whoever moves MADE or SPAN makes every file of every image look new once more.
"""
import datetime
import hashlib
import importlib.util
import mmap
import os
import pathlib
import stat
import struct
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

MADE = 1767225600  # 2026-01-01 00:00:00 UTC
SPAN = 182 * 86400
FONTS = ("usr/share/fonts", "usr/local/share/fonts")


def by_content(digest):
    """The time of a file that the build made, from its sha256."""
    return MADE + int.from_bytes(digest[:8], "big") % SPAN


def settled(path, moment):
    """The time that a file of the tree will have in the image."""
    when = os.stat(path, follow_symlinks=False)
    if when.st_mtime < moment:
        return int(when.st_mtime)
    if not stat.S_ISREG(when.st_mode):
        return MADE
    with open(path, "rb") as f:
        return by_content(hashlib.file_digest(f, "sha256").digest())


def source_of(folder, name):
    """Where the source of a compiled file is: beside it, or beside its folder __pycache__."""
    if os.path.basename(folder) == "__pycache__":
        return f"{os.path.dirname(folder)}/{name.split('.')[0]}.py"
    return f"{folder}/{name[:-1]}"


def compiled(path, source, moment):
    """Write into a compiled file which time its source will have. False if it stays as it is."""
    if os.path.islink(path) or not os.path.isfile(source):
        return False
    source = os.path.realpath(source)
    made = os.stat(source)
    with open(path, "rb") as f:
        head = f.read(16)
    # The four bytes after the first are zero where it goes by time and size, and not by the source's content.
    if made.st_mtime < moment or head[4:] != struct.pack("<III", 0, int(made.st_mtime), made.st_size):
        return False
    with open(path, "r+b") as f:
        f.seek(8)
        f.write(struct.pack("<I", settled(source, moment)))
    return True


def files(top):
    for folder, _, names in os.walk(top):
        for name in names:
            yield folder, name


def real(tree, path):
    """Where a path of the tree's system leads: a link's "/" is the tree's, and not that of this machine."""
    done, left, links = [], path.split("/")[::-1], 0
    while left:
        name = left.pop()
        if name == "..":
            done = done[:-1]
        elif name not in ("", "."):
            here = "/".join((tree, *done, name))
            if not os.path.islink(here):
                done.append(name)
            elif links == 40:
                return ""
            else:
                links, to = links + 1, os.readlink(here)
                done, left = [] if to.startswith("/") else done, left + to.split("/")[::-1]
    return "/".join((tree, *done))


def font_folders(tree):
    """Every folder that fontconfig reads, which follows links to folders elsewhere (poppler's, on Debian)."""
    found, left = set(), [real(tree, top) for top in FONTS]
    while left:
        folder = left.pop()
        if folder not in found and os.path.isdir(folder):
            found.add(folder)
            with os.scandir(folder) as entries:
                left += [real(tree, f"{folder[len(tree):]}/{e.name}") for e in entries if e.is_symlink() or e.is_dir()]
    return sorted(found)


def tree_step(tree, moment):
    python = sum(compiled(f"{folder}/{name}", source_of(folder, name), moment) for folder, name in files(tree) if name.endswith(".pyc"))
    profiles = [settled(f"{folder}/{name}", moment) for folder, name in files(f"{tree}/etc/apparmor.d")]
    caches = [f"{folder}/{name}" for folder, name in files(f"{tree}/var/cache/apparmor")]
    youngest = max(profiles, default=MADE)
    for cache in caches:
        os.utime(cache, (youngest, youngest))
    fonts = font_folders(tree)
    for folder in fonts:
        when = settled(folder, moment)  # In whole seconds, as the disk has it: the caches hold the rest too.
        os.utime(folder, (when, when))
    print(f"file-times: {python} compiled Python files, {len(caches)} compiled profiles, {len(fonts)} folders of fonts")


class Inodes:
    """The disk's own tables: debugfs prints a time as a text only, and would be slow at giving out every file."""

    def __init__(self, data, start):
        self.data, self.start, top = data, start, start + 1024
        self.block = 1024 << self.number("I", top + 24)
        self.per_group, self.size = self.number("I", top + 40), self.number("H", top + 88)
        self.wide = self.number("I", top + 96) & 0x80  # 64bit: each group's entry has a second half
        self.entry = self.number("H", top + 254) if self.wide else 32

    def number(self, kind, at):
        return struct.unpack_from("<" + kind, self.data, at)[0]

    def at(self, inode):
        group, place = divmod(inode - 1, self.per_group)
        entry = self.start + max(self.block, 2048) + group * self.entry
        table = self.number("I", entry + 8) | (self.number("I", entry + 40) << 32 if self.wide else 0)
        return self.start + table * self.block + place * self.size

    def changed(self, inode):
        return self.number("I", self.at(inode) + 16)

    def extents(self, at):
        """(first block in the file, blocks, first block on the disk) of each piece, in order."""
        magic, count, _, depth = struct.unpack_from("<4H", self.data, at)
        if magic != 0xF30A:
            sys.exit("file-times: a file on the disk is not stored in extents")
        for entry in range(at + 12, at + 12 + count * 12, 12):
            if depth:
                _, low, high = struct.unpack_from("<IIH", self.data, entry)
                yield from self.extents(self.start + (high << 32 | low) * self.block)
            else:
                first, length, high, low = struct.unpack_from("<IHHI", self.data, entry)
                if length <= 32768:  # More: room that was never written, which reads as zeros.
                    yield first, length, high << 32 | low

    def time(self, inode):
        """The time by its content for a file, and MADE for all else."""
        return by_content(self.digest(inode)) if stat.S_ISREG(self.number("H", self.at(inode))) and inode > 10 else MADE

    def digest(self, inode):
        """The sha256 of a file's content, or of where a link leads."""
        at = self.at(inode)
        size, done, digest = self.number("I", at + 4) | self.number("I", at + 108) << 32, 0, hashlib.sha256()
        if stat.S_ISLNK(self.number("H", at)) and size < 60:  # It stands where a file has its extents.
            return hashlib.sha256(self.data[at + 40:at + 40 + size]).digest()

        def zeros(until):
            for begin in range(done, until, 1 << 20):
                digest.update(bytes(min(1 << 20, until - begin)))

        for first, length, place in self.extents(at + 40) if size else ():
            begin, end = first * self.block, min((first + length) * self.block, size)
            if begin >= size:
                break
            zeros(begin)
            with memoryview(self.data) as whole, whole[self.start + place * self.block:][:end - begin] as piece:
                digest.update(piece)
            done = end
        zeros(size)
        return digest.digest()


def open_disk(path):
    spec = importlib.util.spec_from_file_location("image_check", pathlib.Path(__file__).resolve().parent / "image-check.py")
    image_check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(image_check)
    return image_check.Disk(path)


def list_step(path):
    disk = open_disk(path)
    with open(path, "rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        table = Inodes(data, disk.start)

        def line(entry):
            name, inode, mode = entry
            content = table.digest(inode).hex() if stat.S_ISREG(mode) or stat.S_ISLNK(mode) else "-"
            return f"{name.encode(errors='surrogateescape')!r}\t{mode:o}\t{table.number('I', table.at(inode) + 4)}\t{table.changed(inode)}\t{content}"

        with ThreadPoolExecutor(os.cpu_count()) as pool:
            print("\n".join(pool.map(line, sorted(disk.walk()))))


def disk_step(path, moment):
    disk = open_disk(path)
    # 2, 7 and 8 have no name in a folder: the top, the room to grow, and the journal.
    inodes = sorted({2, 7, 8} | {inode for _, inode, _ in disk.walk()})
    with open(path, "rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        table = Inodes(data, disk.start)
        times = {inode: table.changed(inode) for inode in inodes}
        made = [inode for inode, when in times.items() if when >= moment]
        with ThreadPoolExecutor(os.cpu_count()) as pool:
            times |= zip(made, pool.map(table.time, made))
    script = "".join(f"set_inode_field <{inode}> {field} @{when}\n" for inode, when in times.items() for field in ("mtime", "atime", "ctime", "crtime"))
    # debugfs writes the time of this call into the file system's head.
    done = subprocess.run(["debugfs", "-w", "-f", "-", disk.fs], input=script.encode(), capture_output=True, check=True,
                          env=os.environ | {"E2FSPROGS_FAKE_TIME": str(MADE)})
    said = [line for line in done.stderr.decode(errors="replace").splitlines() if line and not line.startswith("debugfs ")]
    with open(path, "rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        table = Inodes(data, disk.start)
        wrong = [inode for inode, when in times.items() if table.changed(inode) != when]
    if said or wrong:
        sys.exit(f"file-times: {len(wrong)} files have another time than they should: {said[:5]}")
    print(f"file-times: {len(times)} files, {len(made)} of them made by the build")


def main():
    if len(sys.argv) == 3 and sys.argv[1] == "list":
        return list_step(os.path.realpath(sys.argv[2]))
    if len(sys.argv) != 4 or sys.argv[1] not in ("tree", "disk"):
        sys.exit(__doc__)
    moment = datetime.datetime.strptime(sys.argv[3], "%Y%m%dT%H%M%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
    {"tree": tree_step, "disk": disk_step}[sys.argv[1]](os.path.realpath(sys.argv[2]), moment)


if __name__ == "__main__":
    main()
