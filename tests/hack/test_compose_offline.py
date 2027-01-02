"""Check offline image overrides without starting a container or contacting a registry."""

import os
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[2]
FILES = ("server", "external-observability")


def _path(variant):
    return ROOT / f"docker-compose/docker-compose.{variant}.yaml"


@pytest.mark.parametrize("variant", FILES)
def test_offline_server_settings(variant):
    service = yaml.safe_load(_path(variant).read_bytes())["services"][
        "tokenflash-server"
    ]
    assert service["image"].startswith("${TOKENFLASH_IMAGE:-")
    assert "tokenflash-data:/var/lib/tokenflash" in service["volumes"]
    assert service["stop_grace_period"] == "60s"


@pytest.mark.parametrize("variant", FILES)
@pytest.mark.parametrize(
    "override", ["", "registry.example.org/mirror/tokenflash:20270102"]
)
def test_resolve_offline_image(variant, override, tmp_path):
    docker = shutil.which("docker")
    if (
        not docker
        or subprocess.run(
            [docker, "compose", "version"], capture_output=True, timeout=15
        ).returncode
    ):
        pytest.skip("requires Docker Compose v2")
    env = dict(os.environ)
    env.update(
        TOKENFLASH_IMAGE=override,
        IMAGE_NAMESPACE="internal",
        TOKENFLASH_IMAGE_NAMESPACE="internal",
        TOKENFLASH_TAG="20270101",
        IMAGE_REGISTRY="registry.example.org",
        TOKENFLASH_GRAFANA_URL="https://grafana.example.org",
        COMPOSE_DISABLE_ENV_FILE="1",
    )
    result = subprocess.run(
        [docker, "compose", "-f", str(_path(variant)), "config", "--images"],
        cwd=tmp_path,
        capture_output=True,
        env=env,
        check=True,
        timeout=15,
        text=True,
    )
    images = result.stdout.splitlines()
    reference = override or "registry.example.org/internal/tokenflash:20270101"
    assert images.count(reference) == 1
    assert not any("/tokenflash:" in image and image != reference for image in images)
