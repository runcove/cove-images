#!/usr/bin/env python3
"""pack.py: write an image folder as an OCI image layout, unsigned, in cove's box format.

Usage: pack.py --image <folder> --out <folder> --name <name> --version <YYYY-MM-DD[.N]> --os-version <version>
               [--arch amd64|arm64] --description <text> --licences <SPDX expression> --source <address> --created <unix time>

<image> is what build.sh wrote: golden.raw, vmlinuz, initrd.img, boot_cmdline, sources.json. The
layout holds one index, named by the version, with one variant (Linux; amd64 for Cloud Hypervisor, or arm64
for the virtual machines of macOS):
a config that names the checksum of every part as cove stores it, then the disk, its chunk index,
the kernel and the initrd. The disk is cut where its content says so (FastCDC), and each chunk is
a zstd frame of its own, so a server fetches only what changed since the image it has. The index
also has the three texts a registry shows, up to 512 characters each. Needs
Python 3.14 and numpy. Prints the index digest.
"""
import argparse
import datetime
import hashlib
import io
import json
import os
import pathlib
import re
import struct
import sys
from compression import zstd
from concurrent.futures import ThreadPoolExecutor

import numpy

BOX, OCI = "application/vnd.cove", "application/vnd.oci.image"
BLOCK = 1 << 20
CHUNKER, LEAST, AVERAGE, MOST = b"cove-fastcdc-v1-16k-64k-256k", 16384, 65536, 262144
# What runs an image of each type, and the agent's target.
TYPES = {"amd64": ("cloud-hypervisor", "x86_64-unknown-linux-musl"), "arm64": ("vz", "aarch64-unknown-linux-musl")}
GEAR = numpy.array([int.from_bytes(hashlib.sha256(b"cove-box-gear-v1" + bytes([i])).digest()[:8], "little") for i in range(256)], dtype=numpy.uint64)
# How many of the hash's top bits must be zero for a cut: up to the average length, and past it.
EARLY, LATE = 18, 14
# How many bytes are hashed at once: with eight bytes for each, they stay in the processor's cache.
SPAN = 1 << 14


def hashes(data):
    """The rolling hash after each byte, over the 64 bytes that end there: h = (h << 1) + gear[byte]."""
    h = GEAR[data]
    for step in (1, 2, 4, 8, 16, 32):
        # The sum over twice as many bytes is this one plus the one `step` bytes before, shifted.
        h[step:] += h[:-step] << numpy.uint64(step)
    return h


def marks_in(data):
    """Where the hash's top LATE bits are zero, and which of these have the top EARLY bits zero too."""
    marks, early = [], []
    for at in range(0, len(data), SPAN):
        before = min(at, 63)
        part = data[at - before:at + SPAN]
        if not part.any():
            continue  # A hash over zeros alone is no mark, and a disk has many of them.
        h = hashes(part)[before:]
        found = numpy.flatnonzero(h < numpy.uint64(1 << (64 - LATE)))
        marks.append(found + at)
        early.append(h[found] < numpy.uint64(1 << (64 - EARLY)))
    return (numpy.concatenate(marks), numpy.concatenate(early)) if marks else ([], [])


def cut(data, last):
    """The lengths of the chunks at the start of the bytes; with `last`, up to their end."""
    marks, early = marks_in(data)
    start = 0
    while len(data) - start > (0 if last else MOST):
        left = len(data) - start
        if left <= LEAST:
            yield left
            return
        length = min(left, MOST)
        # The hash starts at zero after the least length, so its first 63 values hold fewer bytes.
        h = 0
        for n in range(LEAST + 1, min(LEAST + 64, left + 1)):
            h = ((h << 1) + int(GEAR[data[start + n - 1]])) & 0xFFFFFFFFFFFFFFFF
            if h >> (64 - EARLY) == 0:
                length = n
                break
        else:
            i = numpy.searchsorted(marks, start + LEAST + 63)
            while i < len(marks) and (n := int(marks[i]) - start + 1) <= length:
                if n > AVERAGE or early[i]:
                    length = n
                    break
                i += 1
        yield length
        start += length


