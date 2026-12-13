"""Exercise Qt window placement without a real monitor, game or Steam session."""

import json
import os
import tempfile
import unittest
from contextlib import chdir
from pathlib import Path
from unittest.mock import Mock, patch

from PySide6.QtCore import QEvent, Qt, QTimer, QUrl
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QLabel, QPushButton

import desktop_update as desktop
import games
import packages as pkg
from main import Window
from test_manager import SDK, archive, sample, update_asset
from widgets import ModPicker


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

    def mod_window(self):
        w = self.open_window()
        root = self.data / "Game"
        games.write(root / games.BIN / games.GAMES[w.app][1], b"test")
        mock = patch.object(games, "running", return_value=[])
        mock.start()
        self.addCleanup(mock.stop)
        w.v.configure(root=str(root))
        w.v.install("sdk", "v3.8", SDK)
        mods = [sample(name, True) for name in ("Alpha", "Bravo", "Charlie", "Delta")]
        for meta, _ in mods:
            meta["name"] = meta["module"]
        w.v.add(mods)
        w.v.activate(["delta"], True)
        w.fill()
        self.app.processEvents()
        return w

    def click_row(self, panel, row, mod=Qt.NoModifier, button=Qt.LeftButton):
        pos = panel.visualItemRect(panel.item(row)).center()
        QTest.mouseClick(panel.viewport(), button, mod, pos)
        self.app.processEvents()
        return pos

    def picker(self, folder):
        picker = ModPicker(self.open_window(), folder)
        picker.show()
        self.addCleanup(picker.close)
        self.app.processEvents()
        for _ in range(100):
            if picker.model.rowCount(picker.view.rootIndex()) == len(
                list(folder.iterdir())
            ):
                break
            QTest.qWait(15)
        return picker

    def test_mixed_picker_selection(self):
        source = self.data / "Downloads"
        games.write(source / "Unpacked" / "__init__.py", b"# local")
        games.write(source / "Archive.ZIP", archive({"ZipMod/__init__.py": b"# zip"}))
        games.write(source / "Packed.sdkmod", archive({"Packed/__init__.py": b"# sdk"}))
        picker = self.picker(source)
        self.assertFalse(picker.submit.isEnabled())
        view = picker.view
        for row in range(3):
            item = picker.model.index(row, 0, view.rootIndex())
            self.assertTrue(item.isValid())
            QTest.mouseClick(
                view.viewport(),
                Qt.LeftButton,
                Qt.ControlModifier if row else Qt.NoModifier,
                view.visualRect(item).center(),
            )
        self.assertEqual(set(picker.selected()), set(source.iterdir()))
        picker.submit.click()
        self.assertEqual(picker.result(), picker.DialogCode.Accepted)
        self.assertEqual(set(picker.paths), set(source.iterdir()))
        w = picker.parent()
        with (
            patch.object(games, "running", return_value=[]),
            patch.object(w, "task", side_effect=lambda work, done, *args: done(work())),
        ):
            w.import_paths(picker.paths)
        self.assertEqual(set(w.v.p["mods"]), {"unpacked", "zipmod", "packed"})
        self.assertEqual(w.panels[False].count(), 3)
        self.assertEqual(w.panels[True].count(), 0)
        self.assertTrue((w.v.available / "Packed.sdkmod").is_file())
        self.assertEqual((w.v.available / "ZipMod/__init__.py").read_bytes(), b"# zip")
        self.assertEqual(
            (w.v.available / "Unpacked/__init__.py").read_bytes(), b"# local"
        )
        self.assertFalse((source / "ZipMod").exists())

    def test_picker_navigate_and_import_open_folder(self):
        source = self.data / "Mod downloads"
        folder = source / "Local"
        games.write(folder / "__init__.py", b"# local")
        picker = self.picker(source)
        view = picker.view
        item = picker.model.index(0, 0, view.rootIndex())
        pos = view.visualRect(item).center()
        QTest.mouseClick(view.viewport(), Qt.LeftButton, pos=pos)
        QTest.mouseDClick(view.viewport(), Qt.LeftButton, pos=pos)
        self.app.processEvents()
        self.assertEqual(picker.directory, folder)
        self.assertEqual(picker.submit.text(), "Import this folder")
        picker.go_up()
        self.assertEqual(picker.directory, source)
        self.assertFalse(picker.selected())
        picker.address.setFocus()
        picker.address.setText(str(folder))
        QTest.keyClick(picker.address, Qt.Key_Return)
        self.assertEqual(picker.directory, folder)
        picker.submit.click()
        self.assertEqual(picker.paths, [folder])

    def test_picker_cancel_and_pasted_path(self):
        source = self.data / "Downloads"
        file = source / "Sample.rar"
        games.write(file, b"Example")
        picker = self.picker(source)
        picker.address.setFocus()
        picker.address.setText('"' + str(file) + '"')
        QTest.keyClick(picker.address, Qt.Key_Return)
        self.assertEqual(picker.paths, [file])
        w = picker.parent()

        def open_picker():
            dialog = QApplication.activeModalWidget()
            buttons = [
                b
                for b in dialog.findChildren(QPushButton)
                if b.text().startswith("Select")
            ]
            if len(buttons) == 1:
                buttons[0].click()
            else:
                dialog.reject()

        with (
            patch.object(ModPicker, "exec", return_value=0) as run,
            patch.object(w, "import_paths") as imported,
        ):
            QTimer.singleShot(0, open_picker)
            w.import_dialog()
            run.assert_called_once()
            imported.assert_not_called()

    def test_steam_move_detect_and_cancel(self):
        w = self.mod_window()
        original = Path(w.v.p["root"])
        destination = self.data / "SteamLibrary" / "New location"
        destination.parent.mkdir()
        original.rename(destination)
        # Startup must not try to update an SDK on a disconnected drive.
        with (
            patch.object(w, "check_components") as components,
            patch.object(w, "error") as error,
        ):
            w.begin()
            components.assert_not_called()
            self.assertEqual(w.stack.currentIndex(), 2)
            self.assertIn("Unavailable", w.directory.text())
            w.tab(0)
            w.toggle_loader()
            self.assertEqual(w.stack.currentIndex(), 2)
            error.assert_not_called()
        with (
            patch.object(games, "detect", return_value=destination),
            patch("main.confirm", side_effect=[False, True]),
        ):
            self.assertFalse(w.detect())
            self.assertEqual(w.v.p["root"], str(original))
            self.assertTrue(w.detect())
        self.assertEqual(w.v.p["root"], str(destination))
        self.assertEqual(w.directory.text(), str(destination))
        self.assertEqual(w.v.p["detection"], "Steam")
        self.assertTrue(w.v.p["enabled"])
        self.assertTrue((destination / "sdk_mods/Delta.sdkmod").is_file())

    def test_browse_with_blank_saved_root(self):
        w = self.mod_window()
        root = Path(w.v.p["root"])
        w.v.p["root"] = ""
        w.refresh()
        with (
            patch("main.QFileDialog.getExistingDirectory", return_value=str(root)),
            patch("main.confirm", return_value=True),
        ):
            w.browse()
        self.assertEqual(w.v.p["root"], str(root))
        self.assertEqual(w.v.p["detection"], "Manual")
        self.assertTrue(w.v.p["mods"]["delta"]["active"])
        self.assertEqual(w.panels[False].count(), 3)

    def test_one_click_manager_update(self):
        w = self.open_window()
        w.tab(3)
        w.update_button.show()
        w.manager_release(update_asset(b"example"))
        self.assertEqual(w.update_button.text(), "Update")
        staged = self.data / "staged"

        def fetch(data, update, progress, cancel):
            progress(1, 2)
            self.assertFalse(cancel.is_set())
            return update.archive(data)

        with (
            patch.object(games, "running", return_value=[]),
            patch.object(desktop, "download", side_effect=fetch) as get,
            patch.object(desktop, "prepare_install", return_value=staged) as prepare,
            patch.object(desktop, "handoff") as handoff,
            patch.object(w, "error") as error,
            patch.object(w, "close") as close,
        ):
            w.update_button.click()
            for _ in range(100):
                if not w.jobs:
                    break
                QTest.qWait(20)
            error.assert_not_called()
            get.assert_called_once()
            prepare.assert_called_once()
            handoff.assert_called_once_with(staged)
            close.assert_called_once()

    def test_manager_update_game_open_or_cancelled(self):
        w = self.open_window()
        w.tab(3)
        w.update_button.show()
        w.manager_release(update_asset(b"example"))
        with (
            patch.object(games, "running", return_value=[1]),
            patch.object(desktop, "download") as get,
        ):
            w.update_button.click()
            get.assert_not_called()
            self.assertIn("Close the game", w.message.toolTip())
        with (
            patch.object(games, "running", return_value=[]),
            patch.object(desktop, "download", return_value=self.data / "example.zip"),
            patch.object(desktop, "prepare_install") as prepare,
        ):
            w.update_button.click()
            w.jobs[-1][2].cancel()
            for _ in range(100):
                if not w.jobs:
                    break
                QTest.qWait(20)
            prepare.assert_not_called()
            self.assertEqual(w.update_button.text(), "Update")
            self.assertTrue(w.update_button.isEnabled())

    def test_settings_switches_loader_by_profile(self):
        w = self.mod_window()
        installed = w.app
        w.tab(3)
        self.assertTrue(w.check_sdk.isVisible())
        w.app = "49520"
        w.refresh()
        self.assertTrue(w.install_sdk.isVisible())
        self.assertFalse(w.check_sdk.isVisible())
        w.app = installed
        w.refresh()
        self.assertTrue(w.check_sdk.isVisible())
        w.manager_release({"tag_name": "v99.0.0"})
        self.assertIn("v99.0.0", w.manager_desc.text())
        w.manager_release({"tag_name": pkg.VERSION})
        self.assertEqual(w.manager_desc.text(), "Up to date.")

    def test_loader_status_repair_remove_install(self):
        w = self.mod_window()
        w.tab(2)
        self.app.processEvents()
        self.assertFalse(
            any(
                "Mod Loader Status" in label.text()
                for label in w.stack.currentWidget().findChildren(QLabel)
            )
        )
        self.assertFalse(w.remove_sdk.isVisible())
        w.tab(3)
        self.app.processEvents()

        def visible_actions():
            row = w.sdk_desc.parentWidget().parentWidget()
            return [b.text() for b in row.findChildren(QPushButton) if b.isVisible()]

        installed = ["GitHub", "Check updates", "Remove Loader", "Reinstall Loader"]
        self.assertEqual(visible_actions(), installed)
        with patch.object(w, "component") as check:
            w.check_sdk.click()
            check.assert_called_once_with(w.app, "sdk", True)
        self.assertTrue(w.remove_sdk.isVisible() and w.reinstall_sdk.isVisible())
        self.assertFalse(w.install_sdk.isVisible())
        self.assertIn("Enabled", w.sdk_desc.text())
        root = Path(w.v.p["root"])
        dll = root / games.BIN / "ddraw.dll"
        dll.unlink()
        w.refresh()
        self.assertIn("Files missing", w.sdk_desc.text())

        def run_task(work, done, *args):
            w.installing.discard(args[-1])
            done(work())

        with (
            patch.object(w, "task", side_effect=run_task),
            patch.object(pkg, "latest", return_value={"tag_name": "v3.8"}),
            patch.object(pkg, "asset", return_value=archive(SDK)) as asset,
        ):
            w.reinstall_sdk.click()
            asset.assert_called_once()
            self.assertEqual(dll.read_bytes(), SDK[games.BIN + "ddraw.dll"])
            w.toggle_loader()
            self.assertIn("Disabled", w.sdk_desc.text())
            w.reinstall_sdk.click()
            self.assertFalse(dll.exists())
            self.assertFalse(w.v.p["enabled"])
            with patch("main.confirm", return_value=False):
                w.remove_sdk.click()
                self.assertTrue(w.v.p["sdk"])
            with patch("main.confirm", return_value=True):
                w.remove_sdk.click()
            self.assertEqual(w.sdk_desc.text(), "Not installed")
            self.assertEqual(visible_actions(), ["Install Loader"])
            self.assertTrue(w.install_sdk.isVisible())
            self.assertFalse(w.remove_sdk.isVisible() or w.reinstall_sdk.isVisible())
            w.check_components(w.app)
            w.set_root(root, "Steam")
            self.assertEqual(asset.call_count, 2)
            self.assertFalse(w.v.p["sdk"])
            w.install_sdk.click()
            self.assertEqual(visible_actions(), installed)
            self.assertEqual(asset.call_count, 3)
            self.assertTrue(dll.is_file())
            self.assertTrue((root / "sdk_mods/Delta.sdkmod").is_file())
            self.assertTrue(w.remove_sdk.isVisible() and w.reinstall_sdk.isVisible())
            self.assertFalse(w.install_sdk.isVisible())

    def test_click_away_and_move_arrows(self):
        w = self.mod_window()
        left, right = w.panels.values()
        for target in (
            left.viewport(),
            right.viewport(),
            w.message,
            w.search,
            w.counts[False],
        ):
            self.click_row(left, 0)
            self.click_row(left, 2, Qt.ControlModifier)
            self.assertEqual(len(left.selectedItems()), 2)
            QTest.mouseClick(target, Qt.LeftButton)
            self.assertFalse(left.selectedItems())
            self.assertFalse(w.arrows[True].isEnabled())
            with patch("main.confirm") as confirm:
                QTest.keyClick(left, Qt.Key_Delete)
                confirm.assert_not_called()
        self.click_row(left, 1)
        self.click_row(right, 0)
        self.assertFalse(left.selectedItems())
        self.assertEqual(len(right.selectedItems()), 1)
        QTest.mouseClick(w.arrows[False], Qt.LeftButton)
        self.assertEqual(left.count(), 4)
        self.assertFalse(left.selectedItems() or right.selectedItems())

    def test_delete_batch_cancel_filter_and_single(self):
        w = self.mod_window()
        panel = w.panels[False]
        self.click_row(panel, 0)
        self.click_row(panel, 2, Qt.ShiftModifier)
        self.assertEqual(len(panel.selectedItems()), 3)
        with patch("main.confirm", return_value=False) as confirm:
            QTest.keyClick(panel, Qt.Key_Delete)
            confirm.assert_called_once()
            self.assertIn("3 mods", confirm.call_args.args[1])
            self.assertEqual(len(w.v.p["mods"]), 4)
        w.search.setText("Bravo")
        with patch("main.confirm", return_value=True) as confirm:
            QTest.keyClick(panel, Qt.Key_Delete)
            confirm.assert_called_once()
            self.assertEqual(set(w.v.p["mods"]), {"alpha", "charlie", "delta"})
        w.search.clear()
        self.click_row(panel, 0)
        self.click_row(panel, 1, Qt.ControlModifier)
        self.click_row(w.panels[True], 0, Qt.ControlModifier)
        with patch("main.confirm", return_value=True) as confirm:
            QTest.keyClick(w.panels[True], Qt.Key_Delete)
            confirm.assert_called_once()
            self.assertIn("3 mods", confirm.call_args.args[1])
            self.assertFalse(w.v.p["mods"])
            self.assertFalse(list(w.v.available.glob("*.sdkmod")))
            self.assertFalse((Path(w.v.p["root"]) / "sdk_mods/Delta.sdkmod").exists())

    def test_right_click_deletes_highlighted_rows(self):
        w = self.mod_window()
        panel = w.panels[False]
        self.click_row(panel, 0)
        self.click_row(panel, 1, Qt.ControlModifier)
        pos = self.click_row(panel, 0, button=Qt.RightButton)
        self.assertEqual(len(panel.selectedItems()), 2)

        def choose_delete():
            popup = QApplication.activePopupWidget()
            if popup:
                QTest.mouseClick(
                    popup,
                    Qt.LeftButton,
                    pos=popup.actionGeometry(popup.actions()[-1]).center(),
                )
                popup.close()

        with patch("main.confirm", return_value=True) as confirm:
            QTimer.singleShot(0, choose_delete)
            panel.menu(pos)
            confirm.assert_called_once()
            self.assertIn("2 mods", confirm.call_args.args[1])
        self.assertEqual(set(w.v.p["mods"]), {"charlie", "delta"})

    def test_browser_rar(self):
        w = self.open_window()
        url = QUrl(
            "https://github.com/PyrexBLJ/blsdk-mods/blob/main/AudioControl/AudioControl1_0_1.rar"
        )
        page = w.browser.page
        with patch.object(page, "direct") as direct:
            self.assertFalse(
                page.acceptNavigationRequest(
                    url, page.NavigationType.NavigationTypeLinkClicked, True
                )
            )
            self.app.processEvents()
            direct.assert_called_once_with(url.toString())
        with patch.object(w, "direct") as direct:
            request = Mock()
            request.requestedUrl.return_value = url
            w.browser.open_new(request)
            direct.assert_called_once_with(url.toString())

    def test_properties_download_buttons_and_panels(self):
        w = self.open_window()
        root = self.data / "Game"
        games.write(root / games.BIN / games.GAMES[w.app][1], b"test")
        url = "https://example.org/Demo.sdkmod"
        data = archive({"Demo/__init__.py": b"old"})
        update = archive({"Demo/__init__.py": b"new"})
        with patch.object(games, "running", return_value=[]):
            w.v.configure(root=str(root))
            w.v.install("sdk", "v3.8", SDK)
            w.v.add([pkg.parse("Demo.sdkmod", data, url)])
            for active, flag, title in [
                (False, "current", "Redownload Mod"),
                (True, "update", "Update Mod"),
                (True, "current", "Redownload Mod"),
                (False, "update", "Update Mod"),
            ]:
                w.v.activate(["demo"], active)
                m = w.v.p["mods"]["demo"]
                w.status[w.app, "demo", m["hash"]] = flag
                clicked = []

                def click(title=title, clicked=clicked):
                    dialog = QApplication.activeModalWidget()
                    for b in dialog.findChildren(QPushButton):
                        if b.text() == title and b.isEnabled():
                            clicked.append(title)
                            b.click()
                            return
                    dialog.reject()

                with (
                    patch("main.confirm", return_value=True),
                    patch.object(pkg, "fetch", return_value=update),
                    patch.object(w, "error") as error,
                ):
                    QTimer.singleShot(0, click)
                    w.properties("demo")
                    self.assertEqual(clicked, [title])
                    for job in w.jobs:
                        job[0].result(timeout=5)
                    w.poll()
                    self.app.processEvents()
                    error.assert_not_called()
                self.assertEqual(w.v.p["mods"]["demo"]["active"], active)
                self.assertEqual(w.panels[active].count(), 1)
                self.assertEqual(w.panels[not active].count(), 0)
                path = (root / "sdk_mods" if active else w.v.available) / "Demo.sdkmod"
                self.assertEqual(path.read_bytes(), update)
                self.assertNotEqual(w.mod_status(w.v.p["mods"]["demo"]), "update")

    def test_properties_live_update_and_quiet_save(self):
        w = self.open_window()
        m, files = sample("Demo", True)
        m["url"] = "https://example.org/Demo.sdkmod"
        with (
            patch.object(games, "running", return_value=[]),
            patch.object(pkg, "probe", return_value="update"),
        ):
            w.v.add([(m, files)])
            w.refresh()
            observed = []

            def finish_check():
                dialog = QApplication.activeModalWidget()
                try:
                    for job in w.jobs:
                        job[0].result(timeout=5)
                    w.poll()
                    observed.extend(b.text() for b in dialog.findChildren(QPushButton))
                finally:
                    dialog.accept()

            w.note("Previous notice")
            QTimer.singleShot(0, finish_check)
            w.properties("demo")
            self.assertIn("Update Mod", observed)
            self.assertEqual(w.message.text(), "")
            self.assertEqual(w.mod_status(m), "update")
            self.assertEqual(
                w.stack.geometry().bottom() + 1,
                w.message.parentWidget().geometry().top(),
            )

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
