"""Versioned, tenant-private static NIM YAML and deployment admission."""

import re
from datetime import datetime, timezone
from hashlib import sha256
from typing import Optional

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from tokenflash.api.exceptions import BadRequestException, NotFoundException
from tokenflash.schemas.nim_recipes import (
    DIGEST,
    MAX_BYTES,
    MODE,
    MODEL_PATH,
    RECIPE_DIR,
    RECIPE_ID,
    NimRecipeInput,
    NimRecipePublic,
)
from tokenflash.schemas.system_settings import SystemSetting

# Settings exposes a closed registry of keys. These internal rows are never
# registered there. The namespace includes the owning principal even for admins.
_SECRET = re.compile(
    r"(?i)(?:^|[-_])(auth(?:orization)?|(?:api|private|access)[-_]?key|"
    r"token|password|secret|credentials?)(?:$|[-_](?:id|file|key|value)$)"
)
_CREDENTIAL = re.compile(
    r"(?i)://[^/\s]*@|bearer\s+\S+|(?:token|password|api[_-]?key|signature)="
    r"|(?:hf_|nvapi-|sk-)[A-Za-z0-9_-]{16,}|-----BEGIN .*PRIVATE KEY"
)
_MANAGED_KEYS = {
    "env",
    "environment",
    "model",
    "model_path",
    "model_name",
    "served_model_name",
    "tokenizer",
    "tokenizer_path",
    "revision",
    "code_revision",
    "tokenizer_revision",
    "host",
    "port",
    "server_port",
    "backend_port",
    "http_api_port",
    "config_file",
    "nim_config_file",
    "nim_model_path",
    "nim_server_port",
    "nim_backend_port",
    "nim_http_api_port",
    "nim_served_model_name",
}


def _invalid(message: str) -> None:
    raise BadRequestException(message=f"NIM recipe: {message}")


def _check_tree(node, depth: int = 0) -> bool:
    """Inspect plain YAML nodes, without constructing user-defined objects."""
    if depth > 36 or not node.tag.startswith("tag:yaml.org,2002:"):
        _invalid("unsupported tag or nesting depth")
    kind = node.tag.split(":")[-1]
    if kind == "map":
        seen = set()
        found = False
        for key, value in node.value:
            if key.tag != "tag:yaml.org,2002:str" or key.value in seen:
                _invalid(f"invalid or duplicate field on line {key.start_mark.line+1}")
            seen.add(key.value)
            if _SECRET.search(key.value) or _CREDENTIAL.search(key.value):
                _invalid(f"credential field on line {key.start_mark.line+1}")
            if key.value.strip().lower().replace("-", "_") in _MANAGED_KEYS:
                _invalid(f"managed field on line {key.start_mark.line+1}")
            found |= _check_tree(value, depth + 1)
        return found
    if kind == "seq":
        return any([_check_tree(child, depth + 1) for child in node.value])
    if kind not in {"str", "int", "float", "bool", "null"}:
        _invalid("only scalar, sequence and mapping values are accepted")
    if _CREDENTIAL.search(node.value):
        _invalid(f"credential value on line {node.start_mark.line+1}")
    return bool(node.value.strip()) and kind != "null"


def _validate_yaml(content: str) -> None:
    if len(content.encode("utf-8")) > MAX_BYTES:
        _invalid("expected at most 1 MiB of UTF-8 text")
    if any(tag in content for tag in ("{{", "{%", "${")):
        _invalid("dynamic templates are not supported in static service recipes")
    try:
        # Aliases and explicit tags have no place in a static service recipe.
        # Bound depth before composing a tree, including for malformed input.
        level = 0
        for token in yaml.scan(content, Loader=yaml.SafeLoader):
            if isinstance(token, (yaml.AliasToken, yaml.AnchorToken, yaml.TagToken)):
                _invalid(
                    f"aliases, anchors and tags are disabled (line {token.start_mark.line+1})"
                )
            if isinstance(
                token,
                (
                    yaml.BlockMappingStartToken,
                    yaml.BlockSequenceStartToken,
                    yaml.FlowMappingStartToken,
                    yaml.FlowSequenceStartToken,
                ),
            ):
                level += 1
            if isinstance(
                token,
                (
                    yaml.BlockEndToken,
                    yaml.FlowMappingEndToken,
                    yaml.FlowSequenceEndToken,
                ),
            ):
                level -= 1
            if level > 36:
                _invalid("maximum nesting exceeded")
        node = yaml.compose(content, Loader=yaml.SafeLoader)
        if not isinstance(node, yaml.MappingNode) or not _check_tree(node):
            _invalid("expected a non-empty service configuration mapping")
        fields = {key.value for key, _ in node.value}
        if fields.intersection({"apiVersion", "model_sets", "deployments", "variants"}):
            _invalid("deployment and catalog documents are not service configurations")
    except yaml.YAMLError as exc:
        mark = getattr(exc, "problem_mark", None)
        line = f" at line {mark.line+1}, column {mark.column+1}" if mark else ""
        raise BadRequestException(message=f"Invalid NIM YAML{line}") from None


def namespace(owner: int) -> str:
    return f"tf.nim.{owner}."


def make_version(body: NimRecipeInput, owner: int, user_id: int) -> NimRecipePublic:
    _validate_yaml(body.content)
    if _CREDENTIAL.search(body.description):
        _invalid("do not include credentials in the description")
    author = user_id if body.temporary else 0
    identity = f"{owner}:{author}:{body.name.casefold()}:{body.version.casefold()}"
    return NimRecipePublic(
        **body.model_dump(),
        id=sha256(identity.encode()).hexdigest()[:32],
        owner_principal_id=owner,
        digest=sha256(body.content.encode()).hexdigest(),
        created_at=datetime.now(timezone.utc),
    )


