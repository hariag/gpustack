"""Focused tests for the experimental vLLM KV residency hint."""

import unittest
from dataclasses import replace
from unittest.mock import patch

import msgpack
from kv_residency import KVScope, PrefillKVResidency, choose_prefill

SCOPE = KVScope("tenant-a", "model-r1", "render-r1", "server-bound-salt")
IDS = [10, 11, 20, 21, 30, 31, 40]


def event(hashes=None, parent=None, tokens=None, **changes):
    return {
        "type": "BlockStored",
        "block_hashes": [11, 22] if hashes is None else hashes,
        "parent_block_hash": parent,
        "token_ids": IDS[:4] if tokens is None else tokens,
        "block_size": 2,
        "medium": "GPU",
        "lora_id": None,
        "lora_name": None,
        "extra_keys": [[SCOPE.cache_salt], None] if parent is None else None,
        "group_idx": 0,
        **changes,
    }


def batch(*events):
    return [1.0, list(events), 0]


class KVResidencyTest(unittest.TestCase):
    def setUp(self):
        self.index = PrefillKVResidency(SCOPE, block_size=2)
        self.index.begin("p1-1")

    def test_positive_longest_prefix(self):
        self.assertTrue(self.index.apply("p1-1", 10, batch(event())))
        self.assertTrue(self.index.apply("p1-1", 11, batch(event([33], 22, [30, 31]))))
        self.assertEqual(self.index.score(SCOPE, IDS), 6)
        self.assertEqual(self.index.score(SCOPE, [10, 11, 20, 21, 30, 12, 99]), 4)
        self.assertEqual(self.index.score(SCOPE, IDS[:6]), 4)
        self.assertEqual(self.index.score(SCOPE, IDS[:1]), 0)

    def test_cold_and_missing_worker(self):
        self.assertEqual(self.index.score(SCOPE, IDS), 0)
        self.assertIsNone(choose_prefill(SCOPE, IDS, {}))
        self.assertIsNone(choose_prefill(SCOPE, IDS, {"p1": self.index}))
        self.assertTrue(self.index.apply("p1-1", 1, batch(event())))
        cold = PrefillKVResidency(SCOPE, block_size=2)
        self.assertEqual(
            choose_prefill(SCOPE, IDS, {"p2": cold, "p1": self.index}), "p1"
        )
        cold.begin("p2-1")
        cold.apply("p2-1", 1, batch(event()))
        self.assertIsNone(choose_prefill(SCOPE, IDS, {"p1": self.index, "p2": cold}))

    def test_expiry_rejects_late_events(self):
        with patch("kv_residency.monotonic", return_value=10):
            self.assertTrue(self.index.apply("p1-1", 1, batch(event())))
        with patch("kv_residency.monotonic", return_value=40):
            self.assertEqual(self.index.score(SCOPE, IDS), 0)
            self.assertFalse(self.index.apply("p1-1", 2, batch(event())))

    def test_delivery_after_idle_does_not_revive_old_state(self):
        with patch("kv_residency.monotonic", return_value=10):
            self.index.apply("p1-1", 1, batch(event()))
        with patch("kv_residency.monotonic", return_value=40):
            self.assertFalse(self.index.apply("p1-1", 2, batch()))
            self.assertEqual(self.index.score(SCOPE, IDS), 0)

    def test_gapped_and_duplicate_sequences(self):
        self.assertTrue(self.index.apply("p1-1", 1, batch(event())))
        self.assertFalse(
            self.index.apply("p1-1", 1, batch({"type": "AllBlocksCleared"}))
        )
        self.assertEqual(self.index.score(SCOPE, IDS), 4)
        self.assertFalse(self.index.apply("p1-1", 3, batch(event())))
        self.assertFalse(self.index.apply("p1-1", 2, batch(event())))
        self.assertEqual(self.index.score(SCOPE, IDS), 0)

    def test_reversed_sequence_invalidates(self):
        self.assertTrue(self.index.apply("p1-1", 7, batch(event())))
        self.assertFalse(self.index.apply("p1-1", 6, batch()))
        self.assertEqual(self.index.score(SCOPE, IDS), 0)

    def test_new_epoch_does_not_reuse_old_residency(self):
        self.index.apply("p1-1", 0, batch(event()))
        self.index.begin("p1-2")
        self.assertFalse(self.index.apply("p1-1", 1, batch(event())))
        self.assertEqual(self.index.score(SCOPE, IDS), 0)
        self.assertTrue(self.index.apply("p1-2", 0, batch(event())))
        self.assertEqual(self.index.score(SCOPE, IDS), 4)

    def test_mixed_scope_never_scores(self):
        self.index.apply("p1-1", 0, batch(event()))
        for field in (
            "tenant",
            "model_generation",
            "renderer_fingerprint",
            "cache_salt",
        ):
            with self.subTest(field=field):
                self.assertEqual(
                    self.index.score(replace(SCOPE, **{field: "other"}), IDS), 0
                )

    def test_unsupported_scope_or_tier_advertises_no_hits(self):
        cases = [
            {"extra_keys": [["other-salt"], None]},
            {"extra_keys": None},
            {"extra_keys": [[SCOPE.cache_salt, "MMhash"], None]},
            {"medium": "CPU"},
            {"medium": "STORAGE"},
            {"locality": "REMOTE"},
            {"group_idx": 1},
            {"kv_cache_spec_kind": "SlidingWindowSpec"},
            {"lora_name": "adapter"},
        ]
        for seq, changes in enumerate(cases):
            with self.subTest(changes=changes):
                self.assertTrue(self.index.apply("p1-1", seq, batch(event(**changes))))
                self.assertEqual(self.index.score(SCOPE, IDS), 0)

    def test_removal_clear_and_parent_chain(self):
        self.index.apply("p1-1", 1, batch(event()))
        self.index.apply(
            "p1-1",
            2,
            batch({"type": "BlockRemoved", "medium": "CPU", "block_hashes": [11]}),
        )
        self.assertEqual(self.index.score(SCOPE, IDS), 4)
        self.index.apply(
            "p1-1",
            3,
            batch({"type": "BlockRemoved", "medium": "GPU", "block_hashes": [11]}),
        )
        self.assertEqual(self.index.score(SCOPE, IDS), 0)
        self.index.apply("p1-1", 4, batch(event(), {"type": "AllBlocksCleared"}))
        self.assertEqual(self.index.score(SCOPE, IDS), 0)

    def test_unregistered_parent_cannot_create_hit(self):
        self.index.apply("p1-1", 1, batch(event([22], 11, [20, 21])))
        self.index.apply(
            "p1-1",
            2,
            batch(event([11], tokens=[10, 11], extra_keys=[[SCOPE.cache_salt]])),
        )
        self.assertEqual(self.index.score(SCOPE, IDS), 2)

    def test_bound_prevents_dangling_prefix_scores(self):
        bounded = PrefillKVResidency(SCOPE, block_size=2, max_blocks=1)
        bounded.begin("p1-1")
        self.assertTrue(bounded.apply("p1-1", 1, batch(event())))
        self.assertEqual(bounded.score(SCOPE, IDS), 0)

    def test_rank_mismatch_and_malformed_batch_invalidate(self):
        self.index.apply("p1-1", 1, batch(event()))
        self.assertFalse(self.index.apply("p1-1", 2, [1.0, [], 1]))
        self.index.begin("p1-2")
        self.index.apply("p1-2", 1, batch(event()))
        self.assertFalse(self.index.apply("p1-2", 2, batch(event(tokens=[10]))))
        self.assertEqual(self.index.score(SCOPE, IDS), 0)

    def test_hash_collision_or_impossible_lineage_invalidates(self):
        self.index.apply("p1-1", 1, batch(event()))
        self.assertFalse(
            self.index.apply("p1-1", 2, batch(event(tokens=[99, 11, 20, 21])))
        )
        self.assertEqual(self.index.score(SCOPE, IDS), 0)

    def test_msgpack_pub_frame_shape_and_invalid_payload(self):
        seq = (7).to_bytes(8, "big")
        payload = msgpack.packb(batch(event()), use_bin_type=True)
        self.assertTrue(self.index.apply_frame("p1-1", seq, payload))
        self.assertEqual(self.index.score(SCOPE, IDS), 4)
        self.assertFalse(
            self.index.apply_frame("p1-1", (8).to_bytes(8, "big"), b"\xc1")
        )
        self.assertEqual(self.index.score(SCOPE, IDS), 0)

    def test_vllm_v030_full_attention_real_shaped_msgpack(self):
        index = PrefillKVResidency(SCOPE, block_size=16)
        index.begin("c500-p2")
        canonical = list(range(989))
        stored = event(
            [value.to_bytes(32, "big") for value in range(1, 62)],
            tokens=canonical[:976],
            block_size=16,
            kv_cache_spec_kind="full_attention",
            kv_cache_spec_sliding_window=None,
            extra_keys=[[SCOPE.cache_salt], *([None] * 60)],
        )
        payload = msgpack.packb(batch(stored), use_bin_type=True)
        self.assertTrue(index.apply_frame("c500-p2", (1).to_bytes(8, "big"), payload))
        self.assertEqual(index.score(SCOPE, canonical), 976)
        self.assertEqual(index.score(SCOPE, canonical[:975]), 960)

    def test_v030_does_not_generalize_to_unsupported_layouts(self):
        cases = [
            {"kv_cache_spec_kind": name}
            for name in (
                "mla_attention",
                "sliding_window",
                "sliding_window_mla",
                "chunked_local_attention",
                "sink_full_attention",
                "mamba",
                "unknown",
            )
        ] + [
            {
                "kv_cache_spec_kind": "full_attention",
                "kv_cache_spec_sliding_window": 128,
            },
            {"kv_cache_spec_kind": "full_attention", "group_idx": 1},
            {"kv_cache_spec_kind": "full_attention", "lora_id": 7},
            {
                "kv_cache_spec_kind": "full_attention",
                "extra_keys": [["foreign-salt"], None],
            },
        ]
        for seq, changes in enumerate(cases):
            with self.subTest(changes=changes):
                self.assertTrue(self.index.apply("p1-1", seq, batch(event(**changes))))
                self.assertEqual(self.index.score(SCOPE, IDS), 0)

    def test_bytes_hash_and_default_rank(self):
        self.assertTrue(
            self.index.apply("p1-1", 0, [1.0, [event([b"a" * 32, b"b" * 32])]])
        )
        self.assertEqual(self.index.score(SCOPE, IDS), 4)


if __name__ == "__main__":
    unittest.main()
