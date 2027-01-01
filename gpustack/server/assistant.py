"""Resolve models visible to the caller and open an authorized session.

Provider protocols belong in assistant_model and turn execution in assistant_runtime.
"""

from typing import List, Optional, Union

from sqlmodel import select

from gpustack.api.exceptions import ServiceUnavailableException
from gpustack.api.tenant import (
    TenantContext,
    assert_resource_visible,
    tenant_list_conditions,
)
from gpustack.schemas.assistant import (
    AssistantChatRequest,
    AssistantChatResponse,
    AssistantDeployment,
    AssistantModels,
    AssistantProviderModel,
    AssistantProviderOption,
)
from gpustack.schemas.model_provider import (
    BaseProviderConfig,
    ModelProvider,
    ModelProviderTypeEnum,
)
from gpustack.schemas.model_routes import (
    ModelRoute,
    ModelRouteTarget,
    TargetStateEnum,
    effective_route_name,
)
from gpustack.schemas.models import (
    BackendEnum,
    CategoryEnum,
    Model,
    ModelStateEnum,
    is_llm_model,
)
from gpustack.schemas.principals import Principal, platform_principal_id
from gpustack.server import (
    assistant_compact,
    assistant_inspection,
    assistant_model,
    assistant_runtime,
)
from gpustack.server.assistant_stream import Emit
from gpustack.server.assistant_tools import AssistantTools, _can_use_provider
from gpustack.server.db import async_session

# Only configs whose configured endpoint accepts Chat Completions with Bearer
# auth. BaseProviderConfig's default path alone cannot establish compatibility.
_CHAT_COMPLETIONS_TYPES = {
    ModelProviderTypeEnum.DEEPSEEK,
    ModelProviderTypeEnum.DOUBAO,
    ModelProviderTypeEnum.FIREWORKS,
    ModelProviderTypeEnum.GEMINI,
    ModelProviderTypeEnum.GROK,
    ModelProviderTypeEnum.GROQ,
    ModelProviderTypeEnum.MISTRAL,
    ModelProviderTypeEnum.MOONSHOT,
    ModelProviderTypeEnum.OLLAMA,
    ModelProviderTypeEnum.OPENAI,
    ModelProviderTypeEnum.OPENROUTER,
    ModelProviderTypeEnum.QWEN,
    ModelProviderTypeEnum.STEPFUN,
    ModelProviderTypeEnum.TOGETHERAI,
    ModelProviderTypeEnum.YI,
    ModelProviderTypeEnum.ZHIPUAI,
}


def _supports_provider_chat(config: Optional[BaseProviderConfig]) -> bool:
    if config is None or (
        config.type != ModelProviderTypeEnum.CLAUDE
        and config.type not in _CHAT_COMPLETIONS_TYPES
    ):
        return False
    return all(config.get_chat_url())


def _provider_model_names(provider: ModelProvider) -> List[str]:
    if not _supports_provider_chat(provider.config):
        return []
    return [m.name for m in provider.models or [] if m.category == CategoryEnum.LLM]


async def get_selected_provider(
    ctx: TenantContext, selection: AssistantProviderModel
) -> ModelProvider:
    unavailable = "Select an available LLM from a provider you can manage"
    if not _can_use_provider(ctx):
        raise ServiceUnavailableException(message=unavailable)
    async with async_session() as session:
        provider = await ModelProvider.one_by_id(session, selection.provider_id)
    assert_resource_visible(ctx, provider, not_found_message=unavailable)
    if provider.deleted_at is not None:
        raise ServiceUnavailableException(message=unavailable)
    if not _supports_provider_chat(provider.config):
        raise ServiceUnavailableException(
            message="The assistant does not support this provider's chat protocol"
        )
    if selection.model not in _provider_model_names(provider):
        raise ServiceUnavailableException(message=unavailable)
    return provider


def _tool_call_priority(model: Model) -> int:
    """Prefer tool-ready defaults without hiding custom deployments or calling them."""
    flags = {item.partition("=")[0] for item in model.backend_parameters or []}
    if {"--enable-auto-tool-choice", "--tool-call-parser"} <= flags:
        return 0
    # A vLLM endpoint with neither flag normally rejects tool_choice=auto.
    # Custom runners may supply defaults, so keep these models selectable.
    return 2 if model.backend == BackendEnum.VLLM else 1


