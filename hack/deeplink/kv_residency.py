"""Conservative Prefill residency hints from vLLM v0.30 KV events.

Experimental: single-rank, single full-attention GPU cache group, text-only.
The caller must use an authenticated publisher, bind its process epoch and
deployment, validate the per-worker topic, and serialize calls to this index.
A score is a routing hint, not an engine hit measurement.
"""

import hmac
from collections import OrderedDict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from hashlib import sha256
from secrets import token_bytes
from struct import pack
from time import monotonic, time

import msgpack

Hash = int | bytes
_UINT64 = (1 << 64) - 1
_MAX_TOKENS = 65536


@dataclass(frozen=True)
class KVScope:
    tenant: str
    model_generation: str
    renderer_fingerprint: str
    # An opaque trusted salt injected into requests by the serving path.
    cache_salt: str = field(repr=False)


def _is_hash(value: object) -> bool:
    return (type(value) is int and 0 <= value <= _UINT64) or (
        type(value) is bytes and len(value) == 32
    )


def _tokens_ok(tokens: Sequence[int]) -> bool:
    return len(tokens) <= _MAX_TOKENS and all(
        type(token) is int and 0 <= token <= 0xFFFFFFFF for token in tokens
    )


class PrefillKVResidency:
    """Index one authenticated worker/rank and one explicitly scoped deployment."""

    def __init__(
        self,
        scope: KVScope,
        *,
        block_size: int,
        rank: int = 0,
        max_blocks: int = 8192,
        stale_after: float = 30,
    ) -> None:
        if (
            not all(
                (
                    scope.tenant,
                    scope.model_generation,
                    scope.renderer_fingerprint,
                    scope.cache_salt,
                )
            )
            or not 0 < block_size <= 4096
            or rank < 0
            or max_blocks <= 0
            or not 0 < stale_after < float("inf")
        ):
            raise ValueError("invalid KV residency configuration")
        self._scope = scope
        self._block_size = block_size
        self._rank = rank
        self._max_blocks = max_blocks
        self._stale_after = stale_after
        self._key = token_bytes(32)
        self._epoch: str | None = None
        self._last_seq: int | None = None
        self._last_seen: float | None = None
        self._valid = False
        self._by_hash: OrderedDict[Hash, tuple[Hash | None, bytes]] = OrderedDict()
        self._by_edge: dict[tuple[Hash | None, bytes], Hash] = {}

    def begin(self, epoch: str) -> None:
        """Activate a new trusted process epoch, starting with no residency."""
        if not epoch or epoch == self._epoch:
            raise ValueError("a new publisher epoch is required")
        self.invalidate()
        self._epoch, self._last_seq, self._valid = epoch, None, True

    def invalidate(self) -> None:
        """On disconnect, replay gap, expiry, or health/scope ambiguity."""
        self._valid = False
        self._last_seen = None
        self._clear()

    def _clear(self) -> None:
        self._by_hash.clear()
        self._by_edge.clear()

    def _forget(self, value: Hash) -> None:
        edge = self._by_hash.pop(value, None)
        if edge is not None:
            self._by_edge.pop(edge, None)

    def _digest(self, tokens: Sequence[int]) -> bytes:
        return hmac.digest(self._key, pack(f"!{self._block_size}I", *tokens), sha256)

    def apply_frame(
        self,
        epoch: str,
        seq_frame: bytes,
        payload: bytes,
        *,
        max_wire_age: float | None = None,
    ) -> bool:
        """Apply the final two frames of an authenticated vLLM PUB/replay message."""
        if not self._valid or epoch != self._epoch:
            return False
        if (
            type(seq_frame) is not bytes
            or len(seq_frame) != 8
            or type(payload) is not bytes
            or len(payload) > 2 * 1024 * 1024
        ):
            self.invalidate()
            return False
        try:
            batch = msgpack.unpackb(
                payload,
                raw=False,
                strict_map_key=True,
                max_array_len=_MAX_TOKENS,
                max_map_len=32,
                max_str_len=4096,
                max_bin_len=32,
                max_ext_len=0,
            )
        except (ValueError, TypeError, msgpack.UnpackException):
            self.invalidate()
            return False
        if max_wire_age is not None and (
            type(batch) is not list
            or not batch
            or type(batch[0]) not in (int, float)
            or not -max_wire_age <= time() - batch[0] <= max_wire_age
        ):
            self.invalidate()
            return False
        return self.apply(epoch, int.from_bytes(seq_frame, "big"), batch)

    def apply(self, epoch: str, seq: int, batch: list) -> bool:
        """Apply decoded vLLM msgpack array [ts, tagged event maps, dp_rank].

        An arbitrary first sequence is allowed: only future positive store
        evidence is indexed. Thereafter a gap or reversed sequence disables
        hints until the subscriber establishes a new trusted epoch.
        """
        if not self._valid or epoch != self._epoch:
            return False
        now = monotonic()
        if self._last_seen is not None and now - self._last_seen >= self._stale_after:
            self.invalidate()
            return False
        if type(seq) is not int or not 0 <= seq <= _UINT64:
            self.invalidate()
            return False
        if self._last_seq is not None:
            if seq == self._last_seq:
                return False
            if seq != self._last_seq + 1:
                self.invalidate()
                return False
        if (
            type(batch) is not list
            or len(batch) not in (2, 3)
            or type(batch[0]) not in (int, float)
            or type(batch[1]) is not list
            or len(batch[1]) > 1024
            or sum(
                len(event.get("token_ids", []))
                for event in batch[1]
                if type(event) is dict and type(event.get("token_ids")) is list
            )
            > _MAX_TOKENS
            or (
                len(batch) == 3
                and batch[2] is not None
                and (type(batch[2]) is not int or batch[2] != self._rank)
            )
            or (self._rank != 0 and (len(batch) == 2 or batch[2] is None))
        ):
            self.invalidate()
            return False
        for event in batch[1]:
            if not self._apply_event(event):
                self.invalidate()
                return False
        self._last_seq, self._last_seen = seq, now
        return True

    def _apply_event(self, event: dict) -> bool:
        if type(event) is not dict:
            return False
        tag = event.get("type")
        if tag == "AllBlocksCleared":
            self._clear()
            return True
        if tag not in ("BlockStored", "BlockRemoved"):
            return False
        # Other tiers are not GPU residency. An ambiguous GPU remove is
        # applied conservatively even when the emitter didn't give its group.
        medium = event.get("medium")
        if medium not in (None, "GPU", "CPU", "STORAGE"):
            return False
        if medium in ("CPU", "STORAGE"):
            return True
        hashes = event.get("block_hashes")
        if (
            type(hashes) is not list
            or len(hashes) > _MAX_TOKENS // self._block_size
            or not all(map(_is_hash, hashes))
        ):
            return False
        if tag == "BlockRemoved":
            for value in hashes:
                self._forget(value)
            return True
        return self._store_event(event, hashes, medium)

    def _store_event(self, event: dict, hashes: list[Hash], medium: str | None) -> bool:
        if medium != "GPU" or event.get("locality") not in (None, "LOCAL"):
            return True
        if (
            event.get("group_idx") not in (None, 0)
            or event.get("kv_cache_spec_sliding_window") is not None
            or event.get("kv_cache_spec_kind")
            not in (None, "FullAttentionSpec", "full_attention")
            or event.get("lora_id") is not None
            or event.get("lora_name") is not None
        ):
            return True
        size = event.get("block_size")
        tokens = event.get("token_ids")
        parent = event.get("parent_block_hash")
        extra = event.get("extra_keys")
        if (
            type(size) is not int
            or size != self._block_size
            or type(tokens) is not list
            or not _tokens_ok(tokens)
            or len(tokens) != len(hashes) * self._block_size
            or (parent is not None and not _is_hash(parent))
            or (
                extra is not None
                and (type(extra) is not list or len(extra) != len(hashes))
            )
        ):
            return False
        return self._store_blocks(hashes, parent, tokens, extra)

    def _store_blocks(
        self,
        hashes: list[Hash],
        parent: Hash | None,
        tokens: list[int],
        extra: list | None,
    ) -> bool:
        for i, value in enumerate(hashes):
            keys = extra[i] if extra is not None else None
            if parent is None:
                # vLLM uses cache_salt only on the first block; exact list
                # excludes LoRA, multimodal and prompt-embedding hashes.
                if keys != [self._scope.cache_salt]:
                    return True
            elif keys is not None and keys != []:
                return True
            # Unknown parents can never contribute reliable contiguous hits;
            # do not retain or later reconnect their unscoped children.
            if parent is not None and parent not in self._by_hash:
                return True
            lo = i * self._block_size
            edge = (parent, self._digest(tokens[lo : lo + self._block_size]))
            other_hash = self._by_edge.get(edge)
            other_edge = self._by_hash.get(value)
            if (other_hash is not None and other_hash != value) or (
                other_edge is not None and other_edge != edge
            ):
                return False
            self._by_edge[edge] = value
            self._by_hash[value] = edge
            self._by_hash.move_to_end(value)
            if len(self._by_hash) > self._max_blocks:
                self._forget(next(iter(self._by_hash)))
            parent = value
        return True

    def score(self, scope: KVScope, canonical_ids: Sequence[int]) -> int:
        """Return conservative contiguous GPU-resident prefix tokens."""
        if not self._valid or self._last_seen is None or scope != self._scope:
            return 0
        if monotonic() - self._last_seen >= self._stale_after:
            self.invalidate()
            return 0
        if not _tokens_ok(canonical_ids):
            return 0
        parent = None
        size = self._block_size
        # vLLM needs at least one token to produce logits even on a full hit.
        for lo in range(0, max(len(canonical_ids) - size, 0), size):
            parent = self._by_edge.get(
                (parent, self._digest(canonical_ids[lo : lo + size]))
            )
            if parent is None:
                return lo
        return max((len(canonical_ids) - 1) // size, 0) * size


def choose_prefill(
    scope: KVScope,
    canonical_ids: Sequence[int],
    eligible_indices: Mapping[str, PrefillKVResidency],
) -> str | None:
    """Return a unique positive best worker, otherwise let caller keep RR."""
    best, selected = 0, None
    for name, index in eligible_indices.items():
        score = index.score(scope, canonical_ids)
        if score > best:
            best, selected = score, name
        elif score == best:
            selected = None
    return selected
