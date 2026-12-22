"""Use only normal public OCI blob requests with a verified per-layer cache."""

import argparse
import concurrent.futures
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

EXPECTED = "sha256:cee5be1e3befa8784aa38ad1dfdfce5c121a9d067026d441988e25415404ba2e"
REPO = "docker.io/vllm/vllm-router"
OFFICIAL_TAG = REPO + ":v0.1.17-x86_64"
FLOOR = 2 * 1024**3
TOTAL_LIMIT = 220 * 1024**2


def sha(data):
    return "sha256:" + hashlib.sha256(data).hexdigest()


def record(path):
    with path.open("rb") as f:
        h = hashlib.sha256()
        total = 0
        for piece in iter(lambda: f.read(1024 * 1024), b""):
            h.update(piece)
            total += len(piece)
        return "sha256:" + h.hexdigest(), total


def main(directory, old_archive):
    root = Path(directory).resolve(strict=True)
    if not root.is_dir() or shutil.disk_usage(root).free < FLOOR:
        raise ValueError("insufficient isolated cache capacity")
    raw = (root / "manifest.json").read_bytes()
    if sha(raw) != EXPECTED and raw.endswith(b"\n"):
        raw = raw[:-1]
    if sha(raw) != EXPECTED:
        raise ValueError("upstream manifest digest did not match")
    manifest = json.loads(raw)
    desc = [manifest["config"], *manifest["layers"]]
    allowed = {i["digest"]: i["size"] for i in desc}
    if sum(allowed.values()) > TOTAL_LIMIT:
        raise ValueError("not an approved small image")
    cache = root / "blobs"
    cache.mkdir(mode=0o700, exist_ok=True)

    def name(digest):
        algorithm, value = digest.split(":", 1)
        if algorithm != "sha256" or len(value) != 64 or int(value, 16) < 0 or value.lower() != value:
            raise ValueError("bad descriptor")
        return cache / value

    def valid(path, digest):
        return path.is_file() and record(path) == (digest, allowed[digest])

    # Salvage only complete digest-matched bytes from the earlier partial archive.
    if old_archive:
        try:
            with tarfile.open(old_archive, "r|") as tar:
                for member in tar:
                    if not member.isfile() or member.size not in allowed.values():
                        continue
                    with tempfile.NamedTemporaryFile(dir=cache, prefix="candidate-", delete=False) as f:
                        tmp = Path(f.name)
                        try:
                            with tar.extractfile(member) as src:
                                shutil.copyfileobj(src, f)
                            f.flush()
                            digest, size = record(tmp)
                            if allowed.get(digest) == size:
                                os.replace(tmp, name(digest))
                        finally:
                            tmp.unlink(missing_ok=True)
        except (tarfile.TarError, EOFError):
            # The previous bounded attempt can end mid-member.
            pass

    def get(digest):
        target = name(digest)
        if not valid(target, digest):
            with tempfile.NamedTemporaryFile(dir=cache, prefix="download-", delete=False) as file:
                tmp = Path(file.name)
                try:
                    subprocess.run(["crane", "blob", REPO + "@" + digest], stdout=file,
                                   check=True, timeout=2400)
                    file.flush()
                    if not valid(tmp, digest):
                        raise ValueError("official OCI blob digest/size mismatch")
                    os.replace(tmp, target)
                finally:
                    tmp.unlink(missing_ok=True)
        if shutil.disk_usage(root).free < FLOOR:
            raise ValueError("cache crossed its disk floor")
        print("verified", digest, allowed[digest], flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=3) as pool:
        for _ in pool.map(get, allowed):
            pass

    config_digest = manifest["config"]["digest"]
    conf = json.loads(name(config_digest).read_bytes())
    if (conf["os"], conf["architecture"]) != ("linux", "amd64"):
        raise ValueError("unexpected image architecture")
    config_name = config_digest.split(":")[1] + ".json"
    layer_names = [i["digest"].split(":")[1] + ".tar.gz" for i in manifest["layers"]]
    archive = root / "verified-router.tar"
    with tarfile.open(archive, "w") as tar:
        tar.add(name(config_digest), config_name)
        for i, layer_name in zip(manifest["layers"], layer_names):
            tar.add(name(i["digest"]), layer_name)
        data = json.dumps([{"Config": config_name, "RepoTags": [OFFICIAL_TAG],
                            "Layers": layer_names}]).encode()
        metadata = tarfile.TarInfo("manifest.json")
        metadata.size = len(data)
        metadata.mode = 0o644
        tar.addfile(metadata, io.BytesIO(data))
    print("archive", archive.name, "config", config_digest, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("directory")
    parser.add_argument("--partial-archive")
    args = parser.parse_args()
    main(args.directory, args.partial_archive)
