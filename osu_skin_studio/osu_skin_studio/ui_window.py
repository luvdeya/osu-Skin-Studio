"""Custom window chrome: painted min/max/close buttons, draggable frames, elided status text."""
from __future__ import annotations

from typing import ClassVar

from PySide6.QtCore import (
    QEasingCurve,
    QParallelAnimationGroup,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QSequentialAnimationGroup,
    Qt,
)
from PySide6.QtGui import QColor, QPainter, QPalette, QPen
from PySide6.QtWidgets import (
    QAbstractButton,
    QColorDialog,
    QComboBox,
    QDialog,
    QFrame,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSizeGrip,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)


class WinButton(QAbstractButton):
    """macOS-style traffic-light window control, painted without external icon assets."""

    _colors: ClassVar[dict[str, tuple[str, str, str]]] = {
        "close": ("#ff5f57", "#e0443e", "#642923"),
        "min": ("#febc2e", "#dea123", "#684d12"),
        "max": ("#28c840", "#1aab29", "#155b20"),
        "restore": ("#28c840", "#1aab29", "#155b20"),
    }

    def __init__(self, kind):
        super().__init__()
        self.kind = kind
        self.setFixedSize(20, 20)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover, True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.set_kind(kind)

    def set_kind(self, kind):
        self.kind = kind
        names = {"close": "Close window", "min": "Minimize window",
                 "max": "Maximize window", "restore": "Restore window"}
        self.setAccessibleName(names.get(kind, "Window control"))
        self.setToolTip(names.get(kind, "Window control"))
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            fill, border, glyph = self._colors.get(self.kind, self._colors["close"])
            cx, cy = self.width() / 2, self.height() / 2
            p.setPen(QPen(QColor(border), 0.8))
            p.setBrush(QColor(fill))
            p.drawEllipse(QPointF(cx, cy), 6.5, 6.5)
            if self.underMouse() or self.isDown():
                p.setPen(QPen(QColor(glyph), 1.15, Qt.PenStyle.SolidLine,
                              Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
                p.setBrush(Qt.BrushStyle.NoBrush)
                if self.kind == "min":
                    p.drawLine(QPointF(cx - 2.7, cy), QPointF(cx + 2.7, cy))
                elif self.kind == "max":
                    p.drawRoundedRect(QRectF(cx - 2.8, cy - 2.8, 5.6, 5.6), 0.8, 0.8)
                elif self.kind == "restore":
                    p.drawRect(QRectF(cx - 2.6, cy - 1.4, 4, 4))
                    p.drawPolyline([QPointF(cx - 0.8, cy - 3.1), QPointF(cx + 2.8, cy - 3.1),
                                    QPointF(cx + 2.8, cy + 0.5)])
                else:
                    p.drawLine(QPointF(cx - 2.3, cy - 2.3), QPointF(cx + 2.3, cy + 2.3))
                    p.drawLine(QPointF(cx - 2.3, cy + 2.3), QPointF(cx + 2.3, cy - 2.3))
        finally:
            p.end()


class DragFrame(QFrame):
    """A frame you can drag the whole window by (optionally only its top `max_y` pixels)."""

    def __init__(self, win, max_y=None, toggle=False):
        super().__init__()
        self.win, self.max_y, self.toggle = win, max_y, toggle

    def mousePressEvent(self, e):
        if (e.button() == Qt.MouseButton.LeftButton and not self.win.isMaximized()
                and (self.max_y is None or e.position().y() <= self.max_y)):
            h = self.win.windowHandle()
            if h:
                h.startSystemMove()
                e.accept()
                return
        super().mousePressEvent(e)

    def mouseDoubleClickEvent(self, e):
        if self.toggle and e.button() == Qt.MouseButton.LeftButton:
            self.win.toggle_max()
            e.accept()
            return
        super().mouseDoubleClickEvent(e)


class ElideLabel(QLabel):
    """Single-line status text that shortens itself with … instead of widening the window."""

    def __init__(self):
        super().__init__()
        self.setObjectName("Sub")
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setMinimumWidth(0)

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            c = self.palette().color(QPalette.ColorRole.WindowText)
            c.setAlpha(170)
            p.setPen(c)
            p.setFont(self.font())
            text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.width())
            p.drawText(self.rect(), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)
        finally:
            p.end()


class AppDialog(QDialog):
    """A dialog that matches the main window: rounded corners, its own draggable title bar, no Windows frame.
    Subclasses put their content in self.body."""

    def __init__(self, title="", parent=None, resizable=False):
        super().__init__(parent)
        self._open_animation = None
        self._open_overlay = None
        self._has_opened = False
        self.setObjectName("AppDialog")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        self.frame = QFrame()
        self.frame.setObjectName("DialogFrame")
        outer.addWidget(self.frame)
        fl = QVBoxLayout(self.frame)
        fl.setContentsMargins(0, 0, 0, 0)
        fl.setSpacing(0)
        self.bar = DragFrame(self)
        self.bar.setObjectName("DialogBar")
        self.bar.setFixedHeight(48)
        bl = QHBoxLayout(self.bar)
        bl.setContentsMargins(22, 0, 12, 0)
        bl.setSpacing(5)
        self.title_lbl = QLabel(title)
        self.title_lbl.setObjectName("Header")
        bl.addWidget(self.title_lbl)
        bl.addStretch()
        close = WinButton("close")
        close.clicked.connect(self.reject)
        bl.addWidget(close)
        fl.addWidget(self.bar)
        self.body = QWidget()
        fl.addWidget(self.body, 1)
        if resizable:
            grip = QSizeGrip(self.frame)
            grip.setFixedSize(18, 18)
            fl.addWidget(grip, 0, Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignBottom)

    def showEvent(self, event):
        super().showEvent(event)
        if self._has_opened or self.isMaximized():
            return
        self._has_opened = True
        end_rect = self.rect()
        start_rect = QRect(0, 0, max(1, round(end_rect.width() * 0.95)),
                           max(1, round(end_rect.height() * 0.95)))
        start_rect.moveCenter(end_rect.center())
        content_effect = QGraphicsOpacityEffect(self.body)
        content_effect.setOpacity(0.0)
        self.body.setGraphicsEffect(content_effect)
        snapshot = self.grab()
        overlay = QLabel(self)
        overlay.setPixmap(snapshot)
        overlay.setScaledContents(True)
        overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        overlay.setGeometry(start_rect)
        self._open_overlay = overlay
        self.frame.hide()
        overlay.show()
        overlay.raise_()
        pop = QPropertyAnimation(overlay, b"geometry")
        pop.setDuration(200)
        pop.setStartValue(start_rect)
        pop.setEndValue(end_rect)
        pop.setEasingCurve(QEasingCurve.Type.OutCubic)
        fade = QPropertyAnimation(content_effect, b"opacity")
        fade.setDuration(180)
        fade.setStartValue(0.0)
        fade.setEndValue(1.0)
        fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        window_fade = QPropertyAnimation(self, b"windowOpacity")
        window_fade.setDuration(200)
        window_fade.setStartValue(0.62)
        window_fade.setEndValue(1.0)
        window_fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        animation = QSequentialAnimationGroup(self)
        opening = QParallelAnimationGroup(animation)
        opening.addAnimation(pop)
        opening.addAnimation(window_fade)
        animation.addAnimation(opening)
        opening.finished.connect(lambda: self._reveal_open_frame(overlay))
        animation.addPause(30)
        animation.addAnimation(fade)
        self._open_animation = animation
        self.setWindowOpacity(0.62)
        animation.start()

    def _reveal_open_frame(self, overlay):
        overlay.hide()
        self.frame.show()
        self._open_overlay = None
        overlay.deleteLater()

    def setWindowTitle(self, title):
        super().setWindowTitle(title)
        if hasattr(self, "title_lbl"):
            self.title_lbl.setText(title)


class AppMessageBox(AppDialog):
    """A small, theme-aware message dialog that shares the app's custom window chrome."""

    def __init__(self, parent, title, text, kind="information", question=False):
        super().__init__(title, parent)
        self.setMinimumWidth(460)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(24, 18, 24, 20)
        layout.setSpacing(18)
        row = QHBoxLayout()
        row.setSpacing(14)
        marks = {"information": ("i", "#5798f2"), "warning": ("!", "#e5a83b"),
                 "critical": ("×", "#e45f67"), "question": ("?", "#5798f2")}
        mark, color = marks.get(kind, marks["information"])
        icon = QLabel(mark)
        icon.setObjectName("DialogIcon")
        icon.setAlignment(Qt.AlignmentFlag.AlignCenter)
        icon.setFixedSize(34, 34)
        icon.setStyleSheet(f"background: {color}; color: white; border-radius: 17px; font-size: 19px; font-weight: 700;")
        row.addWidget(icon, 0, Qt.AlignmentFlag.AlignTop)
        self.message = QLabel(text)
        self.message.setWordWrap(True)
        self.message.setTextFormat(Qt.TextFormat.AutoText)
        self.message.setMinimumWidth(320)
        self.message.setMaximumWidth(540)
        row.addWidget(self.message, 1)
        layout.addLayout(row)
        buttons = QHBoxLayout()
        buttons.addStretch()
        if question:
            no = QPushButton("No")
            no.clicked.connect(self.reject)
            buttons.addWidget(no)
        ok = QPushButton("Yes" if question else "OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(ok)
        layout.addLayout(buttons)
        self.resize(460, 180)
        self.adjustSize()


def show_message(parent, title, text, kind="information"):
    """Show a themed information/warning/error popup."""
    AppMessageBox(parent, title, text, kind).exec()


def ask_question(parent, title, text):
    """Show a themed Yes/No popup and return True only for Yes."""
    return AppMessageBox(parent, title, text, "question", question=True).exec() == QDialog.DialogCode.Accepted


class AppTextInputDialog(AppDialog):
    def __init__(self, parent, title, prompt, text=""):
        super().__init__(title, parent)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(24, 18, 24, 20)
        layout.setSpacing(12)
        label = QLabel(prompt)
        label.setWordWrap(True)
        layout.addWidget(label)
        self.input = QLineEdit(text)
        layout.addWidget(self.input)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(ok)
        layout.addLayout(buttons)
        self.setMinimumWidth(420)
        self.resize(460, 165)


def get_text(parent, title, prompt, text=""):
    dialog = AppTextInputDialog(parent, title, prompt, text)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    return dialog.input.text(), accepted


class AppItemInputDialog(AppDialog):
    def __init__(self, parent, title, prompt, items, index=0):
        super().__init__(title, parent)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(24, 18, 24, 20)
        layout.setSpacing(12)
        label = QLabel(prompt)
        label.setWordWrap(True)
        layout.addWidget(label)
        self.items = QComboBox()
        self.items.addItems(items)
        if self.items.count():
            self.items.setCurrentIndex(max(0, min(index, self.items.count() - 1)))
        layout.addWidget(self.items)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        ok = QPushButton("OK")
        ok.setDefault(True)
        ok.clicked.connect(self.accept)
        buttons.addWidget(ok)
        layout.addLayout(buttons)
        self.setMinimumWidth(420)
        self.resize(460, 165)


def get_item(parent, title, prompt, items, index=0):
    dialog = AppItemInputDialog(parent, title, prompt, items, index)
    accepted = dialog.exec() == QDialog.DialogCode.Accepted
    return dialog.items.currentText(), accepted


class AppColorDialog(AppDialog):
    """The built-in color chooser embedded in the app's animated, close-only dialog chrome."""

    def __init__(self, parent, initial_color, title="Pick a color"):
        super().__init__(title, parent)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(12, 8, 12, 12)
        self.picker = QColorDialog(initial_color, self.body)
        self.picker.setOption(QColorDialog.ColorDialogOption.DontUseNativeDialog, True)
        self.picker.setWindowFlags(Qt.WindowType.Widget)
        self.picker.accepted.connect(self.accept)
        self.picker.rejected.connect(self.reject)
        layout.addWidget(self.picker)
        self.resize(500, 470)


def get_color(parent, initial_color, title="Pick a color"):
    dialog = AppColorDialog(parent, initial_color, title)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        return dialog.picker.currentColor()
    return QColor()
