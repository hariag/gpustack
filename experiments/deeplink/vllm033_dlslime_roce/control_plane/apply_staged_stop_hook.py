"""Apply the opt-in staged Worker lifecycle hook to an isolated 69da-derived tree."""
from pathlib import Path
import sys

source=Path(sys.argv[1])
if source.resolve()!=source or not source.is_dir():
    raise SystemExit("an absolute, canonical isolated source tree is required")
p=source/"gpustack/worker/serve_manager.py"
original=p.read_text()
find="""        logger.debug(f"Stopping model instance {mi.name or mi.id}")

        # Stop container log persistence thread
"""
put="""        logger.debug(f"Stopping model instance {mi.name or mi.id}")

        staged = getattr(self, "_native_staged_local_profile", None)
        staged_stopped = staged.stop(mi.id, mi.restart_count or 0) if staged is not None else None
        if staged_stopped is False:
            # The normal lifecycle lock is held here. Never let the stock
            # deletion path bypass a pending sidecar/model drain.
            return False

        # Stop container log persistence thread
"""
old="""        # Delete workload.
        deployment_metadata = mi.get_deployment_metadata(self._worker_id)
        if deployment_metadata:
            delete_workload(deployment_metadata.name)
"""
new="""        # Delete stock workloads. A staged role just reaped its exact
        # labeled workload; do not issue a second unqualified deletion.
        deployment_metadata = mi.get_deployment_metadata(self._worker_id)
        if deployment_metadata and staged_stopped is None:
            delete_workload(deployment_metadata.name)
"""
if original.count(find)!=1 or original.count(old)!=1:
    raise SystemExit("expected unique verified lifecycle source anchors")
p.write_text(original.replace(find,put).replace(old,new))

