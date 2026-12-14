"""Reusable widgets: thumbnails, slot cards, color button, volume button, audio, and the live previews."""
from __future__ import annotations

import hashlib
import math
import re
from pathlib import Path

from PySide6.QtCore import (
    QAbstractAnimation,
    QEasingCurve,
    QEvent,
    QObject,
    QPoint,
    QPointF,
    QParallelAnimationGroup,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    QUrl,
    QVariantAnimation,
    Signal,
)
from PySide6.QtGui import (
    QBrush,
    QColor,
    QFont,
    QIcon,
    QImage,
    QLinearGradient,
    QPainter,
    QPainterPath,
    QPalette,
    QPen,
    QPixmap,
    QRegion,
)
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QListView,
    QPushButton,
    QSlider,
    QStackedWidget,
    QStyle,
    QStyledItemDelegate,
    QToolButton,
    QVBoxLayout,
    QWidget,
    QComboBox,
)

try:
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
    HAVE_AUDIO = True
except Exception:       # audio backend missing: previews just stay silent
    HAVE_AUDIO = False

from audiofx import convert_ogg_to_wav, soften_wav
from core import DEFAULT_COMBOS
from imaging import tinted
from ui_window import get_color

AA = QPainter.RenderHint.Antialiasing


class _ThemePopupDelegate(QStyledItemDelegate):
    """Rounded, gently animated item treatment for the theme picker popup."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.hovered = -1
        self.amount = {}
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance)
        view.entered.connect(self._set_hovered)
        view.destroyed.connect(self._timer.stop)
        view.viewport().installEventFilter(self)
        view.setMouseTracking(True)
        view.viewport().setMouseTracking(True)

    def _set_hovered(self, index):
        self.hovered = index.row() if index.isValid() else -1
        self._timer.start()

    def eventFilter(self, watched, event):
        try:
            if watched is self.view.viewport() and event.type() == QEvent.Type.Leave:
                self.hovered = -1
                self._timer.start()
        except RuntimeError:  # the popup view can be deleted before its delegate
            return False
        return super().eventFilter(watched, event)

    def _advance(self):
        moving = False
        for row in range(self.view.model().rowCount()):
            current = self.amount.get(row, 0.0)
            target = 1.0 if row == self.hovered else 0.0
            value = current + (target - current) * 0.38
            if abs(value - target) < 0.025:
                value = target
            else:
                moving = True
            self.amount[row] = value
            self.view.update(self.view.visualRect(self.view.model().index(row, 0)))
        if not moving:
            self._timer.stop()

    def sizeHint(self, option, index):
        return QSize(max(120, option.rect.width()), 36)

    def paint(self, painter, option, index):
        painter.save()
        try:
            painter.setRenderHint(AA)
            rect = QRectF(option.rect).adjusted(5, 2, -5, -2)
            hovered = index.row() == self.hovered
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
            amount = self.amount.get(index.row(), 0.0)
            accent = option.palette.color(QPalette.ColorRole.Highlight)
            base = option.palette.color(QPalette.ColorRole.AlternateBase)
            if hovered and amount:
                fill = QColor(*(round(a + (b - a) * 0.13 * amount) for a, b in (
                    (base.red(), accent.red()), (base.green(), accent.green()),
                    (base.blue(), accent.blue()))))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(fill)
                painter.drawRoundedRect(rect, 8, 8)
            if selected or (hovered and amount > 0.03):
                edge = QColor(accent)
                edge.setAlpha(145 if selected else round(100 * amount))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.setPen(QPen(edge, 1.0))
                painter.drawRoundedRect(rect.adjusted(.5, .5, -.5, -.5), 8, 8)
            painter.setPen(option.palette.color(QPalette.ColorRole.Text))
            painter.setFont(option.font)
            painter.drawText(rect.adjusted(10, 0, -8, 0),
                             int(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft),
                             str(index.data(Qt.ItemDataRole.DisplayRole) or ""))
        finally:
            painter.restore()


class _ThemePopupListView(QListView):
    """List view that paints only the rounded popup surface, not a square backing panel."""

    def paintEvent(self, event):
        painter = QPainter(self.viewport())
        painter.setRenderHint(AA)
        rect = QRectF(self.viewport().rect()).adjusted(.5, .5, -.5, -.5)
        painter.setPen(QPen(self.palette().color(QPalette.ColorRole.Mid), 1))
        painter.setBrush(self.palette().color(QPalette.ColorRole.AlternateBase))
        painter.drawRoundedRect(rect, 12, 12)
        painter.end()
        super().paintEvent(event)


class ThemeComboBox(QComboBox):
    """Theme-only combo with a custom rounded popup and subtle open/hover animations."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("ThemePicker")
        view = _ThemePopupListView()
        view.setObjectName("ThemePickerPopup")
        view.setFrameShape(QFrame.Shape.NoFrame)
        view.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        view.setUniformItemSizes(True)
        view.setSpacing(1)
        view.setMouseTracking(True)
        self.setView(view)
        self._theme_delegate = _ThemePopupDelegate(view)
        view.setItemDelegate(self._theme_delegate)
        self._popup_fade = None
        self._popup_closing = False
        self._configure_popup_window()

    def _configure_popup_window(self):
        popup = self.view().window()
        if isinstance(popup, QFrame):
            popup.setObjectName("ThemePopupFrame")
            popup.setFrameShape(QFrame.Shape.NoFrame)
            popup.setLineWidth(0)
            popup.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, False)
            popup.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
            surface = popup.palette().color(QPalette.ColorRole.AlternateBase).name()
            popup.setStyleSheet(f"background-color: {surface}; border: none;")
        if not popup.windowFlags() & Qt.WindowType.NoDropShadowWindowHint:
            popup.setWindowFlag(Qt.WindowType.NoDropShadowWindowHint, True)

    def _animate_popup_opacity(self, start, end, duration, finished=None):
        popup = self.view().window()
        if self._popup_fade is not None:
            self._popup_fade.stop()
        self._popup_fade = QPropertyAnimation(popup, b"windowOpacity", self)
        self._popup_fade.setDuration(duration)
        self._popup_fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._popup_fade.setStartValue(start)
        self._popup_fade.setEndValue(end)
        if finished is not None:
            self._popup_fade.finished.connect(finished)
        self._popup_fade.start()

    def showPopup(self):
        if self._popup_fade is not None:
            self._popup_fade.stop()
        self._popup_closing = False
        self._configure_popup_window()
        super().showPopup()
        popup = self.view().window()
        self._configure_popup_window()
        popup.setFixedWidth(max(self.width(), 205))
        screen_rect = self.screen().availableGeometry()
        popup_height = popup.height()
        button_top = self.mapToGlobal(QPoint(0, 0))
        below_y = button_top.y() + self.height() + 4
        if below_y + popup_height > screen_rect.bottom() + 1:
            above_y = button_top.y() - popup_height - 4
            if above_y >= screen_rect.top():
                below_y = above_y
            else:
                popup.setMaximumHeight(max(80, screen_rect.bottom() + 1 - below_y))
        x = max(screen_rect.left(), min(button_top.x(), screen_rect.right() + 1 - popup.width()))
        popup.move(x, below_y)
        popup_path = QPainterPath()
        popup_path.addRoundedRect(QRectF(0, 0, popup.width(), popup.height()), 12, 12)
        popup.setMask(QRegion(popup_path.toFillPolygon().toPolygon()))
        popup.setWindowOpacity(0.72)
        self._animate_popup_opacity(0.72, 1.0, 150)

    def hidePopup(self):
        popup = self.view().window()
        if self._popup_closing or not popup.isVisible():
            super().hidePopup()
            return
        self._popup_closing = True

        def finish_close():
            self._popup_closing = False
            super(ThemeComboBox, self).hidePopup()
            popup.setWindowOpacity(1.0)

        self._animate_popup_opacity(popup.windowOpacity(), 0.0, 105, finish_close)


