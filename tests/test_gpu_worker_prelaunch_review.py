import unittest
from types import SimpleNamespace

from gpustack.worker.organization_gpu_prelaunch import (
    GPUWorkerPrelaunchDenied,
    require_protected_prelaunch,
)


class Client:
    def __init__(self, status, body):
        self.status = status
        self.body = body
        self.calls = []
        self.http_client = self

    def get_httpx_client(self):
        return self

    def post(self, path, **kwargs):
        self.calls.append((path, kwargs))
        return SimpleNamespace(status_code=self.status, json=lambda: self.body)


class WorkerPrelaunchReviewTest(unittest.TestCase):
    def test_allow_requires_exact_server_answer(self):
        client = Client(200, {"approved": True})
        require_protected_prelaunch(client, {"lease_id": "review-selected"})
        self.assertEqual(len(client.calls), 1)
        self.assertFalse(client.calls[0][1]["follow_redirects"])

    def test_no_fallback_or_proof_disclosure(self):
        for status, body in (
            (302, {"approved": True}),
            (404, {"approved": True}),
            (200, {"approved": 1}),
            (200, {"approved": True, "unknown": True}),
        ):
            with self.subTest(status=status, body=body):
                client = Client(status, body)
                with self.assertRaisesRegex(GPUWorkerPrelaunchDenied, "^Protected Worker launch plan denied$"):
                    require_protected_prelaunch(client, {"lease_id": "private-sentinel"})
                self.assertEqual(len(client.calls), 1)
        client = Client(200, {"approved": True})
        with self.assertRaises(GPUWorkerPrelaunchDenied):
            require_protected_prelaunch(client, None)
        self.assertFalse(client.calls)
