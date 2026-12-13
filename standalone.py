"""Entry point for the portable desktop build."""

import sys
import tempfile
from contextlib import suppress
from pathlib import Path

import psutil
from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication, QMessageBox

import desktop_update
import packages as pkg
from main import DATA, Window, main
from widgets import ROOT


def smoke_test():
    """Test the frozen UI in isolation. Skip Steam, downloads and real profiles."""
    if DATA != Path(sys.executable).resolve().parent / "Data":
        return 2
    app = QApplication([])
    for name in (
        "49520.jpg",
        "261640.jpg",
        "1712840.jpg",
        "back.webp",
        "forward.webp",
        "refresh.webp",
    ):
        if QPixmap(str(ROOT / "icons" / name)).isNull():
            return 3
    with tempfile.TemporaryDirectory() as folder:
        window = Window(Path(folder), auto=False)
        window.tab(3)
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        window.browser.page.internal = True

        def loaded(ok):
            app.exit(0 if ok and window.install_sdk.isVisible() else 4)

        window.browser.view.loadFinished.connect(loaded)
        QTimer.singleShot(
            0, lambda: window.browser.view.setHtml("<p>MBEMM browser test</p>")
        )
        QTimer.singleShot(30000, lambda: app.exit(5))
        result = app.exec()
        window.close()
        app.processEvents()
        return result


if __name__ == "__main__":
    args = sys.argv[1:]
    if args and args[0] == "--smoke-test":
        if len(args) > 1 and args[1] != pkg.VERSION:
            sys.exit(6)
        sys.exit(smoke_test())
    if len(args) == 2 and args[0] == "--apply-update":
        try:
            desktop_update.finish_install(int(args[1]))
        except Exception as exc:  # noqa: BLE001 - report errors before the normal UI starts
            app = QApplication([])
            QMessageBox.critical(
                None,
                "MBEMM update failed",
                f"{exc}\nThe update did not complete. Your profiles remain in Data. Reopen MBEMM or extract the downloaded ZIP into a fresh folder.",
            )
            sys.exit(1)
        sys.exit(0)
    if len(args) == 4 and args[0] == "--updated":
        with suppress(OSError, ValueError, psutil.Error):
            desktop_update.cleanup_install(DATA, int(args[1]), args[2], args[3])
    main()
