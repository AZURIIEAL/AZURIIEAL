#!/usr/bin/env python3
"""Koi pond banner: an animated SVG for the profile README.

Koi are drawn in the cell-and-glyph style of https://github.com/AZURIIEAL/ASCII-animals and
animated with SMIL and CSS only, because GitHub shows README images without running scripts.

How it moves:
  * Each fish is a chain of body segments. Every segment rides the same looping path, a fixed
    time apart, so the body bends through each turn the way the head took it.
  * On top of that, each segment sways sideways a little later than the one in front of it,
    which sends a swimming wave down to the tail.
  * Food pellets drop just ahead of a fish. Their timing is worked out from the fish's own path,
    so the fish swims up and eats them one by one. Both loop with the fish's period, so they
    stay in step forever.

    python scripts/koi_pond.py                     # writes assets/koi-pond.svg
    python scripts/koi_pond.py --seed 42           # a different pond
    python scripts/koi_pond.py --at 12 -o x.svg    # frozen at t = 12 s, for previews

Standard library only.
"""

from __future__ import annotations

import argparse
import bisect
import math
import random
from pathlib import Path

W, H = 1200, 360
C = 12.0  # cell size, px
FONT = "ui-monospace,SFMono-Regular,Menlo,Consolas,monospace"

# --------------------------------------------------------------------------------------------
# Helpers ported from ASCII-animals (src/engine/shapes.ts, src/math/*.ts)


def clamp01(x: float) -> float:
    return 0.0 if x < 0 else 1.0 if x > 1 else x


def smooth(a: float, b: float, x: float) -> float:
    t = clamp01((x - a) / (b - a))
    return t * t * (3 - 2 * t)


def soft_cov(e: float, inner: float = 0.84, outer: float = 1.12) -> float:
    return smooth(outer, inner, e)


def ellipse(x, y, cx, cy, rx, ry, rot=0.0) -> float:
    dx, dy = x - cx, y - cy
    c, s = math.cos(rot), math.sin(rot)
    return math.hypot((dx * c + dy * s) / rx, (-dx * s + dy * c) / ry)


def _imul(a: int, b: int) -> int:
    return (a * b) & 0xFFFFFFFF


def hash2(x: int, y: int) -> float:
    h = _imul(int(x) & 0xFFFFFFFF, 374761393) ^ _imul(int(y) & 0xFFFFFFFF, 668265263)
    h = _imul(h ^ (h >> 13), 1274126177)
    return ((h ^ (h >> 16)) & 0xFFFFFFFF) / 4294967296


def vnoise(t: float) -> float:
    i = math.floor(t)
    f = t - i
    u = f * f * (3 - 2 * f)
    return hash2(i, 17) * (1 - u) + hash2(i + 1, 17) * u


def angdiff(a: float, b: float) -> float:
    return abs((a - b + math.pi) % (2 * math.pi) - math.pi)


# --------------------------------------------------------------------------------------------
# Colour

PALETTES = {
    # Koi ramps, straight from src/animals/koi.ts.
    "white": ["#1a1a1d", "#3a3a40", "#8a8d96", "#d9dce3", "#ffffff"],
    "red": ["#2a0505", "#6b0d0d", "#b91c1c", "#e5483c", "#ff8a75"],
    "orange": ["#2a1203", "#6b2a06", "#c2410c", "#f97316", "#fdba74"],
    "gold": ["#2a2003", "#6b5306", "#ca8a04", "#facc15", "#fef08a"],
    "black": ["#050608", "#14171d", "#262b35", "#3c4352"],
    "brown": ["#1c0d03", "#4a2306", "#92400e", "#b45309", "#e0a15c"],
    # New for the pond.
    "blue": ["#05080f", "#16233a", "#3b5274", "#7d93b5", "#cfdbee"],
    "lily": ["#03130a", "#0a3519", "#166534", "#2f9e5b", "#a7e8bd"],
    "lotus": ["#2a0a1a", "#6b1d42", "#db2777", "#f472b6", "#fde2f0"],
    "food": ["#1c0d03", "#4a2306", "#92400e", "#d08a3a", "#f6dcb0"],
}
TILE_GLYPHS = " .:-=+*#%@"  # brightness ramp for the glyph inside a tile
BG_GLYPHS = ".,:;'`-_=+|/\\"
STEPS = 24


