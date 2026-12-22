"""Apply narrow staged active readback to an isolated exact Server tree."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
if not root.is_absolute() or root.resolve()!=root:
    raise SystemExit("canonical isolated path required")
def replace(path,old,new):
    if path.read_text().count(old)!=1:
        raise SystemExit("unverified implementation anchor")
    path.write_text(path.read_text().replace(old,new))
read=root/"gpustack/server/pd/deeplink_role_start_read.py"
data=read.read_text()
if "async def read_native_bw150_staged_active(" in data:
    raise SystemExit("already applied")
read.write_text(data.rstrip()+"\n\n\n"+"async def read_native_bw150_staged_active(session, *, expected_api_port, **assignment):\n    \"\"\"Locked readback for the exact admitted, non-draining staged pair.\"\"\"\n    model, member, peer, current = await _read_role_placement(session, **assignment)\n    if (\n        not isinstance(current.prefill.artifact, BW150StagedRuntimeArtifact)\n        or not isinstance(current.decode.artifact, BW150StagedRuntimeArtifact)\n        or peer.state != State.RUNNING\n        or (peer.restart_count or 0) != 0\n        or (member.restart_count or 0) != 0\n        or member.deleted_at is not None\n        or peer.deleted_at is not None\n        or member.draining_since is not None\n        or peer.draining_since is not None\n    ):\n        raise DeepLinkArtifactMismatch(\"current staged role pair is not active\")\n    from gpustack.worker.deeplink_native_ports import staged_bw150_reserved_ports\n\n    try:\n        member_api = staged_bw150_reserved_ports(member).api\n        peer_api = staged_bw150_reserved_ports(peer).api\n    except (AttributeError, ValueError) as exc:\n        raise DeepLinkArtifactMismatch(\"invalid staged active API reservation\") from exc\n    if member_api != expected_api_port or member_api == peer_api:\n        raise DeepLinkArtifactMismatch(\"staged active API reservation changed\")\n    return validate_native_bw150_role_placement(\n        model, member, peer, current, role=member.role, state=State.RUNNING\n    )\n")
routes=root/"gpustack/routes/model_instances.py"
replace(routes,"""from gpustack.server.pd.deeplink_role_start_read import (
    read_native_bw150_role_preparation,
    read_native_bw150_role_start_v1,
)""","""from gpustack.server.pd.deeplink_role_start_read import (
    read_native_bw150_role_preparation,
    read_native_bw150_role_start_v1,
    read_native_bw150_staged_active,
)""")
replace(routes,"""    session: SessionDep, ctx: TenantContextDep, id: int
) -> BW150ScheduledPair:
    \"\"\"Read-only, assigned-Worker review proof. Not a launch lease or admission.\"\"\"
""","""    session: SessionDep,
    ctx: TenantContextDep,
    id: int,
    response: Response = None,
    active_restart_count: Annotated[int | None, Query(ge=0)] = None,
    active_api_port: Annotated[int | None, Query(ge=1024, le=65535)] = None,
) -> BW150ScheduledPair:
    \"\"\"Read-only, assigned-Worker review proof. Not a launch lease or admission.\"\"\"
    if active_restart_count is not None or active_api_port is not None:
        try:
            if active_restart_count is None or active_api_port is None:
                raise DeepLinkArtifactMismatch("staged active fence requires attempt and API port")
            assignment = await _native_bw150_worker_assignment(
                session, ctx, id, active_restart_count
            )
            result = await read_native_bw150_staged_active(
                session, expected_api_port=active_api_port, **assignment
            )
        except (DeepLinkArtifactMismatch, ValidationError) as exc:
            raise ConflictException(
                message="Reviewed staged active proof unavailable"
            ) from exc
        if response is not None:
            response.headers["Cache-Control"] = "no-store"
        return result
""")
client=root/"gpustack/client/model_instance_client.py"
replace(client,"""    def prepare_native_bw150_v1(
""","""    def read_native_bw150_staged_active(
        self, id: int, restart_count: int, api_port: int
    ) -> BW150ScheduledPair:
        \"\"\"Read the exact active proof via the assigned Worker-only review route.\"\"\"
        response = self._client.get_httpx_client().get(
            f"{self._url}/{id}/native-bw150-proof",
            params={"active_restart_count": restart_count, "active_api_port": api_port},
        )
        raise_if_response_error(response)
        return BW150ScheduledPair.model_validate(response.json())

    def prepare_native_bw150_v1(
""")
