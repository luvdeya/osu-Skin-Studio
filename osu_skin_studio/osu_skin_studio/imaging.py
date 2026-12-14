"""Image recoloring (overlay colors / gradients) built on Qt's painter - no extra libraries."""
from __future__ import annotations

import shutil
from array import array
from dataclasses import dataclass, field
from math import cos, radians, sin
from pathlib import Path

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import (QBrush, QColor, QConicalGradient, QImage, QLinearGradient, QPainter,
                           QRadialGradient)

CM = QPainter.CompositionMode
PREMUL = QImage.Format.Format_ARGB32_Premultiplied

MODE_LABELS = [
    ("tint", "Tint — keeps the cursor's detail (recommended)"),
    ("overlay", "Solid overlay — flat color over everything"),
    ("multiply", "Multiply (darkens)"),
    ("screen", "Screen (lightens)"),
    ("softlight", "Soft light (gentle tint)"),
]
PATTERN_LABELS = [
    ("solid", "Solid color"),
    ("linear", "Linear gradient"),
    ("reflected", "Reflected gradient"),
    ("radial", "Radial gradient"),
    ("conical", "Conical / sweep"),
    ("bands", "Hard bands"),
    ("rings", "Hard rings"),
]
_BLEND = {"multiply": CM.CompositionMode_Multiply, "screen": CM.CompositionMode_Screen,
          "softlight": CM.CompositionMode_SoftLight}


@dataclass
class RecolorSpec:
    mode: str = "overlay"
    strength: float = 1.0
    pattern: str = "solid"
    colors: list = field(default_factory=lambda: [(255, 102, 170)])
    weights: list = field(default_factory=lambda: [1])
    angle: float = 45.0
    detail: float = 1.0          # tint mode: how much of the original light/dark detail is kept


def _stops(spec: RecolorSpec):
    n = max(1, min(5, len(spec.colors)))
    cols = list(spec.colors[:n])
    ws = [max(0.01, float(w)) for w in (list(spec.weights) + [1.0] * 5)[:n]]
    total = sum(ws)
    hard = spec.pattern in ("bands", "rings")
    st, cum = [], 0.0
    for c, w in zip(cols, ws):
        a, b = cum / total, (cum + w) / total
        cum += w
        if hard:
            st += [(a + 1e-4 if a > 0 else 0.0, c), (b - 1e-4 if b < 1 else 1.0, c)]
        else:
            st.append(((a + b) / 2, c))
    if not hard:
        st = [(0.0, cols[0])] + st + [(1.0, cols[-1])]
    if spec.pattern == "reflected":
        st = [(p / 2, c) for p, c in st] + [(1 - p / 2, c) for p, c in reversed(st)]
    return st


def make_brush(spec: RecolorSpec, w: int, h: int) -> QBrush:
    if spec.pattern == "solid" or len(spec.colors) == 1:
        return QBrush(QColor(*spec.colors[0]))
    cx, cy = w / 2, h / 2
    pat = spec.pattern
    if pat in ("linear", "reflected", "bands"):
        a = radians(spec.angle)
        dx, dy = cos(a), sin(a)
        half = (abs(w * dx) + abs(h * dy)) / 2 or 1
        g = QLinearGradient(cx - dx * half, cy - dy * half, cx + dx * half, cy + dy * half)
    elif pat in ("radial", "rings"):
        g = QRadialGradient(QPointF(cx, cy), (max(w, h) / 2) or 1)
    else:
        g = QConicalGradient(QPointF(cx, cy), -float(spec.angle))
    for pos, c in _stops(spec):
        g.setColorAt(min(1.0, max(0.0, pos)), QColor(*c))
    return QBrush(g)


