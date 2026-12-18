"""Synthetic offline role plan cases. Nothing here attests an actual GPU."""
from dataclasses import replace
from datetime import UTC, datetime, timedelta
import unittest

from v033_abi_review import RoleObservation, WireABI
from v033_role_plan import Recipe, RoleArtifacts, RolePlan, review_recipe


def pin(ch):
    return "sha256:" + ch * 64


class RolePlanTest(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 12, 18, 8, 20, tzinfo=UTC)
        self.abi = WireABI("0.33.0", "NixlConnector", 15, "1.5.0", "LBNHC",
                           "TRITON_ATTN", "float16", "float16", 1, 16, 8, 128,
                           pin("1"), pin("2"), False)
        pa = RoleArtifacts(pin("3"), pin("4"), pin("5"))
        da = RoleArtifacts(pin("6"), pin("7"), pin("8"))
        self.recipe = Recipe(pa, da, pin("1"), pin("2"), "pd")
        def role(name, accel, worker, gen, a):
            runtime = RoleObservation(name, accel, worker, gen, self.now,
                                      a.image, a.build, a.transport, self.abi)
            return RolePlan(runtime, "tenant-a", "qwen-demo", pin("9"),
                            "ucx-tcp-host-staged", False, False, False)
        self.p = role("prefill", "C500", 10, 1, pa)
        self.d = role("decode", "BW150", 20, 3, da)

    def review(self, r=None, p=None, d=None, gens=None):
        return review_recipe(
            r or self.recipe, p or self.p, d or self.d, now=self.now,
            active_generations={10: 1, 20: 3} if gens is None else gens)

    def test_positive_modes_and_binding(self):
        plain = self.review()
        self.assertEqual(plain, self.review())
        self.assertRegex(plain, r"^sha256:[0-9a-f]{64}$")
        gpu = self.review(replace(self.recipe, mode="gpu-kv-aware"),
                          replace(self.p, gpu_prefix_events=True))
        cpu = self.review(replace(self.recipe, mode="prefill-lmcache-cpu"),
                          replace(self.p, lmcache_cpu=True))
        self.assertEqual(len({plain, cpu, gpu}), 3)
        for field, value in (("tenant", "tenant-b"), ("deployment", "qwen-other"),
                             ("salt_scope_digest", pin("a"))):
            self.assertNotEqual(plain, self.review(p=replace(self.p, **{field: value}),
                                                   d=replace(self.d, **{field: value})))
        self.assertNotEqual(plain, self.review(
            d=replace(self.d, runtime=replace(self.d.runtime, generation=4)),
            gens={10: 1, 20: 4}))

    def test_recipe_rejections(self):
        variants = [
            replace(self.recipe, enabled=x) for x in (True, 0, None)
        ] + [
            replace(self.recipe, mode=x) for x in ("gpu-plus-lmcache", [], "", "rdma")
        ] + [
            replace(self.recipe, model=pin("e")),
            replace(self.recipe, tokenizer=pin("e")),
            replace(self.recipe, prefill=replace(self.recipe.prefill, image="latest")),
            replace(self.recipe, prefill=self.recipe.decode),
        ]
        for recipe in variants:
            with self.subTest(recipe=recipe), self.assertRaises(ValueError):
                self.review(recipe)

    def test_context_transport_and_tier_rejections(self):
        fields = dict(tenant="tenant-b", deployment="qwen-other",
                      salt_scope_digest=pin("a"), gpu_prefix_events=True,
                      lmcache_cpu=True, transport="ucx-rdma-device-direct",
                      recompute_on_miss=True)
        for field, value in fields.items():
            for side in ("p", "d"):
                plan = self.p if side == "p" else self.d
                with self.subTest(side=side, field=field), self.assertRaises(ValueError):
                    self.review(**{side: replace(plan, **{field: value})})
        for mode, plan in (
            ("gpu-kv-aware", replace(self.p, gpu_prefix_events=True, lmcache_cpu=True)),
            ("prefill-lmcache-cpu", replace(self.p, gpu_prefix_events=True, lmcache_cpu=True)),
        ):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                self.review(replace(self.recipe, mode=mode), plan)
        p, d = (replace(plan, tenant="") for plan in (self.p, self.d))
        with self.assertRaisesRegex(ValueError, "scope"):
            self.review(p=p, d=d)

    def test_runtime_and_wire_rejections(self):
        idle = self.now - timedelta(seconds=301)
        future = self.now + timedelta(seconds=1)
        variants = [
            replace(self.d.runtime, **{field: value})
            for field, value in (("role", "prefill"), ("device", "RTX PRO 6000D"),
                                 ("generation", 1), ("worker_id", 10),
                                 ("measured_at", idle), ("measured_at", future),
                                 ("oci_manifest_digest", pin("e")),
                                 ("effective_build_digest", pin("e")),
                                 ("loaded_transport_digest", pin("e")))
        ] + [
            replace(self.d.runtime, abi=replace(self.abi, **{field: value}))
            for field, value in (("block_size", 32), ("layout", "LBHNC"),
                                 ("hybrid_manager", True), ("protocol", 11),
                                 ("tokenizer_digest", pin("f")), ("tensor_parallel", True))
        ]
        for runtime in variants:
            with self.subTest(runtime=runtime), self.assertRaises(ValueError):
                self.review(d=replace(self.d, runtime=runtime))
        with self.assertRaises(ValueError):
            self.review(gens={10: 1})
        both_wrong = [replace(plan, runtime=replace(plan.runtime,
                      abi=replace(self.abi, block_size=32))) for plan in (self.p, self.d)]
        with self.assertRaisesRegex(ValueError, "wire"):
            self.review(p=both_wrong[0], d=both_wrong[1])


if __name__ == "__main__":
    unittest.main()
