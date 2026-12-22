import unittest

from gpustack.worker.organization_gpu_epoch import negotiate_gpu_epoch


class Reply:
    def __init__(self, status, value):
        self.status_code = status
        self.value = value

    def json(self):
        return self.value


class Client:
    def __init__(self, *replies):
        self.replies = iter(replies)
        self.calls = []
        self.http_client = self

    def get_async_httpx_client(self):
        return self

    async def post(self, path, **kwargs):
        self.calls.append((path, kwargs))
        return next(self.replies)


def offer():
    return Reply(200, {"epoch": "epoch-example", "challenge": "private-marker",
                       "expires_at": "2050-01-01T00:00:00Z"})


class GPUWorkerEpochTest(unittest.IsolatedAsyncioTestCase):
    async def test_default_sends_nothing(self):
        client = Client()
        self.assertIsNone(await negotiate_gpu_epoch(client, opt_in=False))
        self.assertEqual(client.calls, [])

    async def test_confirmation_returns_only_epoch(self):
        client = Client(offer(), Reply(200, {"confirmed": True}))
        self.assertEqual(await negotiate_gpu_epoch(client, opt_in=True), "epoch-example")
        self.assertTrue(all(kwargs["follow_redirects"] is False for _, kwargs in client.calls))
        self.assertEqual(client.calls[1][1]["json"]["challenge"], "private-marker")

    async def test_failure_is_closed_and_does_not_echo_proof(self):
        for response in (Reply(403, {}), Reply(307, {}), Reply(200, {"confirmed": 1})):
            client = Client(offer(), response)
            with self.assertRaisesRegex(RuntimeError, "^Worker GPU epoch review confirmation failed$"):
                await negotiate_gpu_epoch(client, opt_in=True)
