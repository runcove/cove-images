#!/usr/bin/env python3
"""disk-check.py: search a finished image for what nobody meant to put into it.

Usage: disk-check.py --image <name> [--initrd <initrd.img>] [--list <list.tsv> ...] [--trace <word> ...] [--minutes <n>] <disk.raw>

Without --list it uses the two lists here, ../disk-check.tsv and ../large/disk-check.tsv. An initrd in the disk's /boot is read
in any case. So `disk-check.py --image debian-13-slim golden.raw` also does for an image that is out already.

It reads the disk itself (debugfs, no mount, no root). The image is refused for:
  - a private key with its body, or a token of a known form: in a file, in a block that no file
    uses (what was deleted stays on a disk), or in the initrd. The disk is searched as it lies, once, and the places where a
    file goes on in another part of the disk are searched again with the two parts together. Not found: a key inside a
    compressed file, and one of a deleted file that lay across two such parts;
  - a --trace word in one of those places: the name of the machine it was built on, and the build's folders;
  - a password or a disk key in the initrd;
  - a program with a setuid or setgid bit, or with file capabilities;
  - a file that is not as its package brought it, and a packaged file that is missing. A file of no package is searched like
    any other, and not reported for itself. What dpkg-divert moved is looked for in its new place;
  - a file that dpkg-divert moved for no package, or for one that is not installed;
  - what every VM must have of its own: a password, a server key of SSH, a key that lets somebody in, a machine ID;
  - an account besides root that can log in, and a file or folder that everybody may write to (a folder with the sticky bit
    may be);
  - a file in /var/lib/systemd that the lists don't name, a log with something in it, what a shell or a program noted about its
    use, and anything in /home, /tmp, /var/tmp, /var/lib/docker or /var/lib/containerd;
  - a package of Fedora or Rocky that has no signature, or one of a key that the lists don't name.
What an image may have of these stands in the lists, one line each, with tabs between:
    what    images    path    reason
"what" is key, trace, setuid, setgid, the capabilities (cap_net_raw=ep), changed, missing, state (a file in /var/lib/systemd), log,
history (never one in /root or /home), signer (its path is the package, a space and the key's ID) or moved (the old path, a space and
the new one). "images" are names, `*` stands
for any part of one. In a path, `*` stands for anything but a slash, `**` for anything. Each line must match something in each
of its images: one that matches nothing gives a warning. The log is public, so what was found is never printed, only its
kind and its place.
The sums compared are those the image itself holds: this finds what the build did, not somebody who changes both.

Exit 0: clean. 1: refused, a line per reason. 2: something could not be read, so nothing is known about the image; also when the search
isn't done after --minutes.
"""
import argparse
import bisect
import concurrent.futures.process
import gzip
import hashlib
import importlib.util
import itertools
import lzma
import multiprocessing
import os
import pathlib
import re
import signal
import struct
import subprocess
import sys
import tempfile
import zlib
from contextlib import contextmanager

sys.dont_write_bytecode = True
HERE = pathlib.Path(__file__).resolve().parent
spec = importlib.util.spec_from_file_location("image_check", HERE / "image-check.py")
image_check = importlib.util.module_from_spec(spec)
sys.modules["image_check"] = image_check  # so that its classes reach the processes below
spec.loader.exec_module(image_check)
rpmdb, tool, Unreadable = image_check.rpmdb, image_check.tool, image_check.Unreadable

