"""Authorization shared by live Benchmark monitoring and archive replay."""

from tokenflash.api.exceptions import ForbiddenException
from tokenflash.api.tenant import assert_resource_visible
from tokenflash.schemas.principals import OrgRole, PrincipalType


def require_benchmark_monitoring_user(ctx):
    if ctx is None or getattr(ctx.user, 'kind', None) == PrincipalType.SYSTEM:
        raise ForbiddenException(
            message='Benchmark monitoring requires a user principal'
        )
    ctx.assert_org_role(OrgRole.OWNER)


def assert_benchmark_monitoring_visible(ctx, benchmark):
    assert_resource_visible(ctx, benchmark, not_found_message='Benchmark not found')
