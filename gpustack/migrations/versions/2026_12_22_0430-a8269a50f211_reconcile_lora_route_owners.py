"""Reconcile the ownership of existing LoRA routes on fork databases.

The upstream repair was added to b6e37a509d24 after it shipped in the fork.
Do not change that historical revision; run the same ownership rules forward.
"""

import logging

import sqlalchemy as sa
from alembic import op

revision = "a8269a50f211"
down_revision = "506b048e3491"
branch_labels = None
depends_on = None

logger = logging.getLogger(__name__)


def table_exists(name: str) -> bool:
    return sa.inspect(op.get_bind()).has_table(name)


def column_exists(table: str, name: str) -> bool:
    return any(c["name"] == name for c in sa.inspect(op.get_bind()).get_columns(table))


def upgrade() -> None:
    """Move each LoRA child route into the Org of the deployment it serves.

    Only a row that is unambiguously such a route moves: one a deployment
    created (``created_model_id``), named ``<deployment>:<adapter>`` after
    it, owned by another principal than the deployment, and whose every live
    target is that deployment. A row whose name the deployment's Org already
    holds stays where it is, since route names are unique per Org.

    API key allowlists (``api_keys.allowed_model_names``) are deliberately
    left untouched. A moved route is published as
    ``<org>/<deployment>:<adapter>``, and allowlists compare model IDs as
    exact strings, so an entry naming the bare ``<deployment>:<adapter>`` no
    longer admits it. The column decides what a key may call, and a bare
    entry cannot be attributed to the moved route with certainty: the key's
    user may belong to several Orgs, and the bare name now resolves in the
    ``default`` Org. Operators update both the model IDs their clients send
    and the allowlists of affected keys.
    """
    if not (
        table_exists('model_routes')
        and table_exists('models')
        and table_exists('model_route_targets')
        and column_exists('model_routes', 'created_model_id')
        and column_exists('model_routes', 'owner_principal_id')
        and column_exists('models', 'owner_principal_id')
    ):
        return
    conn = op.get_bind()
    routes = sa.table(
        'model_routes',
        sa.column('id', sa.Integer()),
        sa.column('name', sa.String()),
        sa.column('created_model_id', sa.Integer()),
        sa.column('owner_principal_id', sa.Integer()),
        sa.column('deleted_at', sa.DateTime()),
    )
    models = sa.table(
        'models',
        sa.column('id', sa.Integer()),
        sa.column('name', sa.String()),
        sa.column('owner_principal_id', sa.Integer()),
    )
    targets = sa.table(
        'model_route_targets',
        sa.column('route_id', sa.Integer()),
        sa.column('model_id', sa.Integer()),
        sa.column('deleted_at', sa.DateTime()),
    )
    candidates = conn.execute(
        sa.select(
            routes.c.id,
            routes.c.name,
            models.c.id,
            models.c.name,
            models.c.owner_principal_id,
        )
        .select_from(routes.join(models, models.c.id == routes.c.created_model_id))
        .where(
            routes.c.deleted_at.is_(None),
            routes.c.owner_principal_id != models.c.owner_principal_id,
        )
        .order_by(routes.c.id)
    ).fetchall()
    for route_id, route_name, model_id, model_name, model_owner in candidates:
        # The suffix rules out the deployment's own route, named exactly
        # after it, and anything not named as one of its adapters.
        if not route_name.startswith(f'{model_name}:'):
            continue
        other_target = conn.execute(
            sa.select(targets.c.route_id)
            .where(
                targets.c.route_id == route_id,
                targets.c.deleted_at.is_(None),
                sa.or_(targets.c.model_id.is_(None), targets.c.model_id != model_id),
            )
            .limit(1)
        ).first()
        if other_target is not None:
            continue
        # Soft-deleted rows count too: the per-Org unique constraint does.
        taken = conn.execute(
            sa.select(routes.c.id)
            .where(
                routes.c.owner_principal_id == model_owner,
                routes.c.name == route_name,
            )
            .limit(1)
        ).first()
        if taken is not None:
            logger.warning(
                "LoRA model route %s (%r) keeps its current owner: the Org of "
                "its deployment already has model route %s of that name.",
                route_id,
                route_name,
                taken[0],
            )
            continue
        conn.execute(
            sa.update(routes)
            .where(routes.c.id == route_id)
            .values(owner_principal_id=model_owner)
        )



def downgrade() -> None:
    # Ownership is data, not schema. As upstream, retain the corrected owner:
    # guessing the old one would move a route back into the wrong namespace.
    pass