def _rgb(h: str):
    v = int(h[1:], 16)
    return ((v >> 16) & 255, (v >> 8) & 255, v & 255)


_STOPS = {k: [_rgb(h) for h in v] for k, v in PALETTES.items()}


def mix(a, b, t):
    return tuple(a[i] + (b[i] - a[i]) * t for i in range(3))


def ramp(pal: str, t: float):
    stops = _STOPS[pal]
    x = clamp01(t) * (len(stops) - 1)
    i = min(len(stops) - 2, int(x))
    return mix(stops[i], stops[i + 1], x - i)


def hexc(c) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, round(v))) for v in c)


# --------------------------------------------------------------------------------------------
# SVG text


def n(x: float, p: int = 2) -> str:
    s = f"{x:.{p}f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


def op_attr(op: float) -> str:
    return "" if op >= 0.995 else f' opacity="{n(op)}"'


def tile(x: float, y: float, pal: str, sh: float, op: float = 1.0) -> str:
    """One cell: a rounded tile with a faint brightness glyph in it, centred on (x, y)."""
    t = round(clamp01(sh) * (STEPS - 1)) / (STEPS - 1)
    col = ramp(pal, t)
    out = f'<use href="#c" x="{n(x)}" y="{n(y)}" fill="{hexc(col)}"{op_attr(op)}/>'
    ch = TILE_GLYPHS[min(len(TILE_GLYPHS) - 1, int(t * len(TILE_GLYPHS)))]
    if ch != " ":
        lum = (0.2126 * col[0] + 0.7152 * col[1] + 0.0722 * col[2]) / 255
        gc = mix(col, (0, 0, 0), 0.32) if lum > 0.42 else mix(col, (255, 255, 255), 0.16)
        out += f'<text x="{n(x)}" y="{n(y + 2.3)}" fill="{hexc(gc)}"{op_attr(op)}>{ch}</text>'
    return out


def osc(kind: str, a: float, period: float, begin: float, pivot: str = "") -> str:
    """Smooth back-and-forth: translate sideways (local y) or rotate about a pivot."""
    if kind == "translate":
        vals = f"0 {n(-a)};0 {n(a)};0 {n(-a)}"
    else:
        vals = f"{n(-a)}{pivot};{n(a)}{pivot};{n(-a)}{pivot}"
    return (
        f'<animateTransform attributeName="transform" type="{kind}" values="{vals}" keyTimes="0;.5;1" '
        f'calcMode="spline" keySplines=".37 0 .63 1;.37 0 .63 1" dur="{n(period, 3)}s" '
        f'begin="{n(begin, 3)}s" repeatCount="indefinite"/>'
    )


def track(attr: str, keys, dur: float, kind: str | None = None) -> str:
    """A keyframed animation over one loop of `dur` seconds. keys: [(t, value), ...]."""
    keys = sorted(keys, key=lambda k: k[0])
    if keys[0][0] > 0:
        keys.insert(0, (0.0, keys[0][1]))
    if keys[-1][0] < dur:
        keys.append((dur, keys[-1][1]))
    times, last = [], -1.0
    for t, _ in keys:
        kt = max(round(t / dur, 5), last + 1e-5) if last >= 0 else 0.0
        times.append(min(kt, 1.0))
        last = kt
    times[-1] = 1.0
    kt = ";".join(n(t, 5) for t in times)
    vals = ";".join(v for _, v in keys)
    tag = "animateTransform" if kind else "animate"
    typ = f' type="{kind}"' if kind else ""
    return (
        f'<{tag} attributeName="{attr}"{typ} values="{vals}" keyTimes="{kt}" '
        f'dur="{n(dur, 3)}s" repeatCount="indefinite"/>'
    )


# --------------------------------------------------------------------------------------------
# Paths

SAMPLES = 240  # per Bézier segment, for arc length


