"""Handle Assistant HTTP requests, SSE framing and client disconnects.

Run each conversation turn in server.assistant_runtime.
"""

import asyncio
import json
import logging
from contextlib import aclosing
from pathlib import Path
import traceback
from typing import Annotated, Optional
from uuid import UUID

import anyio
from fastapi import APIRouter, Query, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import StreamingResponse
from fastapi.routing import APIRoute
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import Send

from tokenflash.api.exceptions import (
    ForbiddenException,
    HTTPException,
    InternalServerErrorException,
)
from tokenflash.routes.model_provider import (
    _assert_provider_egress_allowed,
    _is_provider_default_endpoint,
)
from tokenflash.schemas.assistant import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantDeployment,
    AssistantMentions,
    AssistantModel,
    AssistantModels,
)
from tokenflash.schemas.model_provider import ModelProvider
from tokenflash.schemas.assistant_workspace import (
    MemoryView,
    RunInspection,
    SaveMemory,
    Workspace,
)
from tokenflash.server import assistant_inspection, assistant_workspace
from tokenflash.server import assistant_router, assistant_runtime
from tokenflash.server.assistant import Assistant, get_selected_provider
from tokenflash.server.deps import TenantContextDep

_MAX_CHAT_BYTES = 32 * 1024 * 1024


class _AssistantRoute(APIRoute):
    """Bound the inbound JSON before FastAPI buffers it, including chunked uploads."""

    def get_route_handler(self):
        handler = super().get_route_handler()
        if self.body_field is None or self.body_field.field_info.annotation not in (
            AssistantChatRequest,
            SaveMemory,
            RunInspection,
        ):
            return handler

        async def chat(request: Request) -> Response:
            remaining = (
                _MAX_CHAT_BYTES
                if self.body_field.field_info.annotation is AssistantChatRequest
                else 4096
            )

            async def receive():
                nonlocal remaining
                message = await request.receive()
                remaining -= len(message.get("body", b""))
                if remaining < 0:
                    raise StarletteHTTPException(413, "Assistant request is too large")
                return message

            try:
                return await handler(Request(request.scope, receive))
            except RequestValidationError as exc:
                # A list-level validation error can include the entire conversation.
                raise RequestValidationError(
                    [
                        {key: err[key] for key in ("loc", "type", "msg")}
                        for err in exc.errors()[:5]
                    ]
                ) from None

        return chat


router = APIRouter(route_class=_AssistantRoute)
logger = logging.getLogger(__name__)


async def match_assistant_action(request: Request, ctx: TenantContextDep) -> None:
    """Add a stale-tab precondition to assistant cards. Native route checks still apply."""
    if request.method not in ("POST", "PUT", "PATCH", "DELETE"):
        return
    if request.headers.get("X-TokenFlash-Source") == "assistant":
        current = assistant_workspace.browser_workspace(request, ctx)
        if not current.can_propose:
            raise ForbiddenException(
                message="This workspace cannot confirm assistant actions."
            )


def _workspace(request, ctx, response, *, bind=True):
    response.headers["Cache-Control"] = "private, no-store"
    return assistant_workspace.browser_workspace(request, ctx, bind=bind)


@router.get("/workspace", response_model=Workspace)
async def get_assistant_workspace(
    request: Request, ctx: TenantContextDep, response: Response
) -> Workspace:
    return _workspace(request, ctx, response, bind=False)


@router.delete("/conversations/{conversation_id}", status_code=204)
async def clear_assistant_conversation(
    request: Request, ctx: TenantContextDep, conversation_id: UUID
) -> Response:
    """Discard tool-domain hints. The server keeps no conversation transcript here."""
    assistant_workspace.browser_workspace(request, ctx)
    key = assistant_runtime._caller_key(Assistant(request, ctx))
    assistant_router.DEFAULT_DOMAIN_CACHE.discard(key, str(conversation_id))
    return Response(status_code=204, headers={"Cache-Control": "private, no-store"})


@router.get("/memory", response_model=MemoryView)
async def get_assistant_memory(
    request: Request, ctx: TenantContextDep, response: Response
) -> MemoryView:
    return await assistant_workspace.read_memory(_workspace(request, ctx, response))


@router.put("/memory", response_model=MemoryView)
async def save_assistant_memory(
    request: Request, ctx: TenantContextDep, response: Response, change: SaveMemory
) -> MemoryView:
    current = _workspace(request, ctx, response)
    return await assistant_workspace.change_memory(current, change.revision, change)


