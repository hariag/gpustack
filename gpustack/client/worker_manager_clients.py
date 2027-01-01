from typing import Any, Dict, Optional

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

REGISTRATION_IDEMPOTENCY_HEADER = "X-Idempotency-Key"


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

    def create(
        self,
        model_create: WorkerStatusPublic,
        *,
        include_identity: bool = False,
    ) -> Optional[Dict[str, Any]]:
        kwargs: Dict[str, Any] = {
            "content": model_create.model_dump_json(),
            "headers": self._headers(),
        }
        if include_identity:
            kwargs["params"] = {"include_identity": "true"}
        response = self._client.get_httpx_client().post(self._url, **kwargs)
        raise_if_response_error(response)
        if include_identity and getattr(response, "status_code", 204) == 200:
            payload = response.json()
            return payload if isinstance(payload, dict) else None
        return None

    async def create_async(
        self,
        model_create: WorkerStatusPublic,
        *,
        include_identity: bool = False,
    ) -> Optional[Dict[str, Any]]:
        kwargs: Dict[str, Any] = {
            "content": model_create.model_dump_json(),
            "headers": self._headers(),
        }
        if include_identity:
            kwargs["params"] = {"include_identity": "true"}
        response = await self._client.get_async_httpx_client().post(self._url, **kwargs)
        raise_if_response_error(response)
        if include_identity and getattr(response, "status_code", 204) == 200:
            payload = response.json()
            return payload if isinstance(payload, dict) else None
        return None


class WorkerRegistrationClient:
    def __init__(self, client: HTTPClient):
        self._client = client
        self._url = "/workers"

    @staticmethod
    def _headers(
        idempotency_key: Optional[str], native_inventory: bool
    ) -> Dict[str, str]:
        headers = WorkerRegistrationClient._registration_headers(native_inventory)
        if idempotency_key:
            headers[REGISTRATION_IDEMPOTENCY_HEADER] = idempotency_key
        return headers

    def create(
        self,
        model_create: WorkerCreate,
        idempotency_key: Optional[str] = None,
        *,
        native_inventory: bool = False,
    ):
        response = self._client.get_httpx_client().post(
            self._url,
            content=model_create.model_dump_json(),
            headers=self._headers(idempotency_key, native_inventory),
        )
        raise_if_response_error(response)
        return WorkerRegistrationPublic.model_validate(response.json())

    async def create_async(
        self,
        model_create: WorkerCreate,
        idempotency_key: Optional[str] = None,
        *,
        native_inventory: bool = False,
    ):
        response = await self._client.get_async_httpx_client().post(
            self._url,
            content=model_create.model_dump_json(),
            headers=self._headers(idempotency_key, native_inventory),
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
