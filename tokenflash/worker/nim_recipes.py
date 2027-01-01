"""Bind the selected NIM checkpoint and immutable service YAML at launch."""

import os
import posixpath
import tempfile
from hashlib import sha256
from pathlib import Path
from typing import Dict, List

from tokenflash_runtime.deployer import (
    ContainerMount,
    ContainerMountModeEnum,
    ContainerMountVolume,
)

from tokenflash.schemas.nim_recipes import (
    CONTAINER_FILE,
    DIGEST,
    MODE,
    RECIPE_DIR,
    RECIPE_ID,
    NimRecipePublic,
)
from tokenflash.utils.path_security import resolve_safe_path


def _fetch(clientset, instance, model) -> NimRecipePublic:
    response = clientset.http_client.get_httpx_client().get(
        f"/model-instances/{instance.id}/nim-recipe",
        params={"restart_count": instance.restart_count or 0},
    )
    if response.is_error:
        raise ValueError(f"NIM recipe unavailable (HTTP {response.status_code})")
    try:
        version = NimRecipePublic.model_validate(response.json())
    except ValueError:
        raise ValueError("Invalid NIM recipe response") from None
    if (
        version.id != model.env[RECIPE_ID]
        or version.engine != model.env[MODE]
        or version.owner_principal_id != model.owner_principal_id
        or version.digest != model.env.get(DIGEST)
        or sha256(version.content.encode()).hexdigest() != version.digest
    ):
        raise ValueError("NIM recipe identity or digest mismatch")
    return version


def _publish(data_dir: Path, version: NimRecipePublic) -> Path:
    base = resolve_safe_path(data_dir)
    relative = (
        Path("nim-recipes")
        / str(version.owner_principal_id)
        / version.id
        / version.digest
    )
    directory = resolve_safe_path(relative, base_dir=base, allow_base_itself=False)
    if directory != base / relative:
        raise ValueError("Unsafe symlink in NIM recipe cache")
    directory.mkdir(mode=0o755, parents=True, exist_ok=True)
    file = directory / "recipe.yaml"
    if file.is_symlink() or any(p.name != file.name for p in directory.iterdir()):
        raise ValueError("Unsafe NIM recipe cache directory")
    # Place the staging file outside the mounted directory. Concurrent launches
    # may replace the same bytes, but never observe a partially written YAML.
    with tempfile.NamedTemporaryFile(dir=directory.parent, delete=False) as stream:
        staging = Path(stream.name)
        try:
            stream.write(version.content.encode())
            stream.flush()
            os.fsync(stream.fileno())
            staging.chmod(0o444)
            stream.close()
            staging.replace(file)
        finally:
            staging.unlink(missing_ok=True)
    if sha256(file.read_bytes()).hexdigest() != version.digest:
        raise ValueError("NIM recipe verification failed after publication")
    return directory


def prepare_nim_launch(
    clientset,
    model,
    instance,
    data_dir: Path,
    model_path: str,
    port: int,
    env: Dict[str, str],
    mounts: List[ContainerMount],
) -> None:
    """Resolve only host paths chosen by the model file controller, never a URI."""
    binding = model.env or {}
    if not binding.get(MODE):
        return
    if not model_path or not posixpath.isabs(model_path) or not port:
        raise ValueError("NIM needs a resolved model directory and serving port")
    ports = instance.ports or []
    if (
        len(ports) != 2
        or ports[0] != port
        or ports[1] == port
        or not all(isinstance(p, int) and 1 <= p <= 65535 for p in ports)
    ):
        raise ValueError("NIM requires separate reserved API and backend ports")
    for key in (MODE, DIGEST, RECIPE_ID, "NIM_CONFIG_FILE"):
        env.pop(key, None)
    env["NIM_MODEL_PATH"] = str(model_path)
    env["NIM_HTTP_API_PORT"] = str(port)
    env["NIM_SERVER_PORT"] = str(port)
    env["NIM_BACKEND_PORT"] = str(ports[1])
    env["NIM_SERVED_MODEL_NAME"] = model.name
    if RECIPE_ID not in binding:
        return
    for mount in mounts:
        path = posixpath.normpath(mount.path).rstrip("/") + "/"
        if (RECIPE_DIR + "/").startswith(path) or path.startswith(RECIPE_DIR + "/"):
            raise ValueError("NIM recipe mount path conflict")
    version = _fetch(clientset, instance, model)
    directory = _publish(data_dir, version)
    mounts.append(
        ContainerMount(
            path=RECIPE_DIR,
            mode=ContainerMountModeEnum.ROX,
            volume=ContainerMountVolume(host_path=str(directory)),
        )
    )
    env["NIM_CONFIG_FILE"] = CONTAINER_FILE
