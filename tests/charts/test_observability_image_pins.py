"""Keep pinned Tempo and Alloy image versions aligned across chart, Dockerfile, and CLI."""

import importlib
import pathlib
import re

from tokenflash.cmd import images

REPO_ROOT = pathlib.Path(__file__).resolve().parents[2]


def test_observability_image_pins_stay_in_sync():
    dockerfile = (REPO_ROOT / "pack" / "Dockerfile").read_text()
    alloy_dockerfile = re.search(r"^ARG ALLOY_VERSION=(\S+)$", dockerfile, re.MULTILINE)
    tempo_dockerfile = re.search(r"^ARG TEMPO_VERSION=(\S+)$", dockerfile, re.MULTILINE)
    assert alloy_dockerfile is not None
    assert tempo_dockerfile is not None
    assert alloy_dockerfile.group(1) == images.alloy_version
    assert tempo_dockerfile.group(1) == images.tempo_version

    namespace = re.search(
        r"^ARG TOKENFLASH_IMAGE_NAMESPACE=(\S+)$", dockerfile, re.MULTILINE
    )
    assert namespace and namespace.group(1) == "tokenflash"
    for image, version in (
        ("alloy", images.alloy_version),
        ("tempo", images.tempo_version),
    ):
        stage = re.search(rf"^FROM (\S+) AS {image}$", dockerfile, re.MULTILINE)
        assert stage
        for registry in (namespace.group(1), "mirror.example.invalid/team"):
            resolved = stage.group(1).replace("${TOKENFLASH_IMAGE_NAMESPACE}", registry)
            resolved = resolved.replace("${" + image.upper() + "_VERSION}", version)
            assert resolved == f"{registry}/mirrored-{image}:{version}"

    alloy_template = (
        REPO_ROOT / "charts" / "tokenflash-chart" / "templates" / "alloy.yaml"
    ).read_text()
    tempo_template = (
        REPO_ROOT / "charts" / "tokenflash-chart" / "templates" / "tempo.yaml"
    ).read_text()
    helpers = (
        REPO_ROOT / "charts" / "tokenflash-chart" / "templates" / "_helper.tpl"
    ).read_text()
    assert f"tokenflash/mirrored-alloy:{images.alloy_version}" in helpers
    assert 'include "tokenflash.alloyImage"' in alloy_template
    assert 'include "tokenflash.alloyImage"' in helpers
    assert f"tokenflash/mirrored-tempo:{images.tempo_version}" in tempo_template


def test_exported_images_include_observability_workloads():
    from tokenflash_runtime.cmds import list_images

    importlib.import_module("tokenflash.cmd.images")
    exported = {image.name for image in list_images()}

    assert {
        f"tokenflash/mirrored-alloy:{images.alloy_version}",
        f"tokenflash/mirrored-tempo:{images.tempo_version}",
    } <= exported
