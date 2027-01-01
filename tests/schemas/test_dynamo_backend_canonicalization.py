import pytest

from tokenflash.routes.models import _engine_command_changed
from tokenflash.schemas.model_sets import ModelSpec
from tokenflash.schemas.models import (
    BackendEnum,
    ModelCreate,
    ModelUpdate,
    RoleSpec,
    canonicalize_changed_role_backends,
)


@pytest.mark.parametrize("schema", [ModelCreate, ModelSpec])
@pytest.mark.parametrize(
    "name, canonical",
    [("dYnAmO", BackendEnum.DYNAMO), (" DYNAMO sglang ", BackendEnum.DYNAMO_SGLANG)],
)
def test_dynamo_create_and_evaluate_canonicalize(schema, name, canonical):
    spec = schema(
        name="model",
        source="local_path",
        local_path="/model",
        backend=name,
        roles=[
            RoleSpec(name="prefill", backend="DYNAMO"),
            RoleSpec(name="decode", backend="Vendor-Dynamo"),
        ],
    )
    assert spec.backend == canonical
    assert [role.backend for role in spec.roles] == [
        BackendEnum.DYNAMO,
        "Vendor-Dynamo",
    ]


def test_dynamo_legacy_role_spelling_is_preserved_until_changed():
    stored = [RoleSpec(name="prefill", backend="dynamo")]
    unchanged = canonicalize_changed_role_backends(
        [RoleSpec(name="prefill", backend="dynamo")], stored
    )
    changed = canonicalize_changed_role_backends(
        [RoleSpec(name="prefill", backend="DYNAMO")], stored
    )
    assert unchanged[0].backend == "dynamo"
    assert changed[0].backend == BackendEnum.DYNAMO
    assert stored[0].backend == "dynamo"


@pytest.mark.parametrize(
    "stored,incoming,changed",
    [
        ("Dynamo", "dynamo", False),
        ("dynamo", "Dynamo", True),
        ("Dynamo", "Dynamo SGLang", True),
        ("Vendor-Dynamo", "vendor-dynamo", True),
    ],
)
def test_dynamo_engine_restart_checks(stored, incoming, changed):
    update = ModelUpdate(
        name="model", source="local_path", local_path="/model", backend=incoming
    )
    assert _engine_command_changed({"backend": stored}, update) is changed