class ClickSlider(QSlider):
    """A slider that jumps straight to where you click (and keeps following while you drag)."""
    HANDLE = 14

    def _value_at(self, pos):
        hw = self.HANDLE
        if self.orientation() == Qt.Orientation.Horizontal:
            f = (pos.x() - hw / 2) / max(1, self.width() - hw)
        else:
            f = 1 - (pos.y() - hw / 2) / max(1, self.height() - hw)
        f = min(1.0, max(0.0, f))
        return self.minimum() + round(f * (self.maximum() - self.minimum()))

    def _apply(self, pos):
        v = self._value_at(pos)
        if v != self.value():
            self.setValue(v)
        self.sliderMoved.emit(v)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.setSliderDown(True)
            self._apply(e.position())
            e.accept()
        else:
            super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self._apply(e.position())
            e.accept()
        else:
            super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.isSliderDown():
            self.setSliderDown(False)
            e.accept()
        else:
            super().mouseReleaseEvent(e)
SMOOTH = QPainter.RenderHint.SmoothPixmapTransform


# --------------------------------------------------------------------------
# Thumbnails
# --------------------------------------------------------------------------
_checker = None
_pm_cache: dict = {}


def checker_brush() -> QBrush:
    global _checker
    if _checker is None:
        pm = QPixmap(16, 16)
        pm.fill(QColor("#2c2c35"))
        p = QPainter(pm)
        p.fillRect(0, 0, 8, 8, QColor("#383844"))
        p.fillRect(8, 8, 8, 8, QColor("#383844"))
        p.end()
        _checker = QBrush(pm)
    return _checker


def load_pm(path) -> QPixmap:
    key = str(path)
    pm = _pm_cache.get(key)
    if pm is None:
        if len(_pm_cache) > 600:
            _pm_cache.clear()
        pm = QPixmap(key)
        pm.setDevicePixelRatio(1.0)
        _pm_cache[key] = pm
    return pm


