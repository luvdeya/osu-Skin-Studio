"""Theme palettes and the Qt style sheet generator."""
from __future__ import annotations

import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette

THEME_NAMES = ["osu! Dark", "Dark", "Rose Dark", "Ocean Dark", "Amethyst Dark", "Light", "Grey Scale", "osu! Colors", "Match Windows", "Dynamic (skin colors)"]
BUNDLED_FONT_FILES = {
    "Inter": "Inter-Variable.ttf",
    "Source Sans 3": "SourceSans3-Variable.ttf",
}
_registered_fonts = None

BASE = {
    "osu! Dark": dict(bg1="#191a20", bg2="#17151d", bg3="#211821", panel="#22242b", panel2="#2a2c34", text="#f5f6fa", sub="#a0a3b0",
                      accent="#ff66aa", accent2="#ee579f", border="#343640", side="#14151a", onacc="#ffffff"),
    "Dark": dict(bg1="#17202b", bg2="#10151e", bg3="#18212b", panel="#202b38", panel2="#283442", text="#eff4fa", sub="#a4b3c2",
                 accent="#68a9ff", accent2="#5bd2cc", border="#364557", side="#111821"),
    "Rose Dark": dict(bg1="#29141f", bg2="#160f19", bg3="#311523", panel="#251923", panel2="#30202c", text="#fff0f4", sub="#c0a5b1",
                      accent="#ff789c", accent2="#ffaf87", border="#49303f", side="#1b1018"),
    "Ocean Dark": dict(bg1="#10232b", bg2="#10151f", bg3="#0c2d36", panel="#182a34", panel2="#203640", text="#eaf7f7", sub="#9db7bf",
                       accent="#56d6c8", accent2="#65a9ff", border="#30434e", side="#0c1a22"),
    "Amethyst Dark": dict(bg1="#211729", bg2="#13121c", bg3="#2b1a37", panel="#251f30", panel2="#30283d", text="#f5efff", sub="#b3a5c4",
                          accent="#ba8cff", accent2="#ff7db7", border="#43364f", side="#17131f"),
    "Light": dict(bg1="#f4f5f8", bg2="#eef0f4", bg3="#e9e9f2", panel="#ffffff", panel2="#f1f2f6", text="#23252d", sub="#727683",
                  accent="#df438d", accent2="#9859dc", border="#dfe1e8", side="#eaecf1"),
    "Grey Scale": dict(bg1="#151515", bg2="#202020", bg3="#292929", panel="#1e1e1e", panel2="#2a2a2a", text="#ededed", sub="#9b9b9b",
                       accent="#dcdcdc", accent2="#8e8e8e", border="#3b3b3b", side="#101010"),
    "osu! Colors": dict(bg1="#1b0f24", bg2="#251331", bg3="#341641", panel="#2a1a38", panel2="#37214a", text="#f6eefa", sub="#b9a3c9",
                        accent="#ff66aa", accent2="#66ccff", border="#4a2f63", side="#150b1d"),
}


def mix(a: str, b: str, t: float) -> str:
    A, B = QColor(a), QColor(b)
    return QColor(round(A.red() + (B.red() - A.red()) * t), round(A.green() + (B.green() - A.green()) * t),
                  round(A.blue() + (B.blue() - A.blue()) * t)).name()


def rgba(c: str, a: float) -> str:
    q = QColor(c)
    return f"rgba({q.red()},{q.green()},{q.blue()},{int(a * 255)})"


def text_on(c: str) -> str:
    return "#111118" if QColor(c).lightness() > 150 else "#ffffff"


def resolve(name: str, combos=None, app=None, sys_accent=None) -> dict:
    if name in BASE:
        return dict(BASE[name])
    if name == "Match Windows":
        dark = True
        try:
            dark = app.styleHints().colorScheme() != Qt.ColorScheme.Light
        except Exception:
            pass
        t = dict(BASE["Dark" if dark else "Light"])
        if sys_accent is not None and sys_accent.isValid():
            t["accent"] = sys_accent.name()
            t["accent2"] = mix(t["accent"], "#ffffff" if dark else "#000000", 0.28)
        return t
    cols = [QColor(*c).name() for c in (combos or [])] or ["#ff66aa", "#66ccff"]
    c1 = cols[0]
    c2 = cols[1] if len(cols) > 1 else mix(c1, "#ffffff", 0.35)
    t = dict(BASE["Dark"])
    t.update(bg1=mix("#0f0f14", c1, .16), bg2=mix("#0f0f14", c2, .22), bg3=mix("#11111a", c2, .24),
             panel=mix("#17171e", c1, .10), panel2=mix("#1f1f28", c1, .16),
             border=mix("#2c2c38", c1, .35), side=mix("#0b0b10", c1, .12), accent=c1, accent2=c2)
    return t


