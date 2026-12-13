"""Exercise Qt window placement without a real monitor, game or Steam session."""

import json
import os
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import patch

from PySide6.QtCore import QEvent
from PySide6.QtWidgets import QApplication

from main import Window


class PlacementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        screens = [
            {"name": "Desk", "x": 0, "y": 0, "width": 1920, "height": 1080},
            {"name": "Left", "x": -2560, "y": 0, "width": 2560, "height": 1440},
        ]
        with (
            tempfile.TemporaryDirectory() as tmp,
            chdir(tmp),
            patch.dict(
                os.environ, {"QT_QPA_PLATFORM": "offscreen:configfile=screens.json"}
            ),
        ):
            Path("screens.json").write_text(json.dumps({"screens": screens}))
            cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.data = Path(tmp.name)
        self.file = self.data / "settings.json"
        self.file.write_text(json.dumps({"last": "261640"}))

    def open_window(self):
        w = Window(self.data, auto=False)
        w.show()
        self.app.processEvents()
        self.addCleanup(self.app.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(w.deleteLater)
        self.addCleanup(self.app.sendPostedEvents, None, QEvent.DeferredDelete)
        self.addCleanup(w.close)
        return w

    def test_position_size_and_last_game(self):
        w = self.open_window()
        w.resize(1320, 805)
        w.move(-2220, 149)
        self.app.processEvents()
        pos, size = w.pos(), w.size()
        self.assertEqual(w.screen().name(), "Left")
        w.close()
        for _ in range(2):
            restored = self.open_window()
            self.assertEqual(restored.screen().name(), "Left")
            self.assertEqual(restored.pos(), pos)
            self.assertEqual(restored.size(), size)
            self.assertEqual(restored.app, "261640")
            restored.close()

    def test_first_maximised_session_preserves_normal_size(self):
        w = self.open_window()
        size = w.size()
        w.showMaximized()
        self.app.processEvents()
        w.close()
        restored = self.open_window()
        self.assertTrue(restored.isMaximized())
        restored.showNormal()
        self.app.processEvents()
        self.assertEqual(restored.size(), size)

    def test_minimised_session_reopens_visible(self):
        w = self.open_window()
        w.resize(1200, 720)
        w.move(240, 120)
        self.app.processEvents()
        pos, size = w.pos(), w.size()
        w.showMinimized()
        self.app.processEvents()
        w.close()
        restored = self.open_window()
        self.assertFalse(restored.isMinimized())
        self.assertEqual(restored.pos(), pos)
        self.assertEqual(restored.size(), size)

    def test_disconnected_display_or_smaller_resolution(self):
        w = self.open_window()
        w.close()
        prefs = json.loads(self.file.read_bytes())
        for screen in ["Disconnected", "Desk"]:
            prefs["window"].update(
                screen=screen, x=-1400, y=6000, width=4800, height=3200
            )
            self.file.write_text(json.dumps(prefs))
            w = self.open_window()
            target = (
                self.app.primaryScreen()
                if screen == "Disconnected"
                else next(s for s in self.app.screens() if s.name() == screen)
            )
            self.assertEqual(w.screen(), target)
            self.assertTrue(
                target.availableGeometry().contains(w.frameGeometry()),
                str(w.frameGeometry()),
            )
            w.close()

    def test_invalid_placement_falls_back_to_defaults(self):
        self.file.write_text(json.dumps({"last": "261640", "window": {"x": "bad"}}))
        w = self.open_window()
        self.assertEqual(w.app, "261640")
        self.assertEqual((w.width(), w.height()), (1120, 740))


if __name__ == "__main__":
    unittest.main()
