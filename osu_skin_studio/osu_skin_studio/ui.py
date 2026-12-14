"""Dialogs, pages and the main window for osu! Skin Studio."""
from __future__ import annotations

import copy
import math
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

from core import (
    APP_NAME,
    CURSOR_KEYS,
    DEFAULT_COMBOS,
    SLOT_BY_KEY,
    default_stable_skins_dir,
    SLOTS,
    SOUND_KEYS,
    VERSION,
    Bundle,
    Library,
    Project,
    Settings,
    apply_fields,
    fields_from_ini,
    files_hash,
    find_skin_folders,
    find_skin_root,
    groups_for,
    list_wips,
    make_custom_bundle,
    parse_ini,
    parse_rgb,
    patch_ini,
    read_text,
    safe_extract_zip,
    safe_name,
    untitled_name,
)
from imaging import (
    MODE_LABELS,
    PATTERN_LABELS,
    RecolorSpec,
    recolor_files,
    recolor_image,
    tinted,
)
from logo import make_logo
from numbergen import CHARS, FontStyle, render_set, write_set
from PySide6.QtCore import (
    QEasingCurve,
    QElapsedTimer,
    QEvent,
    QObject,
    QPauseAnimation,
    QPointF,
    QPropertyAnimation,
    QRect,
    QRectF,
    QRunnable,
    QSequentialAnimationGroup,
    QSize,
    Qt,
    QThreadPool,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import (
    QColor,
    QDesktopServices,
    QFont,
    QFontDatabase,
    QIcon,
    QImage,
    QLinearGradient,
    QImageReader,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPalette,
    QRegion,
)
from PySide6.QtWidgets import (
    QApplication,
    QAbstractItemView,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QPlainTextEdit,
    QPushButton,
    QProgressBar,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QStyle,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)
from themes import (
    THEME_NAMES,
    apply_app_font,
    apply_palette,
    build_qss,
    register_bundled_fonts,
    resolve,
)
from ui_playfield import HudEditorDialog, PlayfieldPage
from ui_widgets import (
    CardGrid,
    CircleView,
    ClickSlider,
    ColorButton,
    FadeStack,
    HudPreview,
    Player,
    PopDelegate,
    PreviewBox,
    Renderer,
    ScenePreview,
    SeekBar,
    SlotCard,
    VolumeButton,
    ThemeComboBox,
    _rounded_bg,
    checker_brush,
    followpoint_pixmap,
    load_pm,
    make_thumb,
    wrap_scroll,
)
from ui_window import (
    AppDialog,
    DragFrame,
    ElideLabel,
    WinButton,
    ask_question,
    get_item,
    get_text,
    show_message,
)

UR = Qt.ItemDataRole.UserRole
THUMB_ROLE = int(UR) + 1


def combo_icon(colors, w=64, h=18) -> QIcon:
    pm = QPixmap(w, h)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    cols = colors or [(90, 90, 105)]
    seg = w / len(cols)
    for i, c in enumerate(cols):
        p.fillRect(int(i * seg), 0, int(seg) + 1, h, QColor(*c))
    p.end()
    return QIcon(pm)


def icon_list(multi_select=False) -> QListWidget:
    lw = QListWidget()
    lw.setViewMode(QListView.ViewMode.IconMode)
    lw.setIconSize(QSize(96, 96))
    lw.setGridSize(QSize(140, 164))
    lw.setResizeMode(QListView.ResizeMode.Adjust)
    lw.setMovement(QListView.Movement.Static)
    lw.setWordWrap(True)
    lw.setSpacing(4)
    lw.setItemDelegate(PopDelegate(lw))
    return lw


class SkinSelectionDelegate(PopDelegate):
    """Keep selected skin tiles visibly accented and mark them with a check badge."""

    def paint(self, painter, option, index):
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        super().paint(painter, option, index)
        if not selected:
            return
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        rect = QRectF(option.rect).adjusted(5, 5, -5, -5)
        accent = option.palette.color(QPalette.ColorRole.Highlight)
        shade = accent.darker(155)
        shade.setAlpha(76)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(shade)
        painter.drawRoundedRect(rect, 14, 14)
        center = QPointF(rect.right() - 15, rect.top() + 15)
        painter.setBrush(accent)
        painter.drawEllipse(center, 9, 9)
        painter.setPen(QPen(QColor("white"), 1.8, Qt.PenStyle.SolidLine,
                            Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
        painter.drawLine(QPointF(center.x() - 4, center.y()), QPointF(center.x() - 1, center.y() + 3))
        painter.drawLine(QPointF(center.x() - 1, center.y() + 3), QPointF(center.x() + 4, center.y() - 3))
        painter.restore()


class SkinImportDialog(AppDialog):
    def __init__(self, skins, parent=None):
        super().__init__("Choose skins to import", parent, True)
        self.resize(820, 610)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(22, 12, 22, 18)
        layout.setSpacing(10)
        row = QHBoxLayout()
        hint = QLabel(f"Found {len(skins)} skin(s). Select one or more to add to your library.")
        hint.setObjectName("Sub")
        row.addWidget(hint, 1)
        self.select_all = QPushButton("Select all")
        self.select_all.clicked.connect(self.toggle_all)
        row.addWidget(self.select_all)
        layout.addLayout(row)
        self.list = QListWidget()
        self.list.setViewMode(QListView.ViewMode.IconMode)
        self.list.setIconSize(QSize(144, 96))
        self.list.setGridSize(QSize(180, 170))
        self.list.setResizeMode(QListView.ResizeMode.Adjust)
        self.list.setMovement(QListView.Movement.Static)
        self.list.setWordWrap(True)
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.MultiSelection)
        self.list.setSpacing(4)
        self.list.setItemDelegate(SkinSelectionDelegate(self.list))
        self.list.setEnabled(False)
        self._skins = skins
        self._populate_index = 0
        self.select_all.setEnabled(False)
        QTimer.singleShot(0, self._populate_batch)
        layout.addWidget(self.list, 1)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.import_button = QPushButton("Import selected (0)")
        self.import_button.setObjectName("Primary")
        self.import_button.setEnabled(False)
        self.import_button.clicked.connect(self.accept)
        buttons.addWidget(self.import_button)
        layout.addLayout(buttons)
        self.list.itemSelectionChanged.connect(self.update_selection)
        self.all_selected = False

    def _populate_batch(self):
        end = min(len(self._skins), self._populate_index + 32)
        for skin in self._skins[self._populate_index:end]:
            item = QListWidgetItem(QIcon(QPixmap.fromImage(skin["preview"])), skin["name"])
            item.setToolTip(f"{skin['name']} · by {skin['author'] or 'unknown'}")
            item.setData(UR, skin)
            self.list.addItem(item)
        self._populate_index = end
        if end < len(self._skins):
            QTimer.singleShot(0, self._populate_batch)
            return
        self.list.setEnabled(True)
        self.select_all.setEnabled(True)

    def toggle_all(self):
        if not self.select_all.isEnabled():
            return
        self.all_selected = not self.all_selected
        self.list.selectAll() if self.all_selected else self.list.clearSelection()
        self.select_all.setText("Deselect all" if self.all_selected else "Select all")

    def update_selection(self):
        count = len(self.list.selectedItems())
        self.import_button.setText(f"Import selected ({count})")
        self.import_button.setEnabled(count > 0)
        self.all_selected = count == self.list.count() and count > 0
        self.select_all.setText("Deselect all" if self.all_selected else "Select all")

    def selected_skins(self):
        return [item.data(UR) for item in self.list.selectedItems()]


class CursorPreviewPill(QPushButton):
    """Clickable preview row that lets the user choose one cursor or trail image."""

    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("CursorPreviewPill")
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(98)
        self.path = ""
        row = QHBoxLayout(self)
        row.setContentsMargins(12, 10, 14, 10)
        row.setSpacing(12)
        self.preview = QLabel("＋")
        self.preview.setObjectName("CursorPreviewImage")
        self.preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.preview.setFixedSize(64, 64)
        self.preview.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        row.addWidget(self.preview)
        text = QVBoxLayout()
        text.setSpacing(4)
        self.title = QLabel(title)
        self.title.setObjectName("Header")
        self.file_name = QLabel("Choose an image…")
        self.file_name.setObjectName("Sub")
        self.file_name.setWordWrap(False)
        for label in (self.title, self.file_name):
            label.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        text.addWidget(self.title)
        text.addWidget(self.file_name)
        text.addStretch()
        row.addLayout(text, 1)

    def set_path(self, path):
        self.path = path or ""
        self.file_name.setText(Path(self.path).name if self.path else "Choose an image…")
        self.file_name.setToolTip(self.path)
        self.preview.setPixmap(QPixmap())
        self.preview.setText("＋")
        if self.path:
            reader = QImageReader(self.path)
            reader.setAutoTransform(True)
            size = reader.size()
            if size.isValid():
                scale = min(64 / size.width(), 64 / size.height())
                reader.setScaledSize(QSize(max(1, round(size.width() * scale)),
                                           max(1, round(size.height() * scale))))
            image = reader.read()
            if not image.isNull():
                self.preview.setText("")
                self.preview.setPixmap(QPixmap.fromImage(image).scaled(
                    self.preview.size(), Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation))


class CursorImportDialog(AppDialog):
    def __init__(self, parent=None):
        super().__init__("Import cursor files", parent)
        self.resize(520, 270)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(22, 14, 22, 18)
        layout.setSpacing(9)
        hint = QLabel("Choose a cursor image. A matching cursor trail is optional.")
        hint.setObjectName("Sub")
        layout.addWidget(hint)
        row = QHBoxLayout()
        row.setSpacing(10)
        self.cursor_pill = CursorPreviewPill("Cursor", self)
        self.trail_pill = CursorPreviewPill("Cursor trail", self)
        self.cursor_pill.clicked.connect(lambda: self.choose_file("cursor"))
        self.trail_pill.clicked.connect(lambda: self.choose_file("trail"))
        row.addWidget(self.cursor_pill, 1)
        row.addWidget(self.trail_pill, 1)
        layout.addLayout(row)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        buttons.addWidget(cancel)
        self.add_button = QPushButton("Continue")
        self.add_button.setObjectName("Primary")
        self.add_button.setEnabled(False)
        self.add_button.clicked.connect(self.accept)
        buttons.addWidget(self.add_button)
        layout.addLayout(buttons)

    def choose_file(self, kind):
        pill = self.cursor_pill if kind == "cursor" else self.trail_pill
        start = str(Path(pill.path).parent) if pill.path else ""
        title = "Choose cursor image" if kind == "cursor" else "Choose cursor trail image"
        path, _ = QFileDialog.getOpenFileName(
            self, title, start, "Images (*.png *.jpg *.jpeg)")
        if path:
            pill.set_path(path)
            self.add_button.setEnabled(bool(self.cursor_pill.path))

    def selected_paths(self):
        return self.cursor_pill.path, self.trail_pill.path


class SkinTaskActivity(AppDialog):
    """Indeterminate progress feedback while skin files are scanned or copied in a worker."""

    def __init__(self, title, message, parent=None):
        super().__init__(title, parent)
        self.setFixedWidth(470)
        layout = QVBoxLayout(self.body)
        layout.setContentsMargins(24, 20, 24, 22)
        layout.setSpacing(14)
        self.message = QLabel(message)
        self.message.setObjectName("Sub")
        self.message.setWordWrap(True)
        layout.addWidget(self.message)
        self.progress = QProgressBar()
        self.progress.setObjectName("SkinTaskProgress")
        self.progress.setRange(0, 0)
        self.progress.setTextVisible(False)
        self.progress.setFixedHeight(8)
        layout.addWidget(self.progress)

    def reject(self):
        # This operation is intentionally not cancellable; closing the dialog would imply otherwise.
        return


class _TutorialScrim(QWidget):
    """Dim the workspace while leaving the focused control visible and clickable."""

    def __init__(self, root):
        super().__init__(root)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.cutout = QRect()

    def set_cutout(self, rect):
        self.cutout = QRect(rect)
        hole = QRegion(self.cutout) if self.cutout.isValid() else QRegion()
        self.setMask(QRegion(self.rect()).subtracted(hole))
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 174))
        painter.end()


class _TutorialSpotlight(QWidget):
    def __init__(self, root, main):
        super().__init__(root)
        self.main = main
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = self.main.app.palette().color(QPalette.ColorRole.Highlight)
        color.setAlpha(235)
        painter.setPen(QPen(color, 2.0))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRoundedRect(QRectF(self.rect()).adjusted(1, 1, -1, -1), 9, 9)
        painter.end()


class GuidedTutorial(QObject):
    """A replayable first-run tour that spotlights and navigates real app controls."""

    STEPS = (
        ("Welcome to osu! Skin Studio",
         "This offline app helps you browse skins, mix their parts, preview changes, and export your own skin. "
         "Your projects and library stay on this computer.", None, None),
        ("Build your skin",
         "The Build page is your workspace. Each tile opens a visual picker for that part, and the live previews "
         "on the right show how your choices look together.", 0, lambda m: m.cards.get("hitcircle")),
        ("Bring in a skin",
         "Import an .osk file, a folder, or your osu! stable skins. Imported skins become available in the Library "
         "and as sources for your project.", 0, lambda m: m.build_import_button),
        ("Browse your Library",
         "The Library keeps imported skins and standalone cursors together. Search, switch between Skins and Cursors, "
         "preview a selection, then use the parts you want.", 4, lambda m: m.library_page.mode_buttons["skins"]),
        ("Import and reuse",
         "Use this menu to add more skins, or choose Cursors to add a cursor and optional trail. Select a library "
         "entry to preview it and see its available parts.", 4, lambda m: m.library_page.import_btn),
        ("Tune the HUD",
         "Adjust hit-number spacing, score and combo presentation, health bar settings, and other HUD elements here.",
         1, lambda m: m.nav.button(1)),
        ("Shape the Playfield",
         "Control which playfield elements show up, customize the border overlay, and open the HUD editor for "
         "positioning gameplay elements.", 2, lambda m: m.nav.button(2)),
        ("Edit skin.ini",
         "Set the skin name, author, combo colors, and slider colors with quick fields—or edit the raw skin.ini "
         "directly.", 3, lambda m: m.nav.button(3)),
        ("Settings and preferences",
         "Choose a bundled app font and manage your local storage settings here. The theme menu stays in the top bar, "
         "and this page has a button to replay the guided tour.", 5, lambda m: m.settings_page.tour_button),
        ("Save your work in progress",
         "Use Save in the top bar to keep a WIP project and continue it later. Open brings saved projects back.",
         None, lambda m: m.btn_save),
        ("Export your skin",
         "When your skin is ready, export it as an .osk file to use in osu!.", None, lambda m: m.btn_export),
        ("You're ready to explore",
         "Try any highlighted control as we go. You can replay this tour at any time from Settings.",
         None, None),
    )

    def __init__(self, main):
        super().__init__(main)
        self.main = main
        self.index = 0
        self._target = None
        self._watched_layout = []
        self._refresh_queued = False
        self.scrim = _TutorialScrim(main.root)
        self.spotlight = _TutorialSpotlight(main.root, main)
        self.card = QFrame(main.root)
        self.card.setObjectName("SettingsCard")
        self.card.setFixedWidth(390)
        layout = QVBoxLayout(self.card)
        layout.setContentsMargins(20, 17, 20, 18)
        layout.setSpacing(12)
        header = QHBoxLayout()
        self.title = QLabel()
        self.title.setObjectName("Header")
        header.addWidget(self.title, 1)
        self.counter = QLabel()
        self.counter.setObjectName("Badge")
        header.addWidget(self.counter)
        layout.addLayout(header)
        self.description = QLabel()
        self.description.setWordWrap(True)
        layout.addWidget(self.description)
        hint = QLabel("The highlighted controls stay clickable. Choose Next when you're ready.")
        hint.setObjectName("Sub")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        buttons = QHBoxLayout()
        self.skip = QPushButton("Skip tour")
        self.skip.clicked.connect(self.finish)
        buttons.addWidget(self.skip)
        buttons.addStretch()
        self.back = QPushButton("Back")
        self.back.clicked.connect(lambda: self.show_step(self.index - 1))
        buttons.addWidget(self.back)
        self.next = QPushButton("Next")
        self.next.setObjectName("Primary")
        self.next.clicked.connect(lambda: self.show_step(self.index + 1))
        buttons.addWidget(self.next)
        layout.addLayout(buttons)
        self.scrim.setGeometry(main.root.rect())
        self.scrim.show()
        self.spotlight.hide()
        self.card.show()
        self.show_step(0)

    def show_step(self, index):
        if index >= len(self.STEPS):
            self.finish()
            return
        self.index = max(0, index)
        title, text, page, target_getter = self.STEPS[self.index]
        if page is not None:
            self.main._navigate(page)
        self.title.setText(title)
        self.description.setText(text)
        self.counter.setText(f"{self.index + 1} / {len(self.STEPS)}")
        self.back.setEnabled(self.index > 0)
        self.next.setText("Finish" if self.index == len(self.STEPS) - 1 else "Next")
        self.card.adjustSize()
        self._place_step(self.index, target_getter)

    def refresh_layout(self):
        if self.main._tutorial_tour is not self:
            return
        self._place_step(self.index, self.STEPS[self.index][3])

    def _queue_refresh(self):
        if self._refresh_queued:
            return
        self._refresh_queued = True
        QTimer.singleShot(0, self._run_queued_refresh)

    def _run_queued_refresh(self):
        self._refresh_queued = False
        if self.main._tutorial_tour is self:
            self.refresh_layout()

    def eventFilter(self, watched, event):
        if watched in self._watched_layout and event.type() in (
            QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show, QEvent.Type.Hide,
            QEvent.Type.LayoutRequest,
        ):
            self._queue_refresh()
        return super().eventFilter(watched, event)

    def _watch_target_layout(self, target):
        for widget in self._watched_layout:
            widget.removeEventFilter(self)
        self._watched_layout.clear()
        widget = target
        while widget is not None:
            widget.installEventFilter(self)
            self._watched_layout.append(widget)
            if widget is self.main.root:
                break
            widget = widget.parentWidget()

    def _place_step(self, index, target_getter):
        if self.index != index or self.main._tutorial_tour is not self:
            return
        root = self.main.root
        self.scrim.setGeometry(root.rect())
        target = target_getter(self.main) if target_getter else None
        if target is not self._target:
            self._target = target
            self._watch_target_layout(target)
        if target is not None and target.isVisible():
            target_rect = QRect(target.mapTo(root, target.rect().topLeft()), target.size())
            target_rect = target_rect.intersected(root.rect())
        else:
            target_rect = QRect()
        self.scrim.set_cutout(target_rect)
        if target_rect.isValid():
            self.spotlight.setGeometry(target_rect)
            self.spotlight.show()
        else:
            self.spotlight.hide()
        self.card.adjustSize()
        card_width, card_height = self.card.width(), self.card.height()
        if target_rect.isValid():
            x = root.width() - card_width - 20 if target_rect.center().x() < root.width() / 2 else 20
            y = root.height() - card_height - 18 if target_rect.center().y() < root.height() / 2 else 16
        else:
            x = (root.width() - card_width) // 2
            y = (root.height() - card_height) // 2
        x = max(12, min(x, root.width() - card_width - 12))
        y = max(12, min(y, root.height() - card_height - 12))
        self.card.move(x, y)
        self.scrim.raise_()
        if self.spotlight.isVisible():
            self.spotlight.raise_()
        self.card.raise_()

    def finish(self):
        self.main.settings.set("tutorial_seen", True)
        self.main._tutorial_tour = None
        self._watch_target_layout(None)
        for widget in (self.scrim, self.spotlight, self.card):
            widget.hide()
            widget.deleteLater()
        self.deleteLater()


