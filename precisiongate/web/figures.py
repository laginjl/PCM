"""Server drawn SVG. Positions come from stored results; nothing here calculates a score."""
from __future__ import annotations

import math

from markupsafe import Markup, escape

from .. import clock
from ..domain.frame import PILLAR_LABELS, PILLARS
from ..domain.spc import Chart, Point


def fmt(v: float | None) -> str:
    if v is None:
        return "none"
    if abs(v) >= 1000:
        return f"{v:,.0f}"
    return f"{v:.1f}".rstrip("0").rstrip(".") if abs(v) >= 10 else f"{v:.2f}".rstrip("0").rstrip(".")


def band(low: float, high: float, grade: float | None, watch: float, track: float, wide: bool = False) -> Markup:
    """The grade as a dot inside its band, on one 0 to 100 scale with the two verdict lines."""
    w, h, y = (270, 40, 11) if wide else (150, 20, 10)
    sx = (w - 16) / 100
    def x(v: float) -> float:
        return round(8 + v * sx, 1)
    label = f"Band {low:.0f} to {high:.0f}" + (f", grade {int(grade + 1e-6)}" if grade is not None else ", grade withheld")
    out = [f'<svg class="band{" wide" if wide else ""}" viewBox="0 0 {w} {h}" role="img" aria-label="{label}"><title>{label}</title>',
           f'<rect class="track" x="8" y="{y - 3}" width="{100 * sx:.1f}" height="6" rx="3"/>',
           f'<rect class="range" x="{x(low)}" y="{y - 5}" width="{max(3, x(high) - x(low)):.1f}" height="10" rx="4"/>']
    for t in (watch, track):
        out.append(f'<line class="tick" x1="{x(t)}" x2="{x(t)}" y1="{y - 9}" y2="{y + 9}"/>')
    if grade is not None:
        out.append(f'<circle class="dot" cx="{x(grade)}" cy="{y}" r="{6 if wide else 5}"/>')
    if wide:
        for v, anchor in ((0, "start"), (watch, "middle"), (track, "middle"), (100, "end")):
            out.append(f'<text x="{x(v)}" y="{y + 25}" text-anchor="{anchor}">{v:.0f}</text>')
    return Markup("".join(out) + "</svg>")


def pillar_bar(v: float | None, low: float, high: float, floor: float) -> Markup:
    def x(a: float) -> float:
        return round(4 + a * 232, 1)
    out = [f'<svg class="pbar" viewBox="0 0 240 22" role="img" aria-label="{"No figure" if v is None else f"{100 * v:.0f}"}, floor {100 * floor:.0f}">',
           '<rect class="track" x="4" y="8" width="232" height="6" rx="3"/>',
           f'<rect class="range" x="{x(low)}" y="6" width="{max(2, x(high) - x(low)):.1f}" height="10" rx="4"/>']
    if v is not None:
        out.append(f'<circle class="dot{" under" if v < floor else ""}" cx="{x(v)}" cy="11" r="5"/>')
    out.append(f'<line class="tick" x1="{x(floor)}" x2="{x(floor)}" y1="2" y2="20"/>')
    return Markup("".join(out) + "</svg>")


def nice(span: float) -> float:
    """A round step that cuts the span into about five."""
    raw = span / 5
    p = 10.0 ** math.floor(math.log10(raw))
    return next(m * p for m in (1, 2, 2.5, 5, 10) if m * p >= raw)


