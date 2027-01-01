#!/usr/bin/env python3
"""file-times.py tree <tree> <moment> | disk <disk.raw> <moment>: what a build made gets one fixed time, and not that of its day.

Else the same tools look like new files in every image, and a build in layers on top of it keeps them all again. <moment> is
the one that the image's packages are from, such as 20261226T100000Z: a file from before it came out of a package or an archive,
with its time, and keeps it. All others get MADE. So what is the same in two images has the same time in both.

tree: first, as the tree's root user. Some files hold or follow the time of another one:
      - Python's compiled files hold that of their source, which is written into them as it will be;
      - AppArmor's compiled profiles count only if no profile is younger, so they get the youngest one's time;
      - fontconfig's caches hold that of their folders. These get their time here, and the caller runs fc-cache after it.
disk: last, when nothing else writes to the disk. Each file's four times become the one it was last changed.

Whoever moves MADE makes every file of every image look new once more.
"""
import datetime
import importlib.util
import mmap
import os
import pathlib
import stat
import struct
import subprocess
import sys

MADE = 1767225600  # 2026-01-01 00:00:00 UTC
FONTS = ("usr/share/fonts", "usr/local/share/fonts")


def settled(when, moment):
    """The time that a file changed at `when` has in the image."""
    return int(when) if when < moment else MADE


def source_of(folder, name):
    """Where the source of a compiled file is: beside it, or beside its folder __pycache__."""
    if os.path.basename(folder) == "__pycache__":
        return f"{os.path.dirname(folder)}/{name.split('.')[0]}.py"
    return f"{folder}/{name[:-1]}"


def compiled(path, source, moment):
    """Write into a compiled file which time its source will have. False if it stays as it is."""
    if os.path.islink(path) or not os.path.isfile(source):
        return False
    made = os.stat(source)
    with open(path, "rb") as f:
        head = f.read(16)
    # The four bytes after the first are zero where it goes by time and size, and not by the source's content.
    if made.st_mtime < moment or head[4:] != struct.pack("<III", 0, int(made.st_mtime), made.st_size):
        return False
    with open(path, "r+b") as f:
        f.seek(8)
        f.write(struct.pack("<I", MADE))
    return True


def files(top):
    for folder, _, names in os.walk(top):
        for name in names:
            yield folder, name


def tree_step(tree, moment):
    python = sum(compiled(f"{folder}/{name}", source_of(folder, name), moment) for folder, name in files(tree) if name.endswith(".pyc"))
    profiles = [settled(os.lstat(f"{folder}/{name}").st_mtime, moment) for folder, name in files(f"{tree}/etc/apparmor.d")]
    caches = [f"{folder}/{name}" for folder, name in files(f"{tree}/var/cache/apparmor")]
    for cache in caches:
        os.utime(cache, (max(profiles), max(profiles)))
    fonts = [folder for top in FONTS for folder, _, _ in os.walk(f"{tree}/{top}") if os.stat(folder).st_mtime >= moment]
    for folder in fonts:
        os.utime(folder, (MADE, MADE))
    print(f"file-times: {python} compiled Python files, {len(caches)} compiled profiles, {len(fonts)} folders of fonts")


def changed(disk, inodes):
    """{inode: when it was last changed}, from the disk's own tables: debugfs prints such a time as a text only."""
    with open(disk.path, "rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
        top = disk.start + 1024
        block = 1024 << struct.unpack_from("<I", data, top + 24)[0]
        per_group, size = struct.unpack_from("<I", data, top + 40)[0], struct.unpack_from("<H", data, top + 88)[0]
        wide = struct.unpack_from("<I", data, top + 96)[0] & 0x80  # 64bit: each group's entry has a second half
        entry = struct.unpack_from("<H", data, top + 254)[0] if wide else 32
        groups = disk.start + max(block, 2048)
        found = {}
        for inode in inodes:
            group, place = divmod(inode - 1, per_group)
            at = groups + group * entry
            table = struct.unpack_from("<I", data, at + 8)[0] | (struct.unpack_from("<I", data, at + 40)[0] << 32 if wide else 0)
            found[inode] = struct.unpack_from("<I", data, disk.start + table * block + place * size + 16)[0]
    return found


def disk_step(path, moment):
    spec = importlib.util.spec_from_file_location("image_check", pathlib.Path(__file__).resolve().parent / "image-check.py")
    image_check = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(image_check)
    disk = image_check.Disk(path)
    # 2, 7 and 8 have no name in a folder: the top, the room to grow, and the journal.
    times = changed(disk, {2, 7, 8} | {inode for _, inode, _ in disk.walk()})
    script = "".join(f"set_inode_field <{inode}> {field} @{settled(when, moment)}\n"
                     for inode, when in sorted(times.items()) for field in ("mtime", "atime", "ctime", "crtime"))
    # debugfs writes the time of this call into the file system's head.
    done = subprocess.run(["debugfs", "-w", "-f", "-", disk.fs], input=script.encode(), capture_output=True, check=True,
                          env=os.environ | {"E2FSPROGS_FAKE_TIME": str(MADE)})
    said = [line for line in done.stderr.decode(errors="replace").splitlines() if line and not line.startswith("debugfs ")]
    late = [inode for inode, when in changed(disk, times).items() if when != settled(times[inode], moment)]
    if said or late:
        sys.exit(f"file-times: {len(late)} files have another time than they should: {said[:5]}")
    print(f"file-times: {len(times)} files, {sum(when >= moment for when in times.values())} of them made by the build")


def main():
    if len(sys.argv) != 4 or sys.argv[1] not in ("tree", "disk"):
        sys.exit(__doc__)
    moment = datetime.datetime.strptime(sys.argv[3], "%Y%m%dT%H%M%SZ").replace(tzinfo=datetime.timezone.utc).timestamp()
    {"tree": tree_step, "disk": disk_step}[sys.argv[1]](os.path.realpath(sys.argv[2]), moment)


if __name__ == "__main__":
    main()
