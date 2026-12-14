"""Playfield page (hidden elements + border) and the HUD layout editor window."""
from __future__ import annotations

import copy
import json

from border import render_border
from competitive import (
    HIDEABLE,
    HUD_TYPES,
    STAGE,
    anchor_fracs,
    comp_box,
    comp_size,
    default_border,
    default_hud_layout,
    make_anchor,
    new_component,
    set_anchor_keep,
    set_origin_keep,
    short_type,
    type_suffix,
)
from core import APP_NAME, DEFAULT_COMBOS, Library
from PySide6.QtCore import QRectF, Qt, Signal
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QMenu,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)
from ui_widgets import ColorButton, wrap_scroll
from ui_window import AppDialog, ask_question, show_message

AA = QPainter.RenderHint.Antialiasing
SMOOTH = QPainter.RenderHint.SmoothPixmapTransform
_border_cache: dict = {}


def border_image(cfg):
    key = json.dumps(cfg, sort_keys=True)
    img = _border_cache.get(key)
    if img is None:
        if len(_border_cache) > 8:
            _border_cache.clear()
        img = _border_cache[key] = render_border(cfg)
    return img


def stage_geometry(w, h, margin=10):
    k = min((w - 2 * margin) / STAGE[0], (h - 2 * margin) / STAGE[1])
    return (w - STAGE[0] * k) / 2, (h - STAGE[1] * k) / 2, k