def catmull_closed(pts):
    segs, k = [], len(pts)
    r = lambda p: (round(p[0], 1), round(p[1], 1))  # noqa: E731  (match what goes into the SVG)
    for i in range(k):
        p0, p1, p2, p3 = pts[i - 1], pts[i], pts[(i + 1) % k], pts[(i + 2) % k]
        c1 = (p1[0] + (p2[0] - p0[0]) / 6, p1[1] + (p2[1] - p0[1]) / 6)
        c2 = (p2[0] - (p3[0] - p1[0]) / 6, p2[1] - (p3[1] - p1[1]) / 6)
        segs.append((r(p1), r(c1), r(c2), r(p2)))
    return segs


class Loop:
    """A closed Catmull-Rom loop with an arc-length table, so we know where a fish is at any time."""

    def __init__(self, pts):
        self.segs = catmull_closed(pts)
        xs, ys = [], []
        for p0, c1, c2, p3 in self.segs:
            for k in range(SAMPLES):
                t = k / SAMPLES
                a, b, c, d = (1 - t) ** 3, 3 * (1 - t) ** 2 * t, 3 * (1 - t) * t * t, t**3
                xs.append(a * p0[0] + b * c1[0] + c * c2[0] + d * p3[0])
                ys.append(a * p0[1] + b * c1[1] + c * c2[1] + d * p3[1])
        xs.append(xs[0])
        ys.append(ys[0])
        cum = [0.0]
        for i in range(1, len(xs)):
            cum.append(cum[-1] + math.hypot(xs[i] - xs[i - 1], ys[i] - ys[i - 1]))
        self.xs, self.ys, self.cum, self.length = xs, ys, cum, cum[-1]

    def at(self, s: float):
        s %= self.length
        i = max(0, min(bisect.bisect_right(self.cum, s) - 1, len(self.cum) - 2))
        seg = self.cum[i + 1] - self.cum[i]
        t = (s - self.cum[i]) / seg if seg > 0 else 0.0
        dx, dy = self.xs[i + 1] - self.xs[i], self.ys[i + 1] - self.ys[i]
        return self.xs[i] + dx * t, self.ys[i] + dy * t, math.atan2(dy, dx)

    def min_radius(self, step: float = 6.0) -> float:
        worst, prev, s = math.inf, self.at(0)[2], 0.0
        while s < self.length:
            s += step
            a = self.at(s)[2]
            d = angdiff(a, prev)
            if d > 1e-9:
                worst = min(worst, step / d)
            prev = a
        return worst

    def visible_fraction(self) -> float:
        inside = sum(1 for x, y in zip(self.xs, self.ys) if 0 <= x <= W and 0 <= y <= H)
        return inside / len(self.xs)

    def d(self) -> str:
        p = self.segs[0][0]
        out = [f"M{n(p[0], 1)} {n(p[1], 1)}"]
        for _, c1, c2, p3 in self.segs:
            out.append("C" + " ".join(f"{n(q[0], 1)} {n(q[1], 1)}" for q in (c1, c2, p3)))
        return "".join(out)


def make_loop(rng: random.Random, cx: float) -> Loop:
    """A wandering loop: a jittered ellipse or figure-eight, rejected if it turns too tightly."""
    for _ in range(5000):
        eight = rng.random() < 0.35
        k = 14 if eight else 12
        rx = rng.uniform(230, 420) if eight else rng.uniform(180, 360)
        ry = rng.uniform(105, 150)
        cy = H / 2 + rng.uniform(-25, 25)
        x0 = cx + rng.uniform(-50, 50)
        tilt = rng.uniform(-0.2, 0.2)
        ct, st = math.cos(tilt), math.sin(tilt)
        pts = []
        for j in range(k):
            a = 2 * math.pi * (j + rng.uniform(-0.12, 0.12)) / k
            f = rng.uniform(0.9, 1.06)
            if eight:
                x, y = rx * math.sin(a) * f, ry * math.sin(2 * a) * f
            else:
                x, y = rx * math.cos(a) * f, ry * math.sin(a) * f
            pts.append((x0 + x * ct - y * st, cy + x * st + y * ct))
        if rng.random() < 0.5:
            pts.reverse()
        loop = Loop(pts)
        if loop.min_radius() < 42 or min(loop.ys) < -20 or max(loop.ys) > H + 20:
            continue
        if loop.visible_fraction() < 0.75:
            continue
        return loop
    raise RuntimeError("could not find a smooth enough loop; try another seed")


# --------------------------------------------------------------------------------------------
# Koi