WHATS = ("key", "trace", "setuid", "setgid", "changed", "missing", "state", "log", "history", "signer", "moved")
PIECE = 64 << 20
REACH = 4096  # how far a key's first line may be from its header; pieces of the disk overlap by it
# After a header: line ends, also written as \n, the quotes and signs of source code, and lines such as "Proc-Type: ...".
BODY = rb"""(?:\s|\\[nrt]|["'+,\\]|(?:Proc-Type|DEK-Info|Version|Comment|Hash|Charset): [^\r\n\\]*){0,200}[A-Za-z0-9+/=]{40}"""
# kind: (the fixed parts to look for first, what stands before them, the whole). What must not stand before a token is eight
# characters long: on the raw disk the few before it may be the end of another block.
KEYS = {
    "a private key": ((b"PRIVATE KEY-----", b"PRIVATE KEY BLOCK-----"), 40, re.compile(rb"-----BEGIN [A-Z0-9 ]{0,24}PRIVATE KEY(?: BLOCK)?-----" + BODY)),
    # "d" is the private part, and stands before or after the kind.
    "a private key in JSON": ((b'"kty"', b'"d"'), 0, re.compile(
        rb"""(?s)(?:"d"\s{0,9}:\s{0,9}"[A-Za-z0-9_-]{40,1000}"[^{}]{0,2500}"kty"|"kty"[^{}]{0,2500}"d"\s{0,9}:\s{0,9}"[A-Za-z0-9_-]{40})""")),
    "a token of GitHub": ((b"ghp_", b"gho_", b"ghu_", b"ghs_", b"ghr_", b"github_pat_"), 0,
                          re.compile(rb"(?:gh[pousr]_[A-Za-z0-9]{36}|github_pat_[A-Za-z0-9_]{50})")),
    "a key of AWS": ((b"AKIA", b"ASIA"), 0, re.compile(rb"(?<![A-Za-z0-9+/]{8})A[KS]IA[A-Z2-7]{16}(?![A-Za-z0-9+/])(?<!EXAMPLE)")),
    "a token of Slack": ((b"xoxa-", b"xoxb-", b"xoxe-", b"xoxp-", b"xoxr-", b"xoxs-", b"xapp-"), 0, re.compile(rb"(?:xox[abeprs]|xapp)-[0-9A-Za-z-]{20}")),
    "a token of Vault": ((b"hvs.", b"hvb.", b"hvr."), 0, re.compile(rb"(?<![A-Za-z0-9_]{8})hv[sbr]\.[A-Za-z0-9_-]{24}")),
    "a token of GitLab": ((b"glpat-",), 0, re.compile(rb"glpat-[A-Za-z0-9_-]{20}")),
    "a key of Anthropic": ((b"sk-ant-",), 0, re.compile(rb"sk-ant-[a-z0-9]{3,8}-[A-Za-z0-9_-]{24}")),
    "a key of age": ((b"AGE-SECRET-KEY-1",), 0, re.compile(rb"AGE-SECRET-KEY-1[0-9A-Z]{58}")),
}
TRACE = "a trace of the build machine"
NO_FILE = "a block that no file uses"
CAPABILITIES = """chown dac_override dac_read_search fowner fsetid kill setgid setuid setpcap linux_immutable net_bind_service
    net_broadcast net_admin net_raw ipc_lock ipc_owner sys_module sys_rawio sys_chroot sys_ptrace sys_pacct sys_admin sys_boot
    sys_nice sys_resource sys_time sys_tty_config mknod lease audit_write audit_control setfcap mac_override mac_admin syslog
    wake_alarm block_suspend audit_read perfmon bpf checkpoint_restore""".split()
FILE, LINK = 0o100000, 0o120000
LOCKED = (b"!", b"*")
GHOST = 1 << 6  # RPMFILE_GHOST: a file the package only names


def found_in(data, words):
    """[(kind, offset)] of the keys and the words in these bytes. grep finds the fixed parts, all of them in one go
    (as one expression: twice as fast as a list of words)."""
    kinds = {part: kind for kind, (parts, _, _) in KEYS.items() for part in parts}
    asked = b"|".join(re.sub(rb"[][\\.^$*+?(){}|]", rb"\\\g<0>", part) for part in (*kinds, *words))
    try:
        done = subprocess.run(["grep", "-aobE", "-e", asked], input=data, capture_output=True, check=False, env={**os.environ, "LC_ALL": "C"})
    except OSError as e:
        raise Unreadable(f"grep: {e}") from e
    if done.returncode > 1 or done.stderr:
        raise Unreadable("grep could not search")
    hits = []
    for line in done.stdout.splitlines():
        at, _, part = line.partition(b":")
        at = int(at)
        if part in words:
            hits.append((TRACE, at))
            continue
        _, before, whole = KEYS[kinds[part]]
        start = data.rfind(b"-----BEGIN ", max(0, at - before), at) if before else at
        match = whole.match(data, start) if start >= 0 else None
        # A placeholder such as ghp_xxxx... has few different characters.
        if match and len(set(match[0][-16:])) > 4:
            hits.append((kinds[part], start))
    return hits


