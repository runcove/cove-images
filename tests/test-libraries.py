#!/usr/bin/env python3
"""test-libraries.py: libraries.py finds a library's texts, and refuses a gap, a changed package and other pins.

Made-up packages in memory; no network. The last test looks at the committed file.
"""
import base64
import hashlib
import importlib.util
import io
import pathlib
import sys
import tarfile
import unittest
import zipfile

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("libraries", pathlib.Path(__file__).resolve().parent.parent / "licences/libraries.py")
lib = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lib)
MIT = b"Copyright (c) someone\n\nPermission is hereby granted, free of charge, to any person\n"
APACHE = b"Apache License\nVersion 2.0\n\nTERMS AND CONDITIONS FOR USE\n"
POINTER = b"Licensed under the Apache License, Version 2.0: https://www.apache.org/licenses/LICENSE-2.0\n"


def crate(files, licence="MIT", repository="https://github.com/x/one"):
    files = {"Cargo.toml": f'[package]\nname = "one"\nlicense = "{licence}"\nrepository = "{repository}"\n'.encode(),
             ".cargo_vcs_info.json": b'{"git": {"sha1": "c0"}, "path_in_vcs": "sub"}', **files}
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(f"one-1.0.0/{name}")
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


def nothing(_url, _sha=None, missing_ok=False):
    assert missing_ok
    return None


def texts(data, get=nothing, exceptions=None):
    declared, files, place = lib.crate_files(data)
    return lib.texts_of(get, "one", "1.0.0", declared, files, place, exceptions or {}, set())


