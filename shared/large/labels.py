#!/usr/bin/env python3
"""labels.py <disk.raw> <tree> | --none <disk.raw>: give every file on the disk its SELinux label, by the image's own policy, and read all of them back.

For a system that has SELinux. seal.sh runs it last, as root of a user namespace: such a root can't write a label into a
file system that is mounted, so debugfs writes them into the finished disk. The tree is where the disk was made from; its own
matchpathcon says each label.

--none is for a system without SELinux: it takes away the labels that a build machine with SELinux left on the disk. In the tree nobody can,
because that machine's kernel shows its own label for every file and refuses to remove it.
"""
import collections
import importlib.util
import os
import pathlib
import re
import stat
import subprocess
import sys
import tempfile

spec = importlib.util.spec_from_file_location("image_check", pathlib.Path(__file__).resolve().parent.parent / "tools/image-check.py")
image_check = importlib.util.module_from_spec(spec)
spec.loader.exec_module(image_check)
KINDS = {stat.S_IFREG: "file", stat.S_IFDIR: "dir", stat.S_IFLNK: "lnk_file", stat.S_IFIFO: "pipe", stat.S_IFSOCK: "sock_file",
         stat.S_IFCHR: "chr_file", stat.S_IFBLK: "blk_file"}


def wanted(tree, paths):
    """{path: label} for paths of one kind each: {kind: [path]}."""
    found = {}
    for kind, names in paths.items():
        for i in range(0, len(names), 2000):
            part = names[i:i + 2000]
            out = subprocess.run(["chroot", tree, "/usr/sbin/matchpathcon", "-n", "-m", kind, *part], check=True, capture_output=True,
                                 env={"PATH": "/usr/sbin:/usr/bin", "LC_ALL": "C"}).stdout.decode().splitlines()
            if len(out) != len(part):
                sys.exit(f"labels: {len(out)} answers for {len(part)} files")
            found.update(zip(part, out))
    return found


def write(fs, labels):
    """labels: {inode: label}. Each value comes from a file, with the zero byte at its end that the kernel writes too."""
    with tempfile.TemporaryDirectory() as t:
        file_of = {label: f"{t}/{i}" for i, label in enumerate(sorted(set(labels.values())))}
        for label, file in file_of.items():
            pathlib.Path(file).write_bytes(label.encode() + b"\0")
        script = "".join(f"ea_set -f {file_of[label]} <{inode}> security.selinux\n" for inode, label in labels.items())
        r = subprocess.run(["debugfs", "-w", "-f", "-", fs], input=script.encode(), capture_output=True, check=True)
        said = [line for line in r.stderr.decode(errors="replace").splitlines() if line and not re.match(r"debugfs [0-9]", line)]
        if said:
            sys.exit(f"labels: {said[:5]}")


def read(fs, inodes):
    script = "".join(f"ea_get <{i}> security.selinux\n" for i in inodes).encode()
    out = subprocess.run(["debugfs", "-f", "-", fs], input=script, capture_output=True, check=True).stdout.decode(errors="replace")
    found, asked = {}, None
    for line in out.splitlines():
        if question := re.fullmatch(r"debugfs: +ea_get <(\d+)> security.selinux", line):
            asked = int(question[1])
        elif label := re.fullmatch(r'security\.selinux \(\d+\) = "([^"\\]+)\\000"', line):
            found[asked] = label[1]
    return found


def labelled(fs, inodes):
    """The inodes that have a label, whatever it says."""
    script = "".join(f"ea_list <{i}>\n" for i in inodes).encode()
    out = subprocess.run(["debugfs", "-f", "-", fs], input=script, capture_output=True, check=True).stdout.decode(errors="replace")
    found, answered, asked = [], 0, None
    for line in out.splitlines():
        if question := re.fullmatch(r"debugfs: +ea_list <(\d+)>", line):
            asked, answered = int(question[1]), answered + 1
        elif re.match(r"\s*security\.selinux \(\d+\)", line):
            found.append(asked)
    if answered != len(inodes):
        sys.exit(f"labels: {answered} answers for {len(inodes)} files")
    return found


def none(path):
    disk = image_check.Disk(path)
    inodes = sorted({2} | {inode for _, inode, _ in disk.walk()})
    if have := labelled(disk.fs, inodes):
        script = "".join(f"ea_rm <{i}> security.selinux\n" for i in have).encode()
        subprocess.run(["debugfs", "-w", "-f", "-", disk.fs], input=script, capture_output=True, check=True)
        if left := labelled(disk.fs, have):
            sys.exit(f"labels: {len(left)} files still have a label, such as inode {left[0]}")
    print(f"labels: taken from {len(have)} of {len(inodes)} files")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    if sys.argv[1] == "--none":
        return none(sys.argv[2])
    disk, tree = image_check.Disk(sys.argv[1]), os.path.realpath(sys.argv[2])
    paths, inode_of, seen = collections.defaultdict(list), {"/": 2}, {2}
    paths["dir"].append("/")
    for path, inode, mode in disk.walk():
        # A second name of the same file: the first one counts.
        if inode not in seen:
            seen.add(inode)
            inode_of[path] = inode
            paths[KINDS[stat.S_IFMT(mode)]].append(path)
    label_of = wanted(tree, paths)
    odd = sorted(path for path, label in label_of.items() if not re.fullmatch(r"\w+:\w+:\w+:s0(:c[0-9.,c]+)?", label))
    if odd:
        sys.exit(f"labels: the policy has no label for {len(odd)} files, such as {', '.join(odd[:5])}")
    labels = {inode_of[path]: label for path, label in label_of.items()}
    write(disk.fs, labels)
    if (have := read(disk.fs, labels)) != labels:
        wrong = [i for i in labels if have.get(i) != labels[i]]
        sys.exit(f"labels: {len(wrong)} files have another label than they should, such as inode {wrong[0]}: {have.get(wrong[0])}")
    print(f"labels: {len(labels)} files, {len(set(labels.values()))} different labels")


if __name__ == "__main__":
    main()
