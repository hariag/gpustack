#!/usr/bin/env python3
"""Derive an isolated review wheel; never install or publish it."""
import argparse
import base64
import csv
import datetime
import hashlib
import io
import json
import os
import re
import subprocess
import tarfile
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

NAME = "gpustack_higress_plugins"
PLUGIN = "gpustack-token-usage"
HERE = Path(__file__).resolve().parent
LOCK = HERE / "inputs.lock.json"
PATCH = HERE / "usage-outcome.patch"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def checked_file(path, sha):
    data = Path(path).read_bytes()
    require(digest(data) == sha, f"{Path(path).name}: SHA256 mismatch")
    return data


def read_wheel(data):
    files = {}
    with zipfile.ZipFile(io.BytesIO(data)) as src:
        require(sum(i.file_size for i in src.infolist()) <= 256 * 1024**2,
                "unexpected wheel size")
        for item in src.infolist():
            if item.is_dir():
                continue
            path = PurePosixPath(item.filename)
            require(
                not path.is_absolute() and ".." not in path.parts
                and str(path) == item.filename and "\\" not in item.filename
                and item.filename not in files,
                f"invalid or duplicate wheel path {item.filename}",
            )
            mode = (item.external_attr >> 16) & 0o170000
            require(mode in (0, 0o100000), f"unexpected wheel type {item.filename}")
            files[item.filename] = (
                src.read(item), 0o755 if (item.external_attr >> 16) & 0o111 else 0o644
            )
    return files


def records(files, record_path):
    out = io.StringIO(newline="")
    w = csv.writer(out, lineterminator="\n")
    for name, (data, _) in sorted(files.items()):
        if name != record_path:
            hashed = base64.urlsafe_b64encode(hashlib.sha256(data).digest()).rstrip(b"=")
            w.writerow((name, "sha256=" + hashed.decode("ascii"), len(data)))
    w.writerow((record_path, "", ""))
    return out.getvalue().encode("utf-8")


def derive(stock, wasm, lock):
    require(digest(stock) == lock["stock_wheel_sha256"], "stock wheel SHA256 mismatch")
    require(wasm.startswith(b"\0asm\x01\0\0\0"), "invalid WebAssembly header")
    files = read_wheel(stock)
    old_version, new_version = lock["stock_version"], lock["review_version"]
    old_module, new_module = lock["stock_module"], lock["review_module"]
    old_info = f"{NAME}-{old_version}.dist-info/"
    new_info = f"{NAME}-{new_version}.dist-info/"
    manifest = f"{NAME}/manifest.json"
    old_prefix = f"{NAME}/plugins/{PLUGIN}/{old_module}"
    new_prefix = f"{NAME}/plugins/{PLUGIN}/{new_module}"
    require(old_prefix + "/plugin.wasm" in files, "expected stock module missing")
    for filename in ("WHEEL", "METADATA", "RECORD"):
        require(old_info + filename in files, f"stock wheel lacks {filename}")
    require(manifest in files, "stock manifest missing")
    require(not any(
        p.startswith(new_prefix + "/") or p.startswith(new_info)
        or p.endswith(("/RECORD.jws", "/RECORD.p7s")) for p in files
    ), "unexpected review path or signed stock RECORD")
    spec = json.loads(files[manifest][0])
    entry = spec["plugins"][PLUGIN]
    require(spec["version"] == old_version and entry["latest"] == old_module
            and entry["versions"] == [old_module] and entry.get("source") == "local",
            "unexpected stock manifest")
    spec["version"] = new_version
    entry["latest"] = new_module
    entry["versions"] = [new_module, old_module]
    files[manifest] = (
        (json.dumps(spec, sort_keys=True, indent=2, ensure_ascii=False) + "\n").encode(),
        0o644,
    )
    when = datetime.datetime.fromtimestamp(
        lock["source_date_epoch"], datetime.timezone.utc,
    )
    info = when.replace(tzinfo=None).isoformat()
    metadata = (
        f"Plugin Name: {PLUGIN}\nSize: {len(wasm)} bytes\n"
        f"Last Modified: {info}\nCreated: {info}\n"
        f"MD5: {hashlib.md5(wasm, usedforsecurity=False).hexdigest()}\n"
    )
    files[new_prefix + "/plugin.wasm"] = (wasm, 0o644)
    files[new_prefix + "/metadata.txt"] = (metadata.encode(), 0o644)
    data, mode = files.pop(old_info + "METADATA")
    head, token, tail = data.partition(b"\n\n")
    require(token == b"\n\n", "invalid wheel metadata headers")
    head, n = re.subn(rb"(?m)^Version: " + re.escape(old_version.encode()) + rb"$",
                      b"Version: " + new_version.encode(), head)
    require(n == 1, "unexpected wheel Version header")
    files[new_info + "METADATA"] = (head + token + tail, mode)
    del files[old_info + "RECORD"]
    for filename in list(files):
        if filename.startswith(old_info):
            files[new_info + filename[len(old_info):]] = files.pop(filename)
    record = new_info + "RECORD"
    files[record] = (records(files, record), 0o644)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_STORED) as out:
        for filename, (payload, mode) in sorted(files.items()):
            entry = zipfile.ZipInfo(filename, when.timetuple()[:6])
            entry.create_system = 3
            entry.external_attr = (0o100000 | mode) << 16
            out.writestr(entry, payload)
    result = buf.getvalue()
    check = read_wheel(result)
    require(check == files and check[record][0] == records(check, record),
            "review wheel RECORD/content verification failed")
    return result


def command(args, cwd=None, env=None):
    return subprocess.check_output(args, cwd=cwd, env=env, text=True).strip()


