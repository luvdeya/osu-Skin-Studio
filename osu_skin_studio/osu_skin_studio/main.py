"""osu! Skin Studio - offline osu! skin mixer. Run with:  python main.py"""
import sys


def main():
    from PySide6.QtGui import QPalette
    from PySide6.QtWidgets import QApplication

    if sys.platform.startswith("win"):
        try:
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("osu.skin.library.app")
        except Exception:
            pass
    app = QApplication(sys.argv)
    app.setApplicationName("osu! Skin Studio")
    try:                                   # remember the system accent color before we restyle the app
        sys_accent = app.palette().color(QPalette.ColorRole.Accent)
    except Exception:
        sys_accent = None
    app.setStyle("Fusion")

    from ui import MainWindow
    win = MainWindow(app, sys_accent)
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