def register_bundled_fonts() -> dict[str, str]:
    """Register app-shipped fonts, independent of fonts installed in the host OS."""
    global _registered_fonts
    if _registered_fonts is not None:
        return dict(_registered_fonts)

    root = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent))
    font_dir = root / "assets" / "fonts"
    registered = {}
    for name, filename in BUNDLED_FONT_FILES.items():
        path = font_dir / filename
        if not path.is_file():
            continue
        font_id = QFontDatabase.addApplicationFont(str(path))
        families = QFontDatabase.applicationFontFamilies(font_id) if font_id >= 0 else []
        if families:
            registered[name] = families[0]
    _registered_fonts = registered
    return dict(registered)


def apply_app_font(app, name: str, families: dict[str, str]):
    """Apply a registered bundled font by its Settings label."""
    family = families.get(name)
    if family:
        app.setFont(QFont(family))


def apply_palette(app, t: dict):
    p = QPalette()
    R, G = QPalette.ColorRole, QPalette.ColorGroup
    for role, key in ((R.Window, "bg1"), (R.WindowText, "text"), (R.Base, "panel2"), (R.AlternateBase, "panel"),
                      (R.Mid, "border"), (R.Text, "text"), (R.Button, "panel"), (R.ButtonText, "text"),
                      (R.ToolTipBase, "panel"),
                      (R.ToolTipText, "text"), (R.Highlight, "accent"), (R.PlaceholderText, "sub"),
                      (R.Link, "accent")):
        p.setColor(role, QColor(t[key]))
    p.setColor(R.HighlightedText, QColor(t.get("onacc") or text_on(t["accent"])))
    for role in (R.Text, R.WindowText, R.ButtonText):
        p.setColor(G.Disabled, role, QColor(t["sub"]))
    app.setPalette(p)