def found_in_each(pieces, words):
    """{(kind, name)} for pieces = [(name, bytes)]: one search for all of them, as starting grep takes longer than a small piece."""
    kinds, waiting, starts, size = set(), [], [], 0
    for number, (name, data) in enumerate(pieces, 1):
        waiting.append((name, data))
        starts.append(size)
        size += len(data) + 8
        if size > PIECE or number == len(pieces):
            for kind, at in found_in(b"".join(data + b"\0" * 8 for _, data in waiting), words):
                kinds.add((kind, waiting[bisect.bisect_right(starts, at) - 1][0]))
            waiting, starts, size = [], [], 0
    return kinds


@contextmanager
def workers(count):
    """Processes to share the work. One that is killed, for want of memory say, is an error here: multiprocessing.Pool would wait for its
    answer for ever. It may hang too when it is ended in the middle of the work, so after an error all the rest is done first."""
    try:
        with concurrent.futures.ProcessPoolExecutor(count, multiprocessing.get_context("fork")) as pool:
            yield pool
    except concurrent.futures.process.BrokenProcessPool as e:
        raise Unreadable("one of the processes of the search was killed") from e


def give_up_after(minutes):
    """The whole search ends then, with an error: nothing it waits for may hold up a build, and nothing unsearched passes."""
    def stop(*_):
        print(f"disk-check: ERROR: not done after {minutes:g} minutes, so the disk was not searched", file=sys.stderr, flush=True)
        for process in multiprocessing.active_children():
            process.kill()
        os._exit(2) # without waiting for anything
    signal.signal(signal.SIGALRM, stop)
    signal.setitimer(signal.ITIMER_REAL, minutes * 60)


@contextmanager
def answers(disk, commands):
    """What one debugfs prints for these commands, to be read to its end."""
    with tempfile.TemporaryFile() as script, tempfile.TemporaryFile() as errors:
        script.write(b"".join(c.encode() + b"\n" for c in commands))
        script.seek(0)
        with subprocess.Popen(["debugfs", "-f", "-", disk.fs], stdin=script, stdout=subprocess.PIPE, stderr=errors) as run:
            yield run.stdout
            if run.stdout.read():
                raise Unreadable("debugfs printed more than was asked for")
        errors.seek(0)
        said = [line for line in errors.read().splitlines() if line.strip() and not line.startswith(b"debugfs ")]
        if run.returncode or said:
            raise Unreadable(f"debugfs: {said[-1:]}")


def contents(disk, inodes):
    """Yield (inode, bytes) of each file, all read by one debugfs: it repeats each command before the file's bytes."""
    with answers(disk, (f"cat <{i}>" for i in inodes)) as out:
        for i in inodes:
            if out.readline() != f"debugfs: cat <{i}>\n".encode():
                raise Unreadable(f"the file before inode {i} was not read as expected")
            data = out.read(disk.sizes[i])
            if len(data) != disk.sizes[i]:
                raise Unreadable(f"the file with inode {i} is cut short")
            yield i, data


def extents(disk, inodes):
    """{inode: [(place in the file, place in the disk's file, length)]}, in bytes, in order; what lies side by side is one."""
    found, current, understood, end = {}, None, 0, os.path.getsize(disk.path)
    size = block_size(disk)
    with answers(disk, (f"ex <{i}>" for i in inodes)) as out:
        for line in out.read().splitlines():
            if command := re.fullmatch(rb"debugfs: ex <(\d+)>", line):
                current = found.setdefault(int(command[1]), [])
            # A line says its level and the lowest one; those above the lowest only lead to it.
            elif part := re.fullmatch(rb"\s*(\d+)/\s*(\d+)\s+\d+/\s*\d+\s+(\d+) -\s+(\d+)\s+(\d+)(?: -\s+(\d+))?\s+(\d+)\s*(Uninit)?\s*", line):
                if part[1] != part[2] or part[8]:  # an "Uninit" part reads as zeros, like a hole
                    continue
                at, on_disk, length = int(part[3]) * size, disk.start + int(part[5]) * size, int(part[7]) * size
                if on_disk + length > end:
                    raise Unreadable("a file lies outside of the disk")
                if current and (current[-1][0] + current[-1][2], current[-1][1] + current[-1][2]) == (at, on_disk):
                    at, on_disk, length = *current[-1][:2], current.pop()[2] + length
                current.append((at, on_disk, length))
            elif line.startswith(b"Level "):  # the heading; debugfs leaves it out, and says nothing else, when it can't read them
                understood += 1
            elif line.strip():
                raise Unreadable("where a file lies was not read as expected")
    if not len(found) == understood == len(inodes):
        raise Unreadable("where some files lie was not read")
    return found


