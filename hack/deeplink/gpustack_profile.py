"""Opt-in DeepLink router profile for isolated GPUStack integration tests.

It deliberately does not register a public PD mode or claim engine support.
The caller supplies a digest of the separately built CPU router image.
"""

import re

from gpustack.schemas.pd_modes import (
    PDMode,
    PDRouter,
    PDRouterCapabilities,
    PDRouterPeers,
)

ROUTER_ENTRYPOINT = "/usr/local/bin/deeplink-router"

_IMAGE_DIGEST = re.compile(r"[a-z0-9][a-z0-9.:/_-]*@sha256:[0-9a-f]{64}\Z")


def staged_router_profile(image: str) -> PDMode:
    """Build the launch half of the recipe; do not configure GPU engines."""
    if not _IMAGE_DIGEST.fullmatch(image):
        raise ValueError("DeepLink router requires an OCI image pinned by digest")
    return PDMode(
        name="deeplink-staged",
        router=PDRouter(
            protocol="two_hop",
            membership_update="restart",
            image=image,
            entrypoint=[ROUTER_ENTRYPOINT],
            connection_args=[
                "--model",
                "{{model_name}}",
                "--host",
                "{{worker_ip}}",
                "--port",
                "{{port}}",
            ],
            peers=PDRouterPeers(
                style="repeated_flag",
                prefill={
                    "flag": "--prefill",
                    "value": "http://{{peer.ip}}:{{peer.port}}",
                },
                decode={
                    "flag": "--decode",
                    "value": "http://{{peer.ip}}:{{peer.port}}",
                },
            ),
            capabilities=PDRouterCapabilities(models_endpoint=True),
            health_path="/health",
        ),
    )