async def read_version(
    session: AsyncSession,
    owner: int,
    id: str,
    actor_id: Optional[int] = None,
    *,
    assigned: bool = False,
    lock: bool = False,
) -> SystemSetting:
    """Read a scoped immutable row. Only assigned launches can read private history."""
    row = None
    if re.fullmatch(r"[0-9a-f]{32}", id):
        row = await session.get(
            SystemSetting,
            namespace(owner) + id,
            with_for_update=lock,
            populate_existing=True,
        )
    metadata = row.value["metadata"] if row else {}
    if (
        metadata.get("id") != id
        or metadata.get("owner_principal_id") != owner
        or (metadata.get("temporary") and not assigned and row.updated_by != actor_id)
    ):
        raise NotFoundException(message="NIM recipe version not found")
    return row


def public_version(row: SystemSetting) -> NimRecipePublic:
    return NimRecipePublic(
        **row.value["metadata"], disabled=row.suspended, content=row.value["content"]
    )


def _model_free_engine(model) -> Optional[str]:
    image = getattr(model, "image_name", None)
    if not isinstance(image, str):
        return None
    match = re.match(
        r"^(vllm|sglang)-model-free-nim(?:[:@]|$)", image.strip().rsplit("/", 1)[-1]
    )
    return match.group(1) if match else None


def _needs_nim_validation(model) -> bool:
    env = getattr(model, "env", None) or {}
    return any(key in env for key in (MODE, RECIPE_ID, DIGEST)) or bool(
        _model_free_engine(model)
    )


def _validate_image(model, mode: str) -> None:
    if (
        model.backend != "Custom"
        or not model.image_name
        or getattr(model, "backend_version", None)
    ):
        _invalid("select Custom and an explicit NIM image, without a backend version")
    image = model.image_name.rsplit("/", 1)[-1]
    if (
        not re.fullmatch(r"[^:@\s]+(?::[\w][\w.-]*)?(?:@sha256:[0-9a-f]{64})?", image)
        or ":" not in image
        or image.endswith(":latest")
    ):
        _invalid("pin a non-latest image tag or sha256 digest")
    engine = _model_free_engine(model)
    if engine and engine != mode:
        _invalid("Model-Free image and selected engine disagree")


def validate_runtime(model) -> None:
    env = getattr(model, "env", None) or {}
    mode = env.get(MODE)
    if mode not in ("vllm", "sglang", "dedicated"):
        _invalid("choose vllm, sglang or dedicated for TOKENFLASH_NIM_MODE")
    _validate_image(model, mode)
    if "NIM_MODEL_PROFILE" in env and not re.fullmatch(
        r"[A-Za-z0-9][A-Za-z0-9_.+-]{0,255}", env["NIM_MODEL_PROFILE"] or ""
    ):
        _invalid("expected a NIM profile ID or profile name")
    if getattr(model, "model_scope_file_path", None) or getattr(
        model, "huggingface_filename", None
    ):
        _invalid("NIM requires a complete model snapshot")
    if getattr(model, "roles", None) or getattr(
        model, "distributed_inference_across_workers", False
    ):
        _invalid("use single-node replicas without PD roles")
    if getattr(model, "run_command", None) or getattr(
        model, "backend_parameters", None
    ):
        _invalid(
            "use the image entrypoint without overriding model or recipe arguments"
        )
    if env.get("NIM_MODEL_PATH") != MODEL_PATH:
        _invalid("set NIM_MODEL_PATH to the managed {{model_path}}")
    if (
        "NIM_CONFIG_FILE" in env
        or "NIM_BACKEND_PORT" in env
        or "NIM_SERVER_PORT" in env
        or "NIM_SERVED_MODEL_NAME" in env
        or env.get("NIM_HTTP_API_PORT", "{{port}}") != "{{port}}"
    ):
        _invalid("the Worker controls the recipe file, served model name and ports")
    if (RECIPE_ID in env) != (DIGEST in env):
        _invalid("the recipe id and digest must be supplied together")
    if mode == "dedicated" and RECIPE_ID in env:
        _invalid("dedicated images do not accept a Model-Free service recipe")
    for mount in getattr(model, "volume_mounts", None) or []:
        target = mount.mount_path.rstrip("/") + "/"
        if (RECIPE_DIR + "/").startswith(target) or target.startswith(RECIPE_DIR + "/"):
            _invalid("volume mount conflicts with the managed recipe directory")


async def check_nim_binding(
    session: AsyncSession,
    model,
    owner: int,
    *,
    actor_id: Optional[int] = None,
    existing: bool = False,
    for_evaluation: bool = False,
    check_only: bool = False,
) -> None:
    if any(_needs_nim_validation(r) for r in getattr(model, "roles", None) or []):
        _invalid("NIM cannot be configured on individual roles")
    if not _needs_nim_validation(model):
        return
    validate_runtime(model)
    env = model.env
    if RECIPE_ID not in env:
        return
    try:
        row = await read_version(
            session,
            owner,
            env[RECIPE_ID],
            actor_id,
            assigned=existing or for_evaluation,
            lock=not (for_evaluation or check_only),
        )
    except NotFoundException:
        raise BadRequestException(message="NIM recipe version not available") from None
    spec = public_version(row)
    if spec.disabled and not existing:
        _invalid("the selected version has been disabled")
    if spec.engine != env[MODE] or spec.digest != env[DIGEST]:
        _invalid("engine or digest differs from the selected version")
    if sha256(spec.content.encode()).hexdigest() != spec.digest:
        _invalid("stored recipe digest mismatch")