def _tint_detail(src: QImage, spec: RecolorSpec) -> QImage:
    """Colors the image with the chosen color/gradient while keeping its light/dark detail (rings, glows, centers).
    The brightness range of the image is stretched first, so even near-white or near-black art keeps its shapes."""
    img = src.convertToFormat(QImage.Format.Format_ARGB32)          # 0xAARRGGBB, not premultiplied
    w, h = img.width(), img.height()
    layer = QImage(w, h, QImage.Format.Format_ARGB32)
    layer.fill(Qt.GlobalColor.transparent)
    lp = QPainter(layer)
    lp.fillRect(0, 0, w, h, make_brush(spec, w, h))                    # the color (or gradient) to apply
    lp.end()
    n = w * h
    px, lay = array("I"), array("I")
    px.frombytes(bytes(img.constBits())[: n * 4])
    lay.frombytes(bytes(layer.constBits())[: n * 4])
    lums, hist = [-1] * n, [0] * 256
    for i in range(n):
        v = px[i]
        a = v >> 24
        if a >= 24:
            L = (((v >> 16) & 255) * 54 + ((v >> 8) & 255) * 183 + (v & 255) * 19) >> 8
            lums[i] = L
            hist[L] += (a * a) >> 8                       # opaque pixels matter most for the brightness range
    total, acc, lo, hi = sum(hist), 0, 0, 255
    if total:
        for L in range(256):
            acc += hist[L]
            if acc >= total * 0.02:
                lo = L
                break
        acc = 0
        for L in range(255, -1, -1):
            acc += hist[L]
            if acc >= total * 0.02:
                hi = L
                break
    span = hi - lo
    d, st = max(0.0, min(1.0, spec.detail)), max(0.0, min(1.0, spec.strength))
    for i in range(n):
        v, t = px[i], lay[i]
        a = v >> 24
        if a == 0:
            continue
        L = lums[i]
        if L < 0:
            g = 1.0                                                     # faint edge pixels: plain color, no darkening
        else:
            ls = 1.0 if span < 10 else min(1.0, max(0.0, (L - lo) / span))
            # detail fades out with transparency, so soft glows stay glowing instead of turning into a dark halo
            g = 1.0 + d * (a / 255.0) ** 3 * ((0.25 + 0.75 * ls ** 1.8) - 1.0)                       # bright parts stay bright, dark parts get darker
        r, gr, b = (v >> 16) & 255, (v >> 8) & 255, v & 255
        nr = min(255, max(0, int(r + (((t >> 16) & 255) * g - r) * st)))
        ng = min(255, max(0, int(gr + (((t >> 8) & 255) * g - gr) * st)))
        nb = min(255, max(0, int(b + ((t & 255) * g - b) * st)))
        px[i] = (v & 0xFF000000) | (nr << 16) | (ng << 8) | nb
    return QImage(px.tobytes(), w, h, w * 4, QImage.Format.Format_ARGB32).copy()


def scale_image(img: QImage, factor: float) -> QImage:
    if abs(factor - 1.0) < 0.005:
        return img
    return img.scaled(max(1, round(img.width() * factor)), max(1, round(img.height() * factor)),
                      Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def recolor_image(src: QImage, spec: RecolorSpec) -> QImage:
    """Recolor an image (see MODE_LABELS), keeping its transparency."""
    if spec.mode == "tint":
        return _tint_detail(src, spec)
    src = src.convertToFormat(PREMUL)
    w, h = src.width(), src.height()
    out = src.copy()
    brush = make_brush(spec, w, h)
    p = QPainter(out)
    if spec.mode == "overlay":
        p.setCompositionMode(CM.CompositionMode_SourceAtop)   # paints only where the image is opaque
        p.setOpacity(spec.strength)
        p.fillRect(0, 0, w, h, brush)
    else:
        layer = QImage(w, h, PREMUL)
        layer.fill(Qt.GlobalColor.transparent)
        lp = QPainter(layer)
        lp.fillRect(0, 0, w, h, brush)
        lp.setCompositionMode(CM.CompositionMode_DestinationIn)
        lp.drawImage(0, 0, src)
        lp.end()
        p.setCompositionMode(_BLEND.get(spec.mode, CM.CompositionMode_Multiply))
        p.setOpacity(spec.strength)
        p.drawImage(0, 0, layer)
    p.end()
    return out


def tinted(src: QImage, rgb) -> QImage:
    """Multiply-tint (how osu! colors hit circles with combo colors)."""
    src = src.convertToFormat(PREMUL)
    out = src.copy()
    p = QPainter(out)
    p.setCompositionMode(CM.CompositionMode_Multiply)
    p.fillRect(out.rect(), QColor(*rgb))
    p.setCompositionMode(CM.CompositionMode_DestinationIn)
    p.drawImage(0, 0, src)
    p.end()
    return out


def recolor_files(files: dict, spec: RecolorSpec, dest, recolor: bool = True, scale: float = 1.0) -> dict:
    """Recolor and/or resize every PNG in a bundle into dest; other files are copied unchanged."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    out = {}
    for name, path in files.items():
        img = QImage(str(path))
        img.setDevicePixelRatio(1.0)
        if img.isNull() or not name.lower().endswith(".png"):
            shutil.copy2(path, dest / name)
        else:
            if recolor:
                img = recolor_image(img, spec)
            scale_image(img, scale).save(str(dest / name), "PNG")
        out[name] = dest / name
    return out
