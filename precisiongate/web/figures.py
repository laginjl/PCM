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
    w, h, y = (540, 48, 14) if wide else (150, 20, 10)
    sx, t = (w - 16) / 100, 5 if wide else 3
    def x(v: float) -> float:
        return round(8 + v * sx, 1)
    label = f"Band {low:.0f} to {high:.0f}" + (f", grade {int(grade + 1e-6)}" if grade is not None else ", grade withheld")
    out = [f'<svg class="band{" wide" if wide else ""}" viewBox="0 0 {w} {h}" preserveAspectRatio="xMinYMid" role="img" aria-label="{label}"><title>{label}</title>',
           f'<rect class="track" x="8" y="{y - t}" width="{100 * sx:.1f}" height="{2 * t}" rx="{t}"/>',
           f'<rect class="range grow" x="{x(low)}" y="{y - t - 2}" width="{max(3, x(high) - x(low)):.1f}" height="{2 * t + 4}" rx="{t + 1}"/>']
    for v in (watch, track):
        out.append(f'<line class="tick" x1="{x(v)}" x2="{x(v)}" y1="{y - t - 6}" y2="{y + t + 6}"/>')
    if grade is not None:
        out.append(f'<circle class="dot" cx="{x(grade)}" cy="{y}" r="{9 if wide else 5}"/>')
    if wide:
        for v, anchor in ((0, "start"), (watch, "middle"), (track, "middle"), (100, "end")):
            out.append(f'<text x="{x(v)}" y="{y + 30}" text-anchor="{anchor}">{v:.0f}</text>')
    return Markup("".join(out) + "</svg>")


def pillar_bar(v: float | None, low: float, high: float, floor: float) -> Markup:
    """A thick bar for the value, the floor as an upright line, and the likely range as a thin line beneath."""
    def x(a: float) -> float:
        return round(4 + a * 232, 1)
    out = [f'<svg class="pbar" viewBox="0 0 240 22" role="img" aria-label="{"No figure" if v is None else f"{100 * v:.0f}"}, floor {100 * floor:.0f}">',
           '<rect class="track" x="4" y="4" width="232" height="9" rx="4.5"/>']
    if v is not None:
        out.append(f'<rect class="fill grow{" under" if v < floor else ""}" x="4" y="4" width="{max(9, x(v) - 4):.1f}" height="9" rx="4.5"/>')
    out.append(f'<rect class="range" x="{x(low)}" y="16" width="{max(2, x(high) - x(low)):.1f}" height="3" rx="1.5"/>')
    out.append(f'<line class="tick" x1="{x(floor)}" x2="{x(floor)}" y1="1" y2="16"/>')
    return Markup("".join(out) + "</svg>")


def reach(attainment: float, state: str) -> Markup:
    """How far one indicator has come from its floor, on the left, to its target, on the right."""
    return Markup(f'<svg class="reach" viewBox="0 0 120 10" role="img" aria-label="{100 * attainment:.0f} percent of the way from floor to target">'
                  f'<rect class="track" x="0" y="1" width="120" height="8" rx="4"/><rect class="fill grow {escape(state)}" x="0" y="1" width="{max(8, 120 * attainment):.1f}" height="8" rx="4"/></svg>')


def trend(rows: list[tuple[str, float | None, float, float]], breaks: frozenset[str] = frozenset(), wide: bool = False) -> Markup:
    """The grade over the last months. The line stops where the rules changed, because the two sides cannot be compared (Article 22)."""
    known = [r[1] for r in rows if r[1] is not None]
    if len(known) < 2:
        return Markup("")
    w, h, side, top, bottom = (340, 104, 16, 24, 24) if wide else (220, 46, 7, 8, 8)
    lo, hi = min(known), max(known)
    pad = max(0.0, 10 - (hi - lo)) / 2  # a change of a point or two must not look like a cliff
    lo, hi = lo - pad, hi + pad
    step = (w - 2 * side) / (len(rows) - 1)
    def x(i: int) -> float:
        return round(side + i * step, 1)
    def y(v: float) -> float:
        return round(top + (hi - v) / (hi - lo) * (h - top - bottom), 1)
    words = ", ".join(f"{clock.label(r[0])} {'withheld' if r[1] is None else int(r[1] + 1e-6)}" for r in rows)
    out = [f'<svg class="trend{" wide" if wide else ""}" viewBox="0 0 {w} {h}" role="img" aria-label="Grade by month: {words}">']
    runs: list[list[tuple[int, float]]] = [[]]
    for i, r in enumerate(rows):
        if r[1] is None or (r[0] in breaks and i):
            runs.append([])
        if r[0] in breaks and i:
            out.append(f'<line class="break" x1="{x(i) - step / 2:.1f}" x2="{x(i) - step / 2:.1f}" y1="{top - 6}" y2="{h - bottom + 6}"/>')
        if r[1] is not None:
            runs[-1].append((i, r[1]))
    for run in runs:
        if len(run) > 1:
            pts = " ".join(f"{x(i)},{y(v)}" for i, v in run)
            out.append(f'<polygon class="under-line" points="{x(run[0][0])},{h - bottom + 6} {pts} {x(run[-1][0])},{h - bottom + 6}"/><polyline class="line draw" pathLength="1" points="{pts}"/>')
    for i, r in enumerate(rows):
        if r[1] is None:
            continue
        last = i == len(rows) - 1
        out.append(f'<circle class="mark{" last" if last else ""}" cx="{x(i)}" cy="{y(r[1])}" r="{(5 if last else 3) if wide else (4 if last else 2.2)}"/>')
        if wide:
            out.append(f'<text x="{x(i)}" y="{y(r[1]) - 10}" text-anchor="middle" class="{"now" if last else "past"}">{int(r[1] + 1e-6)}</text>')
    if wide:
        out += [f'<text x="{x(i)}" y="{h - 3}" text-anchor="middle">{clock.label(r[0])[:3]}</text>' for i, r in enumerate(rows)]
    return Markup("".join(out) + "</svg>")


def ring(done: int, total: int) -> Markup:
    """How much of a person's own work is finished. Never a score."""
    return Markup(f'<svg class="ring" viewBox="0 0 120 120" role="img" aria-label="{done} of {total}"><circle class="track-ring" cx="60" cy="60" r="50"/>'
                  + (f'<circle class="fill-ring" cx="60" cy="60" r="50" pathLength="100" stroke-dasharray="{100 * done / total:.1f} 100" transform="rotate(-90 60 60)"/>' if done else "")
                  + f'<text x="60" y="68" text-anchor="middle">{done} of {total}</text></svg>')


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
        out.append('<polygon class="usual" points="' + " ".join([f"{x(i)},{y(ch.upper[i])}" for i in limits] + [f"{x(i)},{y(ch.lower[i])}" for i in reversed(limits)]) + '"/>')  # type: ignore[arg-type]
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
    out.append('<polyline class="line draw" pathLength="1" points="' + " ".join(f"{x(i)},{y(p.value)}" for i, p in enumerate(points)) + '"/>')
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


__all__ = ["PILLARS", "PILLAR_LABELS", "band", "control_chart", "fmt", "history", "pillar_bar", "reach", "ring", "trend"]
