import hashlib
import io
import json
import unittest
import warnings
import zipfile
from pathlib import Path

from derive_wheel import NAME, PLUGIN, derive, digest, read_wheel, records

WASM = b"\0asm\x01\0\0\0fixed"
STOCK_MODULE = f"{NAME}/plugins/{PLUGIN}/1.5.2/plugin.wasm"
NEW_MODULE = f"{NAME}/plugins/{PLUGIN}/1.5.3-hariag.1/plugin.wasm"
ROOT = Path(__file__).resolve().parent


def make_stock(extra=None, latest="1.5.2"):
    info = f"{NAME}-0.6.0.dist-info"
    manifest = {
        "version": "0.6.0",
        "plugins": {
            PLUGIN: {"latest": latest, "versions": ["1.5.2"], "source": "local"},
            "other": {"latest": "4.0.0", "source": "remote"},
        },
    }
    data = {
        f"{NAME}/manifest.json": json.dumps(manifest).encode(),
        f"{NAME}/server.py": b"api = 1\n",
        STOCK_MODULE: b"\0asm\x01\0\0\0stock",
        f"{NAME}/plugins/other/4.0.0/plugin.wasm": b"\0asm\x01\0\0\0unchanged",
        f"{info}/METADATA": b"Metadata-Version: 2.3\nName: gpustack-higress-plugins\n"
                            b"Version: 0.6.0\nRequires-Dist: uvicorn>=0.32.1\n\nreadme\n",
        f"{info}/WHEEL": b"Wheel-Version: 1.0\nRoot-Is-Purelib: true\nTag: py3-none-any\n",
        f"{info}/RECORD": b"legacy\n",
    }
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as z:
        for name, payload in data.items():
            z.writestr(name, payload)
        if extra:
            z.writestr(extra, b"x")
    stock = out.getvalue()
    lock = json.loads((ROOT / "inputs.lock.json").read_text())
    lock["stock_wheel_sha256"] = digest(stock)
    return stock, lock


class ReviewWheelTests(unittest.TestCase):
    def test_reproducible_derivation_preserves_old_and_unrelated_modules(self):
        stock, lock = make_stock()
        one = derive(stock, WASM, lock)
        two = derive(stock, WASM, lock)
        self.assertEqual(one, two)
        files = read_wheel(one)
        self.assertEqual(files[STOCK_MODULE], read_wheel(stock)[STOCK_MODULE])
        self.assertEqual(files[NEW_MODULE][0], WASM)
        self.assertEqual(files[f"{NAME}/server.py"], read_wheel(stock)[f"{NAME}/server.py"])
        other = f"{NAME}/plugins/other/4.0.0/plugin.wasm"
        self.assertEqual(files[other], read_wheel(stock)[other])
        manifest = json.loads(files[f"{NAME}/manifest.json"][0])
        self.assertEqual(manifest["version"], "0.6.0+hariag.2")
        self.assertEqual(manifest["plugins"][PLUGIN]["versions"], ["1.5.3-hariag.1", "1.5.2"])
        self.assertEqual(manifest["plugins"][PLUGIN]["latest"], "1.5.3-hariag.1")
        info = f"{NAME}-0.6.0+hariag.2.dist-info"
        self.assertIn(b"Version: 0.6.0+hariag.2\n", files[info + "/METADATA"][0])
        self.assertIn(b"Requires-Dist: uvicorn>=0.32.1\n\nreadme\n",
                      files[info + "/METADATA"][0])
        self.assertEqual(files[info + "/RECORD"][0], records(files, info + "/RECORD"))
        self.assertNotIn(f"{NAME}-0.6.0.dist-info/RECORD", files)
        meta = files[NEW_MODULE.replace("plugin.wasm", "metadata.txt")][0]
        self.assertIn(hashlib.md5(WASM, usedforsecurity=False).hexdigest().encode(), meta)

    def test_rejects_wrong_official_sha_and_non_wasm(self):
        stock, lock = make_stock()
        with self.assertRaisesRegex(ValueError, "SHA256 mismatch"):
            derive(stock + b"x", WASM, lock)
        with self.assertRaisesRegex(ValueError, "invalid WebAssembly"):
            derive(stock, b"not wasm", lock)

    def test_rejects_duplicate_traversing_and_premature_review_paths(self):
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            for path in ("../traversal", f"{NAME}/server.py", NEW_MODULE):
                with self.subTest(path=path):
                    stock, lock = make_stock(extra=path)
                    with self.assertRaises(ValueError):
                        derive(stock, WASM, lock)

    def test_rejects_stock_manifest_drift(self):
        stock, lock = make_stock(latest="wrong")
        with self.assertRaisesRegex(ValueError, "unexpected stock manifest"):
            derive(stock, WASM, lock)


if __name__ == "__main__":
    unittest.main()
