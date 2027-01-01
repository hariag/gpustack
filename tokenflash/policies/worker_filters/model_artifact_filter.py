"""Worker capabilities required to deliver managed model files and recipes."""

from typing import Dict, List, Optional, Tuple

from tokenflash.policies.base import WorkerFilter
from tokenflash.schemas.nim_recipes import MODE as NIM_MODE
from tokenflash.schemas.workers import Worker
from tokenflash.utils.source_revision import HF_ENDPOINT_KEY, REVISION

_FEATURES = {
    NIM_MODE: "nim_recipe_v1",
    REVISION: "source_revision_v1",
    HF_ENDPOINT_KEY: "public_hf_v1",
}


class ModelArtifactFilter(WorkerFilter):
    def __init__(self, env: Optional[Dict[str, str]]):
        self.required = tuple(
            feature for key, feature in _FEATURES.items() if env and key in env
        )

    async def filter(self, workers: List[Worker]) -> Tuple[List[Worker], List[str]]:
        candidates = []
        for worker in workers:
            features = getattr(worker.status, "model_artifact_features", None) or ()
            if all(feature in features for feature in self.required):
                candidates.append(worker)
        if len(candidates) == len(workers):
            return candidates, []
        return candidates, [
            f"Matched {len(candidates)}/{len(workers)} workers with required "
            f"model artifact support ({', '.join(self.required)}). "
            "Upgrade unsupported workers."
        ]
