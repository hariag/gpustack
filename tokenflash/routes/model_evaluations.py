from fastapi import APIRouter, Request
from sqlmodel import select

from tokenflash.api.tenant import (
    assert_cluster_visible,
    assert_resource_visible,
    cluster_visibility_conditions,
    tenant_list_conditions,
    tenant_stream_filter,
)
from tokenflash.config.config import Config
from tokenflash.scheduler.evaluator import evaluate_models
from tokenflash.schemas.clusters import Cluster
from tokenflash.schemas.models import Model
from tokenflash.schemas.workers import Worker
from tokenflash.schemas.model_evaluations import (
    ModelEvaluationRequest,
    ModelEvaluationResponse,
    ModelEvaluationResult,
)

from tokenflash.api.exceptions import (
    InternalServerErrorException,
    BadRequestException,
    NotFoundException,
)
from tokenflash.server.deps import SessionDep, TenantContextDep
from tokenflash.server.nim_recipes import check_nim_binding
from tokenflash.schemas.nim_recipes import RECIPE_ID as NIM_RECIPE_ID
from tokenflash.schemas.principals import platform_principal_id
from tokenflash.utils.source_revision import model_revision

router = APIRouter()


async def _check_evaluation_artifacts(session, ctx, specs):
    """Check each binding before the shared compatibility cache is consulted."""
    accepted, rejected = [], {}
    for index, spec in enumerate(specs):
        try:
            model_revision(spec)
            if spec.owner_principal_id is None and NIM_RECIPE_ID in (spec.env or {}):
                spec.owner_principal_id = platform_principal_id()
            await check_nim_binding(
                session,
                spec,
                spec.owner_principal_id,
                actor_id=getattr(ctx.user, "id", None),
                check_only=True,
            )
        except (BadRequestException, ValueError) as exc:
            message = exc.message if isinstance(exc, BadRequestException) else str(exc)
            rejected[index] = ModelEvaluationResult(
                compatible=False, compatibility_messages=[message]
            )
        else:
            accepted.append(spec)
    return accepted, rejected


@router.post("", response_model=ModelEvaluationResponse)
async def create_model_evaluation(
    request: Request,
    session: SessionDep,
    ctx: TenantContextDep,
    model_evaluation_in: ModelEvaluationRequest,
):
    config: Config = request.app.state.server_config
    model_specs = model_evaluation_in.model_specs
    if not model_specs:
        raise BadRequestException(message="Provide at least one model specification.")

    # If a specific cluster was named, gate access through cluster visibility.
    cluster = None
    visible_clusters = None
    if model_evaluation_in.cluster_id is not None:
        cluster = await Cluster.one_by_id(session, model_evaluation_in.cluster_id)
        assert_cluster_visible(ctx, cluster, not_found_message="Cluster not found")
    else:
        visible_clusters = select(Cluster.id).where(
            Cluster.deleted_at.is_(None), *cluster_visibility_conditions(ctx, Cluster)
        )

    placement_options = {
        "worker_visible": tenant_stream_filter(ctx, Worker),
    }
    if model_evaluation_in.include_placement:
        if cluster is None:
            raise BadRequestException(message="Placement preview requires a cluster.")
        # Shared-cluster visibility alone does not grant access to its workers.
        assert_resource_visible(ctx, cluster, not_found_message="Cluster not found")
        placement_options.update(
            include_placement=True,
            worker_conditions=tenant_list_conditions(ctx, Worker),
        )

    # Stamp the owner the model would be created under (mirrors
    # create_model's resolution: current Org context, else the target
    # cluster's owner Org). Server-authoritative — a client-supplied
    # value is overwritten, so a caller can't probe another Org's
    # backend versions through evaluation results. With the owner set,
    # compatibility checks resolve the same Org-scoped backend versions
    # an actual deploy would.
    owner_principal_id = ctx.current_principal_id
    if owner_principal_id is None and cluster is not None:
        owner_principal_id = cluster.owner_principal_id
    replacement_id = model_evaluation_in.replacement_model_id
    if replacement_id is not None:
        replacement = await Model.one_by_id(session, replacement_id)
        assert_resource_visible(ctx, replacement, not_found_message="Model not found")
        if replacement.deleted_at is not None:
            raise NotFoundException(message="Model not found")
        if cluster is None or replacement.cluster_id != cluster.id:
            raise BadRequestException(
                message="Replacement evaluation requires the model's current cluster."
            )
        owner_principal_id = replacement.owner_principal_id
    for spec in model_specs:
        spec.owner_principal_id = owner_principal_id
        # The spec schema deliberately carries no cluster, but vGPU
        # (InstanceType) checks resolve pools per cluster — stamp the
        # request's cluster so those checks see it.
        spec.cluster_id = model_evaluation_in.cluster_id

    model_specs, rejected = await _check_evaluation_artifacts(session, ctx, model_specs)
    if not model_specs:
        return ModelEvaluationResponse(results=list(rejected.values()))
    try:
        results = await evaluate_models(
            cluster_id=model_evaluation_in.cluster_id,
            config=config,
            session=session,
            model_specs=model_specs,
            visible_clusters=visible_clusters,
            **placement_options,
            **(
                {"replacement_model_id": replacement_id}
                if replacement_id is not None
                else {}
            ),
        )
    except Exception as e:
        raise InternalServerErrorException(
            message="Failed to evaluate model compatibility."
        ) from e

    for index, refusal in rejected.items():
        results.insert(index, refusal)
    return ModelEvaluationResponse(results=results)
