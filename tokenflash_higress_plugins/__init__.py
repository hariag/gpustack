"""HTTP distribution of bundled TokenFlash gateway plugins."""

import json
from pathlib import Path

from tokenflash_higress_plugins.server import router

__version__ = json.loads(
    Path(__file__).with_name("manifest.json").read_text(encoding="utf-8")
)["version"]
__all__ = ["__version__", "router"]
