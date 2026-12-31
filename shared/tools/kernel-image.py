#!/usr/bin/env python3
"""kernel-image.py <vmlinuz> <new file>: write the plain arm64 kernel ("Image") that a packed one holds.

A distribution's arm64 kernel may be packed for a boot loader: gzip, a program for UEFI that unpacks itself
("zboot": a header with the place, length and compression of the kernel), or such a program inside another one,
in its section .linux. This takes off one after the other. The result must have the arm64 kernel's mark, the
bytes "ARM" and 0x64 at 0x38. Needs Python 3.14 for zstd.
"""
import gzip
import pathlib
import struct
import sys
from compression import zstd


class Refused(Exception):
    pass


def is_image(data):
    return data[0x38:0x3C] == b"ARM\x64"


def section(data, wanted):
    """The bytes of a section of a PE program, or None."""
    at = struct.unpack_from("<I", data, 0x3C)[0]
    if data[at:at + 4] != b"PE\0\0":
        return None
    count, optional = struct.unpack_from("<H", data, at + 6)[0], struct.unpack_from("<H", data, at + 20)[0]
    for n in range(count):
        name, size, _, raw, start = struct.unpack_from("<8sIIII", data, at + 24 + optional + 40 * n)
        if name.rstrip(b"\0") == wanted:
            if size > raw or start + size > len(data):
                raise Refused("the section with the kernel is cut off")
            return data[start:start + size]
    return None


def unpacked(data):
    for _ in range(4):
        if data[:2] == b"\x1f\x8b":
            data = gzip.decompress(data)
        elif data[:2] == b"MZ" and data[4:8] == b"zimg":
            start, size = struct.unpack_from("<II", data, 8)
            kind = data[0x18:0x38].split(b"\0")[0]
            packed = data[start:start + size]
            if len(packed) != size or kind not in (b"gzip", b"zstd"):
                raise Refused(f"a packed kernel that is cut off, or packed with {kind!r}")
            # The build puts the length of the unpacked kernel behind the zstd frame, inside the size.
            data = gzip.decompress(packed) if kind == b"gzip" else zstd.ZstdDecompressor().decompress(packed)
        elif is_image(data):
            # A kernel for UEFI is a program itself, but none with another kernel inside.
            return data
        elif data[:2] == b"MZ" and (inner := section(data, b".linux")):
            data = inner
        else:
            break
    raise Refused("no arm64 kernel in it")


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    try:
        kernel = unpacked(pathlib.Path(sys.argv[1]).read_bytes())
    except (Refused, OSError, EOFError, struct.error, zstd.ZstdError) as e:
        sys.exit(f"kernel-image: {sys.argv[1]}: {e}")
    pathlib.Path(sys.argv[2]).write_bytes(kernel)
    print(f"kernel-image: {len(kernel)} bytes")


if __name__ == "__main__":
    main()
