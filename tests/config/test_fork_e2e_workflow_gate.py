"""The fork imports the test catalogue without enabling physical runners."""

from pathlib import Path

import yaml


def test_hardware_dispatch_is_disabled_in_fork():
    root = Path(__file__).resolve().parents[2]
    workflow = yaml.load(
        (root / ".github/workflows/e2e-runner-release.yml").read_text(),
        Loader=yaml.BaseLoader,
    )
    assert set(workflow["on"]) == {"workflow_dispatch", "repository_dispatch"}
    jobs = workflow["jobs"]
    guard = "github.repository == 'gpustack/gpustack'"
    assert jobs["plan"]["if"] == guard
    assert jobs["validate"]["if"] == guard
    assert jobs["aggregate"]["if"] == f"always() && {guard}"
    assert workflow["permissions"]["contents"] == "read"


def test_hosted_utility_gate_remains_required():
    root = Path(__file__).resolve().parents[2]
    for name in ("ci.yml", "pr.yml"):
        workflow = yaml.load(
            (root / ".github/workflows" / name).read_text(),
            Loader=yaml.BaseLoader,
        )
        job = workflow["jobs"]["e2e-utils-test"]
        assert job["runs-on"] == "ubuntu-latest"
        assert any(
            "uv run pytest -c pytest.ini --confcutdir=e2e/utils e2e/utils/tests"
            in step.get("run", "")
            for step in job["steps"]
        )
        if name == "pr.yml":
            assert "e2e-utils-test" in workflow["jobs"]["pr-checks"]["needs"]