RADII = [1.55, 1.95, 2.05, 1.95, 1.75, 1.5, 1.22, 0.98, 0.76, 0.55]  # head → tail (koi.ts)
SEGMENTS = 8  # body segments at scale 1, one cell apart
PLUMP = 1.18  # koi.ts spaces segments closer than a cell; widen to keep its proportions
VARIETIES = ["kohaku", "showa", "yamabuki", "ogon", "tancho", "asagi", "chagoi", "kohaku", "showa"]
WAVE = 0.45  # radians of tail-beat phase between neighbouring segments
SWAY = 0.3  # sideways sway at the tail, in cells


def radii_for(count: int, sc: float) -> list[float]:
    out = []
    for i in range(count):
        x = i * (len(RADII) - 1) / (count - 1)
        j = min(len(RADII) - 2, int(x))
        r = (RADII[j] + (RADII[j + 1] - RADII[j]) * (x - j)) * sc * PLUMP
        out.append(max(r, 1.0))  # keep faint flanks on the tail stock, so it tapers into the fan
    return out


class Koi:
    def __init__(self, idx: int, rng: random.Random, cx: float, variety: str, depth: float):
        self.id = idx
        self.variety = variety
        self.pat = rng.uniform(0, 100)
        self.sc = rng.uniform(0.85, 1.15)
        self.n = round(SEGMENTS * self.sc)
        self.radii = radii_for(self.n, self.sc)
        self.path = make_loop(rng, cx)
        speed = rng.uniform(52, 70)
        self.dur = round(self.path.length / speed, 3)
        self.speed = self.path.length / self.dur  # exactly what the browser will do
        self.lag = C / self.speed  # seconds between segments → one cell apart
        self.x0 = (self.n + 2) * self.lag + rng.uniform(0, self.dur)
        self.beat = round(rng.uniform(0.9, 1.1) * 60 / self.speed, 3)  # tail-beat period, s
        self.phi0 = 6 * self.beat + rng.uniform(0, self.beat)
        self.depth = depth
        self.opacity = 1 - 0.4 * depth

    # Where the head is at time t (seconds since the image started).
    def head_s(self, t: float) -> float:
        return ((t + self.x0) % self.dur) / self.dur * self.path.length

    def pal_for(self, s: float, side: int, lat: float, r: float) -> str:
        """Which ramp a body cell uses, from the fish's pattern (koi.ts rampFor, plus two more)."""
        nz = vnoise(s * 0.5 + self.pat + side * 0.18 + lat * 0.08)
        edge = abs(lat) / r
        v = self.variety
        if v == "kohaku":
            return "red" if nz > 0.5 + 0.15 * edge or (s < 1.6 and nz > 0.3) else "white"
        if v == "showa":
            n2 = vnoise(s * 0.6 + self.pat * 2.3 + side * 0.3)
            return "red" if nz > 0.58 else ("white" if n2 > 0.62 else "black")
        if v == "tancho":
            return "red" if s < 1.3 and abs(lat) <= 1 else "white"
        if v == "asagi":
            if s < 1.0:
                return "white"
            return "blue" if abs(lat) <= r * 0.5 else "red"
        return {"ogon": "orange", "yamabuki": "gold", "chagoi": "brown"}[v]

    def fin_pal(self) -> str:
        return {"showa": "black", "asagi": "red", "tancho": "white", "kohaku": "white"}.get(
            self.variety, self.pal_for(2, 1, 0, 1)
        )

    def body_cells(self, i: int) -> list[str]:
        r = self.radii[i]
        s = i * 9 / (self.n - 1)
        out = []
        for lat in range(-4, 5):
            e = abs(lat) / r
            cov = soft_cov(e)
            if cov < 0.12:
                continue
            side = -1 if lat < 0 else 1
            pal = self.pal_for(s, side, lat, r)
            sh = 0.42 + 0.3 * (1 - clamp01(abs(lat) / r))  # light back, darker flanks
            sh -= 0.45 * smooth(0.7, 1.0, e) * sh  # rim
            sh += (hash2(i * 3 + 31, lat * 2 + self.id * 17) - 0.5) * 0.12  # mottling
            sh -= 0.1 * clamp01((s - 6) / 3)  # tail end a bit darker
            if i == 0:
                if lat == 0 and self.variety != "tancho":
                    sh = 0.97  # head highlight
                if abs(lat) == 1:
                    pal, sh = "black", 0.05  # eyes
            out.append(tile(0, lat * C, pal, sh, cov))
        if i == 0:  # snout, one cell ahead
            rs = r * 0.7
            for lat in (-1, 0, 1):
                cov = soft_cov(abs(lat) / rs)
                if cov >= 0.12:
                    out.append(tile(C, lat * C, self.pal_for(0, 1, lat, r), 0.6 - 0.1 * abs(lat), cov))
        return out

    def fin_cells(self, side: int) -> list[str]:
        """Pectoral fin on one side of segment 2: a short, swept-back, half-transparent paddle."""
        out = []
        for a in range(0, 3):  # cells behind segment 2 (positive = toward the tail)
            row_r = self.radii[min(self.n - 1, 2 + a)]
            lat = math.floor(row_r + 0.16) + 1  # first cell clear of the body
            if a > 1 and row_r > 1.6:
                continue
            e = ellipse(lat - row_r, a, 0.5, 0.6, 0.9, 1.25, 0.5)
            cov = soft_cov(e)
            if cov < 0.15:
                continue
            sh = 0.48 - 0.2 * smooth(0.6, 1.0, e) + (hash2(lat * 2, a * 2 + self.id * 5) - 0.5) * 0.1
            out.append(tile(-a * C, side * lat * C, self.fin_pal(), sh, cov * 0.45))
        return out

    def tail_cells(self) -> list[str]:
        """A fan behind the last segment: narrow at the root, splayed at the tips."""
        out = []
        rows = [(1, (-1, 0, 1)), (2, (-2, -1, 1, 2))]
        if self.sc > 1.0:
            rows.append((3, (-2, 2)))
        for a, lats in rows:
            for lat in lats:
                tip = a == rows[-1][0]
                sh = 0.5 - (0.12 if tip else 0) + (hash2(lat * 2, a * 2 + self.id * 5) - 0.5) * 0.1
                out.append(tile(-a * C, lat * C, self.fin_pal(), sh, 0.55 if tip else 0.72))
        return out

    def svg(self, pid: str) -> str:
        wave_lag = WAVE / (2 * math.pi) * self.beat
        out = [f'<g opacity="{n(self.opacity)}">']
        for i in reversed(range(self.n)):  # tail first, so the head is drawn on top
            begin = -(self.x0 - i * self.lag)
            out.append(
                f'<g><animateMotion dur="{n(self.dur, 3)}s" begin="{n(begin, 3)}s" '
                f'repeatCount="indefinite" rotate="auto"><mpath href="#{pid}"/></animateMotion><g>'
            )
            amp = SWAY * C * (i / (self.n - 1))
            if amp > 0.05:
                out.append(osc("translate", amp, self.beat, -(self.phi0 - i * wave_lag)))
            if i == self.n - 1:
                tb = -(self.phi0 - (i + 1.5) * wave_lag)
                out.append("<g>" + osc("rotate", 16, self.beat, tb) + "".join(self.tail_cells()) + "</g>")
            if i == 2:
                for side in (-1, 1):
                    pivot = f" 0 {n(side * self.radii[2] * C * 0.8)}"
                    out.append(
                        "<g>"
                        + osc("rotate", 14 * side, self.beat * 1.9, -(self.phi0 + side * 0.2), pivot)
                        + "".join(self.fin_cells(side))
                        + "</g>"
                    )
            out.extend(self.body_cells(i))
            out.append("</g></g>")
        out.append("</g>")
        return "".join(out)