def portion(file, parts, start, end):
    """The bytes from start to end of a file that lies in these parts of the disk; a hole is zeros."""
    made = bytearray(end - start)
    for at, on_disk, length in parts:
        first, last = max(start, at), min(end, at + length)
        if first < last:
            file.seek(on_disk + first - at)
            data = file.read(last - first)
            if len(data) != last - first:
                raise Unreadable("a file is cut short")
            made[first - start:last - start] = data
    return bytes(made)


def read_files(disk, inodes, sums, words):
    """({inode: its sum}, {(kind, inode)}). sums: {inode: "md5" or "sha256"}. The kinds are those found where a file goes on
    in another part of the disk; read_piece() finds the others."""
    made, seams = {}, []
    lie = extents(disk, inodes)
    with open(disk.path, "rb") as file:
        for i in inodes:
            if i in sums:
                made[i] = hashlib.new(sums[i], usedforsecurity=False)
                for start in range(0, disk.sizes[i], 1 << 20):
                    made[i].update(portion(file, lie[i], start, min(start + (1 << 20), disk.sizes[i])))
                made[i] = made[i].hexdigest()
            for (at, _, length), (then, _, _) in itertools.pairwise(lie[i]):
                if at + length == then:
                    seams.append((i, portion(file, lie[i], max(0, then - REACH), then + REACH)))
    return made, found_in_each(seams, words)


def capabilities(disk, inodes):
    """{inode: text} of the files that have some."""
    found, current = {}, None
    with answers(disk, (f"ea_list <{i}>" for i in inodes)) as out:
        text = out.read()
    asked = 0
    for line in text.split(b"\n"):
        if command := re.fullmatch(rb"debugfs: ea_list <(\d+)>", line):
            current, asked = int(command[1]), asked + 1
        elif b"security.capability" in line:
            value = re.fullmatch(rb"\s*security\.capability \((\d+)\) = ((?:[0-9a-f]{2} ?)+)\s*", line)
            if not value or int(value[1]) not in (20, 24):
                raise Unreadable(f"the capabilities of inode {current} are not understood")
            found[current] = capability_text(bytes.fromhex(value[2].decode()))
    if asked != len(inodes):
        raise Unreadable("the attributes of some files were not read")
    return found


def capability_text(value):
    kind, *sets = struct.unpack("<5I", value[:20])
    permitted, inheritable = sets[0] | sets[2] << 32, sets[1] | sets[3] << 32
    texts = []
    for flags in ("ep" if kind & 1 else "p"), "i":
        chosen = inheritable if flags == "i" else permitted
        names = [f"cap_{CAPABILITIES[n]}" if n < len(CAPABILITIES) else f"cap_{n}" for n in range(64) if chosen >> n & 1]
        texts += [f"{','.join(names)}={flags}"] if names else []
    return " ".join(texts) or "cap_none"


def pieces(path):
    """[(start, end)] of the parts of a file that hold data; the rest of a disk file is holes. A part takes small holes along:
    searching some zeros is quicker than starting one more search."""
    size, found = os.path.getsize(path), []
    with open(path, "rb") as f:
        at = 0
        while at < size:
            try:
                start = os.lseek(f.fileno(), at, os.SEEK_DATA)
            except OSError:  # nothing but a hole up to the end
                break
            at = os.lseek(f.fileno(), start, os.SEEK_HOLE)
            if found and start - found[-1][1] < 1 << 20:
                start = found.pop()[0]
            found.append((start, at))
    return [(begin, min(begin + PIECE, end)) for start, end in found for begin in range(start, end, PIECE)]


