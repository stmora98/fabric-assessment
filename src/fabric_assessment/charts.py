"""Self-contained inline SVG chart generators for the HTML reports.

No external JS/CSS/CDN dependency (Chart.js, D3, etc.) — every chart is a
plain SVG string built with basic geometry, matching the project's
offline-first philosophy (reports must open standalone in any browser).
"""
from __future__ import annotations

import math

# Matches the CSS custom properties in templates/assets/style.css so charts
# blend into the existing dark theme without needing JS to read computed
# styles at render time.
_COLORS = {
    "critical": "#e5484d",
    "warning": "#e0a123",
    "info": "#3d8bff",
    "good": "#22a35e",
    "muted": "#9aa0ac",
    "border": "#2a2e3a",
    "panel": "#171a23",
    "text": "#e8e9ee",
}

_SEVERITY_ORDER = ["critical", "warning", "info", "good"]


def severity_donut(counts_by_severity: dict[str, int], *, size: int = 180) -> str:
    """Donut chart of findings by severity. Returns an empty-state SVG when
    there are zero findings at all (avoids drawing a divide-by-zero circle)."""
    total = sum(counts_by_severity.get(s, 0) for s in _SEVERITY_ORDER)
    radius = size / 2 - 14
    center = size / 2
    circumference = 2 * math.pi * radius

    if total == 0:
        return (
            f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" role="img" '
            f'aria-label="Sin hallazgos registrados">'
            f'<circle cx="{center}" cy="{center}" r="{radius}" fill="none" '
            f'stroke="{_COLORS["border"]}" stroke-width="18" />'
            f'<text x="{center}" y="{center}" text-anchor="middle" dominant-baseline="middle" '
            f'fill="{_COLORS["muted"]}" font-size="13">Sin datos</text>'
            f"</svg>"
        )

    segments = []
    offset = 0.0
    # Start at 12 o'clock and go clockwise: rotate the whole group -90deg.
    for sev in _SEVERITY_ORDER:
        count = counts_by_severity.get(sev, 0)
        if not count:
            continue
        fraction = count / total
        dash = fraction * circumference
        segments.append(
            f'<circle cx="{center}" cy="{center}" r="{radius}" fill="none" '
            f'stroke="{_COLORS[sev]}" stroke-width="18" '
            f'stroke-dasharray="{dash:.2f} {circumference - dash:.2f}" '
            f'stroke-dashoffset="{-offset:.2f}" stroke-linecap="butt" />'
        )
        offset += dash

    return (
        f'<svg viewBox="0 0 {size} {size}" width="{size}" height="{size}" role="img" '
        f'aria-label="Distribución de hallazgos por severidad">'
        f'<g transform="rotate(-90 {center} {center})">{"".join(segments)}</g>'
        f'<text x="{center}" y="{center - 6}" text-anchor="middle" dominant-baseline="middle" '
        f'fill="{_COLORS["text"]}" font-size="26" font-weight="600">{total}</text>'
        f'<text x="{center}" y="{center + 16}" text-anchor="middle" dominant-baseline="middle" '
        f'fill="{_COLORS["muted"]}" font-size="11">hallazgos</text>'
        f"</svg>"
    )


def pillar_bar_chart(counts_by_pillar: dict[str, dict[str, int]], *, width: int = 420, bar_height: int = 22) -> str:
    """Horizontal stacked bar chart: one row per pillar, segments by severity."""
    pillars = list(counts_by_pillar.keys())
    if not pillars:
        return '<svg viewBox="0 0 10 10" width="10" height="10"></svg>'

    max_total = max(sum(counts_by_pillar[p].values()) for p in pillars) or 1
    row_gap = 10
    label_width = 110
    track_width = width - label_width - 10
    height = len(pillars) * (bar_height + row_gap)

    rows = []
    for i, pillar in enumerate(pillars):
        y = i * (bar_height + row_gap)
        counts = counts_by_pillar[pillar]
        total = sum(counts.values())
        x = label_width
        segments = []
        for sev in _SEVERITY_ORDER:
            count = counts.get(sev, 0)
            if not count:
                continue
            seg_width = (count / max_total) * track_width if max_total else 0
            segments.append(
                f'<rect x="{x:.1f}" y="{y}" width="{seg_width:.1f}" height="{bar_height}" '
                f'fill="{_COLORS[sev]}" rx="3" />'
            )
            x += seg_width
        rows.append(
            f'<text x="0" y="{y + bar_height / 2 + 4}" fill="{_COLORS["text"]}" font-size="12">'
            f"{pillar}</text>"
            f'<rect x="{label_width}" y="{y}" width="{track_width}" height="{bar_height}" '
            f'fill="{_COLORS["panel"]}" stroke="{_COLORS["border"]}" rx="3" />'
            + "".join(segments)
            + f'<text x="{label_width + track_width + 6}" y="{y + bar_height / 2 + 4}" '
            f'fill="{_COLORS["muted"]}" font-size="11">{total}</text>'
        )

    return (
        f'<svg viewBox="0 0 {width} {height}" width="{width}" height="{height}" role="img" '
        f'aria-label="Hallazgos por pilar">{"".join(rows)}</svg>'
    )


def health_score_gauge(score: int, *, size: int = 180) -> str:
    """Semi-circular gauge (0-100) colored by the same thresholds used
    elsewhere in the report (>=80 good, >=50 warning, else critical)."""
    radius = size / 2 - 16
    center_x = size / 2
    center_y = size / 2 + 6
    circumference = math.pi * radius  # half circle

    if score >= 80:
        color = _COLORS["good"]
    elif score >= 50:
        color = _COLORS["warning"]
    else:
        color = _COLORS["critical"]

    fraction = max(0, min(100, score)) / 100
    dash = fraction * circumference

    # Semi-circle path from (left) to (right) along the top.
    x0, y0 = center_x - radius, center_y
    x1, y1 = center_x + radius, center_y
    path = f"M {x0:.1f} {y0:.1f} A {radius:.1f} {radius:.1f} 0 0 1 {x1:.1f} {y1:.1f}"

    return (
        f'<svg viewBox="0 0 {size} {size / 2 + 26}" width="{size}" height="{size / 2 + 26}" '
        f'role="img" aria-label="Health score {score} de 100">'
        f'<path d="{path}" fill="none" stroke="{_COLORS["border"]}" stroke-width="16" '
        f'stroke-linecap="round" />'
        f'<path d="{path}" fill="none" stroke="{color}" stroke-width="16" stroke-linecap="round" '
        f'stroke-dasharray="{dash:.2f} {circumference - dash:.2f}" />'
        f'<text x="{center_x}" y="{center_y - 6}" text-anchor="middle" '
        f'fill="{_COLORS["text"]}" font-size="30" font-weight="700">{score}</text>'
        f'<text x="{center_x}" y="{center_y + 16}" text-anchor="middle" '
        f'fill="{_COLORS["muted"]}" font-size="11">/ 100</text>'
        f"</svg>"
    )
