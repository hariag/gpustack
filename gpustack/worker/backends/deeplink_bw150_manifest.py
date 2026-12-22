"""BW150 materialized-model tree v1; standalone inside the role container."""

import hashlib
import json
import os
import stat

SCHEMA = "gpustack.bw150.model-tree.v1"
READ_CHUNK = 1 << 20


def _hash_regular(directory_fd, name):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(name, flags, dir_fd=directory_fd)
    with os.fdopen(fd, "rb") as stream:
        before = os.fstat(stream.fileno())
        if not stat.S_ISREG(before.st_mode):
            raise ValueError("BW150 model artifact is not a regular file")
        hasher = hashlib.sha256()
        size = 0
        for chunk in iter(lambda: stream.read(READ_CHUNK), b""):
            size += len(chunk)
            hasher.update(chunk)
        after = os.fstat(stream.fileno())
        if (
            size != before.st_size
            or after.st_size != before.st_size
            or after.st_mtime_ns != before.st_mtime_ns
            or after.st_ctime_ns != before.st_ctime_ns
        ):
            raise ValueError("BW150 model artifact changed during validation")
    return size, hasher.hexdigest()


def _walk(directory_fd, prefix, entries):
    for name in sorted(os.listdir(directory_fd)):
        path = f"{prefix}/{name}" if prefix else name
        st = os.stat(name, dir_fd=directory_fd, follow_symlinks=False)
        if stat.S_ISDIR(st.st_mode):
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            child = os.open(name, flags, dir_fd=directory_fd)
            try:
                _walk(child, path, entries)
            finally:
                os.close(child)
        elif stat.S_ISREG(st.st_mode):
            size, digest = _hash_regular(directory_fd, name)
            entries.append({"path": path, "size": size, "sha256": digest})
        else:
            raise ValueError(
                "BW150 tree must be materialized, without links or specials"
            )


def read_model_tree_v1(root):
    """Hash regular file bytes; paths are relative and sorted by Unicode code point.

    Directories without files are not part of the manifest. Device nodes,
    symlinks and non-UTF8 names are not accepted. The root must be a dedicated
    materialized snapshot, not a mutable shared Hugging Face cache directory.
    """
    if os.name != "posix":
        raise ValueError("BW150 model-tree verification requires a POSIX runtime")
    flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
    fd = os.open(root, flags)
    entries = []
    try:
        _walk(fd, "", entries)
    finally:
        os.close(fd)
    if not entries:
        raise ValueError("BW150 model tree is empty")
    entries.sort(key=lambda row: row["path"])
    for row in entries:
        # Reject undecodable filesystem names rather than canonicalizing them.
        row["path"].encode("utf-8", errors="strict")
    return {"schema": SCHEMA, "files": entries}


def model_tree_v1_digest(root):
    canonical = json.dumps(
        read_model_tree_v1(root),
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return "sha256:" + hashlib.sha256(canonical).hexdigest()