# --------------------------------------------------------------------------------------------
# Lily pads


class Pad:
    def __init__(self, cx, cy, r, notch, flower=False):
        self.cx, self.cy, self.r, self.notch, self.flower = cx, cy, r, notch, flower

    def covers(self, x, y, margin=0.0) -> bool:
        return math.hypot(x - self.cx, y - self.cy) < self.r * C + margin

    def svg(self, rng: random.Random) -> str:
        out = ["<g>"]
        dx, dy = rng.uniform(-1.6, 1.6), rng.uniform(-1.2, 1.2)
        out.append(
            f'<animateTransform attributeName="transform" type="translate" values="0 0;{n(dx)} {n(dy)};0 0" '
            f'keyTimes="0;.5;1" calcMode="spline" keySplines=".45 0 .55 1;.45 0 .55 1" '
            f'dur="{n(rng.uniform(8, 12), 1)}s" repeatCount="indefinite"/>'
        )
        c0, c1 = int((self.cx - (self.r + 1) * C) // C), int((self.cx + (self.r + 1) * C) // C)
        r0, r1 = int((self.cy - (self.r + 1) * C) // C), int((self.cy + (self.r + 1) * C) // C)
        for col in range(c0, c1 + 1):
            for row in range(r0, r1 + 1):
                px, py = (col + 0.5) * C, (row + 0.5) * C
                ux, uy = (px - self.cx) / C, (py - self.cy) / C
                d = math.hypot(ux, uy)
                e = d / self.r
                cov = soft_cov(e)
                if cov < 0.15:
                    continue
                ang = math.atan2(uy, ux)
                if d > 0.6 and angdiff(ang, self.notch) < 0.3:
                    continue  # the notch
                spoke = min(angdiff(ang, self.notch + k * 2 * math.pi / 7) for k in range(1, 7))
                sh = 0.3 + 0.2 * e + (hash2(col, row) - 0.5) * 0.1  # cupped: lighter toward the rim
                if d > 0.8 and spoke * d < 0.5:
                    sh -= 0.12  # veins
                if e > 0.82:
                    sh += 0.1  # curled rim
                out.append(tile(px, py, "lily", sh, cov))
        if self.flower:
            fx = (int(self.cx // C) - 1 + 0.5) * C
            fy = (int(self.cy // C) - 1 + 0.5) * C
            for ux, uy, pal, sh in [(0, 0, "gold", 0.88)] + [
                (ux, uy, "lotus", 0.8 if ux == 0 or uy == 0 else 0.62)
                for ux in (-1, 0, 1)
                for uy in (-1, 0, 1)
                if ux or uy
            ]:
                out.append(tile(fx + ux * C, fy + uy * C, pal, sh))
            out.append(
                '<g><animate attributeName="opacity" values=".45;.95;.45" dur="7s" repeatCount="indefinite"/>'
            )
            for ux, uy in ((0, -2), (2, 0), (0, 2), (-2, 0)):
                out.append(tile(fx + ux * C, fy + uy * C, "lotus", 0.52))
            out.append("</g>")
        out.append("</g>")
        return "".join(out)


# --------------------------------------------------------------------------------------------
# Feeding


def feeding_svg(fish: Koi, rng: random.Random, pads: list[Pad]) -> str:
    """Drop pellets on a fish's path a few seconds before it gets there; it eats them in order."""
    D, L = fish.dur, fish.path.length
    for _ in range(2000):
        lead = rng.uniform(2.2, 3.0)
        count = rng.randint(5, 8)
        gaps = [0.0]
        for _ in range(count - 1):
            gaps.append(gaps[-1] + rng.uniform(7, 14))
        t0 = rng.uniform(lead + 0.4, D - gaps[-1] / fish.speed - 1.0)
        s_mouth = fish.head_s(t0) + 1.3 * C
        pellets = []
        for g in gaps:
            x, y, a = fish.path.at(s_mouth + g)
            off = rng.uniform(-4.5, 4.5)
            pellets.append((x - math.sin(a) * off, y + math.cos(a) * off, t0 + g / fish.speed))
        if not all(70 < x < W - 70 and 45 < y < H - 45 for x, y, _ in pellets):
            continue
        if any(p.covers(x, y, 2 * C) for p in pads for x, y, _ in pellets):
            continue
        hx, hy, _ = fish.path.at(fish.head_s(t0 - lead))
        if not (10 < hx < W - 10 and 10 < hy < H - 10):
            continue  # we want to watch it swim over
        break
    else:
        return ""

    tA = t0 - lead
    cx = sum(p[0] for p in pellets) / len(pellets)
    cy = sum(p[1] for p in pellets) / len(pellets)
    food = hexc(ramp("food", 0.82))
    ring = "#efe3cc"
    out = ["<g>"]
    # Splash where the food lands: two dotted rings.
    for k, (r1, dt) in enumerate(((40, 0.0), (26, 0.18))):
        s = tA + dt
        out.append(
            f'<circle cx="{n(cx, 1)}" cy="{n(cy, 1)}" r="2" fill="none" stroke="{ring}" stroke-width="1.4" '
            f'stroke-dasharray="2.5 4.5" stroke-linecap="round" opacity="0">'
            + track("r", [(s - 0.01, "2"), (s, "2"), (s + 0.75, str(r1))], D)
            + track("opacity", [(s - 0.01, "0"), (s, ".7" if k == 0 else ".45"), (s + 0.75, "0")], D)
            + "</circle>"
        )
    for x, y, te in pellets:
        sx, sy = cx + rng.uniform(-6, 6), cy + rng.uniform(-6, 6)
        out.append(
            '<g opacity="0">'
            + track(
                "transform",
                [(tA - 0.01, f"{n(sx, 1)} {n(sy, 1)}"), (tA, f"{n(sx, 1)} {n(sy, 1)}"), (tA + 0.9, f"{n(x, 1)} {n(y, 1)}")],
                D,
                kind="translate",
            )
            + track("opacity", [(tA - 0.01, "0"), (tA + 0.1, "1"), (te - 0.04, "1"), (te + 0.03, "0")], D)
            + f'<use href="#p" fill="{food}"/></g>'
        )
        # A tiny gulp ring where it was eaten.
        out.append(
            f'<circle cx="{n(x, 1)}" cy="{n(y, 1)}" r="1" fill="none" stroke="{ring}" stroke-width="1" opacity="0">'
            + track("r", [(te - 0.01, "1"), (te, "1"), (te + 0.4, "11")], D)
            + track("opacity", [(te - 0.01, "0"), (te, ".5"), (te + 0.4, "0")], D)
            + "</circle>"
        )
    out.append("</g>")
    return "".join(out)


# --------------------------------------------------------------------------------------------
# Scene


def build(seed: int, fish_count: int, at: float | None) -> str:
    rng = random.Random(seed)
    onload = f' onload="this.pauseAnimations();this.setCurrentTime({at})"' if at is not None else ""

    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" width="{W}" height="{H}" '
        f'role="img" aria-labelledby="title"{onload}>',
        "<title id=\"title\">Koi swimming in a pond made of ASCII cells, eating food that drops in</title>",
        "<style>"
        f"text{{font:6.7px {FONT};text-anchor:middle}}"
        ".b text{font-size:7.4px}"
        "@keyframes s{0%,100%{opacity:1}50%{opacity:.12}}"
        ".s{animation:s 7s ease-in-out infinite}"
        "</style>",
        "<defs>",
        f'<rect id="c" x="{n(-C * 0.42)}" y="{n(-C * 0.42)}" width="{n(C * 0.84)}" height="{n(C * 0.84)}" rx="{n(C * 0.18)}"/>',
        f'<rect id="p" x="{n(-C * 0.22)}" y="{n(-C * 0.22)}" width="{n(C * 0.44)}" height="{n(C * 0.44)}" rx="1.2"/>',
        '<radialGradient id="water" cx="50%" cy="45%" r="75%">'
        '<stop offset="0" stop-color="#0c1315"/><stop offset="1" stop-color="#08090b"/></radialGradient>',
        '<radialGradient id="glow"><stop offset="0" stop-color="#5eead4" stop-opacity=".055"/>'
        '<stop offset="1" stop-color="#5eead4" stop-opacity="0"/></radialGradient>',
        '<radialGradient id="vignette" cx="50%" cy="50%" r="72%">'
        '<stop offset=".6" stop-color="#000" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".55"/>'
        "</radialGradient>",
        f'<pattern id="grid" width="{n(C)}" height="{n(C)}" patternUnits="userSpaceOnUse">'
        f'<rect x=".7" y=".7" width="{n(C - 1.4)}" height="{n(C - 1.4)}" rx="1.5" fill="#fff" fill-opacity=".022"/>'
        "</pattern>",
        f'<clipPath id="frame"><rect width="{W}" height="{H}" rx="16"/></clipPath>',
    ]

    # Fish, spread across the width, deeper ones first so the shallow ones pass over them.
    varieties = VARIETIES[:fish_count] if fish_count <= len(VARIETIES) else VARIETIES * 2
    varieties = varieties[:fish_count]
    rng.shuffle(varieties)
    slots = list(range(fish_count))
    rng.shuffle(slots)
    fish = []
    for i in range(fish_count):
        cx = W * (slots[i] + 0.5) / fish_count
        fish.append(Koi(i, rng, cx, varieties[i], depth=i / max(1, fish_count - 1)))
    fish.sort(key=lambda f: -f.depth)
    for k, f in enumerate(fish):
        out.append(f'<path id="k{k}" d="{f.path.d()}"/>')
    out.append("</defs>")

    out.append('<g clip-path="url(#frame)">')
    out.append(f'<rect width="{W}" height="{H}" fill="url(#water)"/>')
    out.append(f'<rect width="{W}" height="{H}" fill="url(#grid)"/>')

    # Background glyph field, a third of it slowly shimmering.
    out.append('<g class="b" fill="#e5e7eb">')
    for row in range(int(H // C)):
        for col in range(int(W // C)):
            if rng.random() >= 0.07:
                continue
            ch = rng.choice(BG_GLYPHS).replace("\\", "&#92;")
            a = 0.05 + 0.07 * rng.random()
            x, y = (col + 0.5) * C, (row + 0.5) * C + 2.6
            if rng.random() < 0.35:
                style = f' class="s" style="animation-delay:-{n(rng.uniform(0, 9), 1)}s;animation-duration:{n(rng.uniform(5, 11), 1)}s"'
            else:
                style = ""
            out.append(f'<text x="{n(x)}" y="{n(y)}" fill-opacity="{n(a, 3)}"{style}>{ch}</text>')
    out.append("</g>")

    # Soft light drifting through the water.
    for _ in range(3):
        x, y = rng.uniform(150, W - 150), rng.uniform(60, H - 60)
        out.append(
            f'<ellipse cx="{n(x)}" cy="{n(y)}" rx="{n(rng.uniform(200, 300))}" ry="{n(rng.uniform(90, 130))}" fill="url(#glow)">'
            f'<animateTransform attributeName="transform" type="translate" '
            f'values="0 0;{n(rng.uniform(-160, 160))} {n(rng.uniform(-40, 40))};0 0" keyTimes="0;.5;1" calcMode="spline" '
            f'keySplines=".45 0 .55 1;.45 0 .55 1" dur="{n(rng.uniform(28, 45), 1)}s" repeatCount="indefinite"/></ellipse>'
        )

    for k, f in enumerate(fish):
        out.append(f.svg(f"k{k}"))

    pads = [
        Pad(W - 64 + rng.uniform(-12, 12), 30 + rng.uniform(-6, 6), 5.2, rng.uniform(1.8, 2.6)),
        Pad(96 + rng.uniform(-12, 12), H - 40 + rng.uniform(-6, 6), 4.3, rng.uniform(-1.2, -0.4), flower=True),
        Pad(W * 0.5 + rng.uniform(-220, 220), H - 8, 2.7, rng.uniform(-2.4, -0.8)),
    ]
    for f in fish:
        out.append(feeding_svg(f, rng, pads))
    for p in pads:
        out.append(p.svg(rng))

    out.append(f'<rect width="{W}" height="{H}" fill="url(#vignette)"/>')
    out.append("</g>")
    out.append(
        f'<rect x=".5" y=".5" width="{W - 1}" height="{H - 1}" rx="15.5" fill="none" stroke="#fff" stroke-opacity=".08"/>'
    )
    out.append("</svg>")
    return "\n".join(out)


def main() -> None:
    root = Path(__file__).resolve().parent.parent
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--seed", type=int, default=7, help="which pond to draw (default 7)")
    ap.add_argument("--fish", type=int, default=7, help="how many koi (default 7)")
    ap.add_argument("-o", "--out", type=Path, default=root / "assets" / "koi-pond.svg")
    ap.add_argument("--at", type=float, help="freeze the animation at this many seconds (for previews)")
    args = ap.parse_args()
    svg = build(args.seed, args.fish, args.at)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(svg, encoding="utf-8")
    print(f"wrote {args.out} ({len(svg.encode()) / 1024:.0f} KB)")


if __name__ == "__main__":
    main()
