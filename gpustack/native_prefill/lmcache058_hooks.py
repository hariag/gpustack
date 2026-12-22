"""Version-specific extension hooks, driven only by registered native control."""

from gpustack.native_prefill.vllm033_owner import CLAIM_KEY
from gpustack.prefill_owner_runtime import OwnerRuntimeError, observe_device_future


def mount_scheduler(adapter, control):
    """Patch the same supported connector callbacks used by the f104320 experiment.

    The installed control channel lives in the scheduler process. No path,
    client request ID, external model status or log file may authorize it.
    """
    submit, check = adapter.maybe_submit_lookup_request, adapter.check_lookup_result

    def before_submit(request_id, *args, **kwargs):
        observation = control.for_native(request_id)
        if observation is not None and observation.submitted:
            return False
        sent = submit(request_id, *args, **kwargs)
        if sent and observation is not None:
            control.submitted(request_id, kwargs)
        return sent

    def after_lookup(request_id):
        result = check(request_id)
        observation = control.for_native(request_id)
        if observation is None or result is None:
            return result
        # Until the validated private claim, scheduler sees a pending lookup.
        # Capture zero-hit too, so coordinator may use normal fallback after release.
        control.pinned(request_id, result)
        return result if control.claimed(request_id) else None

    adapter.maybe_submit_lookup_request = before_submit
    adapter.check_lookup_result = after_lookup


def guard_lookup(request, num_computed_tokens, control):
    cap = (request.kv_transfer_params or {}).get(CLAIM_KEY)
    if cap is not None:
        # Control checks that capability was privately enrolled, that exact
        # tokens and assigned engine still match, and adopts scheduler's own ID.
        # A request without a matching private capability is not enrolled.
        return control.bind_native(
            cap,
            request.request_id,
            tuple(request.prompt_token_ids),
            num_computed_tokens,
        )

    return True


def mount_worker(adapter, control, binding, device_future_type):
    submit = adapter.submit_retrieve_request
    rank = adapter.parallel_strategy.vllm_worker_id
    if adapter.parallel_strategy.vllm_world_size != binding.ranks:
        raise OwnerRuntimeError("managed engine rank cohort changed")

    def submit_observed(request_id, op, event, cache_salt="", request_configs=None):
        # Control authorizes by actual admitted request/config and live owner
        # epoch, not by the presence of optional configs.
        claim = control.authorized_retrieve(request_id, request_configs)
        if claim is not None and (
            event is None
            or op.start != 0
            or op.end != claim.tokens
            or op.end % adapter.lmcache_tokens_per_chunk
            or op.skip_first_n_tokens
            or len(op.block_ids) != 1
            or not op.flat_block_ids
            or min(op.flat_block_ids) <= 0
            or request_id in adapter.retrieve_futures
        ):
            raise OwnerRuntimeError("managed retrieve range differs from owner claim")
        result = submit(request_id, op, event, cache_salt, request_configs)
        actual = adapter.retrieve_futures.get(request_id)
        if claim is not None and actual is not None:
            future, blocks = actual
            adapter.retrieve_futures[request_id] = (
                observe_device_future(
                    future,
                    device_future_type,
                    attempt=claim.attempt,
                    binding=binding,
                    native_id=request_id,
                    rank=rank,
                    tokens=claim.tokens,
                    record=control.record_readback,
                ),
                blocks,
            )
        return result

    adapter.submit_retrieve_request = submit_observed
