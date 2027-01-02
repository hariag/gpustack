"""Rebuild the offline charts from the first comparison table on each benchmark page."""

import argparse
import re
from decimal import Decimal
from html import escape
from pathlib import Path

DOCS = Path(__file__).resolve().parents[1] / "docs"
IMAGES = DOCS / "assets" / "performance-lab"
METRIC = re.compile(r"(Total TPS|Mean latency):\s*([0-9,.]+)(?:\s*[x×]\s*(\d+))?", re.I)


def number(cell, metric):
    value = METRIC.search(cell)
    if not value or value[1].lower() != metric.lower():
        raise ValueError(f"Missing {metric} in {cell}")
    # A result may be scaled to the baseline accelerator count, e.g. 7081.34x2.
    return Decimal(value[2].replace(",", "")) * int(value[3] or 1)


def comparison(source, latency):
    table = re.search(r"^\|.*\n\|[-: |]*\|\n((?:^\|.*\n)+)", source, re.M)
    if not table:
        raise ValueError("Missing comparison table")
    metric = "Mean latency" if latency else "Total TPS"
    for line in table[1].splitlines():
        name, left, right = (cell.strip() for cell in line.split("|")[1:-1])
        yield name.replace("*", ""), number(left, metric), number(right, metric)


def chart(label, rows, latency):
    height = 130 + 89 * len(rows)
    upper = max(max(row[1:]) for row in rows)
    unit = "Mean latency (s / request)" if latency else "Throughput (tokens / second)"
    title = escape(label)
    colors = ("#8299bb", "#305be8")
    lines = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="960" '
        f'height="{height}" viewBox="0 0 960 {height}" role="img" '
        'aria-labelledby="chart-title">',
        f"<title id=\"chart-title\">{title} — {unit}</title>",
        f'<rect width="960" height="{height}" rx="18" fill="#f6f9ff"/>',
        '<g font-family="Arial, sans-serif" fill="#102b50">',
        f'<text x="32" y="40" font-size="22" font-weight="bold">{title}</text>',
        f'<text x="32" y="72" font-size="16">{unit}</text>',
    ]
    for i, name in enumerate(("Baseline", "Optimized")):
        x = 665 + 126 * i
        lines.append(f'<circle cx="{x}" cy="66" r="6" fill="{colors[i]}"/>')
        lines.append(f'<text x="{x + 12}" y="72" font-size="16">{name}</text>')
    for i, (name, baseline, tuned) in enumerate(rows):
        y = 109 + 89 * i
        lines.append(
            f'<text x="32" y="{y}" font-size="16" font-weight="bold">'
            f"{escape(name)}</text>"
        )
        for j, value in enumerate((baseline, tuned)):
            top = y + 12 + 24 * j
            width = value / upper * 764
            lines.append(
                f'<rect x="32" y="{top}" width="{width:.2f}" '
                f'height="14" rx="4" fill="{colors[j]}"/>'
            )
            lines.append(
                f'<text x="925" y="{top + 13}" font-size="16" '
                f'text-anchor="end">{value:,.2f}</text>'
            )
    return "\n".join([*lines, "</g>", "</svg>", ""])


def render():
    for page in sorted((DOCS / "performance-lab").rglob("*.md")):
        text = page.read_text(encoding="utf-8")
        image = re.search(
            r"!\[.*?\]\([^)]*assets/performance-lab/([^/()]+\.svg)\)", text
        )
        if not image:
            continue
        name = image[1]
        latency = name.endswith("-latency.svg")
        heading = text.splitlines()[0].lstrip("# ").strip()
        if name == "deepseek-v3.2-h200.svg":
            heading = "DeepSeek-V3.2 · 8 × NVIDIA H200"
        rows = list(comparison(text, latency))
        yield IMAGES / name, chart(heading, rows, latency)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    seen = set()
    for path, data in render():
        if path in seen:
            raise ValueError(f"Duplicate chart reference: {path.name}")
        seen.add(path)
        if args.check:
            if path.read_text(encoding="utf-8") != data:
                raise SystemExit(f"Stale benchmark chart: {path.name}")
        else:
            path.write_text(data, encoding="utf-8")
    if not seen or set(IMAGES.glob("*.svg")) != seen:
        raise SystemExit("The chart directory must match the benchmark pages")
    print(f"Verified {len(seen)} benchmark charts.")


if __name__ == "__main__":
    main()
