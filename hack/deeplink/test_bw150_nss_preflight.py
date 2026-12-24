"""Exercise the strict role NSS gate without importing Torch or GPUStack."""

import ast
import os
import pwd
import unittest
from pathlib import Path
from unittest.mock import patch


def _guard(index):
    root = Path(__file__).resolve().parents[2]
    path = root / "gpustack/worker/backends/deeplink_bw150.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    preflight = next(
        node.value.value
        for node in tree.body
        if isinstance(node, ast.Assign)
        and any(
            isinstance(target, ast.Name) and target.id == "PREFLIGHT"
            for target in node.targets
        )
    )
    parsed = ast.parse(preflight)
    cdi = next(
        node
        for node in parsed.body
        if isinstance(node, ast.If) and "expected_index" in ast.unparse(node.test)
    )
    gate = cdi.body[index]
    assert isinstance(gate, (ast.Try, ast.If))
    return compile(ast.Module(body=[gate], type_ignores=[]), "<nss-gate>", "exec")


class TestBW150NSSPreflight(unittest.TestCase):
    def test_missing_uid_fails_with_actionable_error(self):
        with (
            patch.object(os, "geteuid", return_value=1000),
            patch.object(pwd, "getpwuid", side_effect=KeyError(1000)) as lookup,
            self.assertRaisesRegex(RuntimeError, "NSS passwd identity"),
        ):
            exec(_guard(0), {"os": os, "pwd": pwd})
        lookup.assert_called_once_with(1000)

    def test_resolvable_uid_passes_identity_gate(self):
        with (
            patch.object(os, "geteuid", return_value=1000),
            patch.object(pwd, "getpwuid", return_value=object()) as lookup,
        ):
            exec(_guard(0), {"os": os, "pwd": pwd})
        lookup.assert_called_once_with(1000)

    def test_untraversable_device_directory_fails_with_actionable_error(self):
        with (
            patch.object(os, "access", return_value=False) as access,
            self.assertRaisesRegex(RuntimeError, "DRM directory is not traversable"),
        ):
            exec(_guard(1), {"os": os})
        access.assert_called_once_with("/dev/dri", os.X_OK)

    def test_traversable_device_directory_passes_gate(self):
        with patch.object(os, "access", return_value=True) as access:
            exec(_guard(1), {"os": os})
        access.assert_called_once_with("/dev/dri", os.X_OK)
