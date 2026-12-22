from dataclasses import replace
from types import SimpleNamespace as NS

import pytest

from dot_retrieve_receipt import KEY, Claim, aggregate, install, stage_path


CLAIM = Claim("prefill", "generation", "e" * 32, "native", "reserved", 512, 2)
OP = NS(
    start=0, end=512, skip_first_n_tokens=0, block_ids=[[1, 2]], flat_block_ids=[1, 2]
)


class DeviceFuture:
    def __init__(self, value=True, event=True):
        self.event_ = object() if event else None
        self.value = value
        self.ready = False

    def query(self):
        return self.ready

    def result(self, timeout=None):
        if not self.ready:
            raise TimeoutError
        if isinstance(self.value, Exception):
            raise self.value
        return self.value


class Adapter:
    lmcache_tokens_per_chunk = 256

    def __init__(self, rank, future):
        self.parallel_strategy = NS(vllm_worker_id=rank, vllm_world_size=2)
        self.retrieve_futures = {}
        self.future = future

    def submit_retrieve_request(self, rid, op, event, salt, configs):
        if self.future is not None:
            self.retrieve_futures[rid] = (self.future, op.flat_block_ids)


def transfer(path, rank, future, current=lambda: CLAIM.epoch, op=OP, claim=CLAIM):
    adapter = Adapter(rank, future)
    install(adapter, DeviceFuture, path, CLAIM.owner, current)
    adapter.submit_retrieve_request(
        CLAIM.native_id, op, object(), "", {KEY: vars(claim)}
    )
    return adapter.retrieve_futures.get(CLAIM.native_id, (None,))[0]


def test_only_same_native_success_on_all_shards_reports_tokens_once(tmp_path):
    pending = transfer(tmp_path, 0, DeviceFuture())
    assert not pending.query()
    with pytest.raises(TimeoutError):
        pending.result()
    assert not stage_path(tmp_path, CLAIM, 0).exists()
    pending.future.ready = True
    assert pending.query() and pending.result() is True
    assert aggregate(tmp_path, CLAIM) is None
    assert pending.result() is True
    peer = transfer(tmp_path, 1, DeviceFuture())
    peer.future.ready = True
    assert peer.result() is True
    assert aggregate(tmp_path, CLAIM)["retrieved_tokens"] == 512
    assert aggregate(tmp_path, replace(CLAIM, native_id="other")) is None


@pytest.mark.parametrize(
    "future", [DeviceFuture(False), DeviceFuture(True, False), DeviceFuture(1), None]
)
def test_finished_without_device_success_never_reports(tmp_path, future):
    observed = transfer(tmp_path, 0, future)
    if future is not None:
        future.ready = True
        observed.result()
    assert not stage_path(tmp_path, CLAIM, 0).exists()


def test_owner_restart_between_submit_and_completion_does_not_report(tmp_path):
    epoch = [CLAIM.epoch]
    future = DeviceFuture()
    observed = transfer(tmp_path, 0, future, current=lambda: epoch[0])
    epoch[0] = "new-owner"
    future.ready = True
    observed.result()
    assert not stage_path(tmp_path, CLAIM, 0).exists()


@pytest.mark.parametrize(
    "invalid", [replace(CLAIM, native_id="other"), replace(CLAIM, tokens=320)]
)
def test_reject_wrong_native_or_partial_range_before_submit(tmp_path, invalid):
    with pytest.raises(ValueError):
        transfer(tmp_path, 0, DeviceFuture(), claim=invalid)


def test_transport_failure_keeps_native_error_and_does_not_issue_receipt(tmp_path):
    future = DeviceFuture(RuntimeError("transport disconnected"))
    observed = transfer(tmp_path, 0, future)
    future.ready = True
    with pytest.raises(RuntimeError, match="transport disconnected"):
        observed.result()
    assert not stage_path(tmp_path, CLAIM, 0).exists()


def test_untagged_retrieve_forwards_original_future_unchanged(tmp_path):
    original = DeviceFuture()
    adapter = Adapter(0, original)
    install(adapter, DeviceFuture, tmp_path, CLAIM.owner, lambda: CLAIM.epoch)
    adapter.submit_retrieve_request(CLAIM.native_id, OP, object())
    assert adapter.retrieve_futures[CLAIM.native_id][0] is original
