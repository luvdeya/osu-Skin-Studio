"""Generate hit circle / score number images from any font (normal + @2x), using Qt's painter."""
from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter,
                           QPainterPath, QPen)

CHARS = {
    "hitnumbers": [(str(d), f"default-{d}") for d in range(10)],
    "scorenumbers": [(str(d), f"score-{d}") for d in range(10)]
                    + [(",", "score-comma"), (".", "score-dot"), ("%", "score-percent"), ("x", "score-x")],
}


@dataclass
class FontStyle:
    family: str = "Segoe UI"
    px: int = 56
    bold: bool = True
    italic: bool = False
    fill: tuple = (255, 255, 255)
    fill2: tuple | None = None        # set for a top-to-bottom gradient
    outline: tuple = (0, 0, 0)
    outline_w: float = 0.0


def render_set(kind: str, style: FontStyle, scale: float = 1.0) -> dict:
    """Returns {file stem: QImage}. Digits share one width so numbers don't jitter."""
    font = QFont(style.family)
    font.setPixelSize(max(4, int(round(style.px * scale))))
    font.setBold(style.bold)
    font.setItalic(style.italic)
    fm = QFontMetricsF(font)
    ow = style.outline_w * scale
    pad = math.ceil(ow) + 2
    chars = CHARS[kind]
    paths = {}
    for ch, stem in chars:
        path = QPainterPath()
        path.addText(0, 0, font, ch)
        paths[stem] = path
    digit_w = max(paths[stem].boundingRect().width() for ch, stem in chars if ch.isdigit())
    height = math.ceil(fm.ascent() + fm.descent()) + 2 * pad
    out = {}
    for ch, stem in chars:
        path = paths[stem]
        br = path.boundingRect()
        w = digit_w if ch.isdigit() else br.width()
        img = QImage(max(1, math.ceil(w) + 2 * pad), height, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        p = QPainter(img)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.translate(pad + (w - br.width()) / 2 - br.left(), pad + fm.ascent())
            if ow > 0:
                p.setPen(QPen(QColor(*style.outline), ow * 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                              Qt.PenJoinStyle.RoundJoin))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawPath(path)
            p.setPen(Qt.PenStyle.NoPen)
            if style.fill2:
                g = QLinearGradient(0, -fm.ascent(), 0, fm.descent())
                g.setColorAt(0, QColor(*style.fill))
                g.setColorAt(1, QColor(*style.fill2))
                p.setBrush(QBrush(g))
            else:
                p.setBrush(QColor(*style.fill))
            p.drawPath(path)
        finally:
            p.end()
        out[stem] = img
    return out


def write_set(kind: str, style: FontStyle, dest) -> dict:
    """Writes normal and @2x PNGs for every character; returns {filename: Path}."""
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    files = {}
    for scale, suffix in ((1.0, ""), (2.0, "@2x")):
        for stem, img in render_set(kind, style, scale).items():
            name = f"{stem}{suffix}.png"
            img.save(str(dest / name), "PNG")
            files[name] = dest / name
    return files
