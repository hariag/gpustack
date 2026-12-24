"""Loopback OpenAI worker fixture shared without importing the sidecar."""

import json
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread


@contextmanager
def engine(role):
    calls = []
    state = {"model": "m", "status": 200, "transfer": True}

    class Handler(BaseHTTPRequestHandler):
        def reply(self, data, content_type="application/json"):
            self.send_response(state["status"])
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            self.reply(json.dumps({"data": [{"id": state["model"]}]}).encode())

        def do_POST(self):
            data = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            calls.append((data, self.headers.get("X-Request-Id")))
            result = {"id": role}
            if role == "P" and state["transfer"]:
                result["kv_transfer_params"] = {
                    "do_remote_prefill": True,
                    "remote_engine_id": "p1",
                    "remote_block_ids": [1],
                }
            if data.get("stream"):
                self.reply(
                    state.get(
                        "stream_body", b'data: {"id":"stream"}\n\ndata: [DONE]\n\n'
                    ),
                    "text/event-stream",
                )
            else:
                self.reply(json.dumps(result).encode())

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", calls, state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)
