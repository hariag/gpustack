"""Opt-in recorder for the exact LMCache 0.5.8 device retrieve future."""

from dataclasses import asdict, dataclass
import json
import os
from pathlib import Path
import re
import tempfile


KEY = "dot.receipt.v1"


@dataclass(frozen=True)
class Claim:
    owner: str
    epoch: str
    attempt: str
    native_id: str
    reservation_id: str
    tokens: int
    ranks: int

    def __post_init__(self):
        if any(
            type(v) is not str or not v
            for v in (self.owner, self.epoch, self.native_id, self.reservation_id)
        ):
            raise ValueError("bad claim identity")
        if not re.fullmatch("[0-9a-f]{32}", self.attempt):
            raise ValueError("bad attempt")
        if type(self.tokens) is not int or self.tokens <= 0:
            raise ValueError("bad token count")
        if type(self.ranks) is not int or not 1 <= self.ranks <= 64:
            raise ValueError("bad rank count")


def stage_path(directory, claim, rank):
    return Path(directory) / f"{claim.attempt}.{rank}.retrieve.json"


def record(directory, claim, rank):
    """Private directory is assigned by the isolated supervisor, never a URL."""
    path = stage_path(directory, claim, rank)
    with tempfile.NamedTemporaryFile(dir=directory, mode="w", delete=False) as dst:
        tmp = dst.name
        try:
            json.dump({"version": 1, **asdict(claim), "rank": rank}, dst)
            dst.close()
            # No overwrites or retries can replace an existing rank receipt.
            os.link(tmp, path)
        finally:
            os.unlink(tmp)


def aggregate(directory, claim):
    """Requires every configured rank, reports shared token range just once."""
    for rank in range(claim.ranks):
        try:
            actual = json.loads(stage_path(directory, claim, rank).read_text())
        except (FileNotFoundError, ValueError):
            return None
        expected = {"version": 1, **asdict(claim), "rank": rank}
        if actual != expected or any(
            type(actual[k]) is not type(v) for k, v in expected.items()
        ):
            return None
    return {
        "version": 1,
        "owner": claim.owner,
        "epoch": claim.epoch,
        "attempt": claim.attempt,
        "native_id": claim.native_id,
        "reservation_id": claim.reservation_id,
        "retrieved_tokens": claim.tokens,
    }


class ObservedFuture:
    def __init__(self, original, completed, cohort_valid):
        self.future = original
        self.completed = completed
        self.cohort_valid = cohort_valid
        self.emitted = False

    def __getattr__(self, attr):
        return getattr(self.future, attr)

    def result(self, *args, **kwargs):
        value = self.future.result(*args, **kwargs)
        if (
            value is True
            and self.future.event_ is not None
            and not self.emitted
            and self.cohort_valid()
        ):
            self.completed()
            self.emitted = True
        return value


def install(adapter, device_future_type, directory, owner, current_epoch):
    """Wrap the upstream worker API, preserving its original submit and poll."""
    submit = adapter.submit_retrieve_request
    rank = adapter.parallel_strategy.vllm_worker_id
    ranks = adapter.parallel_strategy.vllm_world_size
    if not 0 <= rank < ranks <= 64:
        raise ValueError("invalid worker cohort")

    def observed(request_id, op, event, cache_salt="", request_configs=None):
        configs = request_configs or {}
        raw = configs.get(KEY)
        if raw is None:
            return submit(request_id, op, event, cache_salt, request_configs)
        claim = Claim(**raw)
        blocks = op.flat_block_ids
        if (
            claim.native_id != request_id
            or claim.owner != owner
            or claim.epoch != current_epoch()
            or claim.ranks != ranks
            or op.start != 0
            or op.end != claim.tokens
            or op.end % adapter.lmcache_tokens_per_chunk
            or op.skip_first_n_tokens != 0
            or len(op.block_ids) != 1
            or not blocks
            or min(blocks) <= 0
            or event is None
            or request_id in adapter.retrieve_futures
        ):
            raise ValueError("unsupported or stale lab retrieve claim")
        out = submit(request_id, op, event, cache_salt, request_configs)
        entry = adapter.retrieve_futures.get(request_id)
        if entry is not None and isinstance(entry[0], device_future_type):
            future, block_ids = entry
            adapter.retrieve_futures[request_id] = (
                ObservedFuture(
                    future,
                    lambda: record(directory, claim, rank),
                    lambda: claim.epoch == current_epoch(),
                ),
                block_ids,
            )
        return out

    adapter.submit_retrieve_request = observed
