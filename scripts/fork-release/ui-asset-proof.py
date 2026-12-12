#!/usr/bin/env python3
"""Record GPUStack UI entry bytes and verify a package or running HTTP endpoint."""

import argparse
import hashlib
import json
import pathlib
import re
import sys
import urllib.parse
import urllib.request
from html.parser import HTMLParser

MAX_BYTES = 32 * 1024 * 1024


class EntryScripts(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.paths = []

    def handle_starttag(self, tag, attributes):
        if tag != "script":
            return
        src = dict(attributes).get("src")
        if not src:
            return
        if not re.fullmatch(r"/?[a-zA-Z0-9_./-]+\.js", src):
            raise ValueError(f"Unsupported script path in index.html: {src!r}")
        relative = src.removeprefix("/")
        if any(part in ("", ".", "..") for part in relative.split("/")):
            raise ValueError(f"Noncanonical script path: {src!r}")
        self.paths.append("/" + relative)


def scripts(index):
    parser = EntryScripts()
    parser.feed(index.decode("utf-8"))
    if not parser.paths:
        raise ValueError("No referenced JavaScript entry in index.html")
    return sorted(set(parser.paths))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def evidence(index, read_entry):
    return {
        "index_sha256": digest(index),
        "entry_scripts": {
            path: digest(read_entry(path)) for path in scripts(index)
        },
    }


def file_evidence(root):
    root = pathlib.Path(root).resolve()

    def read_entry(path):
        asset = (root / path.removeprefix("/")).resolve(strict=True)
        if not asset.is_relative_to(root):
            raise ValueError(f"Asset escaped UI root: {path}")
        with asset.open("rb") as f:
            return read_bounded(f)

    return evidence(read_entry("/index.html"), read_entry)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def read_bounded(f):
    content = f.read(MAX_BYTES + 1)
    if len(content) > MAX_BYTES:
        raise ValueError("Asset exceeds size limit")
    return content


def http_evidence(base):
    u = urllib.parse.urlsplit(base)
    if (
        u.scheme not in ("http", "https")
        or not u.hostname
        or u.username is not None
        or u.path not in ("", "/")
        or u.query
        or u.fragment
    ):
        raise ValueError("Use the GPUStack server origin without credentials or path")
    origin = urllib.parse.urlunsplit((u.scheme, u.netloc, "", "", ""))
    opener = urllib.request.build_opener(NoRedirect())

    def read_entry(path):
        req = urllib.request.Request(
            origin + path,
            headers={"Cache-Control": "no-cache", "Accept-Encoding": "identity"},
        )
        with opener.open(req, timeout=20) as response:
            enc = response.headers.get("Content-Encoding", "identity")
            if response.status != 200 or enc.lower() != "identity":
                raise ValueError(f"Unexpected response for {path}: {response.status}/{enc}")
            return read_bounded(response)

    return evidence(read_entry("/"), read_entry)


def verify(expected, observed, scope):
    if observed != expected:
        raise ValueError(
            f"{scope} UI bytes differ: expected={expected!r}; observed={observed!r}"
        )
    print(json.dumps({"scope": scope, **observed}, sort_keys=True))


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cmds = cli.add_subparsers(dest="cmd", required=True)
    cmds.add_parser("record").add_argument("directory")
    p = cmds.add_parser("files")
    p.add_argument("manifest")
    p.add_argument("directory")
    p = cmds.add_parser("http")
    p.add_argument("manifest")
    p.add_argument("origin")
    cmds.add_parser("installed").add_argument("manifest_json")
    args = cli.parse_args()
    if args.cmd == "record":
        print(json.dumps(file_evidence(args.directory), sort_keys=True))
    elif args.cmd == "files":
        expected = json.loads(pathlib.Path(args.manifest).read_text(encoding="utf-8"))
        verify(expected, file_evidence(args.directory), "files")
    elif args.cmd == "http":
        expected = json.loads(pathlib.Path(args.manifest).read_text(encoding="utf-8"))
        verify(expected, http_evidence(args.origin), "http")
    else:
        import gpustack

        installed_ui = pathlib.Path(gpustack.__file__).parent / "ui"
        verify(json.loads(args.manifest_json), file_evidence(installed_ui), "installed")


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError) as exc:
        sys.exit(str(exc))
