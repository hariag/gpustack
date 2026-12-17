"""Offline artifact byte verification; synthetic files are never live evidence."""

from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import review_runtime_artifacts as artifacts
import stage_c500_lmcache_layout as lmcache


def _pin(label: str, value: bytes) -> artifacts.Pin:
    return artifacts.Pin(label, sha256(value).hexdigest(), len(value))


class ArtifactReviewTest(unittest.TestCase):
    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name)

    def _file(self, name, value):
        path = self.root / name
        path.write_bytes(value)
        return path

    def test_checked_in_patch_matches_immutable_pin(self):
        result, _ = artifacts._checked(artifacts._PATCH, artifacts._UCX_PATCH)
        self.assertEqual(result["sha256"], artifacts._UCX_PATCH.digest)

    def test_ucx_stages_are_distinct_and_never_authorize(self):
        source = self._file("source", b"synthetic source")
        release = self._file("release", b"synthetic release")
        libucs = self._file("libucs", b"synthetic rebuilt library")
        with (
            patch.object(artifacts, "_UCX_SOURCE", _pin("source", source.read_bytes())),
            patch.object(
                artifacts, "_UCX_RELEASE", _pin("release", release.read_bytes())
            ),
            patch.object(artifacts, "_UCS_LAB", _pin("libucs", libucs.read_bytes())),
        ):
            inputs = artifacts.verify_ucx(source, release)
            complete = artifacts.verify_ucx(source, release, libucs)
            self.assertEqual(inputs["stage"], "inputs_only")
            self.assertEqual(complete["stage"], "inputs_and_lab_libucs")
            self.assertEqual(len(inputs["components"]), 3)
            self.assertEqual(len(complete["components"]), 4)
            self.assertFalse(complete["oci_manifest_verified"])
            self.assertFalse(complete["runtime_or_deployment_verified"])
            libucs.write_bytes(b"synthetic changed library")
            with self.assertRaisesRegex(
                artifacts.ArtifactError, "libucs: SHA-256 mismatch"
            ):
                artifacts.verify_ucx(source, release, libucs)

    def test_valid_shape_and_exact_generated_lmcache_file(self):
        original_bytes = (
            b"def legacy():\n    try:\n        return 'old'\n" + lmcache.OLD.encode()
        )
        overlay_bytes = original_bytes.replace(
            lmcache.OLD.encode(), lmcache.NEW.encode()
        )
        original = self._file("original.py", original_bytes)
        overlay = self._file("overlay.py", overlay_bytes)
        with (
            patch.object(lmcache, "SOURCE_SHA", sha256(original_bytes).hexdigest()),
            patch.object(lmcache, "OVERLAY_SHA", sha256(overlay_bytes).hexdigest()),
        ):
            result = artifacts.verify_lmcache(original, overlay)
            self.assertEqual(result["stage"], "replayed_overlay")
            self.assertFalse(result["oci_manifest_verified"])
            self.assertEqual(
                result["components"][1]["sha256"], sha256(overlay_bytes).hexdigest()
            )
            # The function is only compiled; no vLLM import was required in this test.
            self.assertNotIn("vllm", sys.modules)
            with patch.object(lmcache, "build_overlay", return_value=b"not exact"):
                with self.assertRaisesRegex(artifacts.ArtifactError, "replay differs"):
                    artifacts.verify_lmcache(original, overlay)
            overlay.write_bytes(overlay_bytes.replace(b"alias=%s", b"alias=XX"))
            with self.assertRaisesRegex(artifacts.ArtifactError, "SHA-256 mismatch"):
                artifacts.verify_lmcache(original, overlay)

    def test_unpinned_vendor_source_is_refused(self):
        original = self._file("original.py", b"unreviewed vendor revision")
        overlay = self._file("overlay.py", b"unreviewed overlay")
        with self.assertRaisesRegex(
            artifacts.ArtifactError, "vendor_utils: SHA-256 mismatch"
        ):
            artifacts.verify_lmcache(original, overlay)

    def test_nonfiles_symlinks_and_bounds_fail_closed(self):
        real = self._file("data", b"test")
        pin = _pin("fixture", b"test")
        with self.assertRaises(artifacts.ArtifactError):
            artifacts._checked(self.root, pin)
        self._file("too-large", b"beyond pin limit")
        with self.assertRaisesRegex(artifacts.ArtifactError, "invalid file size"):
            artifacts._checked(self.root / "too-large", pin)
        if os.name != "nt":
            symlink = self.root / "alias"
            symlink.symlink_to(real)
            with self.assertRaisesRegex(
                artifacts.ArtifactError, "expected a regular file"
            ):
                artifacts._checked(symlink, pin)
            fifo = self.root / "fifo"
            os.mkfifo(fifo)
            with self.assertRaisesRegex(
                artifacts.ArtifactError, "expected a regular file"
            ):
                artifacts._checked(fifo, pin)

    def test_cli_never_emits_success_receipt_for_changed_bytes(self):
        script = Path(artifacts.__file__)
        unreviewed = self._file("private-input-label", b"unexpected bytes")
        response = subprocess.run(
            [
                sys.executable,
                "-B",
                str(script),
                "ucx",
                "--source",
                str(unreviewed),
                "--release",
                str(unreviewed),
            ],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        self.assertEqual(response.returncode, 2)
        self.assertEqual(response.stdout, "")
        self.assertIn("ucx_source_release: SHA-256 mismatch", response.stderr)
        self.assertNotIn(str(unreviewed), response.stderr)
        self.assertNotIn("private-input-label", response.stderr)

    def test_receipt_is_path_independent(self):
        file = self._file("name-1", b"abc")
        copy = self._file("name-2", b"abc")
        pin = _pin("fixture", b"abc")
        a, _ = artifacts._checked(file, pin)
        b, _ = artifacts._checked(copy, pin)
        self.assertEqual(json.dumps(a, sort_keys=True), json.dumps(b, sort_keys=True))


if __name__ == "__main__":
    unittest.main()