_QSS = """
* { font-size: 13px; }
QWidget { color: $text; }
QMainWindow { background: transparent; }
QDialog, QMessageBox, QInputDialog { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 $bg1, stop:1 $bg2); }
#AppDialog { background: transparent; }
#DialogFrame { background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 $bg1, stop:1 $bg2); border: 1px solid $border; border-radius: 16px; }
#DialogBar { background: transparent; }
#Root { background: transparent; border: none; border-radius: 14px; }
#Root[maximized="true"] { border: none; border-radius: 0px; }
#TitleBar { background: transparent; }
#Sidebar { background: $side; border: none; border-right: 1px solid $border; border-top-left-radius: 13px; border-bottom-left-radius: 13px; }
#Sidebar[maximized="true"] { border-radius: 0px; }
QLabel { background: transparent; }
#Header { font-size: 15px; font-weight: 700; }
#Title { font-size: 17px; font-weight: 750; }
#BrandTitle { font-size: 15px; font-weight: 720; letter-spacing: 0.2px; }
#HeaderDivider { background: $border; }
#Big { font-size: 25px; font-weight: 750; }
#Sub { color: $sub; font-size: 12px; }
#Section { color: $sub; font-size: 10px; font-weight: 700; letter-spacing: 1px; }
#Badge { background: $panel2; border: 1px solid $border; border-radius: 9px; padding: 5px 9px; }

QFrame#Card { background: $panel; border: 1px solid $border; border-radius: 13px; }
QFrame#Card:hover, QFrame#Card[hovered="true"] { background: $panel_accent; border: 1px solid $accent; }
QFrame#SettingsCard { background: $panel; border: 1px solid $border; border-radius: 13px; }
QFrame#SettingsCard:hover { background: $panel; border-color: $border; }
QLabel#FontPreview { background: $panel2; border: 1px solid $border; border-radius: 10px; padding: 9px 12px; font-size: 22px; }
QFrame#Panel { background: $panel; border: 1px solid $border; border-radius: 15px; }
QFrame#Inset { background: $panel_lo; border: 1px solid $border; border-radius: 12px; }
QProgressBar#SkinTaskProgress { background: $bg2; border: none; border-radius: 5px; }
QProgressBar#SkinTaskProgress::chunk { background: $accent; border-radius: 5px; }

QPushButton { background: $panel2; border: 1px solid $border; border-radius: 9px; padding: 8px 13px; }
QPushButton:hover { background: $panel2_hi; border: 1px solid $acc30; }
QPushButton:pressed { background: $panel; }
QPushButton:disabled { color: $sub; background: $panel; }
QPushButton#CursorPreviewPill { background: $panel2; border: 1px solid $border; border-radius: 13px; text-align: left; padding: 0; }
QPushButton#CursorPreviewPill:hover { background: $panel2_hi; border-color: $accent; }
QLabel#CursorPreviewImage { background: $panel; border: 1px solid $border; border-radius: 10px; }
QPushButton:checked { background: $acc14; border: 1px solid $accent; }
QPushButton#Primary { background: $accent; border: 1px solid $accent; color: $onacc; font-weight: 700; border-radius: 10px; padding: 9px 17px; }
QPushButton#Primary:hover { background: $accent2; border-color: $accent2; }
QPushButton::menu-indicator { image: none; width: 0px; }
QPushButton#Primary:disabled { background: $panel2; color: $sub; border-color: $border; }
QPushButton#SettingsAction:hover { background: $acc14; border-color: $acc30; color: $text; }
QPushButton#Danger { color: #e4777b; border-color: #77474b; }
QPushButton#Danger:hover { background: rgba(190, 63, 71, 0.16); border-color: #e4777b; }
QPushButton#Nav { text-align: left; padding: 10px 14px; border: 1px solid transparent; border-radius: 9px; background: transparent; font-size: 13px; color: $sub; }
QPushButton#Nav:hover { background: $acc14; color: $text; border: 1px solid transparent; }
QPushButton#Nav:checked { background: $acc14; color: $accent; font-weight: 700; border: 1px solid $acc30; }
QFrame#CreateMenu, QFrame#LibraryMenu { background: transparent; border: 1px solid $border; border-radius: 13px; }
QFrame#CreateMenu[active="true"], QFrame#LibraryMenu[active="true"] { background: transparent; border-color: $acc30; }
QFrame#CreateMenuGlow, QFrame#LibraryMenuGlow, QFrame#LibraryModeGlow { background: $bg1; border: none; border-radius: 13px; }
QFrame#LibraryModeCapsule { background: transparent; border: 1px solid $border; border-radius: 13px; }
QFrame#LibraryModeCapsule[active="true"] { border-color: $acc30; }
QPushButton#LibraryModeTab { background: transparent; border: 1px solid transparent; border-radius: 10px; padding: 9px 19px; color: $sub; font-weight: 650; }
QPushButton#LibraryModeTab:hover, QPushButton#LibraryModeTab:checked { background: transparent; border-color: transparent; color: $text; }
QPushButton#TopTab { background: transparent; border: 1px solid transparent; border-radius: 10px; padding: 9px 21px; color: $sub; font-weight: 650; }
QPushButton#TopTab:hover { background: $acc14; border-color: transparent; color: $text; }
QPushButton#TopTab:checked { background: transparent; color: $text; border: 1px solid transparent; }
QPushButton#LibraryTab { background: transparent; border: 1px solid transparent; border-radius: 10px; padding: 11px 21px; color: $sub; font-weight: 650; }
QPushButton#LibraryTab:hover { background: transparent; color: $text; }
QPushButton#LibraryTab:checked { background: transparent; border-color: transparent; color: $text; }
QPushButton#CreateRootTab { background: transparent; border: 1px solid transparent; border-radius: 10px; padding: 9px 19px; color: $sub; font-weight: 650; }
QPushButton#CreateRootTab:hover { background: transparent; color: $text; }
QPushButton#CreateRootTab:checked { background: transparent; border-color: transparent; color: $text; }
QPushButton#CreatePageTab { background: transparent; border: 1px solid transparent; border-radius: 9px; padding: 11px 13px; color: $sub; font-weight: 650; }
QPushButton#CreatePageTab:hover { background: $acc14; color: $text; }
QPushButton#CreatePageTab:checked { background: $acc14; border-color: $acc30; color: $accent; }
QPushButton#SettingsButton { background: $panel2; border: 1px solid $border; border-radius: 8px; padding: 0; color: $sub; font-size: 15px; font-weight: 700; }
QPushButton#SettingsButton:hover { background: $acc14; border-color: $acc30; color: $text; }
QPushButton#SettingsButton:checked { background: $acc14; border-color: $acc30; color: $accent; }
QPushButton:focus, QToolButton:focus { border: 1px solid $accent; }
QCheckBox { spacing: 8px; }
QCheckBox::indicator { width: 17px; height: 17px; border-radius: 5px; border: 1px solid $border; background: $panel2; }
QCheckBox::indicator:hover { border-color: $accent; }
QCheckBox::indicator:checked { background: $accent; border-color: $accent; }
QToolButton#Mini { background: $panel2; border: 1px solid transparent; border-radius: 8px; padding: 3px 9px; }
QToolButton#Mini:hover { background: $panel2_hi; border: 1px solid $acc30; }
QToolButton#Volume, QToolButton#Volume:hover, QToolButton#Volume:focus { background: transparent; border: 1px solid transparent; border-radius: 0px; }

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit { background: $panel2; border: 1px solid $border; border-radius: 9px; padding: 7px 10px; selection-background-color: $accent; selection-color: $onacc; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus, QPlainTextEdit:focus { border: 1px solid $accent; }
QPlainTextEdit { font-family: "Cascadia Mono", Consolas, "Courier New", monospace; font-size: 12px; border-radius: 14px; padding: 10px; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox QAbstractItemView { background: $panel; border: 1px solid $border; border-radius: 8px; selection-background-color: $accent; selection-color: $onacc; outline: none; }
QComboBox#ThemePicker { padding-left: 12px; padding-right: 8px; }
QFrame#ThemePopupFrame { background: transparent; border: none; }
QComboBox#ThemePicker QAbstractItemView#ThemePickerPopup { background: transparent; border: none; border-radius: 12px; padding: 5px; selection-background-color: transparent; selection-color: $text; outline: none; }
QComboBox#ThemePicker QAbstractItemView#ThemePickerPopup QWidget#qt_scrollarea_viewport { background: transparent; border: none; }
QComboBox#ThemePicker QAbstractItemView#ThemePickerPopup::item { min-height: 26px; padding: 4px 8px; border: none; }
QComboBox#ThemePicker QAbstractItemView#ThemePickerPopup::item:selected, QComboBox#ThemePicker QAbstractItemView#ThemePickerPopup::item:hover { background: transparent; color: $text; }
QListWidget { background: transparent; border: none; outline: none; }
QListWidget::item { border-radius: 10px; padding: 6px; border: 1px solid transparent; }
QListWidget::item:hover { background: $acc14; }
QListWidget::item:selected { background: $acc30; border: 1px solid $accent; color: $text; }
QScrollArea { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar::handle:vertical { background: $border; border-radius: 4px; min-height: 30px; }
QScrollBar::handle:vertical:hover { background: $accent; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle:horizontal { background: $border; border-radius: 4px; min-width: 30px; }
QScrollBar::handle:horizontal:hover { background: $accent; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }
QSlider::groove:horizontal { height: 5px; background: $panel2; border-radius: 2px; }
QSlider::sub-page:horizontal { background: qlineargradient(x1:0,y1:0,x2:1,y2:0, stop:0 $accent, stop:1 $accent2); border-radius: 2px; }
QSlider::handle:horizontal { background: $text; width: 14px; height: 14px; margin: -5px 0; border-radius: 7px; }
QSlider::groove:vertical { width: 5px; background: $panel2; border-radius: 2px; }
QSlider::add-page:vertical { background: qlineargradient(x1:0,y1:0,x2:0,y2:1, stop:0 $accent2, stop:1 $accent); border-radius: 2px; }
QSlider::sub-page:vertical { background: $panel2; border-radius: 2px; }
QSlider::handle:vertical { background: $text; width: 14px; height: 14px; margin: 0 -5px; border-radius: 7px; }
QToolTip { background: $panel; color: $text; border: 1px solid $border; border-radius: 6px; padding: 5px 8px; }
QMenu { background: $panel; border: 1px solid $border; border-radius: 10px; padding: 6px; }
QMenu::item { padding: 7px 20px; border-radius: 7px; }
QMenu::item:selected { background: $accent; color: $onacc; }
QStatusBar { background: transparent; color: $sub; }
"""


def build_qss(t: dict) -> str:
    d = dict(t)
    d.setdefault("bg3", t["bg2"])
    d["onacc"] = t.get("onacc") or text_on(t["accent"])
    d["panel_hi"] = mix(t["panel"], t["text"], 0.05)
    d["panel_lo"] = mix(t["panel"], t["bg1"], 0.5)
    d["panel_accent"] = mix(t["panel"], t["accent"], 0.24)
    d["panel2_hi"] = mix(t["panel2"], t["text"], 0.08)
    d["acc14"] = rgba(t["accent"], .14)
    d["acc30"] = rgba(t["accent"], .30)
    d["acc2_14"] = rgba(t["accent2"], .14)
    s = _QSS
    for k in sorted(d, key=len, reverse=True):
        s = s.replace("$" + k, d[k])
    return s
