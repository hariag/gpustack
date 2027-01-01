"""Stage the matching TokenFlash UI build without contacting a public mirror."""

import os
from pathlib import Path
import shutil
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def stage(root: Path, configured: str | None = None) -> None:
    target = root / "tokenflash" / "ui"
    if target.is_symlink() or (root / "tokenflash").is_symlink():
        raise ValueError("UI destination must be inside the source tree")
    if os.environ.get("UI_DOWNLOAD", "true").lower() != "true":
        return
    if configured:
        src = Path(configured).expanduser().resolve()
    else:
        src = next(
            (
                path
                for path in (
                    root / "ui-dist",
                    root.parent / "tokenflash-ui" / "dist",
                    target,
                )
                if (path / "index.html").is_file()
            ),
            None,
        )
    if not src or not (src / "index.html").is_file():
        raise ValueError(
            "Build the matching UI and point TOKENFLASH_UI_DIST at its dist "
            "directory. Set UI_DOWNLOAD=false for a backend-only installation."
        )
    if src == target:
        return
    if src in target.parents or target in src.parents:
        raise ValueError("UI input and destination must be separate directories")
    if any(path.is_symlink() for path in src.rglob("*")):
        raise ValueError("UI distribution must not include symlinks")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        staged = Path(tmp) / "assets"
        previous = Path(tmp) / "previous"
        shutil.copytree(src, staged)
        if target.exists():
            target.replace(previous)
        try:
            staged.replace(target)
        except OSError:
            if previous.exists():
                previous.replace(target)
            raise


if __name__ == "__main__":
    try:
        stage(ROOT, os.environ.get("TOKENFLASH_UI_DIST"))
    except (ValueError, OSError) as exc:
        sys.exit(str(exc))
