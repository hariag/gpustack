import tempfile
import unittest
from pathlib import Path

import install_oci


class TestWheelGate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.file = self.dir / "gpustack_higress_plugins-test-py3-none-any.whl"
        self.file.write_bytes(b"locked fixture")
        self.inputs = {
            "review_version": "test",
            "deterministic_review_wheel_sha256": install_oci.digest(self.file),
        }

    def test_exact_wheel_name_and_hash_are_required(self):
        self.assertEqual(install_oci.verify_wheel(self.dir, self.inputs), self.file)
        self.file.rename(self.dir / "other.whl")
        with self.assertRaisesRegex(ValueError, "content does not match lock"):
            install_oci.verify_wheel(self.dir, self.inputs)

    def test_tampered_wheel_is_rejected_before_install(self):
        self.file.write_bytes(b"different fixture")
        with self.assertRaisesRegex(ValueError, "content does not match lock"):
            install_oci.verify_wheel(self.dir, self.inputs)