class Libraries(unittest.TestCase):
    def test_texts_of_a_package(self):
        inside = crate({"LICENSE": b"\xef\xbb\xbf" + MIT.replace(b"\n", b"\r\n"), "c/zlib/COPYING": APACHE, "tests/LICENSE": b"of a test", "src/license.rs": b"code"})
        self.assertEqual(texts(inside), ("package", [MIT, APACHE]))

    def test_text_from_the_repository_at_the_crates_commit(self):
        def get(url, _sha=None, missing_ok=False):
            return MIT if url == "https://raw.githubusercontent.com/x/one/c0/LICENSE-MIT" else nothing(url, missing_ok=missing_ok)
        self.assertEqual(texts(crate({}), get), ("repository", [MIT]))

    def test_gap_is_refused(self):
        for data in (crate({}), crate({"LICENSE": POINTER}, "Apache-2.0"), crate({"LICENSE": MIT}, "MIT AND Apache-2.0")):
            with self.assertRaisesRegex(lib.Gap, "one 1.0.0 has no text for"):
                texts(data)

    def test_exception_says_what_upstream_states(self):
        source, given = texts(crate({}), exceptions={("one", "1.0.0"): ("", "", "only the word MIT")})
        self.assertEqual((source, given), ("exception", [b"one 1.0.0: only the word MIT\n"]))

    def test_licence_written_in_markdown(self):
        text = b"Apache License\n==============\n\n_Version 2.0, January 2004_\n\n### Terms and Conditions for use, reproduction\n"
        self.assertEqual(lib.kinds(text), {"Apache-2.0"})
        self.assertEqual(lib.kinds(POINTER), set())

    def test_declared_licence(self):
        have = {"MIT", "BSD"}
        for declared, answer in {"MIT": True, "Apache-2.0": False, "MIT/Apache-2.0": True, "MIT AND Apache-2.0": False,
                                 "(MIT OR Apache-2.0) AND BSD-3-Clause": True, "Apache-2.0 WITH LLVM-exception OR MIT": True,
                                 "Apache-2.0 OR MIT AND Zlib": False}.items():
            self.assertEqual(lib.enough(declared, have), answer, declared)

    def test_go_module(self):
        out = io.BytesIO()
        with zipfile.ZipFile(out, "w") as z:
            z.writestr("example.com/One@v1.0.0/LICENSE", MIT)
            z.writestr("example.com/One@v1.0.0/one.go", "package one")
        lines = "".join(f"{hashlib.sha256(d).hexdigest()}  example.com/One@v1.0.0/{n}\n" for n, d in (("LICENSE", MIT), ("one.go", b"package one")))
        right = "h1:" + base64.b64encode(hashlib.sha256(lines.encode()).digest()).decode()
        self.assertEqual(lib.go_zip(out.getvalue(), "example.com/One", "v1.0.0", right), {"LICENSE": MIT})
        with self.assertRaisesRegex(lib.Gap, "does not have its checksum"):
            lib.go_zip(out.getvalue(), "example.com/One", "v1.0.0", "h1:other")
        self.assertEqual(lib.go_escape("example.com/One"), "example.com/!one")

    def test_go_module_list(self):
        listing = "one: go1.27.5\n\tpath\tx\n\tmod\tx\tv1\n\tdep\ta\tv1\th1:a\n\tdep\tb\tv1\n\tdep\tc\tv1\n\t=>\td\tv2\th1:d\n\tbuild\tCGO_ENABLED=0\n"
        self.assertEqual(lib.go_modules(listing, "b v1 h1:b\n"), ("go1.27.5", [("a", "v1", "h1:a"), ("b", "v1", "h1:b"), ("d", "v2", "h1:d")]))
        with self.assertRaisesRegex(lib.Gap, "b v1 has no checksum"):
            lib.go_modules(listing, "")
        # A module of the program's own source has no checksum; one of somebody else needs it.
        self.assertEqual(lib.go_modules(listing + "\tdep\tx/api\t(devel)\n", "b v1 h1:b\n"), lib.go_modules(listing, "b v1 h1:b\n"))
        with self.assertRaisesRegex(lib.Gap, "y/api .devel. has no checksum"):
            lib.go_modules(listing + "\tdep\ty/api\t(devel)\n", "b v1 h1:b\n")

    def test_source_of_vault(self):
        self.assertEqual(lib.source_of("https://releases.hashicorp.com/vault/1.2.3/vault_1.2.3_linux_amd64.zip"),
                         ("v1.2.3", "https://codeload.github.com/hashicorp/vault/tar.gz/refs/tags/v1.2.3"))

    def test_a_feature_that_came_later(self):
        self.assertEqual(lib.newer_options("mise", '[features]\nnix = [\n  "dep:x",\n]\n'), ["--features", "nix"])
        self.assertEqual(lib.newer_options("mise", '[features]\ndefault = ["nix"]\n'), [])
        self.assertEqual(lib.newer_options("other", "nix = []\n"), [])

    def test_packed_file_and_pins(self):
        name = lib.identity(MIT)
        pins = {"bat": ("url", "5" * 64), "btop": ("url", "6" * 64)}

        def packed(ids=(name,), given=None):
            return lib.pack([("bat", "v1", "5" * 64)], [("bat", "one", "1.0.0", "MIT", "package", list(ids))], given or {name: MIT})
        lib.check(packed(), pins)
        for data, other, why in ((packed(()), pins, "one 1.0.0 in bat has no text"), (packed(["0" * 16]), pins, "has no text"),
                                 (packed(given={name: APACHE}), pins, "was changed"), (packed()[:-9], pins, "cannot be read"),
                                 (packed(), {"bat": ("url", "7" * 64)}, "no licence texts for the pinned bat"),
                                 (packed(), pins | {"gh": ("url", "7" * 64)}, "no licence texts for the pinned gh"),
                                 (packed(), pins | {"new": ("url", "7" * 64)}, "new is a new program")):
            with self.assertRaisesRegex(lib.Gap, why):
                lib.check(data, other)

    def test_committed_file_fits_the_pins(self):
        lib.check((lib.PINS / lib.NAME).read_bytes(), lib.pinned())


if __name__ == "__main__":
    unittest.main()
