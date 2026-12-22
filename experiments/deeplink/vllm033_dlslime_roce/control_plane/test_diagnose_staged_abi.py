from contextlib import redirect_stderr
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from diagnose_staged_abi import category, launch


class DiagnosticTrace(unittest.TestCase):
    def test_traces_audited_catch_without_raw_filename_or_message(self):
        source=b"""import sys
def try_read():
    raise PermissionError(13,'hidden original detail','/opt/deeplink/role.py')
def main():
    try:
        try_read()
    except PermissionError:
        sys.exit(2)
main()
"""
        with TemporaryDirectory() as scratch:
            p=Path(scratch)/"probe.py"
            p.write_bytes(source)
            captured=StringIO()
            before=sys.path[:]
            with patch("diagnose_staged_abi._PROBE_SHA",sha256(source).hexdigest()),redirect_stderr(captured):
                with self.assertRaises(SystemExit) as stopped:
                    launch(str(p),[])
            self.assertEqual(stopped.exception.code,2)
            self.assertEqual(sys.path,before)
            document=json.loads(captured.getvalue())
            self.assertEqual(document["path_category"],"role-program")
            self.assertEqual(document["errno"],13)
            self.assertEqual(document["frames"][-1]["function"],"try_read")
            self.assertNotIn(str(p),captured.getvalue())
            self.assertNotIn("/opt/deeplink/role.py",captured.getvalue())
            self.assertNotIn("hidden original detail",captured.getvalue())

    def test_trace_does_not_execute_modified_probe(self):
        with TemporaryDirectory() as scratch:
            p=Path(scratch)/"probe.py"
            p.write_text("raise AssertionError('must not run')\n")
            with self.assertRaisesRegex(SystemExit,"unexpected audited probe bytes"):
                launch(str(p),[])

    def test_unknown_file_and_private_cache_are_category_only(self):
        self.assertEqual(category("/home/sensitive/thing",{}),"other-absolute-path")
        self.assertEqual(category("/root/token",{}),"root-home")
        self.assertEqual(category("/tmp/private-uuid/cache.cfg",{}),"private-tmp-content")


if __name__=="__main__":
    unittest.main()