def rebuild(source, work, cache, patch, lock, native_tests):
    pin = lock["upstream_commit"]
    require(command(["git", "-C", source, "rev-parse", pin]) == pin,
            "unexpected upstream commit")
    require(command(["git", "-C", source, "rev-parse", f"{pin}^{{tree}}"])
            == lock["upstream_tree"], "unexpected upstream tree")
    # The source input may contain local edits: archive the exact Git object only.
    with subprocess.Popen(
        ["git", "-C", source, "archive", "--format=tar", pin], stdout=subprocess.PIPE,
    ) as proc:
        with tarfile.open(fileobj=proc.stdout, mode="r|") as stream:
            stream.extractall(work, filter="data")
        require(proc.wait() == 0, "cannot archive pinned upstream source")
    subprocess.run(["git", "apply", "--check", patch], cwd=work, check=True)
    subprocess.run(["git", "apply", patch], cwd=work, check=True)
    plugin = work / "extensions" / PLUGIN
    env = os.environ.copy()
    for k in ("GOOS", "GOARCH", "GOFLAGS", "GOCACHE", "GOWORK", "GOROOT", "GOPATH",
              "GOENV", "GOEXPERIMENT", "GOWASM"):
        env.pop(k, None)
    env.update(
        GOWORK="off", GOTOOLCHAIN="local", GOENV="off", GOPROXY="off",
        GOSUMDB="off", GOVCS="*:off", GONOPROXY="none", CGO_ENABLED="0",
        GOMODCACHE=str(cache), GOCACHE=str(work / ".go-cache"),
        SOURCE_DATE_EPOCH=str(lock["source_date_epoch"]),
    )
    require(command(["go", "version"], env=env).split()[2] == lock["go_version"],
            "wrong Go toolchain")
    sum_file = plugin / "go.sum"
    original_sums = sum_file.read_bytes()
    subprocess.run(["go", "mod", "verify"], cwd=plugin, env=env, check=True)
    expanded_sums = sum_file.read_bytes()
    if expanded_sums != original_sums:
        require(set(original_sums.splitlines()) <= set(expanded_sums.splitlines()),
                "module graph verification changed pinned sums")
        # Verifier may add graph-only .mod sums; build from the exact input.
        sum_file.write_bytes(original_sums)
    if native_tests:
        subprocess.run(["go", "test", "-mod=readonly", "./..."],
                       cwd=plugin, env=env, check=True)
    wasm = work / "plugin.wasm"
    env.update(GOOS="wasip1", GOARCH="wasm")
    subprocess.run(["go", "build", *lock["wasm_build_flags"], "-o", wasm, "."],
                   cwd=plugin, env=env, check=True)
    return wasm.read_bytes()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stock_wheel", type=Path)
    parser.add_argument("output_dir", type=Path)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--reviewed-wasm", type=Path)
    group.add_argument("--rebuild", type=Path, metavar="OFFICIAL_GIT_CHECKOUT")
    parser.add_argument("--offline-cache", type=Path)
    a = parser.parse_args()
    lock = json.loads(LOCK.read_text())
    stock = checked_file(a.stock_wheel, lock["stock_wheel_sha256"])
    checked_file(PATCH, lock["patch_sha256"])
    expected_wasm = expected_wheel = None
    if a.reviewed_wasm:
        require(a.offline_cache is None, "--offline-cache only applies to rebuild")
        wasm = checked_file(a.reviewed_wasm, lock["live_reference_wasm_sha256"])
        source = "previous-live-Wasm/repack-only"
    else:
        require(a.offline_cache is not None and a.offline_cache.is_dir(),
                "--offline-cache must point to a prefetched Go module cache")
        cache = a.offline_cache.resolve()
        with tempfile.TemporaryDirectory(prefix="higress-review-a-") as one:
            wasm = rebuild(a.rebuild.resolve(), Path(one), cache, PATCH, lock, True)
        with tempfile.TemporaryDirectory(prefix="higress-review-b-") as two:
            second = rebuild(a.rebuild.resolve(), Path(two), cache, PATCH, lock, False)
        require(wasm == second, "clean-path rebuild is not reproducible")
        source = "two-offline-source-builds"
        if lock["deterministic_review_wasm_sha256"]:
            expected_wasm = lock["deterministic_review_wasm_sha256"]
            expected_wheel = lock["deterministic_review_wheel_sha256"]
    require(expected_wasm is None or digest(wasm) == expected_wasm, "locked Wasm differs")
    wheel = derive(stock, wasm, lock)
    require(wheel == derive(stock, wasm, lock), "wheel derivation is not reproducible")
    require(expected_wheel is None or digest(wheel) == expected_wheel, "locked wheel differs")
    a.output_dir.mkdir(parents=True, exist_ok=True)
    name = f"{NAME}-{lock['review_version']}-py3-none-any.whl"
    receipt = {
        "source": source,
        "wasm_sha256": digest(wasm),
        "wheel_sha256": digest(wheel),
        "input_wheel_sha256": lock["stock_wheel_sha256"],
        "upstream_commit": lock["upstream_commit"],
        "patch_sha256": lock["patch_sha256"],
        "module_version": lock["review_module"],
        "wheel_version": lock["review_version"],
        "source_variant_matches_live_reference": digest(wasm) == lock["live_reference_wasm_sha256"],
        "release_ready": False,
    }
    with (a.output_dir / name).open("xb") as target:
        target.write(wheel)
    with (a.output_dir / "review-provenance.json").open("x") as target:
        target.write(json.dumps(receipt, sort_keys=True, indent=2) + "\n")
    print("HIGRESS_PACK_REVIEW", json.dumps(receipt, sort_keys=True))


if __name__ == "__main__":
    main()
