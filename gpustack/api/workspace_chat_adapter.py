"""Unregistered, default-closed application adapter for offline chat tests only.

No production router imports this module. Dispatcher and receipt sink are
injected; the adapter does not open a network connection or write a ledger.
"""

from dataclasses import dataclass
from typing import AsyncContextManager, Awaitable, Callable, Optional

from fastapi import Request
from sqlmodel.ext.asyncio.session import AsyncSession

from gpustack.api.exceptions import (
    BadRequestException,
    NotFoundException,
    ServiceUnavailableException,
)
from gpustack.api.workspace_inference import (
    CanonicalRoute,
    WorkspaceInferenceDecision,
    authorize_canonical_workspace_route,
    resolve_authenticated_workspace,
)
from gpustack.api.workspace_target_lookup import CanonicalLocalTarget
from gpustack.schemas.model_usage import OperationEnum
from gpustack.schemas.principals import Principal


@dataclass(frozen=True)
class CompletedText:
    """Contract of the dummy dispatcher: returned only on completed text."""

    text: str
    input_tokens: int
    output_tokens: int


# The resolver must return a single exact route, never pick an ambiguous
# match. Only the pre-admission resolver receives the requested model string.
ResolveUniqueRoute = Callable[[AsyncSession, str], Awaitable[Optional[CanonicalRoute]]]
SelectLocalTarget = Callable[
    [AsyncSession, WorkspaceInferenceDecision],
    Awaitable[Optional[CanonicalLocalTarget]],
]
DispatchCanonical = Callable[[CanonicalLocalTarget, str], Awaitable[CompletedText]]
RecordCompleted = Callable[[WorkspaceInferenceDecision, CompletedText], Awaitable[None]]


async def run_workspace_text_chat(
    *,
    request: Request,
    actor: Principal,
    open_session: Callable[[], AsyncContextManager[AsyncSession]],
    model: str,
    prompt: str,
    resolve_unique: ResolveUniqueRoute,
    select_target: SelectLocalTarget,
    dispatch: DispatchCanonical,
    record: RecordCompleted,
    enabled: bool = False,
) -> CompletedText:
    if enabled is not True:
        raise NotFoundException(message="Not found")
    async with open_session() as session:
        workspace = await resolve_authenticated_workspace(
            request=request,
            actor=actor,
            operation=OperationEnum.CHAT_COMPLETION,
            session=session,
        )
        if not model or not prompt.strip():
            raise BadRequestException(message="Model and text are required")
        route = await resolve_unique(session, model)
        if route is None:
            raise NotFoundException(message="Model not found", is_openai_exception=True)
        decision = await authorize_canonical_workspace_route(
            workspace=workspace, route=route, session=session, published_name=model
        )
        target = await select_target(session, decision)
        if target is None or target.decision is not decision:
            raise ServiceUnavailableException(message="No eligible local model target")
    # Only the admitted route/actor/consumer travel beyond this point.
    # This offline fixture deliberately does not retry either side effect.
    result = await dispatch(target, prompt)
    if (
        not isinstance(result, CompletedText)
        or not isinstance(result.text, str)
        or type(result.input_tokens) is not int
        or type(result.output_tokens) is not int
        or result.input_tokens < 0
        or result.output_tokens < 0
    ):
        raise ServiceUnavailableException(message="No valid completion")
    await record(decision, result)
    return result
