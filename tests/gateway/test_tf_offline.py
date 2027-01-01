"""Offline gateway business metrics have no service or database dependency."""

from decimal import Inexact, localcontext

import pytest

from tokenflash.gateway.offline_tools import TOOL_NAMES, run


@pytest.mark.parametrize(
    "slug,query,expected",
    [
        ("production-oee", "90 95 99", "84.645%"),
        ("production-oee", "100, 100, 100 pct", "100%"),
        ("production-oee", "0pct 97pct 100pct", "0%"),
        ("inventory-days", "1200 kg 80 kg", "15 天"),
        ("inventory-days", "0,3", "0 天"),
        ("inventory-days", ".125, +.05 kg", "2.5 天"),
        ("inventory-days", "1 3", "约 0.333333 天"),
        ("quality-ppm", "3,10000", "300 PPM"),
        ("quality-ppm", "0 100 pcs", "0 PPM"),
        ("quality-ppm", "1 1", "1000000 PPM"),
        ("growth-rate", "500 620", "增长率 24%"),
        ("growth-rate", "0.1 0.3 CNY", "变动额 0.2 CNY"),
        ("growth-rate", "25 0", "增长率 -100%"),
        ("growth-rate", "25 -5", "增长率 -120%"),
        ("series-summary", "12 18 22 24 40", "均值 23.2，中位数 22"),
        ("series-summary", "0.3 0.1 -0.3 0.5 kg", "均值 0.15，中位数 0.2"),
        ("series-summary", "3, 2, -9, +1", "最小值 -9，最大值 3"),
        ("series-summary", "-0 0", "合计 0，均值 0，中位数 0"),
    ],
)
def test_offline_calculation(slug, query, expected):
    lines = run(slug, query).splitlines()
    assert len(lines) == 3
    assert lines[0].startswith("输入")
    assert lines[1].startswith("公式")
    assert lines[2].startswith("结果")
    assert expected in lines[2]


@pytest.mark.parametrize(
    "slug,query",
    [
        ("production-oee", "-1 2 3"),
        ("production-oee", "1 2 100.000001"),
        ("production-oee", "1 2 3 4"),
        ("production-oee", "90 95 99 kg"),
        ("inventory-days", "-1 2"),
        ("inventory-days", "12 0"),
        ("inventory-days", "12 -1"),
        ("inventory-days", "500g 2kg"),
        ("inventory-days", "2 kg 4"),
        ("quality-ppm", "1.5 2"),
        ("quality-ppm", "1 2.5"),
        ("quality-ppm", "3 2"),
        ("quality-ppm", "0 0"),
        ("quality-ppm", "-1 2"),
        ("quality-ppm", "2 10 kg"),
        ("growth-rate", "0 20"),
        ("growth-rate", "-10 -2"),
        ("growth-rate", "1 USD 2 CNY"),
        ("series-summary", "5"),
        ("series-summary", "1 pcs 2 3 pcs"),
        ("microsoft-learn", "1 2"),
        ("tf_series_summary", "1 2"),
        (None, "1 2"),
        ([], "1 2"),
    ],
)
def test_invalid_metric_arguments(slug, query):
    with pytest.raises(ValueError, match="^invalid_parameters$"):
        run(slug, query)


@pytest.mark.parametrize(
    "query",
    [
        "",
        None,
        42,
        ["1", "2"],
        "   ",
        "2,1".ljust(257),
        "1\n2",
        "1\t2",
        "1 2\n",
        "1 2\u202e",
        "１ ２",
        "1，2",
        "1 2%",
        "1 2 k g",
        "1 2 secret",
        "1 2e9",
        "NaN 0",
        "-Infinity 1",
        "1,,3",
        ",1 2",
        "1,2,",
        "1+2",
        "1..2 3",
        "1*2 3",
        "1 / 2",
        "1_000 2",
        "1 https://example.org",
        "open('data')",
    ],
)
def test_invalid_input_is_never_echoed(query):
    with pytest.raises(ValueError, match="^invalid_parameters$"):
        run("series-summary", query)


def test_decimal_isolation_and_limits():
    with localcontext() as caller:
        # localcontext copies sticky flags from unrelated earlier arithmetic.
        caller.clear_flags()
        caller.prec = 2
        caller.traps[Inexact] = True
        assert "84.645%" in run("production-oee", "90 95 99".ljust(256))
        assert "0.333333" in run("inventory-days", "1 3")
        assert "0.00000001 PPM" in run("quality-ppm", "1 100000000000000")
        assert "100000000000000000001" in run("series-summary", "1 1" + "0" * 20)
        assert caller.prec == 2
        assert not caller.flags[Inexact]


def test_local_tool_contract():
    assert TOOL_NAMES == {
        "production-oee": "tf_production_oee",
        "inventory-days": "tf_inventory_days",
        "quality-ppm": "tf_quality_ppm",
        "growth-rate": "tf_growth_rate",
        "series-summary": "tf_series_summary",
    }
