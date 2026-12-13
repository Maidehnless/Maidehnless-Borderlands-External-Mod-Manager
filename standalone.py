"""Entry point for the portable desktop build."""

import sys
import tempfile
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QPixmap
from PySide6.QtWidgets import QApplication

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
    if sys.argv[1:] == ["--smoke-test"]:
        sys.exit(smoke_test())
    main()