def read_piece(path, start, end, words):
    with open(path, "rb") as f:
        f.seek(max(0, start - 64))
        ahead = min(start, 64)
        data = f.read(end - start + ahead + REACH)
    return [(kind, at - ahead + start) for kind, at in found_in(data, words) if 0 <= at - ahead < end - start]


def block_size(disk):
    return int(re.search(rb"^Block size: +(\d+)$", tool("debugfs", "-R", "stats -h", disk.fs), re.M)[1])


def owners(disk, offsets):
    """{offset in the disk's file: inode or None}."""
    size = block_size(disk)
    blocks = {at: (at - disk.start) // size for at in offsets if at >= disk.start}
    asked, used = sorted(set(blocks.values())), {}
    for i in range(0, len(asked), 200):
        text = tool("debugfs", "-R", "icheck " + " ".join(map(str, asked[i:i + 200])), disk.fs)
        used |= {int(b): int(n) for b, n in re.findall(rb"^(\d+)\t(\d+)$", text, re.M)}
    return {at: used.get(blocks.get(at)) for at in offsets}


def unpacked(data):
    """What a compressed file holds, or None for another file."""
    if data[:4] == b"\x28\xb5\x2f\xfd":
        return tool("zstd", "-dcq", stdin=data)
    if data[:3] == b"\x1f\x8b\x08":
        return gzip.decompress(data)
    return lzma.decompress(data) if data[:6] == b"\xfd7zXZ\0" else None


def nested(data):
    """What is in a compressed file, with what is in that, one after the other."""
    inner = unpacked(data)
    return b"" if inner is None else inner + b"\0" + nested(inner)


def archive(data):
    """Yield (name, bytes) of an initrd: cpio archives one after the other, each perhaps compressed as a whole."""
    at = 0
    while at < len(data):
        if data[at] == 0:
            at += 1
        elif data[at:at + 6] == b"070701":
            size, names = int(data[at + 54:at + 62], 16), int(data[at + 94:at + 102], 16)
            name = data[at + 110:at + 110 + names - 1].decode(errors="replace")
            start = (at + 110 + names + 3) // 4 * 4
            if len(data) < start + size:
                raise Unreadable("the initrd is cut short")
            if name != "TRAILER!!!":
                yield name, data[start:start + size]
            at = (start + size + 3) // 4 * 4
        elif (inner := unpacked(data[at:])) is not None:
            yield from archive(inner)
            return
        else:
            raise Unreadable("the initrd holds something that is neither cpio nor compressed in a known way")


def packaged(disk, there):
    """({path: (sums, how they are made, inode)} of the packaged files, {path of a file, folder or link: may it be missing?},
    {(package, ID of the key that signed it)} for RPM packages)."""
    files, names, signers = {}, {}, set()
    # /bin and its like are links to folders in /usr, and packages name files by either.
    merged = [f for f in ("/bin", "/sbin", "/lib", "/lib32", "/lib64", "/libx32", "/usr/sbin", "/usr/lib64") if there.get(f, (0, 0))[1] & 0o170000 == LINK]

    def real(path):
        for folder in merged:
            if path.startswith(folder + "/"):
                path = ("" if folder.startswith("/usr/") else "/usr") + path
                path = "/usr/bin/" + path.removeprefix("/usr/sbin/") if path.startswith("/usr/sbin/") and "/usr/sbin" in merged else path
                break
        return path

    if database := next((there[p][0] for p in rpmdb.PATHS if p in there), None):
        for package in rpmdb.packages(disk.raw(database)):
            if not package["sha256"] and any(d for _, _, d, _ in package["files"]):
                raise Unreadable(f"the package {package['name']} has sums that are not SHA-256")
            signers.add((package["name"], package["signer"]))
            for path, mode, digest, flags in package["files"]:
                path = real(path)
                names[path] = names.get(path, True) and bool(flags & GHOST)
                if mode & 0o170000 == FILE and not flags & GHOST:
                    files.setdefault(path, set()).add(digest)
        return {p: (s, "sha256") for p, s in files.items()}, names, signers, []

    info = {inode: path.rpartition("/")[2] for path, (inode, _) in there.items()
            if path.startswith("/var/lib/dpkg/info/") and path.endswith((".list", ".md5sums"))}
    special = {there[p][0]: p for p in ("/var/lib/dpkg/status", "/var/lib/dpkg/diversions") if p in there}
    if len(special) != 2 or not info:
        raise Unreadable("there is no list of packages")
    texts = {i: data.decode(errors="surrogateescape") for i, data in contents(disk, [*special, *info])}
    status, diversions = (next(texts[i] for i, p in special.items() if p.endswith(end)) for end in ("status", "diversions"))
    lines = diversions.splitlines()
    moved = {(real(old), package): real(new) for old, new, package in zip(lines[::3], lines[1::3], lines[2::3])}

    def place(path, package):
        path = real(path)
        away = [new for (old, by), new in moved.items() if old == path and by != package]
        return away[0] if away else path

    for i, name in info.items():
        package = name.rpartition(".")[0].partition(":")[0]
        for line in texts[i].splitlines():
            if name.endswith(".list"):
                if line != "/.":
                    names[place(line, package)] = False
            else:
                digest, _, path = line.partition("  ")
                files.setdefault(place("/" + path.removeprefix("./"), package), set()).add(digest)
    installed = set()
    for block in status.split("\n\n"):
        package = re.match(r"Package: (\S+)", block)
        if package and re.search(r"^Status: \S+ \S+ installed$", block, re.M):
            installed.add(package[1])
        section = re.search(r"^Conffiles:\n((?: .*\n?)+)", block, re.M)
        for line in section[1].splitlines() if section else ():
            path, digest, *state = line.split()
            if "obsolete" not in state and "remove-on-upgrade" not in state:
                files[place(path, package[1])] = {digest}
    return {p: (s, "md5") for p, s in files.items()}, names, signers, [(old, new) for (old, by), new in moved.items() if by not in installed]


def pattern(text):
    parts = re.split(r"(\*\*|\*)", text)
    return re.compile("".join({"**": ".*", "*": "[^/]*"}.get(p, re.escape(p)) for p in parts), re.S)


def read_lists(paths, image):
    """[(what, pattern, the line as it stands)] of the lines for this image."""
    lines = []
    for path in paths:
        for number, line in enumerate(path.read_text().splitlines(), 1):
            if not line or line.startswith("#"):
                continue
            field = line.split("\t")
            if len(field) != 4 or not all(field) or not (field[0] in WHATS or field[0].startswith("cap_")):
                raise Unreadable(f"line {number} of {path} does not have its four fields")
            if any(pattern(name).fullmatch(image) for name in field[1].split()):
                lines.append((field[0], pattern(field[2]), f"{field[0]} {field[2]}"))
    return lines


def search(disk, initrd, words):
    """[(what, place, text)] of everything a list may allow or not; "" as what: nothing may."""
    there = {path: (inode, mode) for path, inode, mode in disk.walk()}
    paths = {}
    for path, (inode, mode) in there.items():
        paths.setdefault(inode, []).append(path)
    regular = sorted({inode for inode, mode in there.values() if mode & 0o170000 == FILE})
    sums, names, signers, moved = packaged(disk, there)
    kinds = {there[p][0]: how for p, (_, how) in sums.items() if p in there and there[p][1] & 0o170000 == FILE}

    # A part for each process, of about the same size.
    processes = len(os.sched_getaffinity(0))
    parts = [[0, []] for _ in range(processes * 4)]
    for inode in sorted(regular, key=lambda i: -disk.sizes[i]):
        if not disk.sizes[inode] and inode not in kinds:
            continue
        part = min(parts, key=lambda p: p[0])
        part[0] += (disk.sizes[inode] if inode in kinds else 0) + 20000
        part[1].append(inode)
    read, places = {}, set()
    with workers(processes) as pool:
        files = [pool.submit(read_files, disk, sorted(chosen), {i: kinds[i] for i in chosen if i in kinds}, words) for _, chosen in parts if chosen]
        whole = [pool.submit(read_piece, disk.path, start, end, words) for start, end in pieces(disk.path)]
        able = pool.submit(capabilities, disk, regular)
        for part in files:
            made, seams = part.result()
            read |= made
            places |= seams
        hits = [hit for part in whole for hit in part.result()]
        able = able.result()
    places = {(kind, path) for kind, inode in places for path in paths[inode]}
    owner = owners(disk, {at for _, at in hits})
    for kind, at in hits:
        places |= {(kind, path) for path in paths.get(owner[at], [NO_FILE])}

    on_disk = sorted({i for p, (i, mode) in there.items() if re.fullmatch(r"/boot/initr[^/]*", p) and mode & 0o170000 == FILE})
    compressed = dict(contents(disk, on_disk))
    if initrd is None and not compressed:
        raise Unreadable("no initrd was given, and /boot has none")
    for origin, data in (*([("the initrd", initrd)] if initrd is not None else ()), *((paths[i][0], d) for i, d in compressed.items() if d != initrd)):
        held = list(archive(data))
        if not held:
            raise Unreadable(f"{origin} is empty")
        places |= {(kind, f"{origin}: {name}") for kind, name in found_in_each([(n, n.encode() + b"\0" + i + b"\0" + nested(i)) for n, i in held], words)}
        for name, inside in held:
            short, lines = name.lstrip("./"), [line for line in inside.splitlines() if line.strip() and not line.startswith(b"#")]
            if short == "etc/crypttab" and lines or short == "etc/shadow" and opens(inside, LOCKED):
                places.add(("a password or a disk key", f"{origin}: {name}"))
    found = [("" if place == NO_FILE else "trace" if kind == TRACE else "key", place, f"{{}} holds {kind}") for kind, place in places]

    for path, (inode, mode) in there.items():
        if mode & 0o170000 == FILE:
            for bit, what in ((0o4000, "setuid"), (0o2000, "setgid")):
                if mode & bit:
                    found.append((what, path, f"{{}} has the {what} bit"))
            if inode in able:
                found.append((able[inode], path, f"{{}} has the capabilities {able[inode]}"))
            if path in sums and read[inode] not in sums[path][0]:
                found.append(("changed", path, "{} is not as its package brought it"))
        elif path in sums:
            found.append(("changed", path, "{} is a file in its package, and something else here"))
    for path in {*names, *sums} - {*there}:
        if not names.get(path) and path != "/":
            found.append(("missing", path, "{} is missing, a package brought it"))
    for package, key in signers:
        found.append(("signer", f"{package} {key}", "the package and the key that signed it are {}") if key else ("", package, "the package {} has no signature"))
    for old, new in moved:
        found.append(("moved", f"{old} {new}", "dpkg-divert moved a file, and not for a package that is installed: {}"))
    return found + own(disk, there)


def opens(accounts, may):
    """Does a password file hold a password, or an account without one? may: how the password's field may begin."""
    fields = [line.split(b":") for line in accounts.splitlines() if line]
    # A lock before a sum keeps the sum: "!" and a word such as "unprovisioned" may follow, a "$" or as much as a sum may not.
    return any(len(f) < 2 or f[1][:1] not in may or b"$" in f[1] or len(f[1].lstrip(b"!*")) >= 13 and f[1] != b"!unprovisioned" for f in fields)


def own(disk, there):
    """What each VM must have of its own, and what the build's own work left: [(what, place, text)]."""
    kinds = {path: mode & 0o170000 for path, (_, mode) in there.items()}
    # "x" says that the password is in the other file, "!" and "*" that there is none that fits. A group without one is closed.
    may = {"/etc/shadow": LOCKED, "/etc/passwd": (b"x", b"!", b"*"), "/etc/group": (b"x", b"!", b"*", b""), "/etc/gshadow": (b"!", b"*", b"")}
    wanted = [p for name in may for p in (name, name + "-") if kinds.get(p) == FILE]
    if not {"/etc/shadow", "/etc/passwd"} <= set(wanted):
        raise Unreadable("there is no /etc/passwd or /etc/shadow")
    held, found = dict(contents(disk, sorted({there[p][0] for p in wanted}))), []
    for path in wanted:
        if opens(held[there[path][0]], may[path.rstrip("-")]):
            found.append(("", path, "{} holds a password, or an account without one"))
    for reason in image_check.logins(*(held[there[p][0]].decode(errors="replace").splitlines() for p in ("/etc/passwd", "/etc/shadow"))):
        found.append(("", "/etc/passwd", "{}: " + reason.replace("{", "{{").replace("}", "}}")))
    if kinds.get("/etc/machine-id") != FILE or disk.sizes[there["/etc/machine-id"][0]]:
        found.append(("", "/etc/machine-id", "{} is not there, or not empty"))
    if kinds.get("/var/lib/dbus/machine-id", LINK) != LINK:
        found.append(("", "/var/lib/dbus/machine-id", "{} is not a link to /etc/machine-id"))
    for path, kind in kinds.items():
        folder, _, name = path.rpartition("/")
        if path.startswith("/etc/ssh/ssh_host_") or image_check.HOST_KEY.fullmatch(name.lower()):
            found.append(("", path, "{} is an SSH host key"))
        if name.lower() in ("authorized_keys", "authorized_keys2") or folder.endswith("/.ssh"):
            found.append(("", path, "{} may let somebody in"))
        if path.startswith(("/home/", "/tmp/", "/var/tmp/", "/var/lib/docker/", "/var/lib/containerd/")):
            found.append(("", path, "{} is in a folder that must be empty"))
        if re.fullmatch(r"\.\w*(history|hsts|lesshst|viminfo)|fish_history", name):
            found.append(("" if path.startswith(("/root/", "/home/")) else "history", path, "{} is what a shell or a program noted about its use"))
        if image_check.open_to_all(there[path][1]):
            found.append(("", path, "{} can be written by everybody"))
        if path.startswith("/var/log/") and kind == FILE and disk.sizes[there[path][0]]:
            found.append(("log", path, "{} is a log with something in it"))
        if path.startswith("/var/lib/systemd/") and kind != 0o040000:
            found.append(("state", path, "{} is an unexpected file in /var/lib/systemd"))
    return found


def judge(found, lines):
    """(what is refused, the lines of the lists that matched nothing)."""
    refused, used = [], set()
    for what, place, text in found:
        fits = {line for kind, path, line in lines if kind == what and path.fullmatch(place)}
        used |= fits
        if not fits:
            refused.append((what, place, text))
    return refused, sorted({line for *_, line in lines} - used)


def shown(place, words):
    """The place for the public log: a name may itself hold what was looked for."""
    data = place.encode(errors="surrogateescape")
    for word in words:
        data = data.replace(word, b"[...]")
    for *_, whole in KEYS.values():
        data = whole.sub(b"[...]", data)
    return repr(data.decode(errors="replace"))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--image", required=True)
    ap.add_argument("--initrd", type=pathlib.Path)
    ap.add_argument("--list", type=pathlib.Path, action="append")
    ap.add_argument("--trace", action="append", default=[])
    ap.add_argument("--minutes", type=float, default=10, help="give up after so long, as an error (10; our own disks take seconds)")
    ap.add_argument("disk")
    args = ap.parse_args()
    give_up_after(args.minutes)
    words = [word.encode() for word in args.trace]
    try:
        if any(len(word) < 8 for word in words):
            raise Unreadable("a --trace word is too short to search for")
        lines = read_lists(args.list or [HERE / "../disk-check.tsv", HERE / "../large/disk-check.tsv"], args.image)
        refused, idle = judge(search(image_check.Disk(args.disk), args.initrd.read_bytes() if args.initrd else None, words), lines)
    except (Unreadable, OSError, EOFError, ValueError, KeyError, struct.error, lzma.LZMAError, zlib.error) as e:
        print(f"disk-check: ERROR: {e}", file=sys.stderr)
        return 2
    for line in idle:
        print(f"{'::warning::' if os.environ.get('GITHUB_ACTIONS') else ''}disk-check: WARNING: nothing in {args.image} fits the line: {line}")
    for _, place, text in sorted(refused):
        print(f"disk-check: REFUSED: {text.format(shown(place, words))}", file=sys.stderr)
    if not refused:
        print("disk-check: ok, no key, no trace of the build, and nothing beyond the packages that the lists don't name")
    return 1 if refused else 0


if __name__ == "__main__":
    sys.exit(main())
