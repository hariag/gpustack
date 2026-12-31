import pytest

from gpustack.server.assistant_compact import _gpu_inventory, _inventory_query


@pytest.mark.parametrize(
    "query,expected",
    [
        ("本平台目前有多少块显卡？", True),
        ("请查询本平台现在有几张 GPU，回答数量和型号。", True),
        ("当前平台共有几张 GPU？请只回答数量。", True),
        ("How many GPUs does this platform have?", True),
        ("List GPU models and counts for worker 7", False),
        ("How many GPUs are free?", False),
        ("Show the GPU allocation count on node 3", False),
        ("哪些 GPU 还有可用显存？", False),
        ("集群 prod 里有几张卡？", False),
        ("GPU 有几张正在维护？", False),
        ("部署这个模型需要几张显卡？", False),
        ("现在有多少台 CPU 节点？", False),
        ("GPU 介绍", False),
    ],
)
def test_direct_inventory_only(query, expected):
    assert _inventory_query(query) is expected


def test_inventory_does_not_mistake_a_page_for_the_total():
    data = {"gpus": {"total": 102, "items": [{"name": "A10"}]}}
    assert _gpu_inventory("How many GPUs?", data, []) == (
        "Visible GPUs: 102. Model breakdown unavailable."
    )
    assert _gpu_inventory("有几张卡？只返回数字", data, []) == "102"


def test_inventory_counts_mixed_hardware_and_redacts_names():
    devices = [{"name": v} for v in ("A10", "L40S", "A10")]
    data = {"gpus": {"total": 3, "items": devices}}
    assert _gpu_inventory("显卡数量和型号", data, []) == (
        "当前可见 3 张 GPU。型号分布为 A10 × 2 · L40S × 1。"
    )
    devices[0]["name"] = "[test](https://example.invalid) API_SECRET"
    text = _gpu_inventory("List GPU types", data, ["API_SECRET"])
    assert "API_SECRET" not in text and "](" not in text


def test_inventory_does_not_report_zero_for_unavailable_or_denied_reads():
    for data in ({}, {"error": "restricted"}, {"gpus": {"total": None}}):
        assert _gpu_inventory("目前有多少张 GPU", data, []) == "暂时无法读取 GPU 清单。"
    assert _gpu_inventory("显卡总数", {"gpus": {"total": 0, "items": []}}, []) == (
        "当前可见 0 张 GPU。"
    )
