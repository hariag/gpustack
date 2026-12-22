"""Offline reservation footprint checks; no physical device is addressed."""

from dataclasses import replace
import unittest

from gpustack.server.organization_gpu_footprint import (
    DeviceClaim,
    PlacementMember,
    validated_footprint_bytes,
)

GIB = 1 << 30


def _claim(worker, generation="current", size=4 * GIB, capacity=8 * GIB):
    return DeviceClaim(worker, generation, "device-A", size, capacity)


def _member(instance, claims=(), cpu=False):
    return PlacementMember(instance, 1, claims, cpu, False, False)


class GPUFootprintTest(unittest.TestCase):
    def setUp(self):
        self.ids = frozenset((1, 2, 3, 4))
        self.group = (
            _member(1, (_claim(2),)),
            _member(2, (_claim(3),)),
            _member(3, (_claim(2),)),
            _member(4, cpu=True),
        )

    def test_group_and_cpu(self):
        self.assertEqual(validated_footprint_bytes(self.ids, self.group), 12 * GIB)
        self.assertEqual(
            validated_footprint_bytes(frozenset((4,)), self.group[-1:]), 0
        )

    def test_fail_closed(self):
        group = self.group
        invalid = (
            group[:-1],
            group[:-1] + (group[0],),
            group[:2] + (_member(3, (_claim(2, "old"),)), group[3]),
            group[:2] + (_member(3, (_claim(2, size=5 * GIB),)), group[3]),
            group[:2] + (_member(3, (_claim(2), _claim(2))), group[3]),
            group[:2] + (_member(3), group[3]),
            group[:2] + (_member(3, (_claim(2, size=True),)), group[3]),
            group[:2] + (_member(3, (_claim(2, capacity=0),)), group[3]),
            group[:3] + (replace(group[3], unmanaged_cache=True),),
            group[:3] + (replace(group[3], overcommits=True),),
            group[:3] + (replace(group[3], generation=0),),
        )
        for index, placement in enumerate(invalid):
            with self.subTest(index=index), self.assertRaises(ValueError):
                validated_footprint_bytes(self.ids, placement)