class _SkinTaskSignals(QObject):
    progress = Signal(str)
    finished = Signal(object)


class _SkinTaskWorker(QRunnable):
    def __init__(self, work):
        super().__init__()
        self.work = work
        self.signals = _SkinTaskSignals()

    def run(self):
        try:
            result = self.work(self.signals.progress.emit)
        except Exception as ex:  # noqa: BLE001 - report unexpected worker errors to the GUI
            result = {"fatal": str(ex)}
        self.signals.finished.emit(result)


class _ThumbSignals(QObject):
    finished = Signal(object, object, object)


class _ThumbWorker(QRunnable):
    def __init__(self, key, spec, size):
        super().__init__()
        self.key, self.spec, self.size = key, spec, size
        self.signals = _ThumbSignals()

    def run(self):
        try:
            image, error = _render_library_thumbnail(self.spec, self.size), ""
        except Exception as ex:  # noqa: BLE001 - a worker failure must not escape the Qt thread pool
            image, error = QImage(), str(ex)
        self.signals.finished.emit(self.key, image, error)


def _read_thumb_sprite(slots, slot, stems):
    files = slots.get(slot, {})
    for stem in stems:
        for suffix, hd in (("@2x", True), ("", False)):
            for ext in (".png", ".jpg", ".jpeg"):
                path = files.get(f"{stem}{suffix}{ext}".casefold())
                if not path:
                    continue
                reader = QImageReader(path)
                reader.setAutoTransform(True)
                source_size = reader.size()
                factor = 1.0
                if source_size.isValid():
                    max_edge = max(source_size.width(), source_size.height())
                    if max_edge > 512:
                        factor = 512 / max_edge
                        reader.setScaledSize(QSize(max(1, round(source_size.width() * factor)),
                                                   max(1, round(source_size.height() * factor))))
                image = reader.read()
                if image.isNull():
                    continue
                if not source_size.isValid():
                    source_size = image.size()
                density = 2 if hd else 1
                logical_width = source_size.width() * factor / density
                logical_height = source_size.height() * factor / density
                image.setDevicePixelRatio(1.0)
                return image, logical_width, logical_height
    return None


def _bounded_thumb_scale(sprite, scale, max_edge):
    if not sprite:
        return scale
    edge = max(sprite[1], sprite[2])
    return min(scale, max_edge / edge) if edge > 0 else scale


def _draw_thumb_sprite(painter, sprite, x, y, scale, opacity=1.0):
    if not sprite or opacity <= 0:
        return
    image, width, height = sprite
    painter.save()
    painter.setOpacity(opacity)
    painter.translate(x, y)
    painter.scale(scale, scale)
    painter.drawImage(QRectF(-width / 2, -height / 2, width, height), image, QRectF(image.rect()))
    painter.restore()


def _render_library_thumbnail(spec, size):
    width, height = size
    image = QImage(width, height, QImage.Format.Format_ARGB32_Premultiplied)
    image.fill(Qt.GlobalColor.transparent)
    painter = QPainter(image)
    try:
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        _rounded_bg(painter, width, height)
        slots = spec["slots"]
        trail = _read_thumb_sprite(slots, "cursortrail", ("cursortrail",))
        cursor = _read_thumb_sprite(slots, "cursor", ("cursor",))
        middle = _read_thumb_sprite(slots, "cursor", ("cursormiddle",))
        cursor_only = spec["cursor_only"]
        if cursor_only:
            reference = cursor or middle
            scale = (height * 0.5) / max(reference[1], reference[2], 1) if reference else 1.0
            cx, cy = width * 0.62, height * 0.5
        else:
            hitcircle = _read_thumb_sprite(slots, "hitcircle", ("hitcircle", "hitcircle-0"))
            scale = (height * 0.56) / (hitcircle[1] if hitcircle else 128.0)
            cx, cy = width * 0.34, height * 0.5
            color = spec["combos"][0]
            colored_circle = ((tinted(hitcircle[0], color), hitcircle[1], hitcircle[2])
                              if hitcircle else None)
            if colored_circle:
                _draw_thumb_sprite(painter, colored_circle, cx, cy, scale)
            else:
                painter.setPen(QPen(QColor(200, 200, 220, 170), 2, Qt.PenStyle.DashLine))
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawEllipse(QPointF(cx, cy), 64 * scale, 64 * scale)

            number = _read_thumb_sprite(slots, "hitnumbers", ("default-1",))
            base = (hitcircle[1] if hitcircle else 128.0) * scale
            if number:
                _draw_thumb_sprite(painter, number, cx, cy,
                                   _bounded_thumb_scale(number, scale, base * 0.75))
            else:
                px = max(8, int(base * 0.42))
                font = QFont("Segoe UI")
                font.setBold(True)
                font.setPixelSize(px)
                painter.setFont(font)
                painter.setPen(QColor("white"))
                painter.drawText(QRectF(cx - px, cy - px, px * 2, px * 2),
                                 Qt.AlignmentFlag.AlignCenter, "1")
            overlay = _read_thumb_sprite(slots, "hitcircleoverlay", ("hitcircleoverlay", "hitcircleoverlay-0"))
            _draw_thumb_sprite(painter, overlay, cx, cy,
                               _bounded_thumb_scale(overlay, scale, base * 1.15))
            cursor_limit = base * 0.65
            trail_limit = base * 0.45
            cx, cy = width * 0.74, height * 0.56

        if cursor_only:
            cursor_limit = height * 0.5
            trail_limit = height * 0.3
        if trail:
            trail_scale = _bounded_thumb_scale(trail, scale, trail_limit)
            for k in range(16, 0, -1):
                _draw_thumb_sprite(painter, trail, cx - k * width * 0.013, cy + k * height * 0.007,
                                   trail_scale, 0.28 * (1 - k / 17))
        if cursor or middle:
            cursor_scale = _bounded_thumb_scale(cursor, scale, cursor_limit)
            middle_scale = _bounded_thumb_scale(middle, scale, cursor_limit)
            _draw_thumb_sprite(painter, cursor, cx, cy, cursor_scale)
            _draw_thumb_sprite(painter, middle, cx, cy, middle_scale)
        else:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QColor(255, 255, 255, 190))
            painter.drawEllipse(QPointF(cx, cy), 4, 4)
    finally:
        painter.end()
    return image


# --------------------------------------------------------------------------
# Picker: visual library for one slot
# --------------------------------------------------------------------------
class PickerDialog(AppDialog):
    def __init__(self, lib: Library, slot, player: Player, parent=None):
        super().__init__("", parent, True)
        self.lib, self.slot, self.player = lib, slot, player
        self.result_bundle = None
        self.partner_bundle = None
        self.setWindowTitle(f"Choose: {slot.label}")
        self.resize(760, 540)
        v = QVBoxLayout(self.body)
        v.setContentsMargins(22, 8, 22, 20)
        v.setSpacing(10)
        h = QLabel(f"{slot.label} library")
        h.setObjectName("Header")
        v.addWidget(h)
        hint = QLabel("Parts found in the skins you imported. Double-click one to use it, right-click to delete it, "
                      "or import your own files.")
        hint.setObjectName("Sub")
        hint.setWordWrap(True)
        v.addWidget(hint)
        self.list = icon_list()
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.itemDoubleClicked.connect(lambda _i: self.choose())
        self.list.customContextMenuRequested.connect(self.context_menu)
        self.renderer = getattr(parent, "renderer", None)
        self._seqs, self._playing_id = {}, None
        self._populate_generation = 0
        if slot.key == "followpoint":
            self.resize(900, 552)
        if slot.key == "followpoint" and self.renderer:
            self.list.itemDelegate().icon_pop = False  # keep the still frame fixed; the tile itself still pops on hover
            self.list.setIconSize(QSize(232, 118))
            self.list.setGridSize(QSize(254, 184))
        v.addWidget(self.list, 1)
        self.empty = QLabel("Nothing here yet — import a skin on the Skin Library tab, or import files below.")
        self.empty.setObjectName("Sub")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.empty)
        if slot.kind == "sound":
            hint.setText("Click a tile to play it and click it again to stop. Double-click a tile (or press “Use "
                         "selected”) to use it, right-click to delete it, or import your own files.")
            self.list.itemClicked.connect(self._toggle_sound)
            player.changed.connect(self._sync_icons)
            self._icon_idle, self._icon_play = QIcon(make_thumb(glyph="♪")), QIcon(make_thumb(glyph="■"))
            if slot.key in ("applause", "fail"):                # only the long sounds get a seek bar
                v.addWidget(SeekBar(player, self.selected_preview))
        row = QHBoxLayout()
        b = QPushButton("Import files…")
        b.clicked.connect(self.import_files)
        row.addWidget(b)
        self.chk = QCheckBox("Also use its matching trail")
        self.chk.setChecked(True)
        self.chk.setVisible(slot.key == "cursor")
        row.addWidget(self.chk)
        row.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(self.reject)
        ok = QPushButton("Use selected")
        ok.setObjectName("Primary")
        ok.clicked.connect(self.choose)
        row.addWidget(cancel)
        row.addWidget(ok)
        v.addLayout(row)
        self.populate()

    def populate(self, select_id=None):
        self._populate_generation += 1
        generation = self._populate_generation
        self._populate_rows = self.lib.assets(self.slot.key)
        self._populate_index = 0
        self._populate_select_id = select_id
        self._seqs, self._playing_id = {}, None
        self.list.clear()
        if not self._populate_rows:
            self.empty.setText("Nothing here yet — import a skin on the Skin Library tab, or import files below.")
            self.empty.show()
            return
        self.empty.setText("Loading previews…")
        self.empty.show()
        QTimer.singleShot(16, lambda: self._populate_batch(generation))

    def _populate_batch(self, generation):
        if generation != self._populate_generation or not self.isVisible():
            return
        end = min(self._populate_index + 3, len(self._populate_rows))
        for r in self._populate_rows[self._populate_index:end]:
            b = self.lib.bundle(r["id"])
            if not b:
                continue
            pf = b.preview_file()
            if self.slot.kind == "sound":
                seq = [str(x) for x in b.preview_sequence()]       # hitsound sets: normal, clap, finish, whistle
                if seq:
                    self._seqs[r["id"]] = seq
            if self.slot.key == "followpoint" and self.renderer:
                th = followpoint_pixmap(self.renderer, b.files, None, size=(232, 118), repeat=False,
                                         show_circles=False)
            elif self.slot.kind == "image" and pf:
                th = make_thumb(load_pm(pf))
            else:
                th = make_thumb(glyph="♪")
            it = QListWidgetItem(QIcon(th), b.name)
            it.setData(UR, r["id"])
            it.setToolTip(f"{b.name}\n{len(b.files)} file(s) · {b.source or 'library'}")
            self.list.addItem(it)
            self.empty.hide()
            if r["id"] == self._populate_select_id:
                self.list.setCurrentItem(it)
        self._populate_index = end
        if self.slot.kind == "sound":
            self._sync_icons(force=True)
        if end < len(self._populate_rows):
            QTimer.singleShot(8, lambda: self._populate_batch(generation))
        elif not self.list.count():
            self.empty.setText("Nothing here yet — import a skin on the Skin Library tab, or import files below.")
            self.empty.show()

    def _toggle_sound(self, it):
        seq = self._seqs.get(it.data(UR))
        if seq:
            self.player.toggle(seq, seq[0])               # click to play, click again to stop

    def _sync_icons(self, force=False):
        cur = None
        if self.player.busy:
            cur = next((aid for aid, s in self._seqs.items() if s[0] == self.player.group), None)
        if cur == self._playing_id and not force:
            return
        for i in range(self.list.count()):
            it = self.list.item(i)
            if it.data(UR) in (cur, self._playing_id):
                it.setIcon(self._icon_play if it.data(UR) == cur else self._icon_idle)
        self._playing_id = cur

    def selected_preview(self):
        it = self.list.currentItem()
        b = self.lib.bundle(it.data(UR)) if it else None
        return b.preview_file() if b else None

    def done(self, r):
        self.player.stop()
        super().done(r)

    def import_files(self):
        exts = "*.png *.jpg *.jpeg" if self.slot.kind == "image" else "*.wav *.mp3 *.ogg"
        paths, _ = QFileDialog.getOpenFileNames(self, f"Import {self.slot.label} files", "",
                                                f"{self.slot.kind.title()} files ({exts})")
        if not paths:
            return
        b = make_custom_bundle(self.slot.key, paths, self.lib.tmp_dir)
        if not b:
            show_message(self, APP_NAME, "None of the selected files fit this slot. Multi-file parts need "
                         "skin-style names such as normal-hitnormal.wav, default-1.png, score-0.png or ranking-panel.png.",
                         "warning")
            return
        if self.slot.key in CURSOR_KEYS:      # cursor database prompt happens after it is applied
            self.result_bundle = b
            self.accept()
            return
        aid = self.lib.add_bundle(self.slot.key, b.name, b.files, "Custom")
        self.populate(aid)

    def context_menu(self, pos):
        it = self.list.itemAt(pos)
        if not it:
            return
        m = QMenu(self)
        act = m.addAction("Delete from library")
        if (m.exec(self.list.mapToGlobal(pos)) == act
                and ask_question(self, APP_NAME, f"Delete “{it.text()}” from your library?")):
            self.lib.delete_asset(it.data(UR))
            self.populate()

    def choose(self):
        it = self.list.currentItem()
        if not it:
            return
        aid = it.data(UR)
        self.result_bundle = self.lib.bundle(aid)
        if self.slot.key == "cursor" and self.chk.isChecked():
            self.partner_bundle = self.lib.partner_bundle(aid)
        self.accept()


# --------------------------------------------------------------------------
# Recolor dialog (overlay / gradients for cursor + trail)
# --------------------------------------------------------------------------
DEFAULT_PICKS = [(255, 102, 170), (102, 204, 255), (255, 214, 102), (140, 255, 170), (190, 140, 255)]