def paint_stage(p: QPainter, ox, oy, k, cfg):
    """Dark 1366x768 screen with the border overlay (or a dashed guide when the border is off)."""
    p.save()
    clip = QPainterPath()
    clip.addRoundedRect(QRectF(ox, oy, STAGE[0] * k, STAGE[1] * k), 8, 8)
    p.setClipPath(clip)
    g = QLinearGradient(0, oy, 0, oy + STAGE[1] * k)
    g.setColorAt(0, QColor("#1b1b25"))
    g.setColorAt(1, QColor("#101017"))
    p.fillRect(QRectF(ox, oy, STAGE[0] * k, STAGE[1] * k), g)
    if cfg.get("enabled"):
        p.drawImage(QRectF(ox, oy, cfg["w"] * k, cfg["h"] * k), border_image(cfg))
    else:
        p.setPen(QPen(QColor(255, 255, 255, 40), 1, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(ox + cfg["x"] * k, oy + cfg["y"] * k, cfg["rw"] * k, cfg["rh"] * k))
    p.restore()


# --------------------------------------------------------------------------
# Border preview (Playfield page)
# --------------------------------------------------------------------------
class BorderPreview(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.setMinimumSize(420, 260)

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            p.setRenderHint(AA)
            p.setRenderHint(SMOOTH)
            pr, r = self.main.project, self.main.renderer
            ox, oy, k = stage_geometry(self.width(), self.height())
            b = pr.border
            paint_stage(p, ox, oy, k, b)
            s = (117.0 * k) / r.circle_width()
            rad = 58.0
            x0, y0, x1, y1 = b["x"] + rad, b["y"] + rad, b["x"] + b["rw"] - rad, b["y"] + b["rh"] - rad
            combos = pr.combos or DEFAULT_COMBOS
            for i, (x, y) in enumerate(((x0, y0), (x1, y0), (x0, y1), (x1, y1), ((x0 + x1) / 2, (y0 + y1) / 2))):
                r.draw_circle(p, ox + x * k, oy + y * k, s, combos[i % len(combos)], i + 1, 1.0, None)
        finally:
            p.end()


# --------------------------------------------------------------------------
# Playfield page
# --------------------------------------------------------------------------
def _row(*widgets):
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 0, 0, 0)
    for x in widgets:
        lay.addWidget(x)
    lay.addStretch()
    return w


def _spin(lo, hi, suffix=""):
    s = QSpinBox()
    s.setRange(lo, hi)
    if suffix:
        s.setSuffix(suffix)
    return s


class PlayfieldPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self._loading = False
        h = QHBoxLayout(self)
        h.setContentsMargins(18, 8, 18, 14)
        h.setSpacing(18)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        v = QVBoxLayout(inner)
        v.setContentsMargins(14, 12, 14, 14)
        v.setSpacing(12)
        t = QLabel("Playfield")
        t.setObjectName("Big")
        v.addWidget(t)

        # --- hidden elements
        box = QFrame()
        box.setObjectName("Inset")
        bv = QVBoxLayout(box)
        bv.setContentsMargins(16, 12, 16, 14)
        bv.setSpacing(4)
        hl = QLabel("Hide unwanted elements")
        hl.setObjectName("Header")
        bv.addWidget(hl)
        hint = QLabel("Competitive skins hide clutter with transparent images. Ticked items are replaced with a "
                      "transparent image when you export or save a WIP.")
        hint.setObjectName("Sub")
        hint.setWordWrap(True)
        bv.addWidget(hint)
        self.hide_boxes = {}
        for key, label, desc, files, _on in HIDEABLE:
            c = QCheckBox(label)
            c.setToolTip(", ".join(files))
            c.toggled.connect(self.edited)
            d = QLabel(desc)
            d.setObjectName("Sub")
            d.setWordWrap(True)
            d.setContentsMargins(24, 0, 0, 4)
            bv.addWidget(c)
            bv.addWidget(d)
            self.hide_boxes[key] = c
        v.addWidget(box)

        # --- playfield border
        box2 = QFrame()
        box2.setObjectName("Inset")
        b2 = QVBoxLayout(box2)
        b2.setContentsMargins(16, 12, 16, 14)
        b2.setSpacing(6)
        hl2 = QLabel("Playfield border")
        hl2.setObjectName("Header")
        b2.addWidget(hl2)
        hint2 = QLabel("Draws a full-screen overlay (saved as scorebar-bg.png, the same trick popular competitive "
                       "skins use) with a border and optional shading outside the playfield. Previewed on a "
                       "1366×768 screen; the sample circles sit at the playfield corners.")
        hint2.setObjectName("Sub")
        hint2.setWordWrap(True)
        b2.addWidget(hint2)
        self.b_enable = QCheckBox("Add a playfield border to my skin")
        self.b_style = QComboBox()
        for k_, l_ in (("full", "Full outline"), ("corners", "Corner brackets"), ("none", "No line")):
            self.b_style.addItem(l_, k_)
        self.b_thick = _spin(0, 12, " px")
        self.b_color = ColorButton((64, 64, 72))
        self.b_opacity = _spin(0, 100, " %")
        self.b_corner = _spin(10, 400, " px")
        self.b_out = QComboBox()
        for k_, l_ in (("none", "No shading"), ("solid", "Solid shade"), ("stripes", "Diagonal stripes")):
            self.b_out.addItem(l_, k_)
        self.b_oc = ColorButton((0, 0, 0))
        self.b_oo = _spin(0, 100, " %")
        self.b_stripe = _spin(4, 60, " px")
        self.b_x, self.b_y = _spin(0, 4096, " px"), _spin(0, 4096, " px")
        self.b_rw, self.b_rh = _spin(50, 4096, " px"), _spin(50, 4096, " px")
        self.b_w, self.b_h = _spin(640, 4096, " px"), _spin(360, 4096, " px")
        reset = QPushButton("Reset to standard size")
        reset.clicked.connect(self.reset_geometry)
        form = QFormLayout()
        form.setSpacing(6)
        form.addRow("Line style", self.b_style)
        form.addRow("Line thickness", self.b_thick)
        form.addRow("Line color & opacity", _row(self.b_color, self.b_opacity))
        form.addRow("Corner length", self.b_corner)
        form.addRow("Outside the playfield", self.b_out)
        form.addRow("Shade color & opacity", _row(self.b_oc, self.b_oo))
        form.addRow("Stripe spacing", self.b_stripe)
        form.addRow("Playfield position (x, y)", _row(self.b_x, self.b_y))
        form.addRow("Playfield size (w, h)", _row(self.b_rw, self.b_rh))
        form.addRow("Overlay image size", _row(self.b_w, self.b_h))
        b2.addWidget(self.b_enable)
        b2.addLayout(form)
        b2.addWidget(reset, alignment=Qt.AlignmentFlag.AlignLeft)
        v.addWidget(box2)

        ed = QPushButton("Open HUD editor…")
        ed.setObjectName("Primary")
        ed.clicked.connect(lambda _=False: main.open_hud_editor())
        v.addWidget(ed, alignment=Qt.AlignmentFlag.AlignLeft)
        v.addStretch()
        scroll.setWidget(inner)
        h.addWidget(wrap_scroll(scroll), 3)

        panel = QFrame()
        panel.setObjectName("Panel")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(14, 12, 14, 14)
        pl = QLabel("Border preview")
        pl.setObjectName("Header")
        self.preview = BorderPreview(main)
        pv.addWidget(pl)
        pv.addWidget(self.preview, 1)
        h.addWidget(panel, 3)

        for w in (self.b_enable,):
            w.toggled.connect(self.edited)
        for w in (self.b_style, self.b_out):
            w.currentIndexChanged.connect(self.edited)
        for w in (self.b_thick, self.b_opacity, self.b_corner, self.b_oo, self.b_stripe, self.b_x, self.b_y,
                  self.b_rw, self.b_rh, self.b_w, self.b_h):
            w.valueChanged.connect(self.edited)
        for w in (self.b_color, self.b_oc):
            w.changed.connect(self.edited)
        self.load()

    def load(self):
        pr = self.main.project
        b = pr.border
        self._loading = True
        for key, c in self.hide_boxes.items():
            c.setChecked(key in pr.hidden)
        self.b_enable.setChecked(bool(b["enabled"]))
        self.b_style.setCurrentIndex(max(0, self.b_style.findData(b["style"])))
        self.b_out.setCurrentIndex(max(0, self.b_out.findData(b["outside"])))
        self.b_thick.setValue(int(b["thickness"]))
        self.b_color.set_color(b["color"])
        self.b_opacity.setValue(int(round(b["opacity"] * 100)))
        self.b_corner.setValue(int(b["corner"]))
        self.b_oc.set_color(b["outside_color"])
        self.b_oo.setValue(int(round(b["outside_opacity"] * 100)))
        self.b_stripe.setValue(int(b["stripe"]))
        for k_, w in (("x", self.b_x), ("y", self.b_y), ("rw", self.b_rw), ("rh", self.b_rh), ("w", self.b_w),
                      ("h", self.b_h)):
            w.setValue(int(b[k_]))
        self._loading = False
        self.preview.update()

    def reset_geometry(self):
        d = default_border()
        self.main.project.border.update({k: d[k] for k in ("x", "y", "rw", "rh", "w", "h")})
        self.load()
        self.main.after_change(skip_details=True, skip_hud=True, skip_playfield=True)

    def edited(self, *_):
        if self._loading:
            return
        pr = self.main.project
        pr.hidden = {k for k, c in self.hide_boxes.items() if c.isChecked()}
        pr.border.update(
            enabled=self.b_enable.isChecked(), style=self.b_style.currentData(), thickness=self.b_thick.value(),
            color=list(self.b_color.color), opacity=self.b_opacity.value() / 100, corner=self.b_corner.value(),
            outside=self.b_out.currentData(), outside_color=list(self.b_oc.color),
            outside_opacity=self.b_oo.value() / 100, stripe=self.b_stripe.value(), x=self.b_x.value(),
            y=self.b_y.value(), rw=self.b_rw.value(), rh=self.b_rh.value(), w=self.b_w.value(), h=self.b_h.value())
        self.preview.update()
        self.main.after_change(skip_details=True, skip_hud=True, skip_playfield=True)


# --------------------------------------------------------------------------
# HUD layout editor (its own window)
# --------------------------------------------------------------------------
class LayoutCanvas(QWidget):
    selected = Signal(int)
    moved = Signal()

    def __init__(self, dlg):
        super().__init__()
        self.dlg = dlg
        self.sel = -1
        self.drag = None
        self.geo = (0, 0, 1)
        self.setMinimumSize(680, 400)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _rect(self, comp):
        ox, oy, k = self.geo
        left, top, w, h = comp_box(comp, self.dlg.size_of(comp))
        return QRectF(ox + left * k, oy + top * k, w * k, h * k)

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            p.setRenderHint(AA)
            p.setRenderHint(SMOOTH)
            self.geo = stage_geometry(self.width(), self.height())
            ox, oy, k = self.geo
            paint_stage(p, ox, oy, k, self.dlg.project.border)
            f = QFont()
            f.setPixelSize(11)
            p.setFont(f)
            for i, (_sec, comp) in enumerate(self.dlg.entries()):
                rect, sel = self._rect(comp), i == self.sel
                col = QColor(255, 102, 170) if sel else QColor(120, 170, 255)
                p.setBrush(QColor(col.red(), col.green(), col.blue(), 90 if sel else 45))
                p.setPen(QPen(col, 2 if sel else 1))
                p.drawRect(rect)
                self.dlg.draw_sample(p, comp, rect, k)
                p.setPen(QColor("white"))
                p.drawText(rect.adjusted(4, 2, -4, -2), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop,
                           HUD_TYPES.get(short_type(comp), (short_type(comp),))[0])
        finally:
            p.end()

    def _hit(self, pos):
        for i in reversed(range(len(self.dlg.entries()))):
            if self._rect(self.dlg.entries()[i][1]).contains(pos):
                return i
        return -1

    def mousePressEvent(self, e):
        if e.button() != Qt.MouseButton.LeftButton:
            return
        self.setFocus()
        self.sel = self._hit(e.position())
        self.selected.emit(self.sel)
        if self.sel >= 0:
            c = self.dlg.entries()[self.sel][1]
            self.drag = (e.position(), c["Position"]["x"], c["Position"]["y"])
        self.update()

    def mouseMoveEvent(self, e):
        if not self.drag or self.sel < 0:
            return
        start, x0, y0 = self.drag
        k = self.geo[2]
        c = self.dlg.entries()[self.sel][1]
        c["Position"]["x"] = self.dlg.snap(x0 + (e.position().x() - start.x()) / k)
        c["Position"]["y"] = self.dlg.snap(y0 + (e.position().y() - start.y()) / k)
        self.moved.emit()
        self.update()

    def mouseReleaseEvent(self, e):
        self.drag = None

    def keyPressEvent(self, e):
        step = 10 if e.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
        d = {Qt.Key.Key_Left: (-step, 0), Qt.Key.Key_Right: (step, 0), Qt.Key.Key_Up: (0, -step),
             Qt.Key.Key_Down: (0, step)}.get(e.key())
        if d and self.sel >= 0:
            c = self.dlg.entries()[self.sel][1]
            c["Position"]["x"] += d[0]
            c["Position"]["y"] += d[1]
            self.moved.emit()
            self.update()
        else:
            super().keyPressEvent(e)


X_OPTS = [("Left", 0.0), ("Centre", 0.5), ("Right", 1.0)]
Y_OPTS = [("Top", 0.0), ("Centre", 0.5), ("Bottom", 1.0)]


def _opts_combo(opts):
    c = QComboBox()
    for label, val in opts:
        c.addItem(label, val)
    return c


class HudEditorDialog(AppDialog):
    """Drag HUD items around a 1366×768 screen. Saved as MainHUDComponents.json (osu!lazer skin layout)."""

    def __init__(self, project, renderer, parent=None):
        super().__init__("", parent, True)
        self.project, self.renderer = project, renderer
        self.data = copy.deepcopy(project.hud_layout) if project.hud_layout else default_hud_layout()
        self._loading = False
        self.setWindowTitle("HUD editor")
        self.resize(1240, 740)
        h = QHBoxLayout(self.body)
        h.setContentsMargins(20, 8, 20, 18)
        h.setSpacing(14)
        left = QVBoxLayout()
        self.canvas = LayoutCanvas(self)
        left.addWidget(self.canvas, 1)
        hint = QLabel("Click an item and drag it, or use the arrow keys (Shift = 10 px). Boxes are approximate sizes; "
                      "the positions saved to the skin are exact. HUD layouts are used by osu!lazer.")
        hint.setObjectName("Sub")
        hint.setWordWrap(True)
        left.addWidget(hint)
        h.addLayout(left, 1)

        right = QVBoxLayout()
        right.setSpacing(8)
        hl = QLabel("HUD items")
        hl.setObjectName("Header")
        right.addWidget(hl)
        self.listw = QListWidget()
        self.listw.setMaximumHeight(220)
        right.addWidget(self.listw)
        row = QHBoxLayout()
        add = QPushButton("Add ▾")
        add.clicked.connect(lambda _=False, b=add: self.add_menu(b))
        rem = QPushButton("Remove")
        rem.clicked.connect(self.remove_selected)
        row.addWidget(add)
        row.addWidget(rem)
        right.addLayout(row)
        form = QFormLayout()
        form.setSpacing(6)
        self.px, self.py = QDoubleSpinBox(), QDoubleSpinBox()
        for s in (self.px, self.py):
            s.setRange(-3000, 3000)
            s.setDecimals(1)
            s.setSuffix(" px")
        self.scale = QDoubleSpinBox()
        self.scale.setRange(0.05, 8)
        self.scale.setSingleStep(0.05)
        self.scale.setDecimals(2)
        self.rot = QDoubleSpinBox()
        self.rot.setRange(-360, 360)
        self.rot.setSuffix(" °")
        self.ax, self.ay = _opts_combo(X_OPTS), _opts_combo(Y_OPTS)
        self.ox, self.oy = _opts_combo(X_OPTS), _opts_combo(Y_OPTS)
        form.addRow("Offset X", self.px)
        form.addRow("Offset Y", self.py)
        form.addRow("Size (scale)", self.scale)
        form.addRow("Rotation", self.rot)
        form.addRow("Anchor to screen", _row(self.ax, self.ay))
        form.addRow("Item origin", _row(self.ox, self.oy))
        right.addLayout(form)
        self.snap_chk = QCheckBox("Snap to grid")
        self.snap_n = QSpinBox()
        self.snap_n.setRange(1, 100)
        self.snap_n.setValue(5)
        self.snap_n.setSuffix(" px")
        right.addWidget(_row(self.snap_chk, self.snap_n))
        lb = QPushButton("Copy layout from a library skin…")
        lb.clicked.connect(self.load_from_skin)
        rb = QPushButton("Reset to default layout")
        rb.clicked.connect(self.reset_layout)
        right.addWidget(lb)
        right.addWidget(rb)
        right.addStretch()
        bottom = QHBoxLayout()
        bottom.addStretch()
        c = QPushButton("Cancel")
        c.clicked.connect(self.reject)
        a = QPushButton("Apply to skin")
        a.setObjectName("Primary")
        a.clicked.connect(self.accept)
        bottom.addWidget(c)
        bottom.addWidget(a)
        right.addLayout(bottom)
        side = QWidget()
        side.setFixedWidth(330)
        side.setLayout(right)
        h.addWidget(side)

        self.canvas.selected.connect(self.select)
        self.canvas.moved.connect(self.load_form)
        self.listw.currentRowChanged.connect(self.select_from_list)
        for s in (self.px, self.py, self.scale, self.rot):
            s.valueChanged.connect(self.form_edited)
        for cmb in (self.ax, self.ay):
            cmb.currentIndexChanged.connect(self.anchor_edited)
        for cmb in (self.ox, self.oy):
            cmb.currentIndexChanged.connect(self.origin_edited)
        self.refresh_list()

    # ---- model helpers
    def entries(self):
        return [(sec, c) for sec, comps in (self.data.get("DrawableInfo") or {}).items() for c in comps]

    def current(self):
        i, ents = self.canvas.sel, self.entries()
        return ents[i][1] if 0 <= i < len(ents) else None

    def size_of(self, comp):
        short, pr, r = short_type(comp), self.project, self.renderer
        base = HUD_TYPES.get(short, ("", "", 0, 0, (0, 0), 1.0, (120, 40)))[6]
        combo = ("combonumbers", "combo") if "combonumbers" in pr.slots else ("scorenumbers", "score")
        spec = {"LegacyScoreCounter": ("00000000", "scorenumbers", "score", pr.score_overlap),
                "LegacyAccuracyCounter": ("100.00%", "scorenumbers", "score", pr.score_overlap),
                "LegacyDefaultComboCounter": ("1000x", combo[0], combo[1], pr.combo_overlap)}.get(short)
        if spec and comp.get("Width") is None:
            sps = r.number_sprites(spec[1], spec[2], spec[0])
            if sps:
                base = (sum(s.w for s in sps) - spec[3] * (len(sps) - 1), max(s.h for s in sps))
        return comp_size(comp, base)

    def draw_sample(self, p, comp, rect, k):
        """Draws the skin's real digits inside number counters."""
        short, pr, r = short_type(comp), self.project, self.renderer
        combo = ("combonumbers", "combo") if "combonumbers" in pr.slots else ("scorenumbers", "score")
        spec = {"LegacyScoreCounter": ("01234567", "scorenumbers", "score", pr.score_overlap),
                "LegacyAccuracyCounter": ("100.00%", "scorenumbers", "score", pr.score_overlap),
                "LegacyDefaultComboCounter": ("123x", combo[0], combo[1], pr.combo_overlap)}.get(short)
        if spec and r.number_sprites(spec[1], spec[2], spec[0]):
            c = rect.center()
            r.draw_number(p, spec[0], spec[1], spec[2], c.x(), c.y(), comp["Scale"]["x"] * k, spec[3], "center")

    def snap(self, v):
        if self.snap_chk.isChecked():
            g = self.snap_n.value()
            return round(v / g) * g
        return round(v, 1)

    # ---- list / selection
    def refresh_list(self, select=-1):
        self.listw.blockSignals(True)
        self.listw.clear()
        for sec, comp in self.entries():
            self.listw.addItem(f"{HUD_TYPES.get(short_type(comp), (short_type(comp),))[0]}  ({sec})")
        self.listw.setCurrentRow(select)
        self.listw.blockSignals(False)
        self.canvas.sel = select
        self.load_form()
        self.canvas.update()

    def select(self, i):
        self.listw.blockSignals(True)
        self.listw.setCurrentRow(i)
        self.listw.blockSignals(False)
        self.load_form()

    def select_from_list(self, row):
        self.canvas.sel = row
        self.load_form()
        self.canvas.update()

    def load_form(self):
        c = self.current()
        self._loading = True
        for w in (self.px, self.py, self.scale, self.rot, self.ax, self.ay, self.ox, self.oy):
            w.setEnabled(c is not None)
        if c:
            self.px.setValue(c["Position"]["x"])
            self.py.setValue(c["Position"]["y"])
            self.scale.setValue(c["Scale"]["x"])
            self.rot.setValue(float(c.get("Rotation", 0.0)))
            for cx, cy, a in ((self.ax, self.ay, c["Anchor"]), (self.ox, self.oy, c["Origin"])):
                fx, fy = anchor_fracs(int(a))
                cx.setCurrentIndex(cx.findData(fx))
                cy.setCurrentIndex(cy.findData(fy))
        self._loading = False

    # ---- edits
    def form_edited(self, *_):
        c = self.current()
        if self._loading or not c:
            return
        c["Position"]["x"], c["Position"]["y"] = self.px.value(), self.py.value()
        c["Scale"]["x"] = c["Scale"]["y"] = self.scale.value()
        c["Rotation"] = self.rot.value()
        self.canvas.update()

    def anchor_edited(self, *_):
        c = self.current()
        if self._loading or not c:
            return
        set_anchor_keep(c, make_anchor(self.ax.currentData(), self.ay.currentData()), self.size_of(c))
        self.load_form()
        self.canvas.update()

    def origin_edited(self, *_):
        c = self.current()
        if self._loading or not c:
            return
        set_origin_keep(c, make_anchor(self.ox.currentData(), self.oy.currentData()), self.size_of(c))
        self.load_form()
        self.canvas.update()

    def add_menu(self, btn):
        have = {short_type(c) for _s, c in self.entries()}
        m = QMenu(self)
        for short, spec in HUD_TYPES.items():
            if short not in have:
                m.addAction(spec[0], lambda checked=False, s=short: self.add_component(s))
        if m.isEmpty():
            m.addAction("(all items are already on screen)").setEnabled(False)
        m.exec(btn.mapToGlobal(btn.rect().bottomLeft()))

    def add_component(self, short):
        info = self.data.setdefault("DrawableInfo", {})
        info.setdefault(HUD_TYPES[short][1], []).append(new_component(short, type_suffix(self.data)))
        self.refresh_list(len(self.entries()) - 1)

    def remove_selected(self):
        c = self.current()
        if not c:
            return
        for comps in self.data["DrawableInfo"].values():
            for i, x in enumerate(comps):
                if x is c:
                    del comps[i]
                    self.refresh_list(-1)
                    return

    def reset_layout(self):
        if ask_question(self, APP_NAME, "Reset the HUD to the default layout?"):
            self.data = default_hud_layout(type_suffix(self.data))
            self.refresh_list(-1)

    def load_from_skin(self):
        main = self.parent()
        sid = main.choose_skin("Copy the HUD layout from…") if main else None
        if not sid:
            return
        hud = Library.skin_hud(main.lib.skin(sid))
        if not hud:
            show_message(self, APP_NAME, "That skin doesn't include a HUD layout (MainHUDComponents.json).")
            return
        self.data = copy.deepcopy(hud)
        self.refresh_list(-1)
