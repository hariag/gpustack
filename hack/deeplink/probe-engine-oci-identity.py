"""Compare an archived OCI manifest with an existing local image without saving its layers."""

import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess


def probe(archive, repository, expected_digest):
    path = Path(archive)
    with path.open("rb") as file:
        raw = file.read(1024 * 1024 + 1)
    assert len(raw) <= 1024 * 1024
    assert f"sha256:{hashlib.sha256(raw).hexdigest()}" == expected_digest
    document = json.loads(raw)
    assert document["schemaVersion"] == 2
    assert document["mediaType"] in (
        "application/vnd.docker.distribution.manifest.v2+json",
        "application/vnd.oci.image.manifest.v1+json",
    )
    config = document["config"]["digest"]
    digest = re.compile(r"sha256:[0-9a-f]{64}")
    assert digest.fullmatch(config)
    layers = document["layers"]
    assert layers and all(digest.fullmatch(entry["digest"]) and entry["size"] > 0
                          for entry in layers)
    by_content, = json.loads(subprocess.check_output(["docker", "image", "inspect", config]))
    reference = f"{repository}@{expected_digest}"
    by_registry, = json.loads(subprocess.check_output(["docker", "image", "inspect", reference]))
    assert by_content["Id"] == by_registry["Id"] == config
    assert reference in by_content["RepoDigests"]
    assert by_content["Os"] == "linux" and by_content["Architecture"] == "amd64"
    diff_ids = by_content["RootFS"]["Layers"]
    assert len(diff_ids) == len(layers) and all(digest.fullmatch(part) for part in diff_ids)
    assert diff_ids == by_registry["RootFS"]["Layers"]
    print(json.dumps({
        "manifest": expected_digest, "config": config, "platform": "linux/amd64",
        "cached_diff_ids": len(diff_ids),
        "cached_diff_ids_sha256": hashlib.sha256(
            json.dumps(diff_ids, separators=(",", ":")).encode()
        ).hexdigest(),
    }, sort_keys=True))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("archive")
    parser.add_argument("repository")
    parser.add_argument("expected_digest")
    probe(**vars(parser.parse_args()))
