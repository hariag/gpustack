"""Deterministic business calculations for the offline MCP adapters."""

import re
from decimal import ROUND_HALF_UP, Context, Decimal, localcontext
from typing import List, Tuple

TOOL_NAMES = {
    "production-oee": "tf_production_oee",
    "inventory-days": "tf_inventory_days",
    "quality-ppm": "tf_quality_ppm",
    "growth-rate": "tf_growth_rate",
    "series-summary": "tf_series_summary",
}

_INVALID = "invalid_parameters"
_MAX_LENGTH = 256
_NUMBER = re.compile(r"([+-]?(?:[0-9]+(?:\.[0-9]+)?|\.[0-9]+))([a-zA-Z]*)")
_COUNTS = frozenset("pc pcs piece pieces unit units ea box boxes".split())
_STOCK = _COUNTS | frozenset("mg g kg t lb oz ml mL l L mm cm m km".split())
_UNITS = _STOCK | frozenset(
    "CNY RMB HKD USD EUR GBP JPY CAD AUD SGD ms s min h d W kW MW Wh kWh "
    "MWh B KB MB GB TB KiB MiB GiB TiB".split()
)


def _parse(query: str) -> Tuple[List[Decimal], str]:
    if not isinstance(query, str) or not 1 <= len(query) <= _MAX_LENGTH:
        raise ValueError(_INVALID)
    # Only ASCII spaces and commas separate values. A single trailing unit
    # applies to the entire series. Never infer a conversion between units.
    raw = re.sub(r"(?<=[0-9]) +(?=[a-zA-Z])", "", query.strip(" "))
    values = []
    units = []
    for token in re.split(r" *, *| +", raw):
        match = _NUMBER.fullmatch(token)
        if not match:
            raise ValueError(_INVALID)
        values.append(Decimal(match[1]))
        units.append(match[2])
    if any(units[:-1]) and len(set(units)) != 1:
        raise ValueError(_INVALID)
    return values, units[-1]


def _exact(number: Decimal) -> str:
    if number == 0:
        return "0"
    text = format(number, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _result(number: Decimal) -> str:
    # Show six decimal places at most for normal values. Preserve significant
    # digits for small nonzero rates rather than reporting a false zero.
    quantum = Decimal(1).scaleb(min(-6, number.adjusted() - 5))
    rounded = number.quantize(quantum)
    return ("约 " if rounded != number else "") + _exact(rounded)


def _oee(values: List[Decimal], unit: str) -> str:
    if len(values) != 3 or unit not in ("", "pct"):
        raise ValueError(_INVALID)
    if any(value < 0 or value > 100 for value in values):
        raise ValueError(_INVALID)
    availability, performance, quality = values
    rate = availability * performance * quality / 10_000
    return (
        f"输入：时间开动率 {_exact(availability)}%，性能开动率 {_exact(performance)}%，"
        f"合格率 {_exact(quality)}%\n"
        "公式：设备综合效率 = 时间开动率 × 性能开动率 × 合格率\n"
        f"结果：OEE = {_result(rate)}%"
    )


def _inventory(values: List[Decimal], unit: str) -> str:
    if len(values) != 2 or (unit and unit not in _STOCK):
        raise ValueError(_INVALID)
    stock, daily = values
    if stock < 0 or daily <= 0:
        raise ValueError(_INVALID)
    suffix = " " + unit if unit else ""
    return (
        f"输入：可用库存 {_exact(stock)}{suffix}，日均用量 {_exact(daily)}{suffix}\n"
        "公式：库存可用天数 = 可用库存 ÷ 日均用量\n"
        f"结果：可用 {_result(stock / daily)} 天"
    )


def _ppm(values: List[Decimal], unit: str) -> str:
    if len(values) != 2 or (unit and unit not in _COUNTS):
        raise ValueError(_INVALID)
    defects, total = values
    if total <= 0 or not 0 <= defects <= total:
        raise ValueError(_INVALID)
    if any(value != value.to_integral_value() for value in values):
        raise ValueError(_INVALID)
    suffix = unit or "件"
    return (
        f"输入：不良 {_exact(defects)} {suffix}，总计 {_exact(total)} {suffix}\n"
        "公式：百万件不良数 = 不良件数 ÷ 总件数 × 1,000,000\n"
        f"结果：{_result(defects * 1_000_000 / total)} PPM"
    )


def _growth(values: List[Decimal], unit: str) -> str:
    if len(values) != 2 or (unit and unit not in _UNITS):
        raise ValueError(_INVALID)
    previous, current = values
    if previous <= 0:
        raise ValueError(_INVALID)
    suffix = " " + unit if unit else ""
    change = current - previous
    return (
        f"输入：上期 {_exact(previous)}{suffix}，本期 {_exact(current)}{suffix}\n"
        "公式：增长率 =（本期 − 上期）÷ 上期 × 100%\n"
        f"结果：增长率 {_result(change * 100 / previous)}%，"
        f"变动额 {_exact(change)}{suffix}"
    )


def _summary(values: List[Decimal], unit: str) -> str:
    count = len(values)
    if count < 2 or (unit and unit not in _UNITS):
        raise ValueError(_INVALID)
    ordered = sorted(values)
    total = sum(ordered, Decimal(0))
    median = (ordered[(count - 1) // 2] + ordered[count // 2]) / 2
    label = f"（单位 {unit}）" if unit else ""
    return (
        f"输入{label}：{'，'.join(map(_exact, values))}\n"
        "公式：均值 = 合计 ÷ 项数；中位数取排序后居中值，偶数项取中间两项均值\n"
        f"结果{label}：共 {count} 项，合计 {_exact(total)}，均值 {_result(total / count)}，"
        f"中位数 {_exact(median)}，最小值 {_exact(ordered[0])}，最大值 {_exact(ordered[-1])}"
    )


_CALCULATIONS = {
    "production-oee": _oee,
    "inventory-days": _inventory,
    "quality-ppm": _ppm,
    "growth-rate": _growth,
    "series-summary": _summary,
}


def run(slug: str, query: str) -> str:
    """Calculate one offline metric without changing the caller's decimal context.

    Args:
        slug: Exact local adapter identifier.
        query: Decimal values separated by ASCII spaces or commas.

    Returns:
        Plain text listing the inputs, formula and result.

    Raises:
        ValueError: If the adapter or any parameter is invalid.
    """
    if not isinstance(slug, str) or slug not in _CALCULATIONS:
        raise ValueError(_INVALID)
    # The combined input has at most 256 digits and no exponents. Reserve
    # precision for every input digit plus alignment, percentage and PPM scales.
    with localcontext(Context(prec=2 * _MAX_LENGTH + 12, rounding=ROUND_HALF_UP)):
        return _CALCULATIONS[slug](*_parse(query))
