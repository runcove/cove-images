#!/usr/bin/env python3
"""test-large-libraries.py: what shared/large/libraries.py adds: npm packages, the ready-made Python, the pins. No network."""
import importlib.util
import io
import pathlib
import sys
import tarfile
import unittest

sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("large", pathlib.Path(__file__).resolve().parent.parent / "shared/large/libraries.py")
lib = importlib.util.module_from_spec(spec)
spec.loader.exec_module(lib)
MIT = b"Permission is hereby granted, free of charge\n"


class Large(unittest.TestCase):
    def test_npm_packages_and_linked_texts(self):
        out = io.BytesIO()
        with tarfile.open(fileobj=out, mode="w:gz") as tar:
            for name, data in (("dist/node_modules/one/package.json", b'{"name": "one", "version": "1.0.0", "license": "MIT"}'),
                               ("dist/node_modules/one/LICENSE", MIT), ("dist/node_modules/@a/two/package.json", b'{"name": "@a/two", "version": "2.0.0", "license": "MIT"}')):
                info = tarfile.TarInfo(name)
                info.size = len(data)
                tar.addfile(info, io.BytesIO(data))
            link = tarfile.TarInfo("dist/node_modules/@a/two/LICENSE")
            link.type, link.linkname = tarfile.LNKTYPE, "dist/node_modules/one/LICENSE"
            tar.addfile(link)
        found = {(n, v): how(None) for n, v, how in lib.npm_packages(out.getvalue())}
        self.assertEqual(found, {(n, v): ("MIT", {"LICENSE": MIT}, None) for n, v in (("one", "1.0.0"), ("@a/two", "2.0.0"))})

    def test_python_of_another_release_is_refused(self):
        url = "https://example.com/1/cpython-3.0.0%2B1-x86_64-unknown-linux-gnu-install_only_stripped.tar.gz"
        with self.assertRaisesRegex(lib.base.Gap, "does not have the pinned cpython-3.0.0.1"):
            lib.python_parts(url, "5" * 64, lambda _url: f"{'6' * 64}  {url.rsplit('/', 1)[1].replace('%2B', '+')}\n".encode())

    def test_a_new_pin_needs_new_texts(self):
        data, pins = (lib.base.PINS / lib.base.NAME).read_bytes(), lib.pinned()
        lib.base.check(data, pins)
        for name in ("pnpm", "python", "rust", "rustup"):
            with self.assertRaisesRegex(lib.base.Gap, f"no licence texts for the pinned {name}$"):
                lib.base.check(data, pins | {name: (pins[name][0], "7" * 64)})


if __name__ == "__main__":
    unittest.main()