@router.delete("/memory", response_model=MemoryView)
async def forget_assistant_memory(
    request: Request, ctx: TenantContextDep, response: Response, revision: UUID
) -> MemoryView:
    return await assistant_workspace.change_memory(
        _workspace(request, ctx, response), revision, None
    )


@router.post(
    "/inspect", response_model=AssistantChatResponse, response_model_exclude_unset=True
)
async def run_assistant_inspection(
    request: Request, ctx: TenantContextDep, response: Response, check: RunInspection
) -> AssistantChatResponse:
    """Read-only skills require no inference model, transcript, attachments or provider."""
    current = _workspace(request, ctx, response)
    assistant_workspace.check_skill(current, check.kind)
    pref = (
        None
        if check.temporary
        else await assistant_workspace.active_preferences(
            current, check.memory_revision
        )
    )
    return await assistant_inspection.run_check(
        Assistant(request, ctx), check.kind, check.locale, pref
    )


def _match_browser(request: Request, ctx: TenantContextDep) -> None:
    if (
        getattr(request.state, "session_authenticated", False)
        or assistant_workspace.HEADER in request.headers
    ):
        assistant_workspace.browser_workspace(request, ctx)


@router.get(
    "/models", response_model=AssistantModels, response_model_exclude_unset=True
)
async def list_assistant_models(
    request: Request, ctx: TenantContextDep
) -> AssistantModels:
    _match_browser(request, ctx)
    return await Assistant(request, ctx).list_models(
        allow_direct_provider=_allows_direct_provider(request)
    )


@router.get("/mentions", response_model=AssistantMentions)
async def list_assistant_mentions(
    request: Request,
    ctx: TenantContextDep,
    q: Annotated[Optional[str], Query(max_length=80)] = None,
) -> AssistantMentions:
    _match_browser(request, ctx)
    return await Assistant(request, ctx).list_mentions(q)


async def _resolve_selection(
    request: Request, assistant: Assistant, selection: AssistantModel
):
    if isinstance(selection, AssistantDeployment):
        await assistant.validate_deployment(selection)
        return selection
    if not _allows_direct_provider(request):
        raise ForbiddenException(
            message="A model-restricted API key cannot use a provider directly"
        )
    provider = await get_selected_provider(assistant.ctx, selection)
    await _check_provider_egress(provider)
    return provider


def _allows_direct_provider(request: Request) -> bool:
    api_key = getattr(request.state, "api_key", None)
    return not (api_key and api_key.allowed_model_names)


async def _check_provider_egress(provider: ModelProvider) -> None:
    endpoint, _ = provider.config.get_chat_url()
    await _assert_provider_egress_allowed(
        None if _is_provider_default_endpoint(provider.config, endpoint) else endpoint,
        provider.proxy_url,
    )


@router.post("/test", status_code=204)
async def test_assistant_model(
    request: Request, ctx: TenantContextDep, selection: AssistantModel
) -> Response:
    _match_browser(request, ctx)
    assistant = Assistant(request, ctx)
    target = await _resolve_selection(request, assistant, selection)
    await assistant.test_model(target, selection.model)
    return Response(status_code=204)


@router.post(
    "/chat", response_model=AssistantChatResponse, response_model_exclude_unset=True
)
async def chat_with_assistant(
    request: Request, ctx: TenantContextDep, chat: AssistantChatRequest
) -> AssistantChatResponse:
    assistant = Assistant(request, ctx)
    target, model = await _chat_target(request, assistant, chat)
    task = asyncio.create_task(assistant.chat(target, model, chat))
    try:
        while not task.done():
            await asyncio.wait({task}, timeout=1)
            if not task.done() and await request.is_disconnected():
                return Response(status_code=499)
        return await task
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Assistant internal error stack=%s", _failure_frames(exc))
        raise InternalServerErrorException() from None
    finally:
        if not task.done():
            await _cancel_chat(task)


async def _chat_target(request, assistant, chat):
    await assistant_workspace.prepare_turn(request, assistant.ctx, chat)
    # Apply the skill gate before opening an SSE stream. A service credential
    # must not gain access to an interactive skill through ordinary chat.
    if kind := assistant_inspection.requested_check(chat):
        if (
            getattr(getattr(request, "state", None), "api_key", None) is not None
            or request.headers.get("authorization")
            or request.headers.get("x-api-key")
        ):
            raise ForbiddenException(message="A signed-in browser session is required.")
        assistant_workspace.check_skill(
            assistant_workspace.workspace_for(assistant.ctx), kind
        )
    target = await _resolve_selection(request, assistant, chat.selection)
    return target, chat.selection.model


