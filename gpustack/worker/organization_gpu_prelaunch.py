"""Protected launch review check using the existing Worker ClientSet.

No ordinary runtime startup path is changed by this module. The future
protected assignment bridge must require this check before every runtime start.
"""

from gpustack.worker.organization_gpu_epoch import EPOCH_REVIEW_PREFIX


class GPUWorkerPrelaunchDenied(RuntimeError):
    """The Worker must not invoke the runtime when preflight is unavailable."""


def require_protected_prelaunch(clientset, proof):
    if proof is None:
        raise GPUWorkerPrelaunchDenied("Protected Worker launch plan is missing")
    try:
        response = clientset.http_client.get_httpx_client().post(
            EPOCH_REVIEW_PREFIX + "/prelaunch", json=proof, follow_redirects=False
        )
        if response.status_code != 200:
            raise ValueError
        body = response.json()
        if (
            not isinstance(body, dict)
            or set(body) != {"approved"}
            or body["approved"] is not True
        ):
            raise ValueError
    except Exception:
        # Do not echo request contents, URL, response body or credentials.
        raise GPUWorkerPrelaunchDenied("Protected Worker launch plan denied") from None


def verify_server_launch_marker(clientset, current, *, previous=None):
    """An ordinary fresh row is a no-op, regardless of Worker env settings.

    A protected previous assignment may never become ordinary by dropping its
    marker. The caller must pass a fresh Server row, not a cache or watch event.
    """
    marker = getattr(current, "organization_gpu_launch_marker", None)
    historical = getattr(previous, "organization_gpu_launch_marker", None)
    if marker is None:
        if historical is not None:
            raise GPUWorkerPrelaunchDenied("Protected Worker launch marker was removed")
        return
    if historical is not None and historical != marker:
        raise GPUWorkerPrelaunchDenied("Protected Worker launch marker changed")
    if (
        marker.phase != "sealed"
        or not marker.lease_id
        or marker.allocation_generation is None
        or not marker.model_incarnation
    ):
        raise GPUWorkerPrelaunchDenied("Protected Worker launch marker is not sealed")
    require_protected_prelaunch(clientset, {
        "lease_id": marker.lease_id,
        "instance_id": current.id,
        "allocation_generation": marker.allocation_generation,
        "restart_count": current.restart_count or 0,
        "model_incarnation": marker.model_incarnation,
    })