def paint_thumb(p: QPainter, rect: QRectF, pm=None, glyph=None, full_bleed=False):
    p.save()
    clip = QPainterPath()
    clip.addRoundedRect(rect, 10, 10)
    p.setClipPath(clip)
    p.fillRect(rect, checker_brush())
    p.setRenderHint(SMOOTH)
    inner = rect if full_bleed else rect.adjusted(8, 8, -8, -8)
    if pm is not None and not pm.isNull():
        sc = pm.scaled(inner.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio,
                       Qt.TransformationMode.SmoothTransformation)
        tgt = QRectF(0, 0, sc.width(), sc.height())
        tgt.moveCenter(inner.center())
        p.drawPixmap(tgt.toRect(), sc)
    elif glyph:
        f = QFont()
        f.setPixelSize(int(rect.height() * 0.42))
        p.setFont(f)
        p.setPen(QColor("#b9b9cc"))
        p.drawText(rect, Qt.AlignmentFlag.AlignCenter, glyph)
    else:   # blank slot: grey X
        p.setPen(QPen(QColor("#6e6e80"), 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        c, d = rect.center(), rect.width() * 0.16
        p.drawLine(QPointF(c.x() - d, c.y() - d), QPointF(c.x() + d, c.y() + d))
        p.drawLine(QPointF(c.x() - d, c.y() + d), QPointF(c.x() + d, c.y() - d))
    p.restore()


def make_thumb(pm=None, glyph=None, size=96) -> QPixmap:
    out = QPixmap(size, size)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.setRenderHint(AA)
    paint_thumb(p, QRectF(0, 0, size, size), pm, glyph)
    p.end()
    return out


class PreviewBox(QWidget):
    def __init__(self, size=96, parent=None, pop=False):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self.pm = None
        self.glyph = None
        self.full_bleed = False
        self.pop_enabled, self._pop = pop, 0.0
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(170)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(self._set_pop)

    def _set_pop(self, v):
        self._pop = float(v)
        self.update()

    def set_hover(self, on):
        """Smoothly grow the thumbnail a little (used when the mouse is over its card)."""
        if not self.pop_enabled:
            return
        self._anim.stop()
        self._anim.setStartValue(self._pop)
        self._anim.setEndValue(1.0 if on else 0.0)
        self._anim.start()

    def show_path(self, path):
        self.pm, self.glyph = (load_pm(path) if path else None), None
        self.full_bleed = False
        self.update()

    def show_image(self, img: QImage):
        self.pm, self.glyph = QPixmap.fromImage(img), None
        self.full_bleed = False
        self.update()

    def show_pixmap(self, pm, full_bleed=False):
        self.pm, self.glyph = pm, None
        self.full_bleed = full_bleed
        self.update()

    def show_glyph(self, g):
        self.pm, self.glyph = None, g
        self.full_bleed = False
        self.update()

    def clear(self):
        self.pm = self.glyph = None
        self.full_bleed = False
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(AA)
        rect = QRectF(self.rect())
        if self.pop_enabled:
            rect = rect.adjusted(4, 4, -4, -4)
            s = 1 + 0.07 * self._pop
            p.translate(rect.center())
            p.scale(s, s)
            p.translate(-rect.center())
        paint_thumb(p, rect, self.pm, self.glyph, full_bleed=self.full_bleed)


# --------------------------------------------------------------------------
# Slot card (blank = grey X, click to open the asset library for that slot)
# --------------------------------------------------------------------------
class SlotCard(QFrame):
    open_picker = Signal(str)
    cleared = Signal(str)
    play = Signal(str)
    stopped = Signal(str)

    def __init__(self, slot):
        super().__init__()
        self.slot = slot
        self.setObjectName("Card")
        self.setAccessibleName(f"{slot.label} slot")
        self.setAccessibleDescription("Click to choose a part from your library.")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedWidth(140)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(10, 10, 10, 8)
        lay.setSpacing(6)
        title = QLabel(slot.label)
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setWordWrap(True)
        title.setMinimumHeight(32)
        title.setStyleSheet("font-weight: 600;")
        lay.addWidget(title)
        self.box = PreviewBox(96)
        lay.addWidget(self.box, alignment=Qt.AlignmentFlag.AlignHCenter)
        self.name = QLabel("Add part")
        self.name.setObjectName("Sub")
        self.name.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lay.addWidget(self.name)
        self.action_area = QWidget()
        self.action_area.setFixedHeight(30)
        row = QHBoxLayout(self.action_area)
        row.setContentsMargins(0, 0, 0, 0)
        row.setSpacing(4)
        row.addStretch()
        if slot.kind == "sound":
            self.play_btn = QToolButton()
            self.play_btn.setObjectName("Mini")
            self.play_btn.setText("▶")
            self.play_btn.setToolTip("Play / stop preview")
            self.play_btn.clicked.connect(lambda _=False: self.play.emit(slot.key))
            row.addWidget(self.play_btn)
            sb = QToolButton()
            sb.setObjectName("Mini")
            sb.setText("■")
            sb.setToolTip("Stop")
            sb.clicked.connect(lambda _=False: self.stopped.emit(slot.key))
            row.addWidget(sb)
        self.clear_btn = QToolButton()
        self.clear_btn.setObjectName("Mini")
        self.clear_btn.setText("✕")
        self.clear_btn.setAccessibleName(f"Clear {slot.label}")
        self.clear_btn.setToolTip("Remove this part from the build")
        self.clear_btn.clicked.connect(lambda _=False: self.cleared.emit(slot.key))
        self.clear_btn.setVisible(False)
        row.addWidget(self.clear_btn)
        row.addStretch()
        lay.addWidget(self.action_area)

    def _set_hover(self, active):
        if bool(self.property("hovered")) == active:
            return
        self.setProperty("hovered", active)
        self.style().unpolish(self)
        self.style().polish(self)
        self.update()

    def enterEvent(self, e):
        self._set_hover(True)
        super().enterEvent(e)

    def leaveEvent(self, e):
        self._set_hover(False)
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self.rect().contains(e.position().toPoint()):
            self.open_picker.emit(self.slot.key)
        super().mouseReleaseEvent(e)

    def set_playing(self, on):
        if self.slot.kind == "sound":
            self.play_btn.setText("■" if on else "▶")

    def refresh(self, bundle):
        if not bundle:
            self.box.clear()
            self.name.setText("Add part")
            self.clear_btn.setVisible(False)
            self.setAccessibleDescription(f"{self.slot.label} is not set. Click to choose a part.")
            self.setToolTip(f"{self.slot.label} · click to choose a part")
            return
        if self.slot.kind == "image":
            self.box.show_path(bundle.preview_file())
        else:
            self.box.show_glyph("♪")
        fm = self.name.fontMetrics()
        self.name.setText(fm.elidedText(bundle.name, Qt.TextElideMode.ElideRight, 116))
        self.clear_btn.setVisible(True)
        self.setAccessibleDescription(f"{self.slot.label}: {bundle.name}. Click to replace this part.")
        self.setToolTip(f"{bundle.name}\n{len(bundle.files)} file(s) · {bundle.source or 'library'}")


# --------------------------------------------------------------------------
# Color button
# --------------------------------------------------------------------------
class ColorButton(QPushButton):
    changed = Signal()

    def __init__(self, color=(255, 255, 255)):
        super().__init__()
        self.color = tuple(color)
        self.setFixedSize(46, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.clicked.connect(self.pick)

    def set_color(self, c):
        self.color = tuple(c)
        self.update()

    def pick(self):
        c = get_color(self.window(), QColor(*self.color), "Pick a color")
        if c.isValid():
            self.color = (c.red(), c.green(), c.blue())
            self.update()
            self.changed.emit()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(AA)
        p.setBrush(QColor(*self.color))
        p.setPen(QPen(QColor(255, 255, 255, 90), 1))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 7, 7)


# --------------------------------------------------------------------------
# Audio + volume button (hover and scroll to change volume)
# --------------------------------------------------------------------------
class Player(QObject):
    """Sound preview player with cached WAV softening and OGG Vorbis decoding fallbacks."""
    changed = Signal()

    def __init__(self, volume=0.7, cache_dir=None):
        super().__init__()
        self.ok = HAVE_AUDIO
        self.cache_dir = Path(cache_dir) if cache_dir else None
        self.current = ""            # the file being played / last played (the original, not the softened copy)
        self.group = ""              # what the user asked for (the first file of the request)
        self.active = False
        if self.ok:
            self.out = QAudioOutput()
            self.mp = QMediaPlayer()
            self.mp.setAudioOutput(self.out)
            self.out.setVolume(volume)
            self.mp.playbackStateChanged.connect(lambda *_: self.changed.emit())
            self.mp.positionChanged.connect(lambda *_: self.changed.emit())
            self.mp.durationChanged.connect(lambda *_: self.changed.emit())
            self.mp.mediaStatusChanged.connect(self._on_status)

    def _on_status(self, status):
        if status == QMediaPlayer.MediaStatus.EndOfMedia:       # finished by itself
            self.active = False
            self.changed.emit()

    # ---- state
    @property
    def playing(self):
        return self.ok and self.mp.playbackState() == QMediaPlayer.PlaybackState.PlayingState

    @property
    def busy(self):
        return self.ok and self.active

    @property
    def position(self):
        return int(self.mp.position()) if self.ok else 0

    @property
    def duration(self):
        return int(self.mp.duration()) if self.ok else 0

    # ---- controls
    @staticmethod
    def _norm(paths):
        if isinstance(paths, (str, Path)):
            paths = [paths]
        return [str(p) for p in paths if p]

    def _soft(self, path):
        """Use a cached PCM WAV for WAV softening and for OGG Vorbis backend compatibility."""
        suffix = Path(path).suffix.casefold()
        if self.cache_dir and suffix in (".wav", ".ogg"):
            try:
                st = Path(path).stat()
                key = hashlib.sha1(f"{path}|{st.st_mtime_ns}|{st.st_size}".encode()).hexdigest()[:16]
                dst = self.cache_dir / f"{key}.wav"
                convert = convert_ogg_to_wav if suffix == ".ogg" else soften_wav
                if dst.exists() or convert(path, dst):
                    return str(dst)
            except OSError:
                pass
        return path

    def play(self, paths, group=None):
        paths = self._norm(paths)
        if not (self.ok and paths):
            return
        path = paths[0]
        self.mp.stop()
        self.current, self.group, self.active = path, group or path, True
        self.mp.setSource(QUrl.fromLocalFile(self._soft(path)))
        self.mp.play()
        self.changed.emit()

    def toggle(self, paths, group=None):
        paths = self._norm(paths)
        if paths and self.active and self.group == (group or paths[0]):
            self.stop()
        else:
            self.play(paths, group)

    def stop(self):
        if self.ok:
            self.mp.stop()
            self.active = False
            self.changed.emit()

    def seek(self, ms):
        if self.ok:
            self.mp.setPosition(int(ms))

    def set_volume(self, v):
        if self.ok:
            self.out.setVolume(v)


def _fmt_ms(ms):
    ms = max(0, int(ms))
    return f"{ms // 60000}:{(ms // 1000) % 60:02d}"


class PlayerBar(QWidget):
    """Play/pause, stop, seek bar and time for previewing a sound."""

    def __init__(self, player, get_path):
        super().__init__()
        self.player, self.get_path = player, get_path
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.btn = QToolButton()
        self.btn.setObjectName("Mini")
        self.btn.setText("▶")
        self.btn.setToolTip("Play / pause")
        self.btn.clicked.connect(self.toggle)
        stop = QToolButton()
        stop.setObjectName("Mini")
        stop.setText("■")
        stop.setToolTip("Stop")
        stop.clicked.connect(lambda _=False: self.player.stop())
        self.slider = ClickSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.sliderMoved.connect(self.player.seek)
        self.lbl = QLabel("0:00 / 0:00")
        self.lbl.setObjectName("Sub")
        for w in (self.btn, stop):
            lay.addWidget(w)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.lbl)
        self.player.changed.connect(self.sync)

    def toggle(self):
        p = self.get_path()
        if p:
            self.player.toggle(p)

    def sync(self, *_):
        p = self.get_path()
        mine = bool(p) and self.player.current == str(p)
        self.btn.setText("⏸" if (mine and self.player.playing) else "▶")
        pos, dur = (self.player.position, self.player.duration) if mine else (0, 0)
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, dur))
        self.slider.setValue(min(pos, max(0, dur)))
        self.slider.blockSignals(False)
        self.lbl.setText(f"{_fmt_ms(pos)} / {_fmt_ms(dur)}")


