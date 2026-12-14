"""Load the supplied studio icon and generate its packaged PNG/ICO variants."""
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QPixmap

ICON_SOURCE = Path(__file__).with_name("new_icon.png")


def make_logo(size: int = 256) -> QPixmap:
    """Return the studio artwork scaled smoothly for UI or window-icon use."""
    source = QPixmap(str(ICON_SOURCE))
    if source.isNull():
        raise FileNotFoundError(f"Studio icon not found: {ICON_SOURCE}")
    return source.scaled(size, size, Qt.AspectRatioMode.KeepAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)


if __name__ == "__main__":
    from PySide6.QtGui import QGuiApplication

    app = QGuiApplication([])
    logo = make_logo(256)
    base = Path(__file__).parent
    if not logo.save(str(base / "icon.png")):
        raise RuntimeError("Could not write icon.png")
    if not logo.save(str(base / "icon.ico")):
        raise RuntimeError("Could not write icon.ico")
    print("Wrote icon.png and icon.ico from new_icon.png")
