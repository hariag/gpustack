"""Offline preparation should work without loading the inference server."""

import os
from pathlib import Path
import subprocess
import sys
import textwrap


def test_download_tools_help_is_standalone():
    script = textwrap.dedent(
        """
        import sys
        from tokenflash.main import main
        sys.argv = ["tokenflash", "download-tools", "--help"]
        try:
            main()
        except SystemExit as exc:
            if exc.code:
                raise
        else:
            raise AssertionError("help did not exit")
        for name in (
            "tokenflash.cmd.start", "tokenflash.worker.worker",
            "tokenflash.server.server", "transformers", "openai"
        ):
            assert name not in sys.modules, name
        """
    )
    root = Path(__file__).resolve().parents[2]
    result = subprocess.run(
        [sys.executable, "-c", script],
        cwd=root,
        env={**os.environ, "PYTHONPATH": str(root)},
        text=True,
        capture_output=True,
        timeout=60,
        check=True,
    )
    assert "--save-archive" in result.stdout
    assert "--load-archive" in result.stdout
    assert "offline" in result.stdout


def test_worker_public_import_still_returns_the_worker_class():
    from tokenflash.worker import Worker
    from tokenflash.worker.worker import Worker as WorkerImplementation

    assert Worker is WorkerImplementation