def _failure_frames(exc: BaseException) -> list[str]:
    # Exception strings can contain upstream bodies, user input or SQL
    # parameters. Log exception types and frame locations without values.
    stack = []
    pending = [exc]
    seen = set()
    while pending and len(seen) < 8:
        error = pending.pop()
        if id(error) in seen:
            continue
        seen.add(id(error))
        stack.append(type(error).__name__)
        stack.extend(
            f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}"
            for frame in traceback.extract_tb(error.__traceback__)
        )
        if isinstance(error, BaseExceptionGroup):
            pending.extend(error.exceptions[:3])
        if cause := error.__cause__ or error.__context__:
            pending.append(cause)
    return stack


async def _cancel_chat(task: asyncio.Task) -> None:
    # Starlette cancels the streaming task group on disconnect. Give the model
    # task a bounded chance to close its clients without repeated cancellation.
    with anyio.CancelScope(shield=True):
        task.cancel()
        _, pending = await asyncio.wait({task}, timeout=5)
        if pending:
            task.cancel()
            logger.warning("Assistant cleanup timed out")


class _AssistantStreamingResponse(StreamingResponse):
    media_type = "text/event-stream"

    async def stream_response(self, send: Send) -> None:
        # A failed ASGI send leaves the iterator suspended at its last yield.
        async with aclosing(self.body_iterator):
            await super().stream_response(send)


@router.post(
    "/chat/stream",
    response_class=_AssistantStreamingResponse,
    responses={
        200: {
            "description": (
                "Server-Sent Events. Each `data:` line contains a JSON object with "
                "`type` and `data` fields. Frames end with a blank line. "
                "Idle streams can send `: keep-alive` comments.\n\n"
                "| Type | Data |\n"
                "| --- | --- |\n"
                "| `text` | String containing a visible text delta. |\n"
                "| `text_commit` | String replacing the current provisional text, "
                "or an empty string to clear it. |\n"
                "| `thinking` | String containing a reasoning delta. |\n"
                "| `tool` | Object with `name` and `call_id` and optional "
                "`scope` and `retry_of`. |\n"
                "| `tool_result` | Object with `name`, `call_id`, and `ok`, "
                "and optional `summary`, `error`, `error_kind`, `warning`, "
                "and `retryable`. |\n"
                "| `done` | Terminal event carrying an `AssistantChatResponse` "
                "object with unset fields omitted. |\n"
                "| `error` | Terminal event carrying an error message string. |"
            ),
            "content": {"text/event-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def stream_assistant_chat(
    request: Request, ctx: TenantContextDep, chat: AssistantChatRequest
):
    assistant = Assistant(request, ctx)
    target, model = await _chat_target(request, assistant, chat)

    async def events():
        queue = asyncio.Queue(maxsize=8)

        async def emit(event, data):
            await queue.put({"type": event, "data": data})

        async def run():
            try:
                reply = await assistant.chat(target, model, chat, emit)
                await emit("done", reply.model_dump(mode="json", exclude_unset=True))
            except HTTPException as exc:
                details = exc.details or {}
                logger.info(
                    "Assistant stream failed status=%s category=%s upstream_status=%s stack=%s",
                    exc.status_code,
                    details.get("code"),
                    details.get("upstream_status"),
                    _failure_frames(exc),
                )
                await emit("error", exc.message)
            except Exception as exc:
                logger.error(
                    "Assistant stream internal error stack=%s",
                    _failure_frames(exc),
                )
                await emit(
                    "error", "An internal error interrupted the assistant request."
                )

        task = asyncio.create_task(run())
        try:
            while True:
                try:
                    event = await asyncio.wait_for(queue.get(), timeout=1)
                except TimeoutError:
                    if await request.is_disconnected():
                        return
                    if not queue.empty():
                        continue
                    if task.done():
                        return
                    yield ": keep-alive\n\n"
                    continue
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
                if event["type"] in ("done", "error"):
                    return
        finally:
            await _cancel_chat(task)

    return _AssistantStreamingResponse(
        events(),
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
