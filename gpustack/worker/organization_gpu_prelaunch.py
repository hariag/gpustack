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