def control_chart(points: list[Point], ch: Chart, unit: str, floor: float, target: float) -> Markup:
    if not points:
        return Markup("")
    w, h, left, right, top, bottom = 860, 300, 52, 92, 16, 34
    vals = [p.value for p in points] + [floor, target] + [v for v in ch.upper + ch.lower if v is not None]
    lo, hi = min(vals), max(vals)
    grid = nice(hi - lo or abs(hi) or 1.0)
    lo, hi = math.floor(lo / grid) * grid, math.ceil(hi / grid) * grid
    if lo == hi:
        hi += grid
    step = (w - left - right) / max(1, len(points) - 1)
    def x(i: float) -> float:
        return round(left + i * step, 1)
    def y(v: float) -> float:
        return round(top + (hi - v) / (hi - lo) * (h - top - bottom), 1)
    out = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="Control chart, {escape(unit)}. The same figures are in the table below.">']
    for i in range(round((hi - lo) / grid) + 1):
        v = round(lo + grid * i, 9)
        out.append(f'<line class="grid" x1="{left}" x2="{w - right}" y1="{y(v)}" y2="{y(v)}"/><text x="{left - 8}" y="{y(v) + 4}" text-anchor="end">{fmt(v)}</text>')
    limits = [i for i, v in enumerate(ch.upper) if v is not None]
    if limits:
        for seq in (ch.upper, ch.lower):
            out.append('<polyline class="limit" points="' + " ".join(f"{x(i)},{y(seq[i])}" for i in limits) + '"/>')  # type: ignore[arg-type]
    if ch.centre is not None:
        out.append(f'<line class="centre" x1="{left}" x2="{w - right}" y1="{y(ch.centre)}" y2="{y(ch.centre)}"/>')
    marks = [(y(floor), "Floor", "std"), (y(target), "Target", "std")]
    if ch.centre is not None:
        marks.append((y(ch.centre), "Usual level", ""))
    if limits:
        marks += [(y(ch.upper[-1]), "Upper limit", ""), (y(ch.lower[-1]), "Lower limit", "")]  # type: ignore[arg-type]
    for v in (floor, target):
        out.append(f'<line class="std" x1="{left}" x2="{w - right}" y1="{y(v)}" y2="{y(v)}"/>')
    last = -99.0
    for yy, name, _ in sorted(marks):
        yy = max(yy, last + 13)
        last = yy
        out.append(f'<text x="{w - right + 8}" y="{yy + 4}">{name}</text>')
    out.append('<polyline class="line" points="' + " ".join(f"{x(i)},{y(p.value)}" for i, p in enumerate(points)) + '"/>')
    for i, p in enumerate(points):
        sig = ch.at(i)
        cls = "" if not sig else " good" if all(s.favourable for s in sig) else " bad"
        tip = f"{p.label}: {fmt(p.value)} {unit}" + (". Signal" if sig else "")
        out.append(f'<g class="pt" data-tip="{escape(tip)}"><circle class="hit" cx="{x(i)}" cy="{y(p.value)}" r="14"/>'
                   f'<circle class="mark{cls}" cx="{x(i)}" cy="{y(p.value)}" r="{6 if sig else 4}"/></g>')
        if i % 3 == (len(points) - 1) % 3:
            month, year = p.label.split()
            out.append(f'<text x="{x(i)}" y="{h - 10}" text-anchor="middle">{month[:3]} {year[2:]}</text>')
    return Markup("".join(out) + "</svg>")


def history(rows: list[tuple[str, float | None, float, float]], watch: float, track: float, breaks: frozenset[str] = frozenset()) -> Markup:
    """Grade with its band over the cycles. `breaks`: cycles in which the rules, not the hospital, changed."""
    w, h, left, right, top, bottom = 560, 190, 34, 72, 10, 28
    step = (w - left - right) / max(1, len(rows) - 1)
    def x(i: float) -> float:
        return round(left + i * step, 1)
    def y(v: float) -> float:
        return round(top + (100 - v) / 100 * (h - top - bottom), 1)
    out = [f'<svg class="chart" viewBox="0 0 {w} {h}" role="img" aria-label="Grade and band over {len(rows)} cycles">']
    for v, name in ((0, ""), (50, ""), (watch, "Watch"), (track, "On track"), (100, "")):
        out.append(f'<line class="grid" x1="{left}" x2="{w - right}" y1="{y(v)}" y2="{y(v)}"/>')
        out.append(f'<text x="{left - 6}" y="{y(v) + 4}" text-anchor="end">{v:.0f}</text>')
        if name:
            out.append(f'<text x="{w - right + 8}" y="{y(v) + 4}">{name}</text>')
    out.append('<polygon class="area" points="' + " ".join([f"{x(i)},{y(r[3])}" for i, r in enumerate(rows)]
               + [f"{x(i)},{y(r[2])}" for i, r in reversed(list(enumerate(rows)))]) + '"/>')
    for i, r in enumerate(rows):
        if r[0] in breaks and i:
            out.append(f'<line class="break" x1="{x(i - 0.5)}" x2="{x(i - 0.5)}" y1="{top}" y2="{h - bottom}"/>')
    run: list[str] = []
    for i, r in enumerate([*rows, ("", None, 0.0, 0.0)]):
        if r[1] is None:
            if len(run) > 1:
                out.append(f'<polyline class="line" points="{" ".join(run)}"/>')
            run = []
        else:
            run.append(f"{x(i)},{y(r[1])}")
    for i, (p, g, lo, hi) in enumerate(rows):
        tip = f"{clock.label(p)}: " + (f"grade {int(g + 1e-6)}" if g is not None else "grade withheld") + f", band {lo:.0f} to {hi:.0f}"
        cy = y(g if g is not None else (lo + hi) / 2)
        out.append(f'<g class="pt" data-tip="{tip}"><circle class="hit" cx="{x(i)}" cy="{cy}" r="12"/>'
                   + (f'<circle class="mark" cx="{x(i)}" cy="{cy}" r="4"/>' if g is not None else "") + "</g>")
        if i % 4 == (len(rows) - 1) % 4:
            m, yr = clock.label(p).split()
            out.append(f'<text x="{x(i)}" y="{h - 8}" text-anchor="middle">{m[:3]} {yr[2:]}</text>')
    return Markup("".join(out) + "</svg>")


__all__ = ["PILLARS", "PILLAR_LABELS", "band", "control_chart", "fmt", "history", "pillar_bar"]
