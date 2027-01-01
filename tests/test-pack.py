#!/usr/bin/env python3
"""test-pack.py: pack.py cuts as the format's test vector says, and the layout holds the disk."""
import hashlib
import importlib.util
import io
import json
import pathlib
import subprocess
import sys
import tempfile
import unittest
from compression import zstd

sys.dont_write_bytecode = True
PACK = pathlib.Path(__file__).resolve().parent.parent / "shared/tools/pack.py"
spec = importlib.util.spec_from_file_location("pack", PACK)
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)
VECTOR = [39127, 68918, 65744, 81265, 67857, 27504, 92550, 137156, 81042, 73836, 73784, 76240, 35945, 76021, 77821, 104879,
          66285, 85169, 79632, 71647, 72248, 95961, 74558, 19142, 91676, 86106, 91520, 70464, 13055]


def splitmix(size, state=1):
    out, top = bytearray(), (1 << 64) - 1
    while len(out) < size:
        state = z = (state + 0x9E3779B97F4A7C15) & top
        z = ((z ^ (z >> 30)) * 0xBF58476D1CE4E5B9) & top
        z = ((z ^ (z >> 27)) * 0x94D049BB133111EB) & top
        out += (z ^ (z >> 31)).to_bytes(8, "little")
    return bytes(out)


class Pack(unittest.TestCase):
    def test_vector(self):
        self.assertEqual([hex(int(pack.GEAR[i])) for i in (0, 1, 255)], ["0x427b73d0ad7f700", "0x6f304d95de6ac0ef", "0xef66f45a482bad42"])
        self.assertEqual([len(c) for c in pack.chunks(io.BytesIO(splitmix(2 << 20)))], VECTOR)

    def test_pieces(self):
        """The cuts do not depend on how the file was read."""
        data = splitmix(3 << 20) + bytes(5 << 20) + splitmix(1 << 20, 7)
        whole = [len(c) for c in pack.chunks(io.BytesIO(data))]
        pack.BLOCK, block = 8191, pack.BLOCK
        self.addCleanup(setattr, pack, "BLOCK", block)
        self.assertEqual([len(c) for c in pack.chunks(io.BytesIO(data))], whole)

    def test_marks(self):
        """Hashing in small parts, and not hashing zeros, finds the same marks as the hash over everything at once."""
        self.assertGreaterEqual(int(pack.hashes(pack.numpy.zeros(64, dtype=pack.numpy.uint8))[-1]), 1 << (64 - pack.LATE))
        noise = splitmix(1 << 20)
        for data in (noise, noise[:pack.SPAN + 1], noise[:70], noise[:5], b"", bytes(1 << 18), bytes(pack.SPAN * 3 - 40) + noise[:99999] + bytes(200000) + noise[:7]):
            data = pack.numpy.frombuffer(data, dtype=pack.numpy.uint8)
            h = [int(x) for x in pack.hashes(data)] if len(data) > 64 else []
            wanted = [(i, x >> (64 - pack.EARLY) == 0) for i, x in enumerate(h) if i >= 63 and x >> (64 - pack.LATE) == 0]
            marks, early = pack.marks_in(data)
            self.assertEqual([(int(m), bool(e)) for m, e in zip(marks, early, strict=True) if m >= 63], wanted)

    def test_layout(self):
        with tempfile.TemporaryDirectory() as t:
            image, out = pathlib.Path(t, "image"), pathlib.Path(t, "layout")
            image.mkdir()
            files = {"golden.raw": splitmix(1 << 20) + bytes(3 << 20), "vmlinuz": b"kernel", "initrd.img": b"initrd"}
            for name, data in files.items():
                (image / name).write_bytes(data)
            (image / "boot_cmdline").write_text("root=/dev/vda1\n")
            sums = {k: hashlib.sha256(files[f]).hexdigest() for k, f in (("rootfs", "golden.raw"), ("kernel", "vmlinuz"), ("initrd", "initrd.img"))}
            record = {"recipe_commit": "a" * 40, "agent_version": "1.2.3", "agent_sha256": "b" * 64} | {f"{k}_sha256": v for k, v in sums.items()}
            (image / "sources.json").write_text(json.dumps(record))
            texts = {"description": "What it is, in a sentence.", "licences": "MIT AND ISC", "source": "https://example.com/x"}
            run = [sys.executable, PACK, "--image", image, "--name", "x-1", "--version", "2026-01-02", "--os-version", "12.3", "--created", "1767312000",
                   *(a for k, v in texts.items() for a in (f"--{k}", v)), "--out"]
            digest = subprocess.run([*run, out], check=True, capture_output=True, text=True).stdout.strip()

            def blob(entry):
                data = (out / "blobs/sha256" / entry["digest"].removeprefix("sha256:")).read_bytes()
                self.assertEqual((hashlib.sha256(data).hexdigest(), len(data)), (entry["digest"].removeprefix("sha256:"), entry["size"]))
                return data
            top = json.loads((out / "index.json").read_text())["manifests"][0]
            self.assertEqual(top["digest"], digest)
            index = json.loads(blob(top))
            self.assertEqual({k: index["annotations"][f"org.opencontainers.image.{k}"] for k in ("description", "licenses", "source")},
                             {"licenses" if k == "licences" else k: v for k, v in texts.items()})
            entry = index["manifests"][0]
            self.assertEqual(entry["platform"], {"architecture": "amd64", "os": "linux", "os.version": "12.3"})
            variant = json.loads(blob(entry))
            disk, _, kernel, initrd = (blob(e) for e in variant["layers"])
            self.assertEqual((zstd.decompress(disk), kernel, initrd), tuple(files.values()))
            self.assertEqual(json.loads(blob(variant["config"]))["layers"]["rootfs"], {"digest": f"sha256:{sums['rootfs']}", "size": 4 << 20})
            again = subprocess.run([*run, pathlib.Path(t, "again")], check=True, capture_output=True, text=True).stdout.strip()
            self.assertEqual(again, digest)
            for name, value in (("description", ""), ("description", "x" * 513), ("licences", " "), ("source", "")):
                refused = subprocess.run([*run, pathlib.Path(t, "refused"), f"--{name}", value], check=False, capture_output=True, text=True)
                self.assertEqual((refused.returncode, refused.stderr), (1, f"pack: the {name} must have 1 to 512 characters\n"))
            (image / "vmlinuz").write_bytes(b"other")
            self.assertNotEqual(subprocess.run([*run, pathlib.Path(t, "third")], check=False, capture_output=True).returncode, 0)


if __name__ == "__main__":
    unittest.main()
