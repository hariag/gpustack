"""Validate the Docker archive exported from the exact upstream amd64 manifest."""

import argparse
import gzip
import hashlib
import json
import tarfile
from pathlib import Path


DIGEST = "sha256:cee5be1e3befa8784aa38ad1dfdfce5c121a9d067026d441988e25415404ba2e"
MAX_ARCHIVE = 220 * 1024 * 1024


def digest_value(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def digest_stream(file):
    hash_ = hashlib.sha256()
    size = 0
    while True:
        b = file.read(1024 * 1024)
        if not b:
            return "sha256:" + hash_.hexdigest(), size
        size += len(b)
        hash_.update(b)


def verify(manifest_path, tar_path):
    raw = Path(manifest_path).read_bytes()
    # Some CLI releases append a display newline to the registry response.
    if digest_value(raw) != DIGEST and raw.endswith(b"\n"):
        raw = raw[:-1]
    if digest_value(raw) != DIGEST:
        raise ValueError("official platform manifest digest mismatch")
    remote = json.loads(raw)
    if remote.get("schemaVersion") != 2 or not remote.get("layers"):
        raise ValueError("expected a platform manifest rather than an index")
    if Path(tar_path).stat().st_size > MAX_ARCHIVE:
        raise ValueError("archive exceeded the permitted small image size")
    with tarfile.open(tar_path, "r:") as archive:
        names = archive.getnames()
        if len(names) != len(set(names)):
            raise ValueError("duplicate archive member")
        for member in archive.getmembers():
            if member.name.startswith("/") or ".." in Path(member.name).parts:
                raise ValueError("unexpected archive traversal")
        (row,) = json.load(archive.extractfile("manifest.json"))
        conf = archive.extractfile(row["Config"]).read()
        if digest_value(conf) != remote["config"]["digest"] or len(conf) != remote["config"]["size"]:
            raise ValueError("image configuration descriptor did not match")
        cfg = json.loads(conf)
        if cfg["architecture"] != "amd64" or cfg["os"] != "linux":
            raise ValueError("unexpected platform")
        layers = row["Layers"]
        diff_ids = cfg["rootfs"]["diff_ids"]
        if not len(layers) == len(remote["layers"]) == len(diff_ids):
            raise ValueError("layer count mismatch")
        for filename, expected, diff_id in zip(layers, remote["layers"], diff_ids):
            with archive.extractfile(filename) as file:
                digest, size = digest_stream(file)
            if digest != expected["digest"] or size != expected["size"]:
                raise ValueError("compressed layer descriptor did not match")
            # Docker verifies diff IDs internally; check now, before transferring.
            if not expected["mediaType"].endswith(("gzip", "gzip+tar")):
                raise ValueError("unexpected compression format")
            with archive.extractfile(filename) as file:
                with gzip.GzipFile(fileobj=file) as layer:
                    actual_diff, _ = digest_stream(layer)
            if actual_diff != diff_id:
                raise ValueError("uncompressed layer diff ID did not match")
    print(json.dumps({"manifest": DIGEST, "config": remote["config"]["digest"],
                      "platform": "linux/amd64", "layers": len(layers)}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("manifest")
    parser.add_argument("archive")
    args = parser.parse_args()
    verify(args.manifest, args.archive)
