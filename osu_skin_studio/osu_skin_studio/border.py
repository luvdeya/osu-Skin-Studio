"""Draws the playfield border overlay (saved into the skin as scorebar-bg.png) with QPainter."""
from __future__ import annotations

from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen


def render_border(cfg: dict) -> QImage:
    W, H = int(cfg["w"]), int(cfg["h"])
    img = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    try:
        rect = QRectF(cfg["x"], cfg["y"], cfg["rw"], cfg["rh"])
        mode = cfg.get("outside", "none")
        if mode != "none":
            clip = QPainterPath()                       # everything except the playfield rectangle
            clip.addRect(QRectF(0, 0, W, H))
            clip.addRect(rect)
            clip.setFillRule(Qt.FillRule.OddEvenFill)
            p.setClipPath(clip)
            oc = QColor(*cfg["outside_color"])
            oc.setAlphaF(float(cfg["outside_opacity"]))
            if mode == "solid":
                p.fillRect(QRectF(0, 0, W, H), oc)
            else:
                step = max(4, int(cfg.get("stripe", 10)))
                p.setPen(QPen(oc, max(1.0, step / 4)))
                for i in range(-H, W, step):
                    p.drawLine(i, 0, i + H, H)
            p.setClipping(False)
        t, style = float(cfg["thickness"]), cfg.get("style", "full")
        if style != "none" and t > 0:
            bc = QColor(*cfg["color"])
            bc.setAlphaF(float(cfg["opacity"]))
            x, y, w, h = rect.x(), rect.y(), rect.width(), rect.height()
            if style == "corners":
                L = float(cfg.get("corner", 60))
                parts = [(x - t, y - t, L + t, t), (x - t, y - t, t, L + t),
                         (x + w - L, y - t, L + t, t), (x + w, y - t, t, L + t),
                         (x - t, y + h, L + t, t), (x - t, y + h - L, t, L + t),
                         (x + w - L, y + h, L + t, t), (x + w, y + h - L, t, L + t)]
            else:
                parts = [(x - t, y - t, w + 2 * t, t), (x - t, y + h, w + 2 * t, t),
                         (x - t, y, t, h), (x + w, y, t, h)]
            for r in parts:
                p.fillRect(QRectF(*r), bc)
    finally:
        p.end()
    return img
