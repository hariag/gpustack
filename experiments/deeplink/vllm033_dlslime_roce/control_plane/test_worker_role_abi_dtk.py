"""A vendor-local suffix is allowed only for the one previously reviewed build."""
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from worker_role_abi import (
    _DTK_DIST,_DTK_STAGED_IMAGE,select_vllm_version,verify_reviewed_bytes,
)


class ExactBW150ABI(unittest.TestCase):
    def test_stock_exact_version_still_passes(self):
        self.assertFalse(select_vllm_version("0.33.0",None))

    def test_default_does_not_accept_vendor_local_suffix(self):
        with self.assertRaisesRegex(RuntimeError,"does not match reviewed"):
            select_vllm_version(_DTK_DIST,None)

    def test_only_pinned_distribution_and_image_pair_can_enter(self):
        self.assertTrue(select_vllm_version(_DTK_DIST,_DTK_STAGED_IMAGE))
        for version,image in (
            ("0.33.0",_DTK_STAGED_IMAGE),
            ("0.33.0+dtk2610",_DTK_STAGED_IMAGE),
            (_DTK_DIST,"sha256:"+"9"*64),
            (_DTK_DIST,"sha256:0026005daac3c48a58f7563224775c10fefe0e7567eb3b00d85b997b6f154b6d"),
            (_DTK_DIST,_DTK_STAGED_IMAGE[:-1]),
        ):
            with self.assertRaisesRegex(RuntimeError,"not the exact reviewed"):
                select_vllm_version(version,image)

    def test_content_pin_checks_actual_bytes(self):
        with TemporaryDirectory() as directory:
            path=Path(directory).resolve()/"METADATA"
            content=b"Version: 0.33.0+reviewed\n"
            path.write_bytes(content)
            expected=sha256(content).hexdigest()
            verify_reviewed_bytes(path,expected)
            path.write_bytes(content+b"changed")
            with self.assertRaisesRegex(RuntimeError,"bytes differ"):
                verify_reviewed_bytes(path,expected)


if __name__=="__main__":
    unittest.main()