class SeekBar(QWidget):
    """Seek slider + time for long sounds (applause, fail). Playing is done by clicking the sound's tile."""

    def __init__(self, player, get_path):
        super().__init__()
        self.player, self.get_path = player, get_path
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.slider = ClickSlider(Qt.Orientation.Horizontal)
        self.slider.setRange(0, 0)
        self.slider.sliderMoved.connect(self.player.seek)
        self.lbl = QLabel("0:00 / 0:00")
        self.lbl.setObjectName("Sub")
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.lbl)
        self.player.changed.connect(self.sync)

    def sync(self, *_):
        p = self.get_path()
        mine = bool(p) and self.player.current == str(p)
        pos, dur = (self.player.position, self.player.duration) if mine else (0, 0)
        self.slider.blockSignals(True)
        self.slider.setRange(0, max(0, dur))
        self.slider.setValue(min(pos, max(0, dur)))
        self.slider.blockSignals(False)
        self.lbl.setText(f"{_fmt_ms(pos)} / {_fmt_ms(dur)}")


def _paint_volume_icon(p, width, height, fg, level, scale=1.0):
    cx, cy = width / 2, height / 2
    p.save()
    p.translate(cx, cy)
    p.scale(scale, scale)
    p.translate(-cx, -cy)
    p.setBrush(fg)
    poly = QPainterPath()
    poly.moveTo(cx - 12, cy - 4)
    poly.lineTo(cx - 7, cy - 4)
    poly.lineTo(cx, cy - 10)
    poly.lineTo(cx, cy + 10)
    poly.lineTo(cx - 7, cy + 4)
    poly.lineTo(cx - 12, cy + 4)
    poly.closeSubpath()
    p.drawPath(poly)
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.setPen(QPen(fg, 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    if level == 0:
        p.drawLine(QPointF(cx + 3, cy - 5), QPointF(cx + 12, cy + 5))
        p.drawLine(QPointF(cx + 3, cy + 5), QPointF(cx + 12, cy - 5))
    else:
        for i, threshold in enumerate((1, 40, 75)):
            if level >= threshold:
                radius = 5 + i * 4
                p.drawArc(QRectF(cx + 2 - radius, cy - radius, radius * 2, radius * 2), -45 * 16, 90 * 16)
    p.restore()


class VolumePopup(QFrame):
    """Unified volume control body that grows from the button's square."""
    entered = Signal()
    left = Signal()
    activated = Signal()
    wheeled = Signal(int)

    def __init__(self, parent, button):
        super().__init__(parent)
        self.setObjectName("VolumePopup")
        self.button = button
        self.setFixedWidth(34)
        self.setMinimumHeight(0)
        self.setMaximumHeight(166)
        self._border_color = self.palette().color(QPalette.ColorRole.Mid)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 39, 2, 8)
        lay.setSpacing(6)
        self.lbl = QLabel("70%")
        self.lbl.setObjectName("Sub")
        self.lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.slider = ClickSlider(Qt.Orientation.Vertical)
        self.slider.setRange(0, 100)
        lay.addWidget(self.lbl)
        lay.addWidget(self.slider, 1, alignment=Qt.AlignmentFlag.AlignHCenter)
        self._icon_pressed = False
        self.hide()

    def set_border_color(self, color):
        self._border_color = QColor(color)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(AA)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(self.palette().color(QPalette.ColorRole.Base))
        p.drawRoundedRect(rect, 8, 8)
        p.setPen(QPen(self._border_color, 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(rect, 8, 8)
        _paint_volume_icon(p, self.width(), 34, self.palette().color(QPalette.ColorRole.WindowText),
                           self.button.effective())

    def enterEvent(self, e):
        self.entered.emit()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.left.emit()
        super().leaveEvent(e)

    def mousePressEvent(self, e):
        self._icon_pressed = e.button() == Qt.MouseButton.LeftButton and e.position().y() < 34
        if self._icon_pressed:
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        activate = self._icon_pressed and e.button() == Qt.MouseButton.LeftButton and e.position().y() < 34
        self._icon_pressed = False
        if activate:
            self.activated.emit()
            e.accept()
            return
        super().mouseReleaseEvent(e)

    def wheelEvent(self, e):
        self.wheeled.emit(1 if e.angleDelta().y() > 0 else -1)
        e.accept()


class VolumeButton(QToolButton):
    changed = Signal(float)

    def __init__(self, vol=0.7):
        super().__init__()
        self.setObjectName("Volume")
        self.vol, self.muted = vol, False
        self.setFixedSize(34, 34)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._press_scale = 1.0
        self._press_anim = QVariantAnimation(self)
        self._press_anim.setDuration(115)
        self._press_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._press_anim.valueChanged.connect(self._set_press_scale)
        self._popup_open = False
        self._popup_anim = None
        self.clicked.connect(self.toggle)
        self.setAccessibleName("Volume")
        self.popup = None
        self.hide_timer = QTimer(self)             # the slider stays up a little after the mouse leaves
        self.hide_timer.setSingleShot(True)
        self.hide_timer.setInterval(350)
        self.hide_timer.timeout.connect(self._maybe_hide)

    def effective(self):
        return 0 if self.muted else int(round(self.vol * 100))

    def _set_press_scale(self, value):
        self._press_scale = float(value)
        self.update()

    def _animate_press_scale(self, target, duration):
        self._press_anim.stop()
        self._press_anim.setDuration(duration)
        self._press_anim.setStartValue(self._press_scale)
        self._press_anim.setEndValue(target)
        self._press_anim.start()

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._animate_press_scale(0.92, 75)
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e):
        super().mouseReleaseEvent(e)
        if e.button() == Qt.MouseButton.LeftButton:
            self._animate_press_scale(1.0, 135)

    def toggle(self):
        self.muted = not self.muted
        self.changed.emit(0.0 if self.muted else self.vol)
        self._sync_popup()
        self.update()

    # ---- slider popup (hover the button; scrolling still works too)
    def _ensure_popup(self):
        win = self.window()
        if self.popup is None or self.popup.parent() is not win:
            self.popup = VolumePopup(win, self)
            self.popup.entered.connect(self.hide_timer.stop)
            self.popup.left.connect(lambda: self.hide_timer.start())
            self.popup.activated.connect(self.toggle)
            self.popup.wheeled.connect(self._change_volume)
            self.popup.slider.valueChanged.connect(self._slider_changed)
        return self.popup

    def _animate_popup(self, opening):
        pop = self._ensure_popup()
        opening = bool(opening)
        if opening == self._popup_open:
            if self._popup_anim is not None and self._popup_anim.state() == QAbstractAnimation.State.Running:
                return
            if pop.isVisible() == opening:
                return
        if self._popup_anim is not None:
            self._popup_anim.stop()
            self._popup_anim.deleteLater()
        self._popup_open = opening
        if opening:
            self._sync_popup()
        pos = self.mapTo(self.window(), QPoint(0, 0))
        x = pos.x()
        y = pos.y()
        current = pop.geometry()
        if not pop.isVisible():
            current = QRect(x, y, pop.width(), self.height())
            pop.setGeometry(current)
        else:
            current.moveTopLeft(QPoint(x, y))
            pop.setGeometry(current)
        end = QRect(x, y, pop.width(), pop.maximumHeight() if opening else self.height())
        inactive_border = pop.palette().color(QPalette.ColorRole.Mid)
        if opening and not pop.isVisible():
            pop._border_color = inactive_border
        accent = self.palette().color(QPalette.ColorRole.Highlight)
        if opening:
            pop.show()
            pop.raise_()
        self._popup_anim = QParallelAnimationGroup(self)
        geometry_anim = QPropertyAnimation(pop, b"geometry", self._popup_anim)
        geometry_anim.setDuration(220)
        geometry_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        geometry_anim.setStartValue(current)
        geometry_anim.setEndValue(end)
        border_anim = QVariantAnimation(self._popup_anim)
        border_anim.setDuration(220)
        border_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        border_anim.setStartValue(pop._border_color)
        border_anim.setEndValue(accent if opening else pop.palette().color(QPalette.ColorRole.Mid))
        border_anim.valueChanged.connect(pop.set_border_color)
        self._popup_anim.addAnimation(geometry_anim)
        self._popup_anim.addAnimation(border_anim)
        self._popup_anim.finished.connect(self._popup_animation_finished)
        self._popup_anim.start()

    def _popup_animation_finished(self):
        if self.popup is None:
            return
        if not self._popup_open:
            self.popup.hide()

    def _show_popup(self):
        self._animate_popup(True)

    def _maybe_hide(self):
        if self.popup is None:
            return
        if self.popup.slider.isSliderDown() or self.popup.underMouse() or self.underMouse():
            self.hide_timer.start()                # still being used
        else:
            self._animate_popup(False)

    def _sync_popup(self):
        if self.popup is not None:
            self.popup.slider.blockSignals(True)
            self.popup.slider.setValue(self.effective())
            self.popup.slider.blockSignals(False)
            self.popup.lbl.setText(f"{self.effective()}%")

    def _slider_changed(self, v):
        self.vol, self.muted = v / 100.0, False
        self.changed.emit(self.vol)
        self.popup.lbl.setText(f"{v}%")
        self.update()

    def enterEvent(self, e):
        self.hide_timer.stop()
        self._show_popup()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.hide_timer.start()
        super().leaveEvent(e)

    def wheelEvent(self, e):
        self._change_volume(1 if e.angleDelta().y() > 0 else -1)
        e.accept()

    def _change_volume(self, direction):
        step = 0.05 * direction
        self.vol = min(1.0, max(0.0, round(self.vol + step, 2)))
        self.muted = False
        self.changed.emit(self.vol)
        self._sync_popup()
        self._show_popup()
        self.hide_timer.start()
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(AA)
        fg = self.palette().color(QPalette.ColorRole.WindowText)
        pill = QRectF(0.5, 0.5, self.width() - 1, self.height() - 1)
        p.setBrush(self.palette().color(QPalette.ColorRole.Base))
        p.setPen(QPen(self.palette().color(QPalette.ColorRole.Mid), 1))
        p.drawRoundedRect(pill, 8, 8)
        _paint_volume_icon(p, self.width(), self.height(), fg, self.effective(), self._press_scale)


# --------------------------------------------------------------------------
# Rendering the skin being built (hit circle preview + mock gameplay scene)
# --------------------------------------------------------------------------
class Sprite:
    def __init__(self, pm: QPixmap, hd: bool):
        self.pm = pm
        self.w = pm.width() / (2 if hd else 1)     # logical size: @2x images count as half
        self.h = pm.height() / (2 if hd else 1)


def _bounded_sprite_scale(sp, scale, max_width=None, max_height=None):
    """Keep unusually large sprites within their preview's intended logical-size bounds."""
    if not sp:
        return scale
    if max_width is not None and sp.w > 0:
        scale = min(scale, max_width / sp.w)
    if max_height is not None and sp.h > 0:
        scale = min(scale, max_height / sp.h)
    return scale


_CHAR_STEM = {",": "comma", ".": "dot", "%": "percent", "x": "x"}


class Renderer:
    def __init__(self, project):
        self.project = project
        self.cache: dict = {}

    def invalidate(self):
        self.cache.clear()

    def _find(self, slot, stems):
        b = self.project.slots.get(slot)
        if not b:
            return None
        for stem in stems:
            for suf, hd in (("@2x", True), ("", False)):
                for ext in (".png", ".jpg", ".jpeg"):
                    n = f"{stem}{suf}{ext}"
                    if n in b.files:
                        return Path(b.files[n]), hd
        return None

    def sprite(self, slot, stems, tint=None):
        f = self._find(slot, stems)
        if not f:
            return None
        path, hd = f
        key = (str(path), tint)
        if key not in self.cache:
            img = QImage(str(path))
            img.setDevicePixelRatio(1.0)
            if img.isNull():
                self.cache[key] = None
            else:
                if tint:
                    img = tinted(img, tint)
                self.cache[key] = Sprite(QPixmap.fromImage(img), hd)
        return self.cache[key]

    def draw(self, p, sp, cx, cy, scale, opacity=1.0, rot=0.0):
        if not sp or opacity <= 0:
            return
        p.save()
        p.setOpacity(opacity)
        p.translate(cx, cy)
        if rot:
            p.rotate(rot)
        p.scale(scale, scale)
        p.drawPixmap(QRectF(-sp.w / 2, -sp.h / 2, sp.w, sp.h), sp.pm, QRectF(sp.pm.rect()))
        p.restore()

    def ghost(self, p, cx, cy, d, alpha=1.0):
        p.save()
        p.setOpacity(alpha * 0.7)
        p.setPen(QPen(QColor(200, 200, 220, 170), 2, Qt.PenStyle.DashLine))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawEllipse(QPointF(cx, cy), d / 2, d / 2)
        p.restore()

    def number_sprites(self, slot, prefix, text):
        out = []
        for ch in text:
            sp = self.sprite(slot, [f"{prefix}-{_CHAR_STEM.get(ch, ch)}"])
            if sp is None:
                return None
            out.append(sp)
        return out

    def draw_number(self, p, text, slot, prefix, x, y, scale, overlap=0, align="center", alpha=1.0, px=24):
        """Draws a number from the skin's digit images (with overlap spacing), or plain text if they're missing."""
        text = str(text)
        sps = self.number_sprites(slot, prefix, text)
        if sps:
            total = (sum(sp.w for sp in sps) - overlap * (len(sps) - 1)) * scale
            x0 = x - total / 2 if align == "center" else (x - total if align == "right" else x)
            for sp in sps:
                self.draw(p, sp, x0 + sp.w * scale / 2, y, scale, alpha)
                x0 += (sp.w - overlap) * scale
            return
        p.save()
        p.setOpacity(alpha)
        f = QFont("Segoe UI")
        f.setBold(True)
        f.setPixelSize(max(8, int(px)))
        p.setFont(f)
        p.setPen(QColor("white"))
        box = px * (len(text) + 1)
        flag = {"center": Qt.AlignmentFlag.AlignHCenter, "right": Qt.AlignmentFlag.AlignRight,
                "left": Qt.AlignmentFlag.AlignLeft}[align]
        left = x - box / 2 if align == "center" else (x - box if align == "right" else x)
        p.drawText(QRectF(left, y - px, box, px * 2), flag | Qt.AlignmentFlag.AlignVCenter, text)
        p.restore()

    def circle_width(self):
        hc = self.sprite("hitcircle", ["hitcircle", "hitcircle-0"])
        return hc.w if hc else 128.0

    def draw_circle(self, p, cx, cy, scale, color, number, alpha=1.0, approach=None):
        hc = self.sprite("hitcircle", ["hitcircle", "hitcircle-0"], tuple(color))
        ov = self.sprite("hitcircleoverlay", ["hitcircleoverlay", "hitcircleoverlay-0"])
        base = (hc.w if hc else 128.0) * scale
        if hc:
            self.draw(p, hc, cx, cy, scale, alpha)
        else:
            self.ghost(p, cx, cy, base, alpha)
        if number is not None:
            self.draw_number(p, number, "hitnumbers", "default", cx, cy, scale, self.project.hitcircle_overlap,
                             "center", alpha, px=max(8, int(base * 0.42)))
        if ov:
            self.draw(p, ov, cx, cy, scale, alpha)
        if approach:
            ap = self.sprite("approachcircle", ["approachcircle"], tuple(color))
            if ap:
                self.draw(p, ap, cx, cy, scale * approach, alpha * 0.9)
            else:
                self.ghost(p, cx, cy, base * approach, alpha * 0.8)


def _rounded_bg(p: QPainter, w, h):
    path = QPainterPath()
    path.addRoundedRect(QRectF(0, 0, w, h), 12, 12)
    p.setClipPath(path)
    g = QLinearGradient(0, 0, 0, h)
    g.setColorAt(0, QColor("#181821"))
    g.setColorAt(1, QColor("#0e0e14"))
    p.fillRect(QRectF(0, 0, w, h), g)


def _slider_shade(rgb, factor, alpha):
    channels = [max(0, min(255, round(value * factor))) for value in rgb]
    return QColor(channels[0], channels[1], channels[2], alpha)


def _draw_slider_body(p, path, diameter, track_rgb, border_rgb):
    """Draw a locally shaded osu!stable-style body that follows the slider curve."""
    p.save()
    p.translate(0, diameter * 0.045)
    p.setPen(QPen(QColor(0, 0, 0, 75), diameter * 1.02, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)
    p.restore()

    border = QColor(*border_rgb)
    border.setAlpha(220)
    p.setPen(QPen(border, diameter * 0.94, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)
    p.setPen(QPen(QColor(*track_rgb, 245), diameter * 0.84, Qt.PenStyle.SolidLine,
                  Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.drawPath(path)

    # Nested strokes shade across the body's local width and follow every turn without seams.
    p.setRenderHint(AA)
    for width, factor, alpha in (
        (0.78, 0.48, 44), (0.60, 0.68, 28), (0.40, 0.84, 20),
        (0.20, 0.96, 16), (0.07, 1.00, 10),
    ):
        p.setPen(QPen(_slider_shade(track_rgb, factor, alpha), diameter * width,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        p.drawPath(path)


class CircleView(QWidget):
    """The complete hit circle (circle + number + overlay + approach circle), updates as slots change."""

    def __init__(self, renderer):
        super().__init__()
        self.r = renderer
        self.setFixedSize(220, 220)

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            p.setRenderHint(AA)
            p.setRenderHint(SMOOTH)
            _rounded_bg(p, self.width(), self.height())
            combos = self.r.project.combos or DEFAULT_COMBOS
            scale = 100.0 / self.r.circle_width()
            self.r.draw_circle(p, 110, 110, scale, combos[0], 1, 1.0, 1.5)
        finally:
            p.end()


def _bez(a, b, c, d, u):
    v = 1 - u
    return tuple(v ** 3 * a[i] + 3 * v * v * u * b[i] + 3 * v * u * u * c[i] + u ** 3 * d[i] for i in (0, 1))


class ScenePreview(QWidget):
    """A still frame of gameplay: circles in your combo colors, a slider, and the cursor with its trail."""
    C1, S0, S1, C3 = (0.16, 0.68), (0.36, 0.32), (0.72, 0.52), (0.85, 0.20)
    CP1, CP2 = (0.50, 0.08), (0.60, 0.88)

    def __init__(self, renderer):
        super().__init__()
        self.r = renderer
        self.setMinimumSize(380, 270)

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            p.setRenderHint(AA)
            p.setRenderHint(SMOOTH)
            self._paint(p)
        finally:
            p.end()

    def _paint(self, p):
        r, pr = self.r, self.r.project
        w, h = self.width(), self.height()
        _rounded_bg(p, w, h)
        fh = h - 24
        fw = fh * 4 / 3
        if fw > w - 24:
            fw = w - 24
            fh = fw * 3 / 4
        fx, fy = (w - fw) / 2, (h - fh) / 2

        def P(n):
            return QPointF(fx + n[0] * fw, fy + n[1] * fh)

        p.setPen(QPen(QColor(255, 255, 255, 22), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRect(QRectF(fx, fy, fw, fh))
        D = fh * 0.2
        s = D / r.circle_width()
        combos = pr.combos or DEFAULT_COMBOS

        def col(i):
            return combos[i % len(combos)]

        def on_slider(u):
            return P(_bez(self.S0, self.CP1, self.CP2, self.S1, u))

        # slider body
        path = QPainterPath(P(self.S0))
        path.cubicTo(P(self.CP1), P(self.CP2), P(self.S1))
        track = pr.slider_track or col(1)
        border = pr.slider_border or (255, 255, 255)
        _draw_slider_body(p, path, D, track, border)
        fp = r.sprite("followpoint", ["followpoint-0", "followpoint"])
        if fp:
            a, b = P(self.C1), P(self.S0)
            for i in range(1, 5):
                r.draw(p, fp, a.x() + (b.x() - a.x()) * i / 5, a.y() + (b.y() - a.y()) * i / 5, s)
        # hit objects (earlier objects on top, like the game)
        c3, s0, c1 = P(self.C3), P(self.S0), P(self.C1)
        r.draw_circle(p, c3.x(), c3.y(), s, col(2), 3, 1.0, 1.9)
        r.draw_circle(p, s0.x(), s0.y(), s, col(1), 2, 1.0, None)
        r.draw_circle(p, c1.x(), c1.y(), s, col(0), 1, 1.0, 1.5)
        ra = r.sprite("reversearrow", ["reversearrow"])
        if ra:                                             # reverse arrow on the slider end, pointing back along it
            e_pt, q0 = P(self.S1), on_slider(0.93)
            r.draw(p, ra, e_pt.x(), e_pt.y(), s, 1.0, math.degrees(math.atan2(q0.y() - e_pt.y(), q0.x() - e_pt.x())))
        tick = r.sprite("slidertick", ["sliderscorepoint"])
        if tick:
            tick_scale = _bounded_sprite_scale(tick, s, max_width=D * 0.28, max_height=D * 0.28)
            for u in (0.25, 0.75):
                tp = on_slider(u)
                r.draw(p, tick, tp.x(), tp.y(), tick_scale)
        # slider ball + follow circle partway along the slider
        bp = on_slider(0.5)
        fol = r.sprite("sliderfollow", ["sliderfollowcircle", "sliderfollowcircle-0"])
        ball = r.sprite("sliderb", ["sliderb0", "sliderb"])
        r.draw(p, fol, bp.x(), bp.y(), s, 0.9)
        if ball:
            r.draw(p, ball, bp.x(), bp.y(), s)
        else:
            r.ghost(p, bp.x(), bp.y(), D * 0.8)
        # frozen cursor + trail (the trail follows the path the cursor just travelled)
        trail = r.sprite("cursortrail", ["cursortrail"])
        if trail:
            n = 110                      # dense samples so the trail reads as a smooth line, not dots
            for k in range(n, 0, -1):
                q = on_slider(0.64 - k * 0.0025)
                r.draw(p, trail, q.x(), q.y(), s, 0.22 * (1 - k / (n + 1)))
        q = on_slider(0.64)
        cur = r.sprite("cursor", ["cursor"])
        mid = r.sprite("cursor", ["cursormiddle"])
        if cur or mid:
            r.draw(p, cur, q.x(), q.y(), s)
            r.draw(p, mid, q.x(), q.y(), s)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(255, 255, 255, 190))
            p.drawEllipse(q, 5, 5)


class HudPreview(QWidget):
    """Still preview of the HUD: health bar, score, accuracy, combo, numbered hit circles and hit results."""

    def __init__(self, renderer):
        super().__init__()
        self.r = renderer
        self.setMinimumSize(420, 320)

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            p.setRenderHint(AA)
            p.setRenderHint(SMOOTH)
            self._paint(p)
        finally:
            p.end()

    def _paint(self, p):
        r, pr = self.r, self.r.project
        w, h = self.width(), self.height()
        _rounded_bg(p, w, h)
        k = h / 420.0
        # health bar (top left)
        bg = r.sprite("healthbar", ["scorebar-bg"])
        col = r.sprite("healthbar", ["scorebar-colour", "scorebar-colour-0"])
        ref = bg or col
        if ref:
            sb = _bounded_sprite_scale(ref, 1.0, max_width=w * 0.5, max_height=h * 0.10)
            bar_width, bar_height = ref.w * sb, ref.h * sb
            if bg:
                r.draw(p, bg, 12 + bg.w * sb / 2, 12 + bg.h * sb / 2, sb)
            if col:
                p.save()
                p.setClipRect(QRectF(12, 12, bar_width * 0.7, bar_height))
                r.draw(p, col, 12 + col.w * sb / 2 + 6 * sb, 12 + ref.h * sb / 2, sb)
                p.restore()
        else:
            p.save()
            p.setPen(QPen(QColor(200, 200, 220, 120), 2, Qt.PenStyle.DashLine))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(QRectF(12, 12, w * 0.5, 16), 6, 6)
            p.restore()
        # score, accuracy (top right) and combo (bottom left)
        r.draw_number(p, "01234567", "scorenumbers", "score", w - 14, 24 + 26 * k, k, pr.score_overlap, "right", 1.0, px=26 * k + 6)
        r.draw_number(p, "98.45%", "scorenumbers", "score", w - 14, 24 + 26 * k + 40 * k + 6, k * 0.6, pr.score_overlap, "right", 1.0, px=16 * k + 4)
        cslot, cpre = ("combonumbers", "combo") if "combonumbers" in pr.slots else ("scorenumbers", "score")
        r.draw_number(p, "123x", cslot, cpre, 14, h - 30 * k - 14, k * 1.2, pr.combo_overlap, "left", 1.0, px=28 * k + 6)
        # numbered hit circles (shows the hit circle number spacing)
        s = min(h * 0.22, w * 0.2) / r.circle_width()
        combos = pr.combos or DEFAULT_COMBOS
        for i, (num, fx) in enumerate((("1", 0.24), ("12", 0.5), ("128", 0.76))):
            r.draw_circle(p, w * fx, h * 0.30, s, combos[i % len(combos)], num, 1.0, None)
        # hit results as a list: miss, 50, 100, 300
        row = h * 0.115
        for i, (stem, label) in enumerate((("hit0", "miss"), ("hit50", "50"), ("hit100", "100"), ("hit300", "300"))):
            cy = h * 0.47 + i * row + row / 2
            sp = None
            for cand in (stem + "-0", stem):               # animated skins use hit300-0; plain hit300 may be a 1x1 blank
                c = r.sprite("hitresults", [cand])
                if c and c.w > 2 and c.h > 2:
                    sp = c
                    break
            if sp:
                r.draw(p, sp, w / 2, cy, min(s, (row * 0.92) / sp.h, (w * 0.5) / sp.w))
            else:
                p.setPen(QColor(200, 200, 220, 110))
                p.drawText(QRectF(0, cy - row / 2, w, row), Qt.AlignmentFlag.AlignCenter, label)


def followpoint_sprites(files: dict) -> list:
    """Frames of a follow point animation, in order (followpoint-0, -1, ...; @2x preferred)."""
    frames = {}
    for name, path in files.items():
        m = re.fullmatch(r"followpoint(?:-(\d+))?(@2x)?\.(?:png|jpg|jpeg)", name.lower())
        if not m:
            continue
        idx = int(m.group(1)) if m.group(1) is not None else -1
        hd = bool(m.group(2))
        cur = frames.get(idx)
        if cur is None or (hd and not cur[1]):
            frames[idx] = (path, hd)
    keys = sorted(frames)
    if any(k >= 0 for k in keys):
        keys = [k for k in keys if k >= 0]
    out = []
    for k in keys:
        pm = load_pm(frames[k][0])
        if not pm.isNull():
            out.append(Sprite(pm, frames[k][1]))
    return out


def _best_frame(frames) -> int:
    """Choose the frame with the most visible artwork for still previews."""
    def visibility(frame):
        image = frame.pm.toImage()
        area = frame.w * frame.h
        if not image.hasAlphaChannel():
            return area
        samples = 16
        alpha = sum(image.pixelColor(
            min(image.width() - 1, int((x + 0.5) * image.width() / samples)),
            min(image.height() - 1, int((y + 0.5) * image.height() / samples)),
        ).alpha() for y in range(samples) for x in range(samples))
        return area * alpha / (samples * samples * 255)

    return max(range(len(frames)), key=lambda i: (visibility(frames[i]), frames[i].w * frames[i].h, -i))


def followpoint_pixmap(renderer, files: dict, frame_idx=None, size=(232, 118), frac=0.22, repeat=True,
                       fill_square=False, show_circles=True) -> QPixmap:
    """Render a follow-point sample, or a static frame-only preview when circles are disabled.

    ``fill_square`` places a subdued full-bleed crop behind the fitted frame for the compact Build tile.
    ``frame_idx`` may select a specific animation frame; ``None`` chooses the most visible one."""
    pm = QPixmap(size[0], size[1])
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    try:
        p.setRenderHint(AA)
        p.setRenderHint(SMOOTH)
        _rounded_bg(p, size[0], size[1])
        frames = followpoint_sprites(files)
        if show_circles:
            combos = renderer.project.combos or DEFAULT_COMBOS
            D = size[1] * 0.26
            s = D / renderer.circle_width()
            cy = size[1] / 2
            x1, x2 = size[0] * 0.11, size[0] * 0.89
            gx0, gx1 = x1 + D / 2, x2 - D / 2             # the space between the two circles
            G = gx1 - gx0
        fr = None
        if frames:
            idx = frame_idx if frame_idx is not None else _best_frame(frames)
            fr = frames[idx % len(frames)]
            if fill_square:
                cover = max(size[0] / max(fr.w, 1), size[1] / max(fr.h, 1))
                renderer.draw(p, fr, size[0] / 2, size[1] / 2, cover, 0.32)
        if show_circles:
            renderer.draw_circle(p, x1, cy, s, combos[0], 1, 1.0, None)
            renderer.draw_circle(p, x2, cy, s, combos[1 % len(combos)], 2, 1.0, None)
        if fr is not None and not show_circles:
            fit = min(size[0] / max(fr.w, 1), size[1] / max(fr.h, 1))
            renderer.draw(p, fr, size[0] / 2, size[1] / 2, fit, 1.0)
        elif fr is not None and not fill_square:
            k = max(s, size[0] * frac / max(fr.w, fr.h, 1))
            k = min(k, size[1] * 0.8 / max(fr.h, 1))
            cw = fr.w * k
            p.save()
            p.setClipRect(QRectF(gx0, 0, G, size[1]))     # nothing is ever drawn inside the circles
            if not repeat:
                scale = min(G / max(fr.w, 1), size[1] * 0.8 / max(fr.h, 1))
                renderer.draw(p, fr, (gx0 + gx1) / 2, cy, scale)
            elif cw >= G * 0.9:                           # long follow point: stretch it across the whole gap
                renderer.draw(p, fr, (gx0 + gx1) / 2, cy, G / max(fr.w, 1))
            else:                                          # short one: repeat it, touching both circles
                n = max(2, int(G // (cw * 1.5)))
                for i in range(n):
                    renderer.draw(p, fr, gx0 + cw / 2 + i * (G - cw) / (n - 1), cy, k)
            p.restore()
        elif fr is None and show_circles:
            p.setPen(QPen(QColor(200, 200, 220, 120), 2, Qt.PenStyle.DashLine))
            p.drawLine(QPointF(gx0 + 4, cy), QPointF(gx1 - 4, cy))
    finally:
        p.end()
    return pm


class CardGrid(QWidget):
    """A grid of fixed-width cards that re-wraps to however wide the window is (no sideways scrolling)."""

    def __init__(self, card_w=140, spacing=12):
        super().__init__()
        self.cards, self.card_w, self.spacing, self.cols = [], card_w, spacing, 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(spacing)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.setMinimumWidth(card_w)

    def add_card(self, card):
        self.cards.append(card)
        self._relayout(force=True)

    def resizeEvent(self, e):
        self._relayout()
        super().resizeEvent(e)

    def _relayout(self, force=False):
        cols = max(1, (self.width() + self.spacing) // (self.card_w + self.spacing))
        if not force and cols == self.cols:
            return
        self.cols = cols
        for c in self.cards:
            self.grid.removeWidget(c)
        for i, c in enumerate(self.cards):
            self.grid.addWidget(c, i // cols, i % cols)


class PopDelegate(QStyledItemDelegate):
    """Draw icon-grid cards with a smooth whole-card hover lift and a clean selected look."""

    def __init__(self, view):
        super().__init__(view)
        self.view = view
        self.t, self.target, self.hover = {}, {}, -1       # row -> current / target pop (0..1)
        self.icon_pop = True
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._step)
        view.setMouseTracking(True)
        view.viewport().setMouseTracking(True)
        view.viewport().installEventFilter(self)

    def eventFilter(self, obj, ev):
        try:
            viewport = self.view.viewport()
            if obj is viewport:
                if ev.type() == QEvent.Type.MouseMove:
                    idx = self.view.indexAt(ev.position().toPoint())
                    self._set_hover(idx.row() if idx.isValid() else -1)
                elif ev.type() == QEvent.Type.Leave:
                    self._set_hover(-1)
        except RuntimeError:  # the owning list can be destroyed before Qt tears down its delegate
            self.timer.stop()
        return False

    def _set_hover(self, row):
        if row == self.hover:
            return
        if self.hover >= 0:
            self.target[self.hover] = 0.0
        self.hover = row
        if row >= 0:
            self.target[row] = 1.0
        self.timer.start()

    def _step(self):
        moving = False
        for row, tgt in list(self.target.items()):
            cur = self.t.get(row, 0.0)
            nxt = tgt if abs(tgt - cur) < 0.015 else cur + (tgt - cur) * 0.32
            self.t[row] = nxt
            if nxt != tgt:
                moving = True
            elif tgt == 0.0:
                self.t.pop(row, None)
                self.target.pop(row, None)
        try:
            self.view.viewport().update()
        except RuntimeError:  # the owning list has already been deleted
            self.timer.stop()
            return
        if not moving:
            self.timer.stop()

    def sizeHint(self, option, index):
        s = self.view.iconSize()
        return QSize(s.width() + 26, s.height() + 66)

    def paint(self, p, option, index):
        p.save()
        try:
            p.setRenderHint(AA)
            p.setRenderHint(SMOOTH)
            pal = option.palette
            rect = QRectF(option.rect).adjusted(5, 5, -5, -5)
            t = self.t.get(index.row(), 0.0)
            hovered = self.hover == index.row()
            selected = bool(option.state & QStyle.StateFlag.State_Selected)
            accent = pal.color(QPalette.ColorRole.Highlight)
            base = pal.color(QPalette.ColorRole.AlternateBase)
            if hovered or t:
                ratio = 0.20 * t
                bg = QColor(*(round(a + (b - a) * ratio) for a, b in (
                    (base.red(), accent.red()), (base.green(), accent.green()), (base.blue(), accent.blue()))))
                p.save()
                p.translate(rect.center())
                p.scale(1 + 0.018 * t, 1 + 0.018 * t)
                p.translate(-rect.center().x(), -rect.center().y() - 1.5 * t)
                if t > 0:
                    shadow = QColor(accent)
                    shadow.setAlpha(round(28 * t))
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(shadow)
                    p.drawRoundedRect(rect.translated(0, 2), 14, 14)
            else:
                bg = base
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(bg)
            p.drawRoundedRect(rect, 14, 14)
            if hovered or selected:
                edge = QColor(accent)
                edge.setAlpha(255 if selected else round(210 * t))
                p.setPen(QPen(edge, 1.6 if selected else 1.25))
                selected_fill = QColor(accent)
                selected_fill.setAlpha(46 if selected else 0)
                p.setBrush(selected_fill if selected else Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(rect, 14, 14)
            isz = self.view.iconSize()
            ic = index.data(Qt.ItemDataRole.DecorationRole)
            if isinstance(ic, QIcon):
                pm = ic.pixmap(isz)
                p.save()
                p.translate(rect.center().x(), rect.top() + 10 + isz.height() / 2)
                s = 1 + (0.035 if self.icon_pop else 0.0) * t
                p.scale(s, s)
                if not self.icon_pop:
                    item = self.view.item(index.row())
                    static_icon = item.data(Qt.ItemDataRole.UserRole + 1)
                    if isinstance(static_icon, QPixmap) and not static_icon.isNull():
                        pm = static_icon
                p.drawPixmap(QRectF(-isz.width() / 2, -isz.height() / 2, isz.width(), isz.height()), pm,
                             QRectF(pm.rect()))
                p.restore()
            f = p.font()
            f.setPixelSize(12)
            p.setFont(f)
            p.setPen(pal.color(QPalette.ColorRole.WindowText))
            ty = rect.top() + 10 + isz.height() + 8
            tr = QRectF(rect.left() + 6, ty, rect.width() - 12, max(10.0, rect.bottom() - ty - 4))
            p.setClipRect(tr)
            p.drawText(tr, int(Qt.AlignmentFlag.AlignHCenter.value) | int(Qt.AlignmentFlag.AlignTop.value)
                       | int(Qt.TextFlag.TextWordWrap.value), str(index.data(Qt.ItemDataRole.DisplayRole) or ""))
            if hovered or t:
                p.restore()
        finally:
            p.restore()


class _Veil(QWidget):
    """A see-through color layer whose opacity is animated; it sits on top of a page while it fades in."""

    def __init__(self, parent):
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.alpha = 0
        self.hide()

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            c = QColor(self.palette().color(QPalette.ColorRole.Window))
            c.setAlpha(max(0, min(255, self.alpha)))
            p.fillRect(self.rect(), c)
        finally:
            p.end()


class FadeStack(QStackedWidget):
    """Stacked pages with a soft fade-in on switch. It only paints a fading veil over the new page (no graphics
    effects, which glitch on see-through windows)."""

    def __init__(self):
        super().__init__()
        self.veil = _Veil(self)
        self._anim = QVariantAnimation(self)
        self._anim.setDuration(190)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.setStartValue(230)
        self._anim.setEndValue(0)
        self._anim.valueChanged.connect(self._set_alpha)
        self._anim.finished.connect(self.veil.hide)

    def _set_alpha(self, v):
        self.veil.alpha = int(v)
        self.veil.update()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.veil.setGeometry(self.rect())

    def fade_to(self, index):
        if index == self.currentIndex():
            return
        self.setCurrentIndex(index)
        self.veil.setGeometry(self.rect())
        self.veil.alpha = 230
        self.veil.show()
        self.veil.raise_()
        self._anim.stop()
        self._anim.start()


def wrap_scroll(scroll):
    """Hide scrollbars while keeping the page surface visually continuous."""
    scroll.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    return scroll
