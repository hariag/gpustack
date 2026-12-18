import os
import shutil
import subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread

import pytest

_SCRIPT = Path(__file__).parents[2] / "pack/rootfs/etc/s6-overlay/scripts/base.sh"
_PATH = "/v2/usage/gateway-metrics"


@pytest.mark.skipif(
    not shutil.which("bash") or not shutil.which("curl"),
    reason="requires bash and curl",
)
@pytest.mark.parametrize(("statuses", "success"), [([404, 405], True), ([200], False)])
def test_local_http_gate_checks_exact_status_before_its_deadline(statuses, success):
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            requests.append((self.path, tuple(self.headers.keys())))
            code = statuses[min(len(requests) - 1, len(statuses) - 1)]
            self.send_response(code)
            self.send_header("Content-Length", "0")
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as listener:
        thread = Thread(target=listener.serve_forever)
        thread.start()
        try:
            result = subprocess.run(
                [
                    "bash",
                    "-c",
                    'source "$1"; '
                    'waitForLocalHTTPStatus ingest "$2" "$3" 405 "$((SECONDS + 4))"',
                    "gateway-test",
                    str(_SCRIPT),
                    str(listener.server_address[1]),
                    _PATH,
                ],
                capture_output=True,
                check=False,
                timeout=8,
                env={
                    **os.environ,
                    "http_proxy": "http://127.0.0.1:1",
                    "no_proxy": "",
                },
            )
        finally:
            listener.shutdown()
            thread.join(timeout=2)
    assert (result.returncode == 0) is success
    assert len(requests) >= 2
    assert all(
        path == _PATH and "Authorization" not in headers for path, headers in requests
    )
    if not success:
        assert b"expected HTTP 405" in result.stderr