class Assistant(AssistantTools):
    """Select the authorized model and run a request through the assistant."""

    interactive = True

    def __init__(self, request, ctx):
        super().__init__(request, ctx)
        self.compact_windows: dict[int, int] = {}

    async def _deployed_options(
        self, selection: Optional[AssistantDeployment] = None
    ) -> List[AssistantDeployment]:
        async with self._platform_api() as api:
            response = await api.get("/v1/models")
        if not response.is_success:
            return []
        visible_names = {item["id"] for item in response.json()["data"]}
        if selection and selection.model not in visible_names:
            return []
        if not visible_names:
            return []

        statement = (
            select(ModelRoute, Model, Principal.name)
            .join(Model, Model.id == ModelRoute.created_model_id)
            .join(Principal, Principal.id == ModelRoute.owner_principal_id)
            .join(ModelRouteTarget, ModelRouteTarget.route_id == ModelRoute.id)
            .where(
                ModelRoute.deleted_at.is_(None),
                ModelRoute.targets == 1,
                Model.ready_replicas > 0,
                Model.state == ModelStateEnum.RUNNING,
                Model.deleted_at.is_(None),
                ModelRouteTarget.deleted_at.is_(None),
                ModelRouteTarget.state == TargetStateEnum.ACTIVE,
                ModelRouteTarget.model_id == Model.id,
                ModelRouteTarget.overridden_model_name.is_(None),
            )
            .order_by(ModelRoute.name)
        )
        if selection:
            statement = statement.where(Model.id == selection.model_id)
        async with async_session() as session:
            rows = (await session.exec(statement)).all()
        options = []
        for route, model, owner_name in sorted(
            rows, key=lambda row: _tool_call_priority(row[1])
        ):
            name = effective_route_name(
                route.name,
                owner_name,
                route.owner_principal_id == platform_principal_id(),
            )
            categories = set(model.categories or [])
            if (
                name in visible_names
                and is_llm_model(model)
                and CategoryEnum.OCR not in categories
                and not (
                    CategoryEnum.DECISION in categories
                    and CategoryEnum.LLM not in categories
                )
            ):
                if window := assistant_compact.budget(model):
                    self.compact_windows[model.id] = window
                options.append(
                    AssistantDeployment(
                        source="deployment", model_id=model.id, model=name
                    )
                )
        return options

    async def list_models(self, *, allow_direct_provider: bool) -> AssistantModels:
        providers = []
        if allow_direct_provider and _can_use_provider(self.ctx):
            async with async_session() as session:
                rows = await ModelProvider.all_by_fields(
                    session,
                    {"deleted_at": None},
                    extra_conditions=tenant_list_conditions(self.ctx, ModelProvider),
                )
            for provider in sorted(rows, key=lambda row: (row.name, row.id)):
                names = _provider_model_names(provider)
                if names:
                    providers.append(
                        AssistantProviderOption(
                            id=provider.id, name=provider.name, models=names
                        )
                    )
        deployments = await self._deployed_options()
        return AssistantModels(
            deployments=deployments,
            providers=providers,
            **(
                {"compact_ids": list(self.compact_windows)}
                if self.compact_windows
                else {}
            ),
        )

    async def validate_deployment(self, selection: AssistantDeployment) -> None:
        if selection not in await self._deployed_options(selection):
            raise ServiceUnavailableException(
                message="Deployment is unavailable. Select a ready LLM with a dedicated route."
            )

    async def test_model(
        self, target: Union[AssistantDeployment, ModelProvider], model: str
    ) -> None:
        if (
            isinstance(target, AssistantDeployment)
            and target.model_id in self.compact_windows
        ):
            async with assistant_model.open_assistant_model(
                self, target, model
            ) as session:
                await assistant_compact.probe(session)
            return
        await assistant_model.test_assistant_model(self, target, model)

    async def chat(
        self,
        target: Union[AssistantDeployment, ModelProvider],
        model: str,
        chat: AssistantChatRequest,
        emit: Optional[Emit] = None,
    ) -> AssistantChatResponse:
        # The route has already authorized the selected model. For direct checks,
        # return exact API values without exposing telemetry to a model provider.
        check = assistant_inspection.requested_check(chat)
        if check:
            return await assistant_inspection.inspect_platform(self, chat, check, emit)
        error = (
            "The model could not process the request with images. "
            "Check the selected model's image support and input limits."
            if any(message.images for message in chat.message_window)
            else "Assistant model request failed"
        )
        async with assistant_model.open_assistant_model(
            self, target, model, stream=emit is not None, error=error
        ) as session:
            if (
                isinstance(target, AssistantDeployment)
                and target.model_id in self.compact_windows
            ):
                async with self._platform_api() as api:
                    context = (
                        {}
                        if chat.restrict_tools
                        else await self._build_chat_context(api, chat)
                    )
                    history = await assistant_runtime._conversation(self, api, chat)
                    return await assistant_compact.run(
                        self,
                        api,
                        session,
                        chat,
                        context,
                        history,
                        self.compact_windows[target.model_id],
                        emit,
                    )
            return await assistant_runtime.run_assistant_chat(
                self, session, model, chat, emit
            )
