from threading import Lock

from gpustack.schemas.deeplink_inventory import (
    CAPABILITY_HEADER,
    SEQUENCE_HEADER,
    REGISTER_HEADER,
    PROTOCOL,
)
from gpustack.api.exceptions import raise_if_response_error
from gpustack.schemas.workers import (
    WorkerStatusPublic,
    WorkerCreate,
    WorkerRegistrationPublic,
)
from .generated_http_client import HTTPClient


class WorkerStatusClient:
    def __init__(self, client: HTTPClient, native_capability=None):
        self._client = client
        self._url = "/worker-status"
        self._native_capability = native_capability
        self._native_sequence = 0
        self._native_lock = Lock()

    def _headers(self):
        headers = {"Content-Type": "application/json"}
        if self._native_capability is not None:
            with self._native_lock:
                self._native_sequence += 1
                headers[SEQUENCE_HEADER] = str(self._native_sequence)
            headers[CAPABILITY_HEADER] = self._native_capability
        return headers

    def create(self, model_create: WorkerStatusPublic):
        response = self._client.get_httpx_client().post(
            self._url,
            content=model_create.model_dump_json(),
            headers=self._headers(),
        )
        raise_if_response_error(response)
        return None

    async def create_async(self, model_create: WorkerStatusPublic):
        response = await self._client.get_async_httpx_client().post(
            self._url,
            content=model_create.model_dump_json(),
            headers=self._headers(),
        )
        raise_if_response_error(response)
        return None


class WorkerRegistrationClient:
    def __init__(self, client: HTTPClient):
        self._client = client
        self._url = "/workers"

    def create(self, model_create: WorkerCreate, native_inventory: bool = False):
        response = self._client.get_httpx_client().post(
            self._url,
            content=model_create.model_dump_json(),
            headers=self._registration_headers(native_inventory),
        )
        raise_if_response_error(response)
        return WorkerRegistrationPublic.model_validate(response.json())

    async def create_async(
        self, model_create: WorkerCreate, native_inventory: bool = False
    ):
        response = await self._client.get_async_httpx_client().post(
            self._url,
            content=model_create.model_dump_json(),
            headers=self._registration_headers(native_inventory),
        )
        raise_if_response_error(response)
        return WorkerRegistrationPublic.model_validate(response.json())

    @staticmethod
    def _registration_headers(native_inventory: bool):
        headers = {"Content-Type": "application/json"}
        if native_inventory:
            headers[REGISTER_HEADER] = PROTOCOL
        return headers

    async def aclose(self) -> None:
        """Close the underlying HTTP client, releasing pooled connections.

        The registration client is single-use; without an explicit close its
        keep-alive connection is stranded until the process exits, because
        httpcore only reaps dead pooled connections on the next request.
        """
        await self._client.aclose()