def _canvas(img: QImage, factor: float, size: int = 150) -> QImage:
    """The image at `factor` size, centered on a fixed canvas so size changes are visible in the preview."""
    out = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
    out.fill(Qt.GlobalColor.transparent)
    sc = img.scaled(max(1, round(img.width() * factor)), max(1, round(img.height() * factor)),
                    Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
    p = QPainter(out)
    p.drawImage(QRectF((size - sc.width()) / 2, (size - sc.height()) / 2, sc.width(), sc.height()), sc)
    p.end()
    return out


class RecolorDialog(AppDialog):
    """Recolor and resize the cursor and its trail, with a live preview."""

    def __init__(self, project: Project, parent=None):
        super().__init__("", parent, False)
        self.setWindowTitle("Cursor: recolor & resize")
        self.setMinimumWidth(620)
        self.imgs = {}
        for key in CURSOR_KEYS:
            b, img = project.slots.get(key), None
            pf = b.preview_file() if b else None
            if pf:
                im = QImage(str(pf))
                im.setDevicePixelRatio(1.0)
                if not im.isNull():
                    img = im.scaled(112, 112, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            self.imgs[key] = img
        v = QVBoxLayout(self.body)
        v.setContentsMargins(24, 8, 24, 20)
        v.setSpacing(12)
        prev = QHBoxLayout()
        prev.setSpacing(28)
        self.boxes, self.sizes = {}, {}
        for key, label in (("cursor", "Cursor"), ("cursortrail", "Trail")):
            col = QVBoxLayout()
            col.setSpacing(8)
            lab = QLabel(label)
            lab.setObjectName("Header")
            lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
            box = PreviewBox(150)
            have = self.imgs[key] is not None
            chk = QCheckBox("Recolor")
            chk.setChecked(have)
            chk.setEnabled(have)
            chk.toggled.connect(self.update_preview)
            sz = ClickSlider(Qt.Orientation.Horizontal)
            sz.setRange(20, 300)
            sz.setValue(100)
            sz.setEnabled(have)
            sz.valueChanged.connect(self.update_preview)
            szl = QLabel("100%")
            szl.setMinimumWidth(40)
            srow = QHBoxLayout()
            srow.addWidget(QLabel("Size"))
            srow.addWidget(sz, 1)
            srow.addWidget(szl)
            col.addWidget(lab)
            col.addWidget(box, alignment=Qt.AlignmentFlag.AlignHCenter)
            col.addWidget(chk, alignment=Qt.AlignmentFlag.AlignHCenter)
            col.addLayout(srow)
            self.boxes[key] = (box, chk)
            self.sizes[key] = (sz, szl)
            prev.addLayout(col, 1)
        v.addLayout(prev)

        form = QFormLayout()
        form.setSpacing(10)
        self.mode = QComboBox()
        for k, label in MODE_LABELS:
            self.mode.addItem(label, k)
        self.strength = ClickSlider(Qt.Orientation.Horizontal)
        self.strength.setRange(0, 100)
        self.strength.setValue(100)
        self.strength_lbl = QLabel("100%")
        srow = QHBoxLayout()
        srow.addWidget(self.strength, 1)
        srow.addWidget(self.strength_lbl)
        self.detail = ClickSlider(Qt.Orientation.Horizontal)
        self.detail.setRange(0, 100)
        self.detail.setValue(100)
        self.detail_lbl = QLabel("100%")
        drow = QHBoxLayout()
        drow.addWidget(self.detail, 1)
        drow.addWidget(self.detail_lbl)
        self.detail_w = QWidget()
        self.detail_w.setLayout(drow)
        self.pattern = QComboBox()
        for k, label in PATTERN_LABELS:
            self.pattern.addItem(label, k)
        self.count = QSpinBox()
        self.count.setRange(1, 5)
        self.count.setValue(2)
        self.angle = ClickSlider(Qt.Orientation.Horizontal)
        self.angle.setRange(0, 359)
        self.angle.setValue(45)
        self.angle_lbl = QLabel("45°")
        arow = QHBoxLayout()
        arow.addWidget(self.angle, 1)
        arow.addWidget(self.angle_lbl)
        form.addRow("Blend", self.mode)
        form.addRow("Strength", srow)
        self.detail_label = QLabel("Detail kept")
        form.addRow(self.detail_label, self.detail_w)
        form.addRow("Pattern", self.pattern)
        form.addRow("Number of colors", self.count)
        v.addLayout(form)

        self.rows, self.cbtn, self.wspin = [], [], []
        for i in range(5):
            w = QWidget()
            r = QHBoxLayout(w)
            r.setContentsMargins(0, 0, 0, 0)
            btn = ColorButton(DEFAULT_PICKS[i])
            sp = QSpinBox()
            sp.setRange(1, 100)
            sp.setValue(50)
            sp.setSuffix(" share")
            r.addWidget(QLabel(f"Color {i + 1}"))
            r.addWidget(btn)
            r.addWidget(sp)
            r.addStretch()
            btn.changed.connect(self.update_preview)
            sp.valueChanged.connect(self.update_preview)
            v.addWidget(w)
            self.rows.append(w)
            self.cbtn.append(btn)
            self.wspin.append(sp)
        arow_w = QWidget()
        al = QHBoxLayout(arow_w)
        al.setContentsMargins(0, 0, 0, 0)
        al.addWidget(QLabel("Angle"))
        al.addLayout(arow, 1)
        self.angle_row = arow_w
        v.addWidget(arow_w)
        note = QLabel("Tint colors the cursor but keeps its light and dark detail (rings, glows, centers), and works on "
                      "white or black cursors too. Solid overlay paints one flat color over everything. Size scales the "
                      "image, so 100% leaves it unchanged.")
        note.setObjectName("Sub")
        note.setWordWrap(True)
        v.addWidget(note)
        btns = QHBoxLayout()
        btns.addStretch()
        c = QPushButton("Cancel")
        c.clicked.connect(self.reject)
        a_ = QPushButton("Apply to skin")
        a_.setObjectName("Primary")
        a_.clicked.connect(self.accept)
        btns.addWidget(c)
        btns.addWidget(a_)
        v.addLayout(btns)

        for sig in (self.mode.currentIndexChanged, self.pattern.currentIndexChanged, self.strength.valueChanged,
                    self.detail.valueChanged, self.count.valueChanged, self.angle.valueChanged):
            sig.connect(self.update_preview)
        self.update_preview()

    def spec(self) -> RecolorSpec:
        n = 1 if self.pattern.currentData() == "solid" else self.count.value()
        return RecolorSpec(mode=self.mode.currentData(), strength=self.strength.value() / 100,
                           pattern=self.pattern.currentData(), colors=[b.color for b in self.cbtn[:n]],
                           weights=[s.value() for s in self.wspin[:n]], angle=float(self.angle.value()),
                           detail=self.detail.value() / 100)

    def flags(self) -> dict:
        """{element: (recolor it?, size factor)}"""
        return {k: (self.boxes[k][1].isChecked(), self.sizes[k][0].value() / 100.0) for k in CURSOR_KEYS}

    def update_preview(self, *_):
        pat = self.pattern.currentData()
        n = 1 if pat == "solid" else self.count.value()
        self.count.setEnabled(pat != "solid")
        for i, row in enumerate(self.rows):
            row.setVisible(i < n)
            self.wspin[i].setVisible(n > 1)
        self.angle_row.setVisible(pat in ("linear", "reflected", "bands", "conical"))
        tint = self.mode.currentData() == "tint"
        self.detail_w.setVisible(tint)
        self.detail_label.setVisible(tint)
        self.strength_lbl.setText(f"{self.strength.value()}%")
        self.detail_lbl.setText(f"{self.detail.value()}%")
        self.angle_lbl.setText(f"{self.angle.value()}°")
        spec = self.spec()
        for key, (box, chk) in self.boxes.items():
            sz, szl = self.sizes[key]
            szl.setText(f"{sz.value()}%")
            img = self.imgs[key]
            if img is None:
                box.clear()
            else:
                box.show_image(_canvas(recolor_image(img, spec) if chk.isChecked() else img, sz.value() / 100.0))


class NumberStrip(QWidget):
    """Shows a generated number set on a checkerboard."""

    def __init__(self):
        super().__init__()
        self.imgs = []
        self.setFixedHeight(110)

    def set_images(self, imgs):
        self.imgs = imgs
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        try:
            p.setRenderHint(QPainter.RenderHint.Antialiasing)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            clip = QPainterPath()
            clip.addRoundedRect(QRectF(self.rect()), 10, 10)
            p.setClipPath(clip)
            p.fillRect(self.rect(), checker_brush())
            if not self.imgs:
                return
            total = sum(i.width() + 4 for i in self.imgs)
            k = min(1.0, (self.width() - 20) / total, (self.height() - 16) / max(i.height() for i in self.imgs))
            x = (self.width() - total * k) / 2
            for img in self.imgs:
                pm = QPixmap.fromImage(img)
                p.drawPixmap(QRectF(x, (self.height() - img.height() * k) / 2, img.width() * k, img.height() * k),
                             pm, QRectF(pm.rect()))
                x += (img.width() + 4) * k
        finally:
            p.end()


class NumberGenDialog(AppDialog):
    """Make hit circle / score numbers from any installed (or loaded) font."""

    def __init__(self, parent=None):
        super().__init__("", parent, False)
        self.setWindowTitle("Generate numbers from a font")
        self.setMinimumWidth(580)
        v = QVBoxLayout(self.body)
        v.setContentsMargins(22, 8, 22, 20)
        v.setSpacing(10)
        form = QFormLayout()
        form.setSpacing(8)
        self.kind_box = QComboBox()
        self.kind_box.addItem("Hit circle numbers (default-0 … 9)", "hitnumbers")
        self.kind_box.addItem("Score & combo numbers (score-0 … 9 , . % x)", "scorenumbers")
        self.font_box = QComboBox()
        self.font_box.setMaxVisibleItems(18)
        self._fill_fonts("Segoe UI")
        load = QPushButton("Load font file…")
        load.clicked.connect(self.load_font)
        frow = QHBoxLayout()
        frow.addWidget(self.font_box, 1)
        frow.addWidget(load)
        self.size = QSpinBox()
        self.size.setRange(16, 200)
        self.size.setValue(56)
        self.size.setSuffix(" px")
        self.bold = QCheckBox("Bold")
        self.bold.setChecked(True)
        self.italic = QCheckBox("Italic")
        srow = QHBoxLayout()
        srow.addWidget(self.size)
        srow.addWidget(self.bold)
        srow.addWidget(self.italic)
        srow.addStretch()
        self.fill = ColorButton((255, 255, 255))
        self.grad = QCheckBox("Gradient to")
        self.fill2 = ColorButton((255, 102, 170))
        crow = QHBoxLayout()
        crow.addWidget(self.fill)
        crow.addWidget(self.grad)
        crow.addWidget(self.fill2)
        crow.addStretch()
        self.outline = ColorButton((0, 0, 0))
        self.ow = QSpinBox()
        self.ow.setRange(0, 12)
        self.ow.setValue(3)
        self.ow.setSuffix(" px")
        orow = QHBoxLayout()
        orow.addWidget(self.outline)
        orow.addWidget(self.ow)
        orow.addStretch()
        form.addRow("Create", self.kind_box)
        form.addRow("Font", frow)
        form.addRow("Size", srow)
        form.addRow("Color", crow)
        form.addRow("Outline", orow)
        v.addLayout(form)
        self.strip = NumberStrip()
        v.addWidget(self.strip)
        note = QLabel("Makes normal and @2x images for every character, adds them to your build and saves them "
                      "in your library. Load a .ttf/.otf file to use a font that isn't installed.")
        note.setObjectName("Sub")
        note.setWordWrap(True)
        v.addWidget(note)
        row = QHBoxLayout()
        row.addStretch()
        c = QPushButton("Cancel")
        c.clicked.connect(self.reject)
        g = QPushButton("Generate and use")
        g.setObjectName("Primary")
        g.clicked.connect(self.accept)
        row.addWidget(c)
        row.addWidget(g)
        v.addLayout(row)
        for sig in (self.kind_box.currentIndexChanged, self.font_box.currentIndexChanged, self.size.valueChanged,
                    self.bold.toggled, self.italic.toggled, self.grad.toggled, self.ow.valueChanged):
            sig.connect(self.update_preview)
        for b in (self.fill, self.fill2, self.outline):
            b.changed.connect(self.update_preview)
        self.update_preview()

    def _fill_fonts(self, keep=None):
        keep = keep or self.font_box.currentText()
        self.font_box.blockSignals(True)
        self.font_box.clear()
        self.font_box.addItems(sorted(set(QFontDatabase.families())))
        self.font_box.setCurrentIndex(max(0, self.font_box.findText(keep)))
        self.font_box.blockSignals(False)

    def load_font(self):
        f, _ = QFileDialog.getOpenFileName(self, "Load a font file", "", "Fonts (*.ttf *.otf)")
        if not f:
            return
        fid = QFontDatabase.addApplicationFont(f)
        fams = QFontDatabase.applicationFontFamilies(fid) if fid >= 0 else []
        if not fams:
            show_message(self, APP_NAME, "That font file couldn't be loaded.", "warning")
            return
        self._fill_fonts(fams[0])
        self.update_preview()

    def kind(self):
        return self.kind_box.currentData()

    def style(self):
        return FontStyle(self.font_box.currentText() or "Segoe UI", self.size.value(), self.bold.isChecked(),
                         self.italic.isChecked(), self.fill.color, self.fill2.color if self.grad.isChecked() else None,
                         self.outline.color, float(self.ow.value()))

    def update_preview(self, *_):
        self.fill2.setEnabled(self.grad.isChecked())
        imgs = render_set(self.kind(), self.style(), 1.0)
        self.strip.set_images([imgs[stem] for _c, stem in CHARS[self.kind()]])


# --------------------------------------------------------------------------
# Save-WIP dialog
# --------------------------------------------------------------------------
class SaveWipDialog(AppDialog):
    def __init__(self, current="", parent=None):
        super().__init__("", parent, False)
        self.setWindowTitle("Save work in progress")
        self.setMinimumWidth(420)
        v = QVBoxLayout(self.body)
        v.setContentsMargins(22, 8, 22, 20)
        v.addWidget(QLabel("Name for this WIP (leave empty for “Untitled” + date and time):"))
        self.edit = QLineEdit(current)
        self.edit.setPlaceholderText(untitled_name())
        v.addWidget(self.edit)
        self.zip = QCheckBox("Save as a .zip instead of a folder")
        v.addWidget(self.zip)
        row = QHBoxLayout()
        row.addStretch()
        c = QPushButton("Cancel")
        c.clicked.connect(self.reject)
        s = QPushButton("Save")
        s.setObjectName("Primary")
        s.clicked.connect(self.accept)
        row.addWidget(c)
        row.addWidget(s)
        v.addLayout(row)

    def name(self):
        return self.edit.text().strip()

    def zipped(self):
        return self.zip.isChecked()


# --------------------------------------------------------------------------
# Pages
# --------------------------------------------------------------------------
class ComboStrip(QWidget):
    def __init__(self):
        super().__init__()
        self.colors = []
        self.setFixedHeight(26)

    def set_colors(self, cols):
        self.colors = cols
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        cols = self.colors or [(80, 80, 95)]
        seg = self.width() / len(cols)
        for i, c in enumerate(cols):
            p.fillRect(int(i * seg), 0, int(seg) + 1, self.height(), QColor(*c))


THUMB = QSize(150, 104)


class LibraryPage(QWidget):
    """Skins and cursors in one library: cards with a hit circle + cursor preview and the name underneath."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self._thumb_cache = {}
        self._thumb_pending = set()
        self._thumb_failed = set()
        self._thumb_workers = {}
        self._item_by_key = {}
        self._visible_thumb_keys = set()
        self._visible_thumb_items = {}
        self._thumb_pool = QThreadPool(self)
        self._thumb_pool.setMaxThreadCount(2)
        self._thumb_scan_timer = QTimer(self)
        self._thumb_scan_timer.setSingleShot(True)
        self._thumb_scan_timer.setInterval(40)
        self._thumb_scan_timer.timeout.connect(self._request_visible_thumbnails)
        v = QVBoxLayout(self)
        v.setContentsMargins(22, 18, 22, 22)
        top = QHBoxLayout()
        self.heading = QLabel("Skins")
        self.heading.setObjectName("Big")
        top.addWidget(self.heading)
        top.addStretch()
        self.mode = "skins"
        self.mode_group = QButtonGroup(self)
        self.mode_group.setExclusive(True)
        self.mode_buttons = {}
        self.mode_capsules = {}
        self.mode_glow_frames = {}
        self.mode_glows = {}
        for label, key in (("Skins", "skins"), ("Cursors", "cursors")):
            capsule = QFrame()
            capsule.setObjectName("LibraryModeCapsule")
            capsule.setFixedSize(122, 43)
            capsule_layout = QHBoxLayout(capsule)
            capsule_layout.setContentsMargins(5, 4, 5, 4)
            capsule_layout.setSpacing(0)
            b = QPushButton(label)
            b.setObjectName("LibraryModeTab")
            b.setFixedWidth(110)
            b.setCheckable(True)
            b.clicked.connect(lambda checked=False, mode=key: self.set_mode(mode))
            capsule_layout.addWidget(b)
            glow_frame = QFrame(self)
            glow_frame.setObjectName("LibraryModeGlow")
            glow_frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
            glow = QGraphicsDropShadowEffect(glow_frame)
            glow.setOffset(0, 0)
            glow.setBlurRadius(0)
            glow.setEnabled(False)
            glow_frame.setGraphicsEffect(glow)
            glow_frame.show()
            capsule.installEventFilter(self)
            self.mode_group.addButton(b)
            self.mode_buttons[key] = b
            self.mode_capsules[key] = capsule
            self.mode_glow_frames[key] = glow_frame
            self.mode_glows[key] = glow
            top.addWidget(capsule)
            if key == self.mode:
                b.setChecked(True)
        self.mode_group.setExclusive(True)
        self.import_btn = QPushButton("Import from…")
        self.import_btn.setObjectName("Primary")
        self.import_btn.clicked.connect(lambda: self.add_cursor() if self.mode == "cursors" else None)
        self.import_menu = QMenu(self.import_btn)
        self.import_menu.addAction(".osk file(s)…", self.main._import_osk_previews)
        self.import_menu.addAction("Skin folder…", lambda: self.main._import_from_folder(False))
        self.import_menu.addAction("osu! stable (auto-detect)", self.main._import_stable_auto)
        self.import_menu.addAction("osu! stable folder…", lambda: self.main._import_from_folder(True))
        self.import_btn.setMenu(self.import_menu)
        top.addWidget(self.import_btn)
        v.addLayout(top)
        sub = QLabel("Import .osk skins or add standalone cursors here. Select an item to preview it, inspect its parts, "
                     "or use it in your current project.")
        sub.setObjectName("Sub")
        sub.setWordWrap(True)
        v.addWidget(sub)
        body = QHBoxLayout()
        body.setSpacing(16)
        self.list = icon_list()
        self.list.setIconSize(THUMB)
        self.list.setGridSize(QSize(176, 172))
        self._thumb_placeholder = self._make_thumb_placeholder()
        self.list.currentItemChanged.connect(self.show_selected)
        self.list.verticalScrollBar().valueChanged.connect(self._schedule_thumb_scan)
        self.list.horizontalScrollBar().valueChanged.connect(self._schedule_thumb_scan)
        self.list.viewport().installEventFilter(self)
        card = QFrame()
        card.setObjectName("Panel")
        card.setFixedWidth(290)
        cv = QVBoxLayout(card)
        cv.setContentsMargins(16, 16, 16, 16)
        cv.setSpacing(10)
        self.search = QLineEdit()
        self.search.setClearButtonEnabled(True)
        self.search.setPlaceholderText("Search your library…")
        self.search.setToolTip("Search skins and cursors by name")
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(180)
        self.search_timer.timeout.connect(self.refresh)
        self.search.textChanged.connect(lambda _text: self.search_timer.start())
        self.results = QStackedWidget()
        self.results.addWidget(self.list)
        empty_page = QWidget()
        empty_lay = QVBoxLayout(empty_page)
        empty_lay.addStretch()
        self.empty_label = QLabel("No matching skins or cursors")
        self.empty_label.setObjectName("Sub")
        self.empty_label.setWordWrap(True)
        self.empty_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        empty_lay.addWidget(self.empty_label)
        empty_lay.addStretch()
        self.results.addWidget(empty_page)
        list_panel = QWidget()
        list_lay = QVBoxLayout(list_panel)
        list_lay.setContentsMargins(0, 0, 0, 0)
        list_lay.setSpacing(10)
        list_lay.addWidget(self.search)
        list_lay.addWidget(self.results, 1)
        body.addWidget(list_panel, 1)
        self.big = QLabel()
        self.big.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.big.setFixedHeight(180)
        self.name = QLabel("Select a skin or cursor")
        self.name.setObjectName("Header")
        self.name.setWordWrap(True)
        self.author = QLabel("")
        self.author.setObjectName("Sub")
        self.strip = ComboStrip()
        self.info = QLabel("")
        self.info.setObjectName("Sub")
        self.parts_btn = QPushButton("Show parts")
        self.parts_btn.setCheckable(True)
        self.parts = QLabel("")
        self.parts.setObjectName("Sub")
        self.parts.setWordWrap(True)
        self.parts.setVisible(False)
        self.parts_btn.toggled.connect(self.parts.setVisible)
        self.use_btn = QPushButton("")
        self.use_btn.setObjectName("Primary")
        self.use_btn.clicked.connect(self.use)
        self.del_btn = QPushButton("Remove from library")
        self.del_btn.clicked.connect(self.remove)
        for w in (self.big, self.name, self.author, self.strip, self.info, self.parts_btn, self.parts,
                  self.use_btn, self.del_btn):
            cv.addWidget(w)
        cv.addStretch()
        body.addWidget(card)
        v.addLayout(body, 1)
        self.refresh()
        self._refresh_mode_capsules()

    def _refresh_mode_capsules(self):
        active_color = self.main.create_glow.color() if hasattr(self.main, "create_glow") else QColor("#ff6aa8")
        for key, capsule in self.mode_capsules.items():
            active = key == self.mode
            capsule.setProperty("active", active)
            capsule.style().unpolish(capsule)
            capsule.style().polish(capsule)
            glow_frame = self.mode_glow_frames[key]
            glow_frame.setProperty("active", active)
            glow_frame.style().unpolish(glow_frame)
            glow_frame.style().polish(glow_frame)
            effect = self.mode_glows[key]
            effect.setColor(active_color)
            effect.setBlurRadius(20 if active else 0)
            effect.setEnabled(active)

    def eventFilter(self, obj, ev):
        if (hasattr(self, "list") and obj is self.list.viewport()
                and ev.type() in (QEvent.Type.Resize, QEvent.Type.Show)):
            self._schedule_thumb_scan()
        if ev.type() in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show):
            key = next((key for key, capsule in self.mode_capsules.items() if capsule is obj), None)
            if key is not None:
                glow_frame = self.mode_glow_frames[key]
                pos = obj.mapTo(self, obj.rect().topLeft())
                glow_frame.setGeometry(pos.x(), pos.y(), obj.width(), obj.height())
                glow_frame.lower()
        return super().eventFilter(obj, ev)

    def set_mode(self, mode):
        if mode == self.mode:
            return
        self.mode = mode
        self.heading.setText("Skins" if mode == "skins" else "Cursors")
        self.import_btn.setText("Import from…" if mode == "skins" else "Import cursor files…")
        self.import_btn.setMenu(self.import_menu if mode == "skins" else None)
        self._refresh_mode_capsules()
        self.refresh()

    # ---- thumbnails: find visible items on the UI thread; decode and render them in workers.
    def _make_thumb_placeholder(self):
        pm = QPixmap(THUMB)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        _rounded_bg(painter, pm.width(), pm.height())
        painter.setPen(QColor("#777787"))
        painter.drawText(QRectF(pm.rect()), Qt.AlignmentFlag.AlignCenter, "…")
        painter.end()
        return pm

    @staticmethod
    def _bundle_thumb_paths(bundle):
        return {name.casefold(): str(path) for name, path in bundle.files.items()}

    def _thumbnail_spec(self, kind, ident):
        lib = self.main.lib
        if kind == "s":
            row = lib.skin(ident)
            if not row:
                return None
            slots = {}
            for key in ("hitcircle", "hitcircleoverlay", "hitnumbers", "cursor", "cursortrail"):
                bundle = lib.skin_bundle(ident, key)
                if bundle:
                    slots[key] = self._bundle_thumb_paths(bundle)
            return {"slots": slots, "combos": Library.skin_combos(row) or DEFAULT_COMBOS,
                    "cursor_only": False}
        bundle = lib.bundle(ident)
        if not bundle:
            return None
        slots = {"cursor": self._bundle_thumb_paths(bundle)}
        trail = lib.partner_bundle(ident)
        if trail:
            slots["cursortrail"] = self._bundle_thumb_paths(trail)
        return {"slots": slots, "combos": DEFAULT_COMBOS, "cursor_only": True}

    def _schedule_thumb_scan(self, *_):
        if not self._thumb_scan_timer.isActive():
            self._thumb_scan_timer.start()

    def _request_visible_thumbnails(self):
        if not self.isVisible() or not self.list.isVisible() or not self.list.count():
            return
        viewport = self.list.viewport()
        visible = viewport.rect().adjusted(0, -THUMB.height() * 2, 0, THUMB.height() * 2)
        count, low, high = self.list.count(), 0, self.list.count()
        while low < high:
            mid = (low + high) // 2
            rect = self.list.visualItemRect(self.list.item(mid))
            if rect.isValid() and rect.bottom() < visible.top():
                low = mid + 1
            else:
                high = mid
        current_items, current_keys = {}, set()
        for index in range(low, count):
            item = self.list.item(index)
            rect = self.list.visualItemRect(item)
            if not rect.isValid():
                break
            if rect.top() > visible.bottom():
                break
            if not rect.intersects(visible):
                continue
            key = item.data(UR)
            kind, _, ident = key.partition(":")
            if kind not in ("s", "c") or not ident.isdigit():
                continue
            current_items[index] = item
            current_keys.add(key)
            cache_key = (kind, int(ident), THUMB.width(), THUMB.height())
            cached = self._thumb_cache.get(cache_key)
            if cached:
                self._thumb_cache[cache_key] = self._thumb_cache.pop(cache_key)
                item.setIcon(QIcon(cached))
            elif len(self._thumb_pending) < 12:
                self._request_thumbnail(kind, int(ident), THUMB, item)
        for index, old_item in self._visible_thumb_items.items():
            if index not in current_items and old_item.listWidget() is self.list:
                old_item.setIcon(QIcon(self._thumb_placeholder))
        self._visible_thumb_items = current_items
        self._visible_thumb_keys = current_keys

    def _request_thumbnail(self, kind, ident, size, item=None):
        key = (kind, ident, size.width(), size.height())
        cached = self._thumb_cache.get(key)
        if cached:
            self._thumb_cache[key] = self._thumb_cache.pop(key)
            if item:
                item.setIcon(QIcon(cached))
            return cached
        if key in self._thumb_pending or key in self._thumb_failed:
            return None
        spec = self._thumbnail_spec(kind, ident)
        if not spec:
            self._thumb_failed.add(key)
            return None
        worker = _ThumbWorker(key, spec, (size.width(), size.height()))
        worker.signals.finished.connect(self._thumbnail_ready)
        self._thumb_pending.add(key)
        self._thumb_workers[key] = worker
        self._thumb_pool.start(worker)
        return None

    def _thumbnail_ready(self, key, image, error):
        self._thumb_pending.discard(key)
        self._thumb_workers.pop(key, None)
        if image.isNull():
            self._thumb_failed.add(key)
            if f"{key[0]}:{key[1]}" == self.current_key() and key[2:] == (256, 176):
                self.big.setText("Preview unavailable")
            self._schedule_thumb_scan()
            return
        if len(self._thumb_cache) >= 240:
            self._thumb_cache.pop(next(iter(self._thumb_cache)))
        pm = QPixmap.fromImage(image)
        self._thumb_cache[key] = pm
        kind, ident, width, height = key
        item_key = f"{kind}:{ident}"
        item = self._item_by_key.get(item_key)
        if (item is not None and item.listWidget() is self.list and item_key in self._visible_thumb_keys
                and (width, height) == (THUMB.width(), THUMB.height())):
            item.setIcon(QIcon(pm))
        if (item_key == self.current_key() and width == 256 and height == 176
                and self.big.text() == "Loading preview…"):
            self.big.setText("" if not error else "Preview unavailable")
            if not error:
                self.big.setPixmap(pm)
        self._schedule_thumb_scan()

    def _show_thumbnail_preview(self, kind, ident):
        size = QSize(256, 176)
        if (kind, ident, size.width(), size.height()) in self._thumb_failed:
            self.big.clear()
            self.big.setText("Preview unavailable")
            return
        pm = self._request_thumbnail(kind, ident, size)
        if pm:
            self.big.setText("")
            self.big.setPixmap(pm)
        else:
            self.big.clear()
            self.big.setText("Loading preview…")

    # ---- list
    def current_key(self):
        it = self.list.currentItem()
        return it.data(UR) if it else ""

    def refresh(self, select=None):
        keep = select or self.current_key()
        lib, mode = self.main.lib, self.mode
        needle = self.search.text().strip().casefold()
        self.list.blockSignals(True)
        self.list.clear()
        self._item_by_key.clear()
        self._visible_thumb_items.clear()
        self._visible_thumb_keys.clear()
        if mode == "skins":
            for s in lib.skins():
                if needle and needle not in s["name"].casefold() and needle not in (s["author"] or "").casefold():
                    continue
                key = f"s:{s['id']}"
                it = QListWidgetItem(QIcon(self._thumb_placeholder), s["name"])
                it.setData(UR, key)
                it.setToolTip(f"{s['name']} · by {s['author'] or 'unknown'}")
                self.list.addItem(it)
                self._item_by_key[key] = it
                cache_key = ("s", s["id"], THUMB.width(), THUMB.height())
                cached = self._thumb_cache.get(cache_key)
                if cached:
                    self._thumb_cache[cache_key] = self._thumb_cache.pop(cache_key)
                    it.setIcon(QIcon(cached))
        if mode == "cursors":
            for r in lib.assets("cursor"):
                if needle and needle not in r["name"].casefold():
                    continue
                key = f"c:{r['id']}"
                it = QListWidgetItem(QIcon(self._thumb_placeholder), r["name"])
                it.setData(UR, key)
                it.setToolTip(f"{r['name']} · cursor")
                self.list.addItem(it)
                self._item_by_key[key] = it
                cache_key = ("c", r["id"], THUMB.width(), THUMB.height())
                cached = self._thumb_cache.get(cache_key)
                if cached:
                    self._thumb_cache[cache_key] = self._thumb_cache.pop(cache_key)
                    it.setIcon(QIcon(cached))
        for i in range(self.list.count()):
            if self.list.item(i).data(UR) == keep:
                self.list.setCurrentRow(i)
        self.list.blockSignals(False)
        if self.list.count() == 0:
            noun = "skins" if mode == "skins" else "cursors"
            self.empty_label.setText(f"No matching {noun}" if needle else
                                     ("No skins yet. Import an .osk skin to get started." if mode == "skins"
                                      else "No cursors yet. Add cursor files to get started."))
        self.results.setCurrentIndex(1 if self.list.count() == 0 else 0)
        self.show_selected()
        self._schedule_thumb_scan()

    def _parse(self):
        kind, _, ident = self.current_key().partition(":")
        return kind, (int(ident) if ident else 0)

    def show_selected(self, *_):
        lib = self.main.lib
        kind, ident = self._parse()
        self.parts_btn.setChecked(False)
        if kind == "s" and lib.skin(ident):
            row = lib.skin(ident)
            labels = sorted(SLOT_BY_KEY[k].label for k in lib.skin_slots(ident))
            self._show_thumbnail_preview("s", ident)
            self.name.setText(row["name"])
            self.author.setText(f"by {row['author'] or 'unknown'}")
            self.strip.set_colors(Library.skin_combos(row))
            self.strip.show()
            self.info.setText(f"{len(labels)} parts in the library")
            self.parts.setText(", ".join(labels))
            self.parts_btn.show()
            self._menu = self._skin_menu(ident)
            self.use_btn.setMenu(self._menu)
            self.use_btn.setText("Use…")
            self.use_btn.setEnabled(True)
            self.del_btn.setEnabled(True)
            self.main.skin_selected(ident)
        elif kind == "c" and lib.bundle(ident):
            b = lib.bundle(ident)
            self._show_thumbnail_preview("c", ident)
            self.name.setText(b.name)
            self.author.setText("Cursor" + (" + trail" if lib.partner_bundle(ident) else ""))
            self.strip.hide()
            self.info.setText(f"From: {b.source or 'library'}")
            self.parts_btn.hide()
            self.use_btn.setMenu(None)
            self.use_btn.setText("Use in my build")
            self.use_btn.setEnabled(True)
            self.del_btn.setEnabled(True)
        else:
            self.big.clear()
            self.name.setText("Select a skin or cursor")
            self.author.setText("")
            self.strip.hide()
            self.info.setText("")
            self.parts_btn.hide()
            self.use_btn.setMenu(None)
            self.use_btn.setText("Nothing selected")
            self.use_btn.setEnabled(False)
            self.del_btn.setEnabled(False)
            self.main.skin_selected(0)

    # ---- actions
    def _skin_menu(self, ident):
        m = QMenu(self.use_btn)
        m.addAction("As my base skin  (everything)…", lambda checked=False: self.main.use_skin_as_base(ident))
        m.addSeparator()
        for label, part in (("Combo colors", "combos"), ("Slider colors", "slider"), ("Number spacing", "spacing"),
                            ("HUD layout", "hud"), ("Cursor & trail", "cursor"), ("All sounds", "sounds"),
                            ("Results screen", "results")):
            m.addAction(label, lambda checked=False, p=part: self.main.use_skin_part(ident, p))
        return m

    def use(self):
        kind, ident = self._parse()
        if kind == "c":
            self.main.apply_cursor(ident)

    def remove(self):
        kind, ident = self._parse()
        what = "this skin and the parts that only it provides" if kind == "s" else "this cursor"
        if not ident or not ask_question(self, APP_NAME, f"Remove {what} from your library?"):
            return
        if kind == "s":
            self.main.lib.remove_skin(ident)
        else:
            self.main.lib.delete_asset(ident)
        self.main.refresh_libraries()

    def add_cursor(self):
        dialog = CursorImportDialog(self)
        if dialog.exec() != QDialog.DialogCode.Accepted:
            return
        cursor_path, trail_path = dialog.selected_paths()
        if not cursor_path:
            return
        default_name = Path(cursor_path).stem.replace("@2x", "")
        name, ok = get_text(self, "Name this cursor", "Name for this cursor:", text=default_name)
        if not ok or not name.strip():
            return

        lib = self.main.lib
        bundles = []
        try:
            cursor = make_custom_bundle("cursor", [cursor_path], lib.tmp_dir)
            if cursor:
                bundles.append(cursor)
            trail = make_custom_bundle("cursortrail", [trail_path], lib.tmp_dir) if trail_path else None
            if trail:
                bundles.append(trail)
            if not cursor:
                return
            cid = lib.add_bundle("cursor", name.strip(), cursor.files, "Custom")
            if trail:
                lib.set_partner(cid, lib.add_bundle("cursortrail", name.strip(), trail.files, "Custom"))
        finally:
            temp_dirs = {Path(next(iter(bundle.files.values()))).parent for bundle in bundles}
            for temp_dir in temp_dirs:
                shutil.rmtree(temp_dir, ignore_errors=True)
        self.refresh()


class DetailsPage(QWidget):
    """skin.ini: simple fields on the left, the raw file on the right. Typing in the raw file is instant; what is
    in it is what gets written to the skin when you export, and the fields on the left stay in sync."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self._loading = self._syncing = self._committing = False
        h = QHBoxLayout(self)
        h.setContentsMargins(18, 8, 18, 14)
        h.setSpacing(18)
        left = QVBoxLayout()
        left.setSpacing(10)
        t = QLabel("Skin details")
        t.setObjectName("Big")
        left.addWidget(t)
        sub = QLabel("Quick fields for the important skin.ini values. For anything else, edit the file on the right.")
        sub.setObjectName("Sub")
        sub.setWordWrap(True)
        left.addWidget(sub)
        form = QFormLayout()
        self.name, self.author = QLineEdit(), QLineEdit()
        self.name.setPlaceholderText("Skin name")
        self.author.setPlaceholderText("Author")
        form.addRow("Skin name", self.name)
        form.addRow("Author", self.author)
        left.addLayout(form)
        hl = QLabel("Combo colors")
        hl.setObjectName("Header")
        left.addWidget(hl)
        self.combo_box = QWidget()
        self.combo_lay = QHBoxLayout(self.combo_box)
        self.combo_lay.setContentsMargins(0, 0, 0, 0)
        self.combo_lay.setSpacing(6)
        left.addWidget(self.combo_box)
        crow = QHBoxLayout()
        add = QPushButton("+ Add color")
        add.clicked.connect(self.add_combo)
        rem = QPushButton("− Remove last")
        rem.clicked.connect(self.remove_combo)
        crow.addWidget(add)
        crow.addWidget(rem)
        crow.addStretch()
        left.addLayout(crow)
        sl = QLabel("Slider colors")
        sl.setObjectName("Header")
        left.addWidget(sl)
        self.slider_rows = {}
        for attr, label in (("slider_border", "Slider border"), ("slider_track", "Slider track"),
                            ("slider_ball", "Slider ball")):
            r = QHBoxLayout()
            chk = QCheckBox(label)
            btn = ColorButton((255, 255, 255))
            chk.toggled.connect(self.edited)
            btn.changed.connect(self.edited)
            r.addWidget(chk, 1)
            r.addWidget(btn)
            left.addLayout(r)
            self.slider_rows[attr] = (chk, btn)
        cp = QPushButton("Copy colors from a library skin…")
        cp.clicked.connect(self.copy_from_skin)
        left.addWidget(cp)
        left.addStretch()
        h.addLayout(left, 1)

        right = QVBoxLayout()
        top = QHBoxLayout()
        rl = QLabel("skin.ini (editable)")
        rl.setObjectName("Header")
        top.addWidget(rl)
        top.addStretch()
        reset = QPushButton("Reset to generated")
        reset.setToolTip("Throw away hand edits and rebuild the file from the fields")
        reset.clicked.connect(self.reset_text)
        top.addWidget(reset)
        right.addLayout(top)
        self.preview = QPlainTextEdit()
        right.addWidget(self.preview, 1)
        note = QLabel("This text is written to skin.ini when you export or save. It stays editable with no lag; "
                      "values the app knows (name, colors, spacing…) are picked up a moment after you stop typing.")
        note.setObjectName("Sub")
        note.setWordWrap(True)
        right.addWidget(note)
        h.addLayout(right, 1)

        self.raw_timer = QTimer(self)
        self.raw_timer.setSingleShot(True)
        self.raw_timer.setInterval(350)
        self.raw_timer.timeout.connect(self._raw_commit)
        self.preview.textChanged.connect(self._raw_changed)
        self.name.textChanged.connect(self.edited)
        self.author.textChanged.connect(self.edited)
        self.combo_btns = []
        self.load()

    # ---- keeping the fields and the raw text in step
    def _rebuild_combos(self):
        while self.combo_lay.count():
            w = self.combo_lay.takeAt(0).widget()
            if w:
                w.deleteLater()
        self.combo_btns = []
        for c in self.main.project.combos:
            b = ColorButton(c)
            b.changed.connect(self.edited)
            self.combo_lay.addWidget(b)
            self.combo_btns.append(b)
        if not self.combo_btns:
            lab = QLabel("None set (osu! default colors)")
            lab.setObjectName("Sub")
            self.combo_lay.addWidget(lab)
        self.combo_lay.addStretch()

    def _load_widgets(self):
        pr = self.main.project
        self._loading = True
        self.name.setText(pr.name)
        self.author.setText(pr.author)
        for attr, (chk, btn) in self.slider_rows.items():
            val = getattr(pr, attr)
            chk.setChecked(bool(val))
            if val:
                btn.set_color(val)
        self._rebuild_combos()
        self._loading = False

    def load(self):
        self._load_widgets()
        self.refresh_text()

    def preview_ini(self):
        self.refresh_text()

    def _set_editor(self, text):
        text = text.replace("\r\n", "\n")
        if self.preview.toPlainText() == text:
            return
        sb = self.preview.verticalScrollBar()
        pos, scroll = self.preview.textCursor().position(), sb.value()
        self._syncing = True
        self.preview.setPlainText(text)
        c = self.preview.textCursor()
        c.setPosition(min(pos, len(text)))
        self.preview.setTextCursor(c)
        sb.setValue(scroll)
        self._syncing = False

    def refresh_text(self):
        if self._committing:
            return
        pr = self.main.project
        if pr.ini_override is None:
            text = pr.ini_text()
        else:
            pr.ini_override = apply_fields(pr.ini_override, pr)     # keep hand edits, refresh known values
            text = pr.ini_override
        self._set_editor(text)

    def reset_text(self):
        self.main.project.ini_override = None
        self.refresh_text()

    def _raw_changed(self):
        if not self._syncing:
            self.raw_timer.start()

    def _raw_commit(self):
        """The user typed in the raw file: remember the text and pick up any values the app understands."""
        pr = self.main.project
        pr.ini_override = self.preview.toPlainText()
        changed = visual = False
        for k, v in fields_from_ini(pr.ini_override).items():
            if getattr(pr, k) != v:
                setattr(pr, k, v)
                changed = True
                visual = visual or k not in ("name", "author")
        if changed:
            self._load_widgets()
        if visual:                                    # colors / spacing changed: refresh the previews
            self._committing = True
            try:
                self.main.after_change(skip_details=True)
            finally:
                self._committing = False

    def edited(self, *_):
        """A field changed. Names and authors are cheap (no full refresh); colors refresh the previews."""
        if self._loading:
            return
        pr = self.main.project
        pr.name, pr.author = self.name.text(), self.author.text()
        combos = [b.color for b in self.combo_btns]
        sl = {a: (btn.color if chk.isChecked() else None) for a, (chk, btn) in self.slider_rows.items()}
        visual = combos != pr.combos or any(getattr(pr, a) != v for a, v in sl.items())
        pr.combos = combos
        for a, v in sl.items():
            setattr(pr, a, v)
        self.refresh_text()
        if visual:
            self.main.after_change(skip_details=True)

    def add_combo(self):
        pr = self.main.project
        if len(pr.combos) < 8:
            pr.combos.append(DEFAULT_COMBOS[len(pr.combos) % len(DEFAULT_COMBOS)])
            self.main.after_change()

    def remove_combo(self):
        if self.main.project.combos:
            self.main.project.combos.pop()
            self.main.after_change()

    def copy_from_skin(self):
        sid = self.main.choose_skin("Copy colors from…")
        if sid:
            self.main.use_skin_colors(sid)


class HudPage(QWidget):
    """In-game HUD parts, number generator, and number spacing with a live still preview."""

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
        v.setSpacing(10)
        t = QLabel("HUD & numbers")
        t.setObjectName("Big")
        v.addWidget(t)
        sub = QLabel("Pick numbers, hit results and the health bar from your library, or generate numbers from "
                     "any font. Number spacing is saved to skin.ini.")
        sub.setObjectName("Sub")
        sub.setWordWrap(True)
        v.addWidget(sub)
        cg = CardGrid()
        for s in [x for x in SLOTS if x.group == "HUD"]:
            cg.add_card(main.make_card(s))
        v.addWidget(cg)
        gen = QPushButton("Generate numbers from a font…")
        gen.setObjectName("Primary")
        gen.clicked.connect(lambda _=False: main.open_number_generator())
        v.addWidget(gen, alignment=Qt.AlignmentFlag.AlignLeft)
        ed = QPushButton("Open HUD editor (move items on screen)…")
        ed.clicked.connect(lambda _=False: main.open_hud_editor())
        v.addWidget(ed, alignment=Qt.AlignmentFlag.AlignLeft)
        box = QFrame()
        box.setObjectName("Inset")
        bv = QVBoxLayout(box)
        bv.setContentsMargins(16, 12, 16, 14)
        hl = QLabel("Number spacing (skin.ini)")
        hl.setObjectName("Header")
        bv.addWidget(hl)
        hint = QLabel("Positive values make the digits overlap, negative values add space between them.")
        hint.setObjectName("Sub")
        hint.setWordWrap(True)
        bv.addWidget(hint)
        form = QFormLayout()
        self.spins = {}
        for attr, label, key in (("hitcircle_overlap", "Hit circle numbers", "HitCircleOverlap"),
                                 ("score_overlap", "Score", "ScoreOverlap"),
                                 ("combo_overlap", "Combo", "ComboOverlap")):
            sp = QSpinBox()
            sp.setRange(-60, 60)
            sp.setSuffix(" px")
            sp.setToolTip(key)
            sp.valueChanged.connect(self.edited)
            form.addRow(label, sp)
            self.spins[attr] = sp
        bv.addLayout(form)
        v.addWidget(box)
        v.addStretch()
        scroll.setWidget(inner)
        h.addWidget(wrap_scroll(scroll), 3)
        panel = QFrame()
        panel.setObjectName("Panel")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(14, 12, 14, 14)
        pl = QLabel("HUD preview")
        pl.setObjectName("Header")
        self.preview = HudPreview(main.renderer)
        pv.addWidget(pl)
        pv.addWidget(self.preview, 1)
        h.addWidget(panel, 2)
        self.load()

    def load(self):
        pr = self.main.project
        self._loading = True
        for attr, sp in self.spins.items():
            sp.setValue(getattr(pr, attr))
        self._loading = False

    def edited(self, *_):
        if self._loading:
            return
        pr = self.main.project
        for attr, sp in self.spins.items():
            setattr(pr, attr, sp.value())
        self.main.after_change(skip_details=True, skip_hud=True)


class SettingsPage(QWidget):
    def __init__(self, main):
        super().__init__()
        self.main = main
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 20)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        content = QWidget()
        v = QVBoxLayout(content)
        v.setContentsMargins(4, 0, 4, 0)
        v.setSpacing(14)
        heading_row = QHBoxLayout()
        title = QLabel("Settings")
        title.setObjectName("Big")
        heading_row.addWidget(title)
        heading_row.addStretch()
        self.tour_button = QPushButton("Start guided tour")
        self.tour_button.clicked.connect(main.start_tutorial)
        heading_row.addWidget(self.tour_button)
        v.addLayout(heading_row)
        subtitle = QLabel("Manage your skin library and app information.")
        subtitle.setObjectName("Sub")
        v.addWidget(subtitle)

        appearance_card = QFrame()
        appearance_card.setObjectName("SettingsCard")
        appearance = QVBoxLayout(appearance_card)
        appearance.setContentsMargins(18, 16, 18, 16)
        appearance.setSpacing(8)
        appearance_heading = QLabel("Appearance")
        appearance_heading.setObjectName("Section")
        appearance.addWidget(appearance_heading)
        font_row = QHBoxLayout()
        font_description = QLabel("App font")
        font_description.setObjectName("Sub")
        font_row.addWidget(font_description)
        font_row.addStretch()
        self.font_box = QComboBox()
        self.font_box.addItems(list(main.font_families) or ["System default"])
        self.font_box.setCurrentText(main.font_name if main.font_name in main.font_families else self.font_box.itemText(0))
        self.font_box.currentTextChanged.connect(main.apply_font)
        font_row.addWidget(self.font_box)
        appearance.addLayout(font_row)
        self.font_preview = QLabel()
        self.font_preview.setObjectName("FontPreview")
        appearance.addWidget(self.font_preview)
        self.update_font_preview(main.font_name)
        appearance_note = QLabel("The app uses this typeface throughout. Fonts are bundled and do not need to be installed in Windows.")
        appearance_note.setObjectName("Sub")
        appearance.addWidget(appearance_note)
        v.addWidget(appearance_card)

        library_card = QFrame()
        library_card.setObjectName("SettingsCard")
        card = QVBoxLayout(library_card)
        card.setContentsMargins(18, 16, 18, 16)
        card.setSpacing(10)
        heading = QLabel("Library & storage")
        heading.setObjectName("Section")
        card.addWidget(heading)
        location = QLabel(f"App data folder: {main.lib.root}")
        location.setObjectName("Sub")
        location.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        location.setWordWrap(True)
        card.addWidget(location)
        actions = QHBoxLayout()
        open_folder = QPushButton("Open data folder")
        open_folder.setObjectName("SettingsAction")
        open_folder.clicked.connect(main.open_data_folder)
        actions.addWidget(open_folder)
        self.stable_folder = QLabel()
        self.stable_folder.setObjectName("Sub")
        self.stable_folder.setWordWrap(True)
        actions.addWidget(self.stable_folder, 1)
        locate = QPushButton("Set osu! stable folder…")
        locate.setObjectName("SettingsAction")
        locate.clicked.connect(main.choose_stable_skins_folder)
        actions.addWidget(locate)
        card.addLayout(actions)
        note = QLabel("Delete Library removes imported skins and saved cursor assets. Saved WIP projects are kept.")
        note.setObjectName("Sub")
        note.setWordWrap(True)
        card.addWidget(note)
        delete = QPushButton("Delete Library…")
        delete.setObjectName("Danger")
        delete.clicked.connect(main.delete_library)
        card.addWidget(delete, 0, Qt.AlignmentFlag.AlignLeft)
        v.addWidget(library_card)

        about_card = QFrame()
        about_card.setObjectName("SettingsCard")
        about = QVBoxLayout(about_card)
        about.setContentsMargins(18, 16, 18, 16)
        about.setSpacing(8)
        about_heading = QLabel("About")
        about_heading.setObjectName("Section")
        about.addWidget(about_heading)
        logo = QLabel()
        logo.setPixmap(make_logo(80))
        about.addWidget(logo)
        name = QLabel(f"{APP_NAME}  ·  v{VERSION}")
        name.setObjectName("Big")
        about.addWidget(name)
        txt = QLabel(
            "<p>An offline desktop tool for browsing osu! skins, mixing parts, and exporting your own skin.</p>"
            "<p>This is an unofficial fan tool. It is not affiliated with or endorsed by osu! or ppy Pty Ltd. "
            "Your library, assets, and WIP skins stay on this computer.</p>"
            "<p><b>Tips:</b> import .osk files or drag them onto the window, choose parts from the Build tab, and "
            "hover or scroll over the volume control to adjust preview volume.</p>")
        txt.setWordWrap(True)
        txt.setTextFormat(Qt.TextFormat.RichText)
        about.addWidget(txt)
        v.addWidget(about_card)
        v.addStretch()
        scroll.setWidget(content)
        outer.addWidget(scroll)
        self.refresh()

    def update_font_preview(self, name):
        family = self.main.font_families.get(name)
        if not family:
            return
        font = QFont(family)
        font.setPointSize(18)
        font.setWeight(QFont.Weight.DemiBold)
        self.font_preview.setFont(font)
        self.font_preview.setText(f"{name}  ·  Aa Gg Qq  0123456789")

    def refresh(self):
        saved = self.main.settings.get("stable_skins_folder", "")
        self.stable_folder.setText(f"osu! stable folder: {saved}" if saved else "osu! stable folder: Auto-detect")


class _GradientRoot(QWidget):
    """Low-frequency animated theme gradient painted behind the main window's widgets."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._colors = (QColor("#191a20"), QColor("#17151d"), QColor("#211821"), QColor("#343640"))
        self._phase = 0.0
        self._clock = QElapsedTimer()
        self._last_frame_ns = 0
        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._advance_gradient)

    def set_theme_colors(self, theme):
        self._colors = tuple(QColor(theme[key]) for key in ("bg1", "bg2", "bg3", "border"))
        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._clock.start()
        self._last_frame_ns = 0
        self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _advance_gradient(self):
        if self.isVisible() and not self.window().isMinimized():
            now_ns = self._clock.nsecsElapsed()
            if self._last_frame_ns:
                elapsed_seconds = (now_ns - self._last_frame_ns) / 1_000_000_000
                self._phase = (self._phase + elapsed_seconds * 0.03) % (2 * math.pi)
            self._last_frame_ns = now_ns
            self.update()

    def paintEvent(self, event):
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        if rect.isEmpty():
            return
        width, height = rect.width(), rect.height()
        dx, dy = math.sin(self._phase) * 0.10, math.cos(self._phase) * 0.10
        start = QPointF(rect.left() + width * (0.08 + dx), rect.top() + height * (0.08 + dy))
        end = QPointF(rect.left() + width * (0.92 - dx), rect.top() + height * (0.92 - dy))
        gradient = QLinearGradient(start, end)
        gradient.setColorAt(0.0, self._colors[0])
        gradient.setColorAt(0.52, self._colors[1])
        gradient.setColorAt(1.0, self._colors[2])
        path = QPainterPath()
        maximized = self.property("maximized") is True
        radius = 0 if maximized else 14
        path.addRoundedRect(rect, radius, radius)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.fillPath(path, gradient)
        if not maximized:
            painter.setPen(QPen(self._colors[3], 1))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawPath(path)
        painter.end()


# --------------------------------------------------------------------------
# Main window
# --------------------------------------------------------------------------
class MainWindow(QMainWindow):
    def __init__(self, app, sys_accent=None):
        super().__init__()
        self.app, self.sys_accent = app, sys_accent
        self.lib = Library()
        self.settings = Settings(self.lib.root / "settings.json")
        self.font_families = register_bundled_fonts()
        self.font_name = self.settings.get("font_family", "Inter")
        if self.font_name not in self.font_families:
            self.font_name = next(iter(self.font_families), "Inter")
        apply_app_font(self.app, self.font_name, self.font_families)
        self.project = Project()
        self.renderer = Renderer(self.project)
        self.player = Player(self.settings.get("volume", 0.7), self.lib.tmp_dir / "soft")
        self._tutorial_tour = None
        self._skin_task_worker = None
        self._skin_task_activity = None
        self._skin_task_done = None
        self.selected_skin = 0
        self.cards = {}
        self.wip_name = ""
        self.theme_name = self.settings.get("theme", "osu! Dark")
        if self.settings.get("ui_version", 0) < 3:                      # new look: switch to osu! Dark once
            self.theme_name = "osu! Dark"
            self.settings.set("theme", self.theme_name)
            self.settings.set("ui_version", 3)
        if self.theme_name not in THEME_NAMES:
            self.theme_name = "Dark"
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(make_logo(256)))
        screen = app.primaryScreen()
        available = screen.availableGeometry() if screen else QRect(0, 0, 1340, 840)
        initial_width = min(1340, max(1, available.width() - 32))
        initial_height = min(840, max(1, available.height() - 48))
        self.setMinimumSize(min(800, initial_width), min(560, initial_height))
        self.resize(initial_width, initial_height)
        self.move(available.center() - QPointF(initial_width / 2, initial_height / 2).toPoint())
        self.setAcceptDrops(True)
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint, True)         # we draw our own title bar
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)  # lets the corners be rounded

        root = self.root = _GradientRoot()
        root.setObjectName("Root")
        self.setCentralWidget(root)
        h = QHBoxLayout(root)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(0)

        self.stack = FadeStack()
        self.nav = QButtonGroup(self)
        self.nav.setExclusive(True)
        self.library_page = LibraryPage(self)
        self.details = DetailsPage(self)
        self.hud = HudPage(self)
        self.playfield = PlayfieldPage(self)
        self.settings_page = SettingsPage(self)
        pages = [("Build", self._build_page()), ("HUD", self.hud), ("Playfield", self.playfield),
                 ("Skin.ini", self.details), ("Library", self.library_page), ("Settings", self.settings_page)]
        for _name, page in pages:
            self.stack.addWidget(page)
        self.settings_button = QPushButton("⚙")
        self.settings_button.setObjectName("SettingsButton")
        self.settings_button.setFixedSize(28, 28)
        self.settings_button.setToolTip("Settings and app information")
        self.settings_button.setCheckable(True)
        self.settings_button.setAccessibleName("Settings")
        self.last_create_page = 0
        self.main_tabs = QButtonGroup(self)
        self.main_tabs.setExclusive(True)
        self.create_menu = QFrame()
        self.create_menu.setObjectName("CreateMenu")
        self.create_glow_frame = QFrame(root)
        self.create_glow_frame.setObjectName("CreateMenuGlow")
        self.create_glow_frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        menu_layout = QHBoxLayout(self.create_menu)
        menu_layout.setContentsMargins(5, 4, 5, 4)
        menu_layout.setSpacing(7)
        self.create_tab = QPushButton("Create")
        self.create_tab.setObjectName("CreateRootTab")
        self.create_tab.setCheckable(True)
        self.create_tab.setChecked(True)
        self.create_tab.setFixedWidth(110)
        self.create_tab.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.create_menu.setFixedHeight(49)
        menu_layout.addWidget(self.create_tab)
        self.create_pages = QWidget()
        self.create_pages.setObjectName("CreatePages")
        pages_layout = QHBoxLayout(self.create_pages)
        pages_layout.setContentsMargins(0, 0, 0, 0)
        pages_layout.setSpacing(6)
        self.create_page_buttons = []
        for glyph, i in (("✦", 0), ("◌", 1), ("◇", 2), ("≡", 3)):
            name = pages[i][0]
            b = QPushButton(f"{glyph}  {name}")
            b.setObjectName("CreatePageTab")
            b.setMinimumWidth((78, 72, 104, 90)[i])
            b.setCheckable(True)
            b.setAccessibleName(name)
            self.nav.addButton(b, i)
            pages_layout.addWidget(b)
            self.create_page_buttons.append(b)
        self.create_pages_effect = QGraphicsOpacityEffect(self.create_pages)
        self.create_pages_effect.setOpacity(1.0)
        self.create_pages.setGraphicsEffect(self.create_pages_effect)
        menu_layout.addWidget(self.create_pages)
        self.library_menu = QFrame()
        self.library_menu.setObjectName("LibraryMenu")
        self.library_glow_frame = QFrame(root)
        self.library_glow_frame.setObjectName("LibraryMenuGlow")
        self.library_glow_frame.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        library_layout = QHBoxLayout(self.library_menu)
        library_layout.setContentsMargins(5, 4, 5, 4)
        library_layout.setSpacing(0)
        self.library_tab = QPushButton("Library")
        self.library_tab.setObjectName("LibraryTab")
        self.library_tab.setCheckable(True)
        self.library_tab.setFixedWidth(110)
        library_layout.addWidget(self.library_tab)
        self.library_menu.setFixedSize(122, 49)
        self.create_glow = QGraphicsDropShadowEffect(self.create_glow_frame)
        self.library_glow = QGraphicsDropShadowEffect(self.library_glow_frame)
        for effect in (self.create_glow, self.library_glow):
            effect.setOffset(0, 0)
            effect.setBlurRadius(0)
            effect.setEnabled(False)
        self.create_glow_frame.setGraphicsEffect(self.create_glow)
        self.library_glow_frame.setGraphicsEffect(self.library_glow)
        self.create_glow_frame.show()
        self.library_glow_frame.show()
        self.create_menu.installEventFilter(self)
        self.library_menu.installEventFilter(self)
        self.main_tabs.addButton(self.create_tab, 0)
        self.main_tabs.addButton(self.library_tab, 1)
        self.main_tabs.addButton(self.settings_button, 2)
        self.create_tab.clicked.connect(self._show_create)
        self.library_tab.clicked.connect(self._show_library)
        self.nav.idClicked.connect(self._navigate)
        self.settings_button.clicked.connect(lambda _=False: self._navigate(5))
        self._menu_anim = None
        self._create_menu_expanded = True
        self._active_capsule = (True, False)
        self.nav.button(0).setChecked(True)
        self.create_pages.setVisible(True)
        self._menu_full_width = self.create_menu.sizeHint().width() + 52
        self._menu_collapsed_width = 122
        self.create_menu.setMinimumWidth(self._menu_collapsed_width)
        self.create_menu.setMaximumWidth(self._menu_full_width)
        right = QVBoxLayout()
        right.setContentsMargins(0, 0, 0, 0)
        self.titlebar = DragFrame(self, toggle=True)
        self.titlebar.setObjectName("TitleBar")
        self.titlebar.setFixedHeight(54)
        top = QHBoxLayout(self.titlebar)
        top.setContentsMargins(20, 0, 8, 0)
        top.setSpacing(7)
        brand_logo = QLabel()
        brand_logo.setPixmap(make_logo(32))
        brand_logo.setFixedSize(32, 32)
        top.addWidget(brand_logo)
        brand_title = QLabel("osu! Skin Studio")
        brand_title.setObjectName("BrandTitle")
        top.addWidget(brand_title)
        top.addWidget(self.settings_button)
        top.addSpacing(10)
        self.wip_lbl = QLabel("")
        self.wip_lbl.setObjectName("Badge")
        top.addWidget(self.wip_lbl)
        self.status_lbl = ElideLabel()
        top.addWidget(self.status_lbl, 1)
        for text, fn in (("New", self.new_project), ("Open ▾", self.open_wip_menu), ("Save", self.save_wip)):
            b = QPushButton(text)
            b.clicked.connect(lambda _=False, f=fn: f())
            top.addWidget(b)
            if text.startswith("Open"):
                self.btn_open = b
            elif text == "Save":
                self.btn_save = b
        ex = QPushButton("Export .osk")
        ex.setObjectName("Primary")
        ex.clicked.connect(self.export_osk)
        self.btn_export = ex
        top.addWidget(ex)
        self.theme_box = ThemeComboBox()
        self.theme_box.setFixedWidth(142)
        self.theme_box.addItems(THEME_NAMES)
        self.theme_box.setCurrentText(self.theme_name)
        self.theme_box.setToolTip("Theme")
        self.theme_box.currentTextChanged.connect(self.apply_theme)
        top.addWidget(self.theme_box)
        self.volume = VolumeButton(self.settings.get("volume", 0.7))
        self.volume.changed.connect(self._volume_changed)
        top.addWidget(self.volume)
        top.addSpacing(10)
        self.btn_min, self.btn_max, self.btn_close = WinButton("min"), WinButton("max"), WinButton("close")
        self.btn_min.clicked.connect(self.showMinimized)
        self.btn_max.clicked.connect(self.toggle_max)
        self.btn_close.clicked.connect(self.close)
        window_controls = QWidget()
        window_controls.setObjectName("WindowControls")
        controls_layout = QHBoxLayout(window_controls)
        controls_layout.setContentsMargins(0, 0, 0, 0)
        controls_layout.setSpacing(2)
        for b in (self.btn_min, self.btn_max, self.btn_close):
            controls_layout.addWidget(b)
        top.addWidget(window_controls)
        right.addWidget(self.titlebar)
        top_tabs = QWidget()
        tab_row = QHBoxLayout(top_tabs)
        tab_row.setContentsMargins(18, 7, 20, 6)
        tab_row.setSpacing(12)
        tab_row.addWidget(self.library_menu)
        tab_row.addWidget(self.create_menu)
        tab_row.addStretch()
        right.addWidget(top_tabs)
        right.addWidget(self.stack, 1)
        h.addLayout(right, 1)

        try:
            self.app.styleHints().colorSchemeChanged.connect(lambda *_: self.theme_name == "Match Windows" and self.apply_theme())
        except Exception:
            pass
        self.player.changed.connect(self.update_play_buttons)
        self.apply_theme()
        self.after_change()
        self.app.installEventFilter(self)
        self._apply_max_state()
        if not self.settings.get("tutorial_seen", False):
            QTimer.singleShot(500, self.start_tutorial)

    # ---- build page
    def _animate_create_menu(self, expanded):
        if getattr(self, "_create_menu_expanded", None) == expanded and self._menu_anim is None:
            return
        if self._menu_anim is not None:
            self._menu_anim.stop()
            self._menu_anim.deleteLater()
        self._create_menu_expanded = expanded
        width_anim = QPropertyAnimation(self.create_menu, b"maximumWidth")
        width_anim.setDuration(210)
        width_anim.setEasingCurve(QEasingCurve.Type.OutCubic if expanded else QEasingCurve.Type.InOutCubic)
        fade_anim = QPropertyAnimation(self.create_pages_effect, b"opacity")
        fade_anim.setDuration(150)
        fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        group = QSequentialAnimationGroup(self)
        if expanded:
            self.create_pages.setVisible(True)
            self.create_pages_effect.setOpacity(0.0)
            width_anim.setStartValue(self.create_menu.maximumWidth())
            width_anim.setEndValue(self._menu_full_width)
            fade_anim.setStartValue(0.0)
            fade_anim.setEndValue(1.0)
            group.addAnimation(width_anim)
            group.addAnimation(QPauseAnimation(55, group))
            group.addAnimation(fade_anim)
        else:
            width_anim.setStartValue(self.create_menu.maximumWidth())
            width_anim.setEndValue(self._menu_collapsed_width)
            fade_anim.setStartValue(self.create_pages_effect.opacity())
            fade_anim.setEndValue(0.0)
            group.addAnimation(fade_anim)
            group.addAnimation(width_anim)
        def finished():
            self._menu_anim = None
            if not expanded:
                self.create_pages.setVisible(False)
        group.finished.connect(finished)
        self._menu_anim = group
        group.start()

    def _navigate(self, index):
        self.stack.fade_to(index)
        if index == 4:
            self.library_tab.setChecked(True)
            self._active_capsule = (False, True)
            self._refresh_capsule_highlights()
            self._animate_create_menu(False)
        elif index == 5:
            self.settings_button.setChecked(True)
            self.main_tabs.setExclusive(False)
            self.create_tab.setChecked(False)
            self.library_tab.setChecked(False)
            self.main_tabs.setExclusive(True)
            self.nav.setExclusive(False)
            for i in range(4):
                self.nav.button(i).setChecked(False)
            self.nav.setExclusive(True)
            self._active_capsule = (False, False)
            self._refresh_capsule_highlights()
            self._animate_create_menu(False)
        else:
            self.settings_button.setChecked(False)
            self.last_create_page = index
            self.create_tab.setChecked(True)
            self._active_capsule = (True, False)
            self._refresh_capsule_highlights()
            self._animate_create_menu(True)

    def _show_create(self):
        index = self.last_create_page if self.last_create_page != 4 else 0
        self.nav.button(index).setChecked(True)
        self._navigate(index)
        self._animate_create_menu(True)

    def _show_library(self):
        self.nav.setExclusive(False)
        for i in (0, 1, 2, 3):
            self.nav.button(i).setChecked(False)
        self.nav.setExclusive(True)
        self.stack.fade_to(4)
        self._active_capsule = (False, True)
        self._refresh_capsule_highlights()
        self._animate_create_menu(False)

    def _run_skin_task(self, title, message, work, finished):
        if self._skin_task_worker is not None:
            return
        activity = SkinTaskActivity(title, message, self)
        activity.setWindowModality(Qt.WindowModality.WindowModal)
        worker = _SkinTaskWorker(work)
        self._skin_task_activity = activity
        self._skin_task_worker = worker
        self._skin_task_done = finished
        worker.signals.progress.connect(self._skin_task_progress)
        worker.signals.finished.connect(self._skin_task_finished)
        activity.show()
        QThreadPool.globalInstance().start(worker)

    def _skin_task_progress(self, message):
        if self._skin_task_activity is not None:
            self._skin_task_activity.message.setText(message)

    def _skin_task_finished(self, result):
        activity = self._skin_task_activity
        finished = self._skin_task_done
        self._skin_task_worker = self._skin_task_activity = self._skin_task_done = None
        if activity is not None:
            activity.accept()
            activity.deleteLater()
        finished(result)

    def _skin_import_candidate(self, folder, fallback_name):
        folder = Path(folder)
        ini_file = next((f for f in folder.iterdir() if f.is_file() and f.name.casefold() == "skin.ini"), None)
        ini = parse_ini(read_text(ini_file)) if ini_file else {}
        general = ini.get("general", {})
        colors = ini.get("colours", ini.get("colors", {}))
        combos = [parse_rgb(colors.get(f"combo{i}")) for i in range(1, 9)]
        combos = [color for color in combos if color] or DEFAULT_COMBOS
        groups = groups_for(folder, ini)
        spec = {
            "slots": {key: {name.casefold(): str(path) for name, path in files.items()}
                      for key, files in groups.items()},
            "combos": combos,
            "cursor_only": False,
        }
        image = _render_library_thumbnail(spec, (144, 96))
        return {
            "folder": folder,
            "fallback": fallback_name,
            "name": general.get("name") or fallback_name,
            "author": general.get("author", ""),
            "preview": image,
        }

    def _scan_skin_folder(self, folder):
        folder = Path(folder)

        def work(progress):
            progress("Locating skin folders…")
            folders = find_skin_folders(folder)
            candidates, errors = [], []
            total = len(folders)
            for index, skin_folder in enumerate(folders, 1):
                progress(f"Reading skin {index} of {total}: {skin_folder.name}")
                try:
                    candidates.append(self._skin_import_candidate(skin_folder, skin_folder.name))
                except Exception as ex:  # noqa: BLE001 - keep scanning remaining folders
                    errors.append(f"{skin_folder.name}: {ex}")
            return {"candidates": candidates, "errors": errors}

        def finished(result):
            if result.get("fatal"):
                show_message(self, APP_NAME, f"Couldn't read skins:\n{result['fatal']}", "warning")
                return
            self._select_and_import_skins(result["candidates"], errors=result["errors"])

        self._run_skin_task("Reading skins", "Locating folders and preparing skin previews…", work, finished)

    def _scan_osk_previews(self, paths):
        paths = [Path(path) for path in paths]
        tmp_dir = self.lib.tmp_dir

        def work(progress):
            candidates, cleanup_roots, errors = [], [], []
            try:
                for index, archive_path in enumerate(paths, 1):
                    progress(f"Reading skin {index} of {len(paths)}: {archive_path.name}")
                    stage = Path(tempfile.mkdtemp(dir=tmp_dir))
                    cleanup_roots.append(stage)
                    try:
                        with zipfile.ZipFile(archive_path) as archive:
                            safe_extract_zip(archive, stage)
                        folder = find_skin_root(stage)
                        candidates.append(self._skin_import_candidate(folder, archive_path.stem))
                    except Exception as ex:  # noqa: BLE001 - continue with the remaining archives
                        errors.append(f"{archive_path.name}: {ex}")
                return {"candidates": candidates, "cleanup_roots": cleanup_roots, "errors": errors}
            except Exception:
                for root in cleanup_roots:
                    shutil.rmtree(root, ignore_errors=True)
                raise

        def finished(result):
            if result.get("fatal"):
                show_message(self, APP_NAME, f"Couldn't read skins:\n{result['fatal']}", "warning")
                return
            self._select_and_import_skins(result["candidates"], result["cleanup_roots"], result["errors"])

        self._run_skin_task("Reading skins", "Extracting and preparing skin previews…", work, finished)

    def _select_and_import_skins(self, candidates, cleanup_roots=(), errors=()):
        failed = list(errors)
        if not candidates and not failed:
            failed.append("No skin folders containing skin.ini were found.")
        if candidates:
            dialog = SkinImportDialog(candidates, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                selected = dialog.selected_skins()
                if selected:
                    self._import_selected_skins(selected, cleanup_roots, failed)
                    return
        for root in cleanup_roots:
            shutil.rmtree(root, ignore_errors=True)
        if failed:
            show_message(self, APP_NAME, "Some skins couldn't be read:\n\n" + "\n".join(failed), "warning")

    def _import_selected_skins(self, skins, cleanup_roots=(), initial_errors=()):
        library_root = self.lib.root
        names = [skin["name"] for skin in skins]

        def work(progress):
            imported, failed = [], list(initial_errors)
            library = None
            try:
                library = Library(library_root, clear_tmp=False, rescan=False)
                for index, skin in enumerate(skins, 1):
                    progress(f"Importing skin {index} of {len(skins)}: {skin['name']}")
                    try:
                        library.import_folder(skin["folder"], skin["fallback"])
                        imported.append(skin["name"])
                    except Exception as ex:  # noqa: BLE001 - report individual import failures
                        failed.append(f"{skin['name']}: {ex}")
            finally:
                if library is not None:
                    library.db.close()
                for root in cleanup_roots:
                    shutil.rmtree(root, ignore_errors=True)
            return {"imported": imported, "failed": failed}

        def finished(result):
            if result.get("fatal"):
                failed = list(initial_errors) + [result["fatal"]]
                show_message(self, APP_NAME, "Some skins couldn't be imported:\n\n" + "\n".join(failed), "warning")
                return
            imported, failed = result["imported"], result["failed"]
            if imported:
                self.refresh_libraries()
                self.status(f"Imported {len(imported)} skin(s): " + ", ".join(imported))
            if failed:
                show_message(self, APP_NAME, "Some skins couldn't be imported:\n\n" + "\n".join(failed), "warning")

        self._run_skin_task("Importing skins", f"Importing {len(names)} selected skin(s)…", work, finished)

    def _default_stable_folder(self):
        saved = self.settings.get("stable_skins_folder", "")
        if saved and Path(saved).is_dir():
            return Path(saved)
        return default_stable_skins_dir()

    def _prompt_locate_stable(self):
        dialog = AppDialog("osu! stable not found", self)
        layout = QVBoxLayout(dialog.body)
        layout.setContentsMargins(24, 18, 24, 20)
        layout.setSpacing(16)
        label = QLabel("Unable to find osu! stable install. Locate folder manually?")
        label.setWordWrap(True)
        layout.addWidget(label)
        buttons = QHBoxLayout()
        buttons.addStretch()
        cancel = QPushButton("Cancel")
        cancel.clicked.connect(dialog.reject)
        buttons.addWidget(cancel)
        locate = QPushButton("Locate")
        locate.setObjectName("Primary")
        locate.clicked.connect(dialog.accept)
        buttons.addWidget(locate)
        layout.addLayout(buttons)
        dialog.setMinimumWidth(430)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def _choose_folder(self, stable=False):
        default = self._default_stable_folder()
        start = default if stable and default.is_dir() else Path.home()
        title = "Select osu! stable skins folder" if stable else "Select skin folder"
        folder = QFileDialog.getExistingDirectory(self, title, str(start))
        if not folder:
            return
        if stable:
            self.settings.set("stable_skins_folder", folder)
            self.settings_page.refresh()
        self._scan_skin_folder(folder)

    def _import_from_folder(self, stable=False):
        self._choose_folder(stable)

    def _import_stable_auto(self):
        folder = self._default_stable_folder()
        if folder.is_dir():
            self._scan_skin_folder(folder)
            return
        if self._prompt_locate_stable():
            self._choose_folder(stable=True)

    def choose_stable_skins_folder(self):
        self._choose_folder(stable=True)

    def open_data_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.lib.root.resolve())))

    def delete_library(self):
        if self._skin_task_worker is not None:
            return
        if not ask_question(
                self, APP_NAME,
                "Delete all imported skins and saved cursor assets? This cannot be undone. "
                "The current unsaved build will be reset; saved WIP projects and settings will be kept."):
            return
        library_root = self.lib.root
        self.lib.db.close()

        def work(progress):
            progress("Removing imported skins and saved cursor assets…")
            library = None
            try:
                library = Library(library_root, clear_tmp=False, rescan=False)
                library.clear_library()
                return {"cleared": True}
            finally:
                if library is not None:
                    library.db.close()

        def finished(result):
            try:
                self.lib = Library(library_root, clear_tmp=False, rescan=False)
            except Exception as ex:  # noqa: BLE001 - report database reopen errors
                show_message(self, APP_NAME, f"Couldn't reopen the library:\n{ex}", "critical")
                return
            if result.get("fatal"):
                show_message(self, APP_NAME, f"Couldn't delete the library:\n{result['fatal']}", "critical")
                return
            self.selected_skin = 0
            self.set_project(Project())
            self.library_page.refresh()
            self.settings_page.refresh()
            self.status("Library cleared. Saved WIP projects were kept.")

        self._run_skin_task("Deleting library", "Removing imported skins and saved cursor assets…", work, finished)

    def _import_osk_previews(self):
        paths, _ = QFileDialog.getOpenFileNames(self, "Choose osu! skin files", "", "osu! skins (*.osk *.zip)")
        if paths:
            self._scan_osk_previews(paths)

    def _build_page(self):
        page = QWidget()
        lay = QHBoxLayout(page)
        lay.setContentsMargins(22, 16, 22, 20)
        lay.setSpacing(18)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        inner = QWidget()
        iv = QVBoxLayout(inner)
        iv.setContentsMargins(4, 0, 4, 0)
        iv.setSpacing(12)
        header_row = QHBoxLayout()
        heading = QVBoxLayout()
        heading.setSpacing(3)
        page_title = QLabel("Build your skin")
        page_title.setObjectName("Big")
        page_subtitle = QLabel("Choose any tile to add or replace a part. Changes stay on your computer.")
        page_subtitle.setObjectName("Sub")
        page_subtitle.setWordWrap(True)
        heading.addWidget(page_title)
        heading.addWidget(page_subtitle)
        header_row.addLayout(heading, 1)
        self.build_count = QLabel("0 parts set")
        self.build_count.setObjectName("Badge")
        header_row.addWidget(self.build_count, 0, Qt.AlignmentFlag.AlignVCenter)
        import_skin = QPushButton("Import from…")
        import_skin.setObjectName("Primary")
        import_menu = QMenu(import_skin)
        import_menu.addAction(".osk file(s)…", self._import_osk_previews)
        import_menu.addAction("Folder…", lambda: self._import_from_folder(False))
        import_menu.addAction("osu! stable (auto-detect)", self._import_stable_auto)
        import_menu.addAction("osu! stable folder…", lambda: self._import_from_folder(True))
        import_skin.setMenu(import_menu)
        self.build_import_button = import_skin
        header_row.addWidget(import_skin, 0, Qt.AlignmentFlag.AlignVCenter)
        iv.addLayout(header_row)
        groups = {}
        for s in SLOTS:
            groups.setdefault(s.group, []).append(s)
        for g, slots in groups.items():
            if g == "HUD":
                continue
            row = QHBoxLayout()
            lbl = QLabel(g.upper())
            lbl.setObjectName("Section")
            row.addWidget(lbl)
            row.addStretch()
            if g == "Cursor":
                b = QPushButton("Recolor…")
                b.clicked.connect(lambda _=False: self.do_recolor())
                row.addWidget(b)
            if g == "Sounds":
                b1 = QPushButton("Swap ALL sounds…")
                b1.clicked.connect(lambda _=False: self.swap_sounds(False))
                b2 = QPushButton("Swap all hitsounds…")
                b2.clicked.connect(lambda _=False: self.swap_sounds(True))
                row.addWidget(b1)
                row.addWidget(b2)
            iv.addLayout(row)
            cg = CardGrid()
            for s in slots:
                cg.add_card(self.make_card(s))
            iv.addWidget(cg)
        iv.addStretch()
        scroll.setWidget(inner)
        # QScrollArea enables auto-fill on its child by default; that opaque fill masks the
        # animated root gradient and creates a hard seam at the viewport edge.
        inner.setAutoFillBackground(False)
        inner.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        scroll.viewport().setAutoFillBackground(False)
        scroll.viewport().setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        lay.addWidget(wrap_scroll(scroll), 3)

        panel = QFrame()
        panel.setObjectName("Panel")
        pv = QVBoxLayout(panel)
        pv.setContentsMargins(14, 12, 14, 14)
        pv.setSpacing(8)
        l1 = QLabel("Your hit circle")
        l1.setObjectName("Header")
        self.circle_view = CircleView(self.renderer)
        pv.addWidget(l1)
        pv.addWidget(self.circle_view, alignment=Qt.AlignmentFlag.AlignHCenter)
        l2 = QLabel("Gameplay preview")
        l2.setObjectName("Header")
        self.scene = ScenePreview(self.renderer)
        pv.addWidget(l2)
        pv.addWidget(self.scene, 1)
        lay.addWidget(panel, 2)
        return page

    def make_card(self, slot):
        c = SlotCard(slot)
        c.open_picker.connect(self.pick)
        c.cleared.connect(self.clear_slot)
        c.play.connect(self.play_slot)
        c.stopped.connect(lambda _k: self.player.stop())
        self.cards[slot.key] = c
        return c

    def update_play_buttons(self, *_):
        for k in SOUND_KEYS:
            card, b = self.cards.get(k), self.project.slots.get(k)
            seq = b.preview_sequence() if b else []
            if card:
                card.set_playing(bool(seq) and self.player.busy and self.player.group == str(seq[0]))

    # ---- state changes
    def status(self, msg):
        self.status_lbl.setText(msg)
        QTimer.singleShot(9000, lambda m=msg: self.status_lbl.setText("") if self.status_lbl.text() == m else None)

    # ---- window chrome: maximise / restore, rounded corners, edge resizing
    def toggle_max(self):
        self.showNormal() if self.isMaximized() else self.showMaximized()

    def changeEvent(self, e):
        if e.type() == QEvent.Type.WindowStateChange and hasattr(self, "btn_max"):
            self._apply_max_state()
        super().changeEvent(e)

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if hasattr(self, "btn_max"):
            self._apply_max_state()
        tour = getattr(self, "_tutorial_tour", None)
        if tour is not None:
            QTimer.singleShot(0, tour.refresh_layout)

    def _apply_max_state(self):
        m = self.isMaximized() or self.isFullScreen()
        if m == getattr(self, "_max_state", None):
            return
        self._max_state = m
        self.root.setProperty("maximized", m)
        self.root.update()
        self.btn_max.set_kind("restore" if m else "max")
        if m:
            self.unsetCursor()

    def _edges_at(self, p):
        m, edges = 7, None
        for cond, e in ((p.x() <= m, Qt.Edge.LeftEdge), (p.x() >= self.width() - m, Qt.Edge.RightEdge),
                        (p.y() <= m, Qt.Edge.TopEdge), (p.y() >= self.height() - m, Qt.Edge.BottomEdge)):
            if cond:
                edges = e if edges is None else edges | e
        return edges

    def _resize_cursor(self, edges):
        if edges is None:
            self.unsetCursor()
            return
        L, R, T, B = (bool(edges & x) for x in (Qt.Edge.LeftEdge, Qt.Edge.RightEdge, Qt.Edge.TopEdge, Qt.Edge.BottomEdge))
        if (L and T) or (R and B):
            self.setCursor(Qt.CursorShape.SizeFDiagCursor)
        elif (R and T) or (L and B):
            self.setCursor(Qt.CursorShape.SizeBDiagCursor)
        elif L or R:
            self.setCursor(Qt.CursorShape.SizeHorCursor)
        else:
            self.setCursor(Qt.CursorShape.SizeVerCursor)

    def _sync_capsule_glow_geometry(self, menu, glow_frame):
        pos = menu.mapTo(self.root, menu.rect().topLeft())
        glow_frame.setGeometry(pos.x(), pos.y(), menu.width(), menu.height())
        glow_frame.lower()

    def eventFilter(self, obj, ev):
        t = ev.type()
        if t in (QEvent.Type.Move, QEvent.Type.Resize, QEvent.Type.Show):
            if obj is getattr(self, "create_menu", None):
                self._sync_capsule_glow_geometry(self.create_menu, self.create_glow_frame)
            elif obj is getattr(self, "library_menu", None):
                self._sync_capsule_glow_geometry(self.library_menu, self.library_glow_frame)
        if (t in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonPress) and not self.isMaximized()
                and isinstance(obj, QWidget) and obj.window() is self):
            edges = self._edges_at(self.mapFromGlobal(ev.globalPosition().toPoint()))
            if t == QEvent.Type.MouseMove:
                if not (ev.buttons() & Qt.MouseButton.LeftButton):
                    self._resize_cursor(edges)
            elif ev.button() == Qt.MouseButton.LeftButton and edges is not None:
                h = self.windowHandle()
                if h:
                    h.startSystemResize(edges)
                    return True
        return super().eventFilter(obj, ev)

    def set_project(self, p, wip_name=""):
        self.project = p
        self.renderer.project = p
        self.wip_name = wip_name
        self.after_change()

    def after_change(self, skip_details=False, skip_hud=False, skip_playfield=False):
        for k, c in self.cards.items():
            c.refresh(self.project.slots.get(k))
        self.renderer.invalidate()
        fp = self.project.slots.get("followpoint")
        if fp and "followpoint" in self.cards:
            self.cards["followpoint"].box.show_pixmap(
                followpoint_pixmap(self.renderer, fp.files, None, (120, 120), fill_square=True,
                                   show_circles=False), full_bleed=True)
        self.circle_view.update()
        self.scene.update()
        self.hud.preview.update()
        if not skip_hud:
            self.hud.load()
        if skip_playfield:
            self.playfield.preview.update()
        else:
            self.playfield.load()
        self.wip_lbl.setText(f"WIP · {self.wip_name}" if self.wip_name else "Unsaved skin")
        if hasattr(self, "build_count"):
            filled = sum(1 for key in self.cards if self.project.slots.get(key))
            self.build_count.setText(f"{filled} / {len(self.cards)} parts set")
        if skip_details:
            self.details.preview_ini()
        else:
            self.details.load()
        if self.theme_name.startswith("Dynamic"):
            self.apply_theme()

    def refresh_libraries(self):
        self.library_page.refresh()

    def skin_selected(self, sid):
        self.selected_skin = sid
        if hasattr(self, "theme_box") and self.theme_name.startswith("Dynamic"):
            self.apply_theme()

    # ---- theme / volume
    def theme_combos(self):
        if self.selected_skin:
            s = self.lib.skin(self.selected_skin)
            if s and Library.skin_combos(s):
                return Library.skin_combos(s)
        return self.project.combos or None

    def apply_font(self, name=None):
        if name in self.font_families:
            self.font_name = name
            self.settings.set("font_family", name)
            apply_app_font(self.app, name, self.font_families)
            if hasattr(self, "settings_page"):
                self.settings_page.update_font_preview(name)

    def start_tutorial(self):
        if self._tutorial_tour is not None:
            self._tutorial_tour.show_step(0)
            return
        self._tutorial_tour = GuidedTutorial(self)

    def apply_theme(self, name=None):
        if isinstance(name, str) and name:
            self.theme_name = name
            self.settings.set("theme", name)
        t = resolve(self.theme_name, self.theme_combos(), self.app, self.sys_accent)
        apply_palette(self.app, t)
        self.app.setStyleSheet(build_qss(t))
        self.root.set_theme_colors(t)
        self._refresh_capsule_highlights(t)

    def _refresh_capsule_highlights(self, theme=None):
        if not hasattr(self, "create_glow"):
            return
        t = theme or resolve(self.theme_name, self.theme_combos(), self.app, self.sys_accent)
        accent = QColor(t["accent"])
        accent.setAlpha(125)
        for frame, effect, active in ((self.create_menu, self.create_glow, self._active_capsule[0]),
                                      (self.library_menu, self.library_glow, self._active_capsule[1])):
            frame.setProperty("active", active)
            frame.style().unpolish(frame)
            frame.style().polish(frame)
            effect.setColor(accent)
            effect.setBlurRadius(20 if active else 0)
            effect.setEnabled(active)
        for glow_frame, active in ((self.create_glow_frame, self._active_capsule[0]),
                                   (self.library_glow_frame, self._active_capsule[1])):
            glow_frame.setProperty("active", active)
            glow_frame.style().unpolish(glow_frame)
            glow_frame.style().polish(glow_frame)
        if hasattr(self, "library_page"):
            self.library_page._refresh_mode_capsules()

    def _volume_changed(self, v):
        self.player.set_volume(v)
        if v > 0:
            self.settings.set("volume", v)

    # ---- picking / swapping
    def pick(self, key):
        slot = SLOT_BY_KEY[key]
        dlg = PickerDialog(self.lib, slot, self.player, self)
        if not dlg.exec() or not dlg.result_bundle:
            return
        self.project.slots[key] = dlg.result_bundle
        if dlg.partner_bundle:
            self.project.slots["cursortrail"] = dlg.partner_bundle
        self.apply_number_spacing(key, dlg.result_bundle)
        if key == "followpoint" and dlg.result_bundle.meta.get("fps"):
            self.project.animation_fps = int(dlg.result_bundle.meta["fps"])     # AnimationFramerate from that skin
        self.after_change()
        if key in CURSOR_KEYS:
            self.prompt_save_cursor()

    def apply_number_spacing(self, key, b):
        """Digit sets come with the spacing (HitCircleOverlap etc.) their skin was designed for."""
        pr, m = self.project, b.meta or {}
        if "overlap" not in m:
            return
        if key == "hitnumbers":
            pr.hitcircle_overlap = int(m["overlap"])
        elif key == "scorenumbers":
            pr.score_overlap = int(m["overlap"])
            if "combonumbers" not in pr.slots and "combo_overlap" in m:
                pr.combo_overlap = int(m["combo_overlap"])
        elif key == "combonumbers":
            pr.combo_overlap = int(m["overlap"])
        else:
            return
        self.status(f"Number spacing set to match “{b.name}”. You can still change it on the HUD tab.")

    def clear_slot(self, key):
        if key in self.project.slots:
            del self.project.slots[key]
            self.after_change()

    def play_slot(self, key):
        b = self.project.slots.get(key)
        seq = b.preview_sequence() if b else []
        if seq:
            self.player.toggle(seq, str(seq[0]))

    def choose_skin(self, title):
        skins = self.lib.skins()
        if not skins:
            show_message(self, APP_NAME, "Import a skin first (Skin Library tab → Import .osk).")
            return None
        items = [f"{s['name']} — {s['author'] or 'unknown'}  (#{s['id']})" for s in skins]
        text, ok = get_item(self, title, "Choose a skin from your library:", items, 0)
        return skins[items.index(text)]["id"] if ok else None

    def swap_sounds(self, hitsounds_only):
        sid = self.choose_skin("Swap hitsounds from…" if hitsounds_only else "Swap ALL sounds from…")
        if not sid:
            return
        applied = cleared = 0
        for k in (["hitsounds"] if hitsounds_only else SOUND_KEYS):
            b = self.lib.skin_bundle(sid, k)
            if b:
                self.project.slots[k] = b
                applied += 1
            elif k in self.project.slots:
                del self.project.slots[k]
                cleared += 1
        self.after_change()
        extra = f" ({cleared} cleared: that skin doesn't include them)" if cleared else ""
        self.status(f"Applied {applied} sound set(s) from “{self.lib.skin(sid)['name']}”{extra}.")

    def use_skin_colors(self, sid):
        s = self.lib.skin(sid) if sid else None
        if not s:
            return
        self.project.combos = Library.skin_combos(s)
        sl = Library.skin_slider(s)
        self.project.slider_border, self.project.slider_track, self.project.slider_ball = (
            sl.get("border"), sl.get("track"), sl.get("ball"))
        for attr, val in Library.skin_fonts(s).items():
            setattr(self.project, attr, val)
        hud = Library.skin_hud(s)
        if hud:
            self.project.hud_layout = copy.deepcopy(hud)
        self.after_change()
        self.status(f"Copied colors, number spacing and HUD layout from “{s['name']}”.")

    def open_hud_editor(self):
        dlg = HudEditorDialog(self.project, self.renderer, self)
        if dlg.exec():
            self.project.hud_layout = dlg.data
            self.after_change(skip_details=True)
            self.status("HUD layout updated. It is saved with the skin as MainHUDComponents.json.")

    def open_number_generator(self):
        dlg = NumberGenDialog(self)
        if not dlg.exec():
            return
        kind, st = dlg.kind(), dlg.style()
        try:
            files = write_set(kind, st, self.lib.mkdtemp())
            aid = self.lib.add_bundle(kind, f"{st.family} (generated)", files, "Generated")
        except Exception as ex:
            show_message(self, APP_NAME, f"Couldn't generate the numbers:\n{ex}", "warning")
            return
        self.project.slots[kind] = self.lib.bundle(aid)
        if kind == "hitnumbers":
            self.project.hitcircle_overlap = 0
        else:
            self.project.score_overlap = 0
            if "combonumbers" not in self.project.slots:
                self.project.combo_overlap = 0
        self.after_change()
        self.status(f"Generated numbers from {st.family} and added them to your skin.")

    def use_skin_part(self, sid, part):
        """Copies one thing from a library skin into the build."""
        s = self.lib.skin(sid)
        if not s:
            return
        pr, name = self.project, s["name"]
        if part == "combos":
            pr.combos, what = list(Library.skin_combos(s)), "combo colors"
        elif part == "slider":
            sl = Library.skin_slider(s)
            pr.slider_border, pr.slider_track, pr.slider_ball = sl.get("border"), sl.get("track"), sl.get("ball")
            what = "slider colors"
        elif part == "spacing":
            for attr, val in Library.skin_fonts(s).items():
                setattr(pr, attr, val)
            what = "number spacing"
        elif part == "hud":
            hud = Library.skin_hud(s)
            if not hud:
                show_message(self, APP_NAME, "That skin doesn't include a HUD layout (MainHUDComponents.json).")
                return
            pr.hud_layout, what = copy.deepcopy(hud), "HUD layout"
        elif part == "cursor":
            c, t = self.lib.skin_bundle(sid, "cursor"), self.lib.skin_bundle(sid, "cursortrail")
            if not (c or t):
                show_message(self, APP_NAME, "That skin has no cursor images.")
                return
            for key, b in (("cursor", c), ("cursortrail", t)):
                if b:
                    pr.slots[key] = b
            what = "cursor and trail"
        elif part == "results":
            b = self.lib.skin_bundle(sid, "results")
            if not b:
                show_message(self, APP_NAME, "That skin has no results screen images.")
                return
            pr.slots["results"], what = b, "results screen"
        elif part == "sounds":
            found = [(k, self.lib.skin_bundle(sid, k)) for k in SOUND_KEYS]
            found = [(k, b) for k, b in found if b]
            if not found:
                show_message(self, APP_NAME, "That skin has no sounds.")
                return
            for k, b in found:
                pr.slots[k] = b
            what = "sounds"
        else:
            return
        self.after_change()
        self.status(f"Using the {what} from “{name}”.")

    def use_skin_as_base(self, sid):
        """Starts the build from a library skin: all its parts, skin.ini, colors, spacing and HUD layout."""
        s = self.lib.skin(sid)
        if not s:
            return
        if (self.project.slots or self.project.ini_override is not None) and not ask_question(
                self, APP_NAME, f"Use “{s['name']}” as your base skin?\n\nThis replaces your current parts, colors, "
                "skin.ini and HUD layout with that skin's. Unsaved changes will be lost."):
            return
        pr = Project()
        for slot in SLOTS:
            b = self.lib.skin_bundle(sid, slot.key)
            if b:
                pr.slots[slot.key] = b
        pr.name, pr.author = s["name"], s["author"] or ""
        pr.combos = list(Library.skin_combos(s))
        sl = Library.skin_slider(s)
        pr.slider_border, pr.slider_track, pr.slider_ball = sl.get("border"), sl.get("track"), sl.get("ball")
        for attr, val in Library.skin_fonts(s).items():
            setattr(pr, attr, val)
        pr.animation_fps = Library.skin_fps(s)
        hud = Library.skin_hud(s)
        pr.hud_layout = copy.deepcopy(hud) if hud else None
        pr.hidden, pr.border = set(self.project.hidden), copy.deepcopy(self.project.border)   # keep your own choices
        pr.base_dir = self.lib.skin_folder(sid)                      # all the skin's other files too
        pr.base_slots = set(pr.slots)
        ini = Library.skin_ini(s)
        if ini:                      # the skin's own skin.ini, minus number-folder prefixes (numbers are normalized)
            pr.ini_override = patch_ini(ini, {("Fonts", "HitCirclePrefix"): None, ("Fonts", "ScorePrefix"): None,
                                              ("Fonts", "ComboPrefix"): None})
        self.set_project(pr, "")
        note = "" if (ini and pr.base_dir) else " (re-import this skin to also bring its full skin.ini and every file)"
        self.status(f"Started from “{s['name']}”: {len(pr.slots)} parts plus all its other files" + note + ".")

    def apply_cursor(self, aid):
        b = self.lib.bundle(aid)
        if not b:
            return
        self.project.slots["cursor"] = b
        t = self.lib.partner_bundle(aid)
        if t:
            self.project.slots["cursortrail"] = t
        self.after_change()
        self.status(f"Using cursor “{b.name}”.")

    def do_recolor(self):
        if not any(k in self.project.slots for k in CURSOR_KEYS):
            show_message(self, APP_NAME, "Pick a cursor or cursor trail first, then recolor it.")
            return
        dlg = RecolorDialog(self.project, self)
        if not dlg.exec():
            return
        spec, flags = dlg.spec(), dlg.flags()
        for key in CURSOR_KEYS:
            b = self.project.slots.get(key)
            rec, scale = flags.get(key, (False, 1.0))
            resized = abs(scale - 1.0) > 0.005
            if b and (rec or resized):
                files = recolor_files(b.files, spec, self.lib.mkdtemp(), rec, scale)
                tag = " + ".join(t for t in ("recolor" if rec else "", f"{round(scale * 100)}%" if resized else "") if t)
                self.project.slots[key] = Bundle(key, f"{b.name} ({tag})", files, None, "Recolored")
        self.after_change()
        self.prompt_save_cursor()

    def prompt_save_cursor(self):
        """Offer to save a new cursor/trail to the database unless a matching one already exists."""
        c, t = self.project.slots.get("cursor"), self.project.slots.get("cursortrail")
        pending = []
        for b in (c, t):
            if b and b.asset_id is None:
                row = self.lib.find_by_hash(b.slot, files_hash(b.files))
                if row:
                    b.asset_id = row["id"]
                else:
                    pending.append(b)
        if not pending:
            return
        name, ok = get_text(self, "Save cursor to database?",
                            "This cursor isn't in your cursor database yet.\n"
                            "Name it to save it, or cancel to skip:", text=pending[0].name)
        if ok and name.strip():
            for b in pending:
                b.asset_id = self.lib.add_bundle(b.slot, name.strip(), b.files, b.source or "Custom")
            if c and t and c.asset_id and t.asset_id:
                self.lib.set_partner(c.asset_id, t.asset_id)
            self.library_page.refresh()
            self.status("Saved to the cursor database.")

    # ---- import / WIP / export
    def import_paths(self, paths):
        paths = [Path(path) for path in paths]
        library_root = self.lib.root

        def work(progress):
            imported, failed = [], []
            library = None
            try:
                library = Library(library_root, clear_tmp=False, rescan=False)
                for index, path in enumerate(paths, 1):
                    progress(f"Importing skin {index} of {len(paths)}: {path.name}")
                    try:
                        library.import_osk(path)
                        imported.append(path.stem)
                    except Exception as ex:  # noqa: BLE001 - report individual archive failures
                        failed.append(f"{path.name}: {ex}")
            finally:
                if library is not None:
                    library.db.close()
            return {"imported": imported, "failed": failed}

        def finished(result):
            if result.get("fatal"):
                show_message(self, APP_NAME, f"Couldn't import skins:\n{result['fatal']}", "warning")
                return
            imported, failed = result["imported"], result["failed"]
            if imported:
                self.refresh_libraries()
                self.status(f"Imported {len(imported)} skin(s): " + ", ".join(imported))
            if failed:
                show_message(self, APP_NAME, "Some skins couldn't be imported:\n\n" + "\n".join(failed), "warning")

        if paths:
            self._run_skin_task("Importing skins", f"Importing {len(paths)} skin(s)…", work, finished)

    def new_project(self):
        if self.project.slots and not ask_question(self, APP_NAME, "Start a new skin? Unsaved changes will be lost."):
            return
        self.set_project(Project())

    def open_wip_menu(self):
        m = QMenu(self)
        wips = list_wips(self.lib.wip_dir)
        if not wips:
            m.addAction("(no saved WIPs yet)").setEnabled(False)
        for w in wips[:25]:
            m.addAction(w.stem if w.is_file() else w.name, lambda checked=False, p=w: self.open_wip(p))
        m.addSeparator()
        m.addAction("Browse for WIP folder…", self.browse_wip_folder)
        m.addAction("Browse for WIP .zip…", self.browse_wip_zip)
        m.exec(self.btn_open.mapToGlobal(self.btn_open.rect().bottomLeft()))

    def browse_wip_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Open WIP folder", str(self.lib.wip_dir))
        if d:
            self.open_wip(Path(d))

    def browse_wip_zip(self):
        f, _ = QFileDialog.getOpenFileName(self, "Open WIP zip", str(self.lib.wip_dir), "Zip files (*.zip)")
        if f:
            self.open_wip(Path(f))

    def open_wip(self, path):
        try:
            p = Project.load_wip(path, self.lib.tmp_dir, self.lib.root / "skins")
        except Exception as ex:
            show_message(self, APP_NAME, f"Couldn't open that WIP:\n{ex}", "warning")
            return
        self.set_project(p, path.stem if path.is_file() else path.name)
        self.status(f"Opened {path.name}")

    def save_wip(self):
        dlg = SaveWipDialog(self.wip_name, self)
        if not dlg.exec():
            return
        try:
            out = self.project.save_wip(self.lib.wip_dir, dlg.name(), dlg.zipped(), self.lib.tmp_dir)
        except Exception as ex:
            show_message(self, APP_NAME, f"Couldn't save:\n{ex}", "critical")
            return
        self.wip_name = out.stem if out.is_file() else out.name
        self.after_change(skip_details=True)
        self.status(f"Saved WIP to {out}")

    def export_osk(self):
        default = safe_name(self.project.name) or "Untitled skin"
        path, _ = QFileDialog.getSaveFileName(self, "Export skin", str(Path.home() / f"{default}.osk"),
                                              "osu! skin (*.osk)")
        if not path:
            return
        if not path.lower().endswith(".osk"):
            path += ".osk"
        try:
            self.project.export_osk(Path(path))
        except Exception as ex:
            show_message(self, APP_NAME, f"Couldn't export:\n{ex}", "critical")
            return
        self.status(f"Exported {path}")

    # ---- drag & drop .osk files
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() and any(u.toLocalFile().lower().endswith((".osk", ".zip")) for u in e.mimeData().urls()):
            e.acceptProposedAction()

    def dropEvent(self, e):
        paths = [u.toLocalFile() for u in e.mimeData().urls() if u.toLocalFile().lower().endswith((".osk", ".zip"))]
        if paths:
            self.import_paths(paths)
