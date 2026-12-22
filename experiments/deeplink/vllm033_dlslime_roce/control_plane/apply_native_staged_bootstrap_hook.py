"""Apply the guarded bootstrap anchor to an isolated tested Worker source only."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
if not root.is_absolute() or root.resolve()!=root or not root.is_dir():
    raise SystemExit("canonical absolute isolated source required")
path=root/"gpustack/worker/worker.py"
old=path.read_text()
key="""        await self._register()
        self._config.reload_worker_config(self._default_config)
        try:
"""
new="""        await self._register()
        self._config.reload_worker_config(self._default_config)
        if os.environ.get("GPUSTACK_BW150_LOCAL_STAGED_WORKER_PLAN"):
            from native_staged_worker_bootstrap import install_after_registration
            await install_after_registration(self)
        try:
"""
if old.count(key)!=1 or "\nimport os\n" not in old:
    raise SystemExit("exact verified registration hook anchor missing")
path.write_text(old.replace(key,new))
