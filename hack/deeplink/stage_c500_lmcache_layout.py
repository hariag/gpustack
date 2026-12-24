#!/usr/bin/env python3
"""Generate the review-only C500 LMCache overlay from the pinned vendor file."""

import argparse
import hashlib
from pathlib import Path

SOURCE_SHA = "6fc541d3434802405477985799d69c3de721cd5937c362f32115d7d0dded8e15"
OVERLAY_SHA = "a7575d0e27a7d449d31209b032cda50ea26d85cef1b9f417143377be58737047"
OLD = '''    except Exception:
        logger.error(
            "vLLM is not available but tried to query kv cache "
            "layout information, cannot get KV cache layout"
        )
        return None
'''
NEW = '''    except ImportError:
        # vLLM 0.30 removed the legacy public helper. Resolve from the actual
        # cache configuration, then use the engine's official legacy alias map.
        from vllm.config import get_current_vllm_config
        from vllm.v1.attention.backends.utils import get_flashinfer_layout_string

        resolved = get_current_vllm_config().cache_config.get_resolved_kv_cache_layout()
        if resolved.name not in ("LBNHC", "LBHNC"):
            raise RuntimeError(f"Unverified LMCache KV layout: {resolved.name}")
        layout = get_flashinfer_layout_string(resolved)
        if layout not in ("NHD", "HND"):
            raise RuntimeError("LMCache layout alias unavailable")
        logger.info("DEEPLINK_VERIFIED_LMCACHE_LAYOUT native=%s alias=%s",
                    resolved.name, layout)
        return layout
'''


def build_overlay(original: bytes) -> bytes:
    """Fail closed on an unreviewed vendor revision or a changed patch."""
    if hashlib.sha256(original).hexdigest() != SOURCE_SHA:
        raise ValueError("unrecognized C500 LMCache source digest")
    source = original.decode("utf-8")
    if source.count(OLD) != 1:
        raise ValueError("unable to identify the unique legacy layout fallback")
    patched = source.replace(OLD, NEW).encode()
    if hashlib.sha256(patched).hexdigest() != OVERLAY_SHA:
        raise ValueError("generated C500 LMCache overlay has an unexpected digest")
    compile(patched, "lmcache/integration/vllm/utils.py", "exec")
    return patched


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("original", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    with args.original.open("rb") as original:
        patched = build_overlay(original.read(64 * 1024 + 1))
    with args.output.open("xb") as output:
        output.write(patched)
    print(OVERLAY_SHA)


if __name__ == "__main__":
    main()