def chunks(source):
    """Each chunk of a file, as bytes. It is read in pieces, and a piece's uncut end is kept."""
    kept = b""
    while True:
        block = source.read(64 * BLOCK)
        data, done = kept + block, 0
        for length in cut(numpy.frombuffer(data, dtype=numpy.uint8), not block):
            yield data[done:done + length]
            done += length
        kept = data[done:]
        if not block:
            return


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    for name in ("image", "out"):
        ap.add_argument(f"--{name}", type=pathlib.Path, required=True)
    for name in ("name", "version", "description", "licences", "source"):
        ap.add_argument(f"--{name}", required=True)
    ap.add_argument("--arch", choices=sorted(TYPES), default="amd64")
    ap.add_argument("--os-version", required=True)
    ap.add_argument("--created", type=int, required=True)
    ap.add_argument("--level", type=int, default=12)
    args = ap.parse_args()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}(\.\d+)?", args.version) or not re.fullmatch(r"[a-z0-9-]+", args.name):
        sys.exit("pack: the name or the version does not have the format's form")
    for name in ("description", "licences", "source"):
        if not 0 < len(getattr(args, name).strip()) <= 512:
            sys.exit(f"pack: the {name} must have 1 to 512 characters")
    vmm, target = TYPES[args.arch]
    blobs = args.out / "blobs/sha256"
    blobs.mkdir(parents=True)

    def take(source, kind):
        """Copy a stream into the layout, whose file name is its checksum."""
        digest, size, part = hashlib.sha256(), 0, blobs / "part"
        with open(part, "wb") as f:
            while block := source.read(BLOCK):
                digest.update(block)
                size += f.write(block)
        part.rename(blobs / digest.hexdigest())
        return {"mediaType": kind, "digest": f"sha256:{digest.hexdigest()}", "size": size}

    def document(value, kind):
        data = json.dumps(value, separators=(",", ":"), sort_keys=True).encode()
        digest = hashlib.sha256(data).hexdigest()
        (blobs / digest).write_bytes(data)
        return {"mediaType": kind, "digest": f"sha256:{digest}", "size": len(data)}

    layers, stored = [], {}
    for role, file in (("rootfs", "golden.raw"), ("kernel", "vmlinuz"), ("initrd", "initrd.img")):
        with open(args.image / file, "rb") as f:
            stored[role] = {"digest": f"sha256:{hashlib.file_digest(f, 'sha256').hexdigest()}", "size": f.tell()}
        if role == "rootfs":
            records, at, stored_at = [], 0, 0
            digest = hashlib.sha256()
            workers = os.cpu_count() or 1
            # Each chunk is compressed by itself, so several at once give the same bytes, in the same order.
            with open(args.image / file, "rb") as f, open(blobs / "part", "wb") as out, ThreadPoolExecutor(workers) as pool:
                for chunk, frame in pool.map(lambda c: (c, zstd.compress(c, args.level)), chunks(f), buffersize=4 * workers):
                    records.append(struct.pack("<32sQIIQII", hashlib.sha256(chunk).digest(), at, len(chunk), 0, stored_at, len(frame), chunk.count(0) == len(chunk)))
                    digest.update(frame)
                    out.write(frame)
                    at, stored_at = at + len(chunk), stored_at + len(frame)
            (blobs / "part").rename(blobs / digest.hexdigest())
            layers.append({"mediaType": f"{BOX}.rootfs.raw.v1+zstd", "digest": f"sha256:{digest.hexdigest()}", "size": stored_at})
            head = struct.pack("<8sHHI32sIIIIQQ", b"COVECHNK", 1, 0, 0, CHUNKER, LEAST, AVERAGE, MOST, 1, len(records), at)
            layers.append(take(io.BytesIO(head + b"".join(records)), f"{BOX}.rootfs.chunks.v1"))
            stored["chunks"] = {k: layers[-1][k] for k in ("digest", "size")}
        else:
            with open(args.image / file, "rb") as f:
                layers.append(take(f, f"{BOX}.{role}.v1"))

    sources = json.loads((args.image / "sources.json").read_text())
    if any(stored[r]["digest"] != "sha256:" + sources[f"{r}_sha256"] for r in ("rootfs", "kernel", "initrd")):
        sys.exit("pack: sources.json is not the record of these files")
    cmdline = (args.image / "boot_cmdline").read_text().strip()
    config = document({
        "schema": 1, "name": args.name, "version": args.version, "os": "linux", "arch": args.arch, "vmm": vmm,
        "cpu_baseline": "generic", "identity": "agent", "boot": {"form": "kernel", "cmdline": cmdline, "root_device": "/dev/vda1"},
        "disk": {"format": "raw", "size": stored["rootfs"]["size"]},
        "agent": {"version": sources["agent_version"], "target": target, "sha256": sources["agent_sha256"]},
        "layers": stored, "sources": sources}, f"{BOX}.box.config.v1+json")
    variant = document({"schemaVersion": 2, "mediaType": f"{OCI}.manifest.v1+json", "artifactType": f"{BOX}.box.v1",
                        "config": config, "layers": layers}, f"{OCI}.manifest.v1+json")
    variant |= {"artifactType": f"{BOX}.box.v1", "platform": {"architecture": args.arch, "os": "linux", "os.version": args.os_version},
                "annotations": {"dev.runcove.box.cpu-baseline": "generic", "dev.runcove.box.vmm": vmm}}
    created = datetime.datetime.fromtimestamp(args.created, datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    index = document({"schemaVersion": 2, "mediaType": f"{OCI}.index.v1+json", "manifests": [variant], "annotations": {
        "dev.runcove.box.name": args.name, "org.opencontainers.image.created": created,
        "org.opencontainers.image.description": args.description, "org.opencontainers.image.licenses": args.licences,
        "org.opencontainers.image.source": args.source,
        "org.opencontainers.image.revision": sources["recipe_commit"].partition("+")[0], "org.opencontainers.image.version": args.version}},
        f"{OCI}.index.v1+json")
    (args.out / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}')
    (args.out / "index.json").write_text(json.dumps({"schemaVersion": 2, "mediaType": f"{OCI}.index.v1+json", "manifests": [
        index | {"annotations": {"org.opencontainers.image.ref.name": args.version}}]}))
    print(index["digest"])


if __name__ == "__main__":
    main()
