"""Maidehnless' Borderlands External Mod Manager."""

import json
import logging
import shutil
import sys
import threading
import time
import traceback
import zipfile
from concurrent.futures import CancelledError, ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QEvent, QLockFile, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QFont, QIcon, QPainter, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QInputDialog,
    QLineEdit,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QProgressDialog,
    QPushButton,
    QSizePolicy,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

import games
import packages as pkg
from games import GAMES
from vault import DATA, Vault, modes, save
from widgets import (
    STYLE,
    Browser,
    ModPicker,
    Panel,
    Tile,
    box,
    button,
    game_icon,
    label,
    properties_dialog,
)

logger = logging.getLogger(__name__)
TITLE = "Maidehnless' Borderlands External Mod Manager"
TABS = ["Mods", "Browse Mods", "Game Config", "Settings"]


def link(url):
    return lambda: QDesktopServices.openUrl(QUrl(url))


def confirm(parent, title, text):
    return (
        QMessageBox.question(
            parent, title, text, QMessageBox.Yes | QMessageBox.No, QMessageBox.No
        )
        == QMessageBox.Yes
    )


def make_badge(status):
    color, symbol = {
        "manual": ("#708093", "–"),
        "current": ("#6cdbad", "✓"),
        "update": ("#ffbf43", "↑"),
        "unknown": ("#e9887d", "!"),
        "tracked": ("#79c8ff", "↻"),
    }[status]
    image = QPixmap(44, 44)
    image.fill(Qt.transparent)
    paint = QPainter(image)
    paint.setRenderHint(QPainter.Antialiasing)
    paint.setBrush(QColor(color))
    paint.setPen(Qt.NoPen)
    paint.drawEllipse(2, 2, 40, 40)
    paint.setPen(QColor("#12171d"))
    font = QFont("Segoe UI Symbol")
    font.setPixelSize(28)
    font.setBold(True)
    paint.setFont(font)
    paint.drawText(image.rect(), Qt.AlignCenter, symbol)
    paint.end()
    return QIcon(image)


class Window(QMainWindow):
    mod_status_changed = Signal()
    manager_progress = Signal(int)

    def __init__(self, base=DATA, auto=True):
        super().__init__()
        self._normal_bounds = None
        self.base = base
        self.pref = base / "settings.json"
        self.backups = base / "Backups"
        self.backups.mkdir(parents=True, exist_ok=True)
        self.vaults = {k: Vault(k, base) for k in GAMES}
        self.prefs = json.loads(self.pref.read_bytes()) if self.pref.exists() else {}
        self.app = self.prefs.get("last", "49520")
        self.status = {}
        self.stopping = False
        self.jobs = []
        self.last_import_dir = None
        self.installing = set()
        self.sessions = {}
        self.pool = ThreadPoolExecutor(4)
        self.badges = {
            s: make_badge(s)
            for s in ("manual", "tracked", "current", "update", "unknown")
        }
        self.setWindowTitle(TITLE)
        self.setAcceptDrops(True)
        self.setMinimumSize(960, 645)
        self.resize(1120, 740)
        body, col = box(True, gap=0)
        self.setCentralWidget(body)
        header, nav = box(False, "bar", 12, 6)
        self.tiles = {}
        for k in GAMES:
            tile = Tile(k, self.select)
            self.tiles[k] = tile
            nav.addWidget(tile)
        nav.addSpacing(16)
        self.nav = []
        for i, name in enumerate(TABS):
            b = button(name, lambda i=i: self.tab(i), "nav")
            b.setCheckable(True)
            nav.addWidget(b)
            self.nav.append(b)
        nav.addStretch()
        self.play = button("▶   Play", lambda: self.launch(self.v.p["enabled"]), "main")
        nav.addWidget(self.play)
        once = button("▾", self.once)
        once.setToolTip("Override this launch only")
        nav.addWidget(once)
        self.once_button = once
        col.addWidget(header)
        self.stack = QStackedWidget()
        col.addWidget(self.stack, 1)
        self.mods_page()
        self.browser = Browser(self)
        self.stack.addWidget(self.browser)
        self.config_page()
        self.settings_page()
        footer, row = box(False, "bar", 10)
        row.addWidget(label("MBEMM   v" + pkg.VERSION, "muted"))
        row.addWidget(button("GitHub", link("https://github.com/" + pkg.SELF), "link"))
        manager_logs = button("Logs", lambda: self.logs(manager=True))
        manager_logs.setToolTip("MBEMM logs")
        row.addWidget(manager_logs)
        self.message = label("", "muted")
        self.message.setAlignment(Qt.AlignCenter)
        self.message.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        row.addWidget(self.message, 1)
        self.notice_timer = QTimer(self, interval=4500, singleShot=True)
        self.notice_timer.timeout.connect(self.clear_notice)
        self.loader_label = label("", "muted")
        row.addWidget(self.loader_label)
        row.addWidget(button("GitHub", link("https://github.com/" + pkg.SDK), "link"))
        row.addWidget(button("?", link(pkg.HOME + "faq/"), "link"))
        row.addWidget(button("Logs", self.logs))
        col.addWidget(footer)
        self.tab(0)
        self.restore_window()
        self.tick = QTimer(self, interval=300)
        self.tick.timeout.connect(self.poll)
        self.tick.start()
        # Keep Python event filtering off Chromium's internal objects.
        for area in (header, footer, self.stack.widget(0)):
            for widget in [area, *area.findChildren(QWidget)]:
                widget.installEventFilter(self)
        self.installEventFilter(self)
        QApplication.instance().applicationStateChanged.connect(self.application_state)
        if auto:
            QTimer.singleShot(0, self, self.begin)

    @property
    def v(self):
        return self.vaults[self.app]

    def mods_page(self):
        page, col = box(True, pad=22, gap=14)
        col.setContentsMargins(22, 18, 22, 10)
        top, row = box()
        row.addWidget(label("Mods", "hero"))
        self.loader = button("", self.toggle_loader)
        row.addWidget(self.loader)
        row.addStretch()
        self.search = QLineEdit()
        self.search.setPlaceholderText("Filter mods…")
        self.search.setClearButtonEnabled(True)
        self.search.setMaximumWidth(230)
        self.search.textChanged.connect(self.filter)
        row.addWidget(self.search)
        row.addWidget(button("Check updates", self.check_mods))
        self.scan_button = button("Refresh", self.refresh_local)
        row.addWidget(self.scan_button)
        row.addWidget(button("＋ Import mod", self.import_dialog, "main"))
        col.addWidget(top)
        panels, row = box()
        self.panels = {}
        self.counts = {}
        self.hints = {}
        self.arrows = {}
        for active in (False, True):
            if active:
                controls, c = box(True)
                c.addStretch()
                for on, s in [(True, "→"), (False, "←")]:
                    b = button(
                        s, lambda on=on: self.move_mods(on, advance=False), "arrow"
                    )
                    b.setToolTip("Enable selected" if on else "Disable selected")
                    self.arrows[on] = b
                    c.addWidget(b)
                c.addStretch()
                row.addWidget(controls)
            card, layout = box(True, "card", 14)
            title, r = box()
            r.addWidget(label("Active Mods" if active else "Available Mods", "title"))
            r.addStretch()
            self.counts[active] = label("", "eyebrow")
            r.addWidget(self.counts[active])
            layout.addWidget(title)
            w = Panel(self, active)
            self.panels[active] = w
            w.itemSelectionChanged.connect(self.selection)
            layout.addWidget(w, 1)
            hint = label(
                "Move a mod here to enable it"
                if active
                else "Drop a folder, ZIP, RAR or .sdkmod here",
                "muted",
            )
            hint.setParent(w.viewport())
            hint.setAlignment(Qt.AlignCenter)
            hint.setAttribute(Qt.WA_TransparentForMouseEvents)
            self.hints[active] = hint
            row.addWidget(card, 1)
        col.addWidget(panels, 1)
        self.stack.addWidget(page)

    def card(self, col, title, sub, *controls):
        w, row = box(False, "card", 14)
        area, lines = box(True, gap=5)
        lines.addWidget(label(title, "title"))
        subtitle = label(sub, "muted")
        subtitle.setWordWrap(True)
        lines.addWidget(subtitle)
        row.addWidget(area, 1)
        for control in controls:
            row.addWidget(control)
        col.addWidget(w)
        return subtitle

    def config_page(self):
        page, col = box(True, pad=22, gap=14)
        col.addWidget(label("Game Config", "hero"))
        self.directory = self.card(
            col,
            "Game Directory",
            "",
            button("Detect", self.detect),
            button("Browse…", self.browse),
            button("Advanced detection  ·  Beta", self.advanced),
        )
        self.directory.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.key = QLineEdit()
        self.key.setFixedWidth(150)
        self.key.setPlaceholderText("Tilde")
        self.ini_desc = self.card(
            col, "Console key", "", self.key, button("Save key", self.set_key)
        )
        self.dx = button("", self.toggle_dx)
        self.dx_desc = self.card(
            col,
            "Performance and Stability Patch",
            "",
            button("GitHub", link("https://github.com/" + pkg.DX), "link"),
            self.dx,
        )
        col.addStretch()
        self.stack.addWidget(page)

    def settings_page(self):
        page, col = box(True, pad=22, gap=10)
        top, row = box()
        row.addWidget(label("Settings", "hero"))
        row.addStretch()
        row.addWidget(button("Game directory…", lambda: self.tab(2)))
        col.addWidget(top)
        self.setup = self.card(
            col,
            "Profile",
            "",
            button("Mod Backup", self.backup),
            button("Restore Backup", self.restore),
        )
        self.manager_repo = button(
            "GitHub", link("https://github.com/" + pkg.SELF), "link"
        )
        self.update_asset = None
        self.update_button = button("Check updates", self.manager_action)
        if not getattr(sys, "frozen", False):
            self.update_button.hide()
        self.manager_desc = self.card(
            col,
            "Mod Manager   ·   v" + pkg.VERSION,
            "Checks for new releases on startup."
            if getattr(sys, "frozen", False)
            else "Checks for a newer GitHub release before opening.",
            self.manager_repo,
            self.update_button,
            button(
                "Open data folder",
                lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.base))),
            ),
        )
        self.install_sdk = button(
            "Install Loader", lambda: self.component(self.app, "sdk", True), "main"
        )
        self.remove_sdk = button("Remove Loader", self.remove_loader, "danger")
        self.reinstall_sdk = button(
            "Reinstall Loader",
            lambda: self.component(self.app, "sdk", True, force=True),
        )
        self.sdk_link = button("GitHub", link("https://github.com/" + pkg.SDK), "link")
        self.check_sdk = button(
            "Check updates", lambda: self.component(self.app, "sdk", True)
        )
        self.sdk_desc = self.card(
            col,
            "Mod Loader",
            "",
            self.sdk_link,
            self.check_sdk,
            self.remove_sdk,
            self.reinstall_sdk,
            self.install_sdk,
        )
        self.card(
            col,
            "Export Mod List",
            "Share repositories and download links as a text file.",
            button("All mods", lambda: self.export(False)),
            button("Active only", lambda: self.export(True)),
        )
        self.card(
            col,
            "Reset Game and Mod Files",
            "Remove managed files and clear preferences for this profile.",
            button("Reset profile…", self.reset, "danger"),
        )
        col.addStretch()
        self.stack.addWidget(page)

    def clear_notice(self):
        self.notice_timer.stop()
        self.message.clear()
        self.message.setToolTip("")

    def note(self, text):
        self.clear_notice()
        if text:
            self.message.setToolTip(text)
            self.message.setText(
                self.message.fontMetrics().elidedText(
                    " ".join(text.splitlines()),
                    Qt.ElideRight,
                    max(1, self.message.width() - 6),
                )
            )
            self.notice_timer.start()
            logger.info("%s", text)

    def error(self, ex):
        logger.error("%s", "".join(traceback.format_exception(ex)))
        self.note(str(ex))
        box = QMessageBox(QMessageBox.Warning, "MBEMM", str(ex), QMessageBox.Ok, self)
        box.setTextFormat(Qt.PlainText)
        box.exec()

    def action(self, fn, msg="", app=None):
        try:
            fn()
            if msg:
                self.note(msg)
            return True
        except Exception as ex:  # noqa: BLE001 - report failures at the Qt callback boundary
            self.error(ex)
            return False
        finally:
            if not app or app == self.app:
                self.refresh()

    def task(self, fn, done, title="", quiet=False, job_id=None):
        progress = None
        if title:
            progress = QProgressDialog(title, None, 0, 0, self)
            progress.setWindowTitle("MBEMM")
            progress.setWindowModality(Qt.ApplicationModal)
            progress.setMinimumDuration(0)
            progress.show()
        self.jobs.append((self.pool.submit(fn), done, progress, quiet, job_id))
        return progress

    def poll(self):
        for job in self.jobs.copy():
            f, done, progress, quiet, job_id = job
            if not f.done():
                continue
            self.jobs.remove(job)
            self.installing.discard(job_id)
            cancelled = (
                job_id == "manager-download" and progress and progress.wasCanceled()
            )
            if progress:
                progress.close()
                progress.deleteLater()
            if job_id in ("manager-check", "manager-download", "manager-install"):
                self.update_button.setEnabled(True)
            try:
                if cancelled:
                    raise CancelledError()
                done(f.result())
            except CancelledError:
                self.manager_release_reset()
                self.note("Download cancelled.")
            except Exception as ex:  # noqa: BLE001 - report failures at the Qt callback boundary
                if job_id in ("manager-check", "manager-download", "manager-install"):
                    self.manager_release_reset()
                if quiet:
                    self.note("Background check skipped • " + str(ex))
                else:
                    self.error(ex)
        for app, (start, seen) in list(self.sessions.items()):
            if games.running(app):
                self.sessions[app] = (start, True)
            elif seen or time.monotonic() - start > 120:
                del self.sessions[app]
                self.action(
                    lambda app=app: self.vaults[app].override(None),
                    "Restored the pre-launch file state."
                    if seen
                    else "Steam launch timed out. Previous mode restored.",
                    app,
                )

    def begin(self):
        for app, v in self.vaults.items():
            try:
                v.recover()
                if self.location_missing(v):
                    continue
                if (
                    not v.p.get("mirrored")
                    and v.p["mods"]
                    and v.p["temporary"] is None
                    and not games.running(app)
                ):
                    v.change(lambda p: None)
                if v.p["temporary"] is not None:
                    if games.running(app):
                        self.sessions[app] = (time.monotonic(), True)
                    else:
                        v.override(None)
            except Exception as ex:  # noqa: BLE001 - report failures at the Qt callback boundary
                self.error(ex)
        if "last" not in self.prefs:
            d = QDialog(self)
            d.setWindowTitle("Select a game")
            col = QVBoxLayout(d)
            col.setContentsMargins(22, 22, 22, 22)
            col.setSpacing(13)
            col.addWidget(label("M B E M M", "eyebrow"))
            col.addWidget(label("Choose a game to mod", "hero"))
            for n, (k, g) in enumerate(GAMES.items()):
                b = button(g[0], lambda n=n: d.done(n + 1))
                b.setIcon(game_icon(k))
                col.addWidget(b)
            chosen = d.exec()
            if not chosen:
                self.close()
                return
            self.select(list(GAMES)[chosen - 1], first=True)
        elif self.location_missing(self.v):
            self.locate_game()
        else:
            self.refresh()
        if getattr(sys, "frozen", False):
            self.check_manager(False)
        for k, v in self.vaults.items():
            if games.saved_root(k, v.p["root"]) is not None:
                self.check_components(k)
                self.check_mods(k, True)

    def check_manager(self, manual=True):
        self.update_button.setEnabled(False)
        self.manager_desc.setText("Checking for updates…")
        self.task(
            lambda: pkg.latest(pkg.SELF),
            self.manager_release,
            "Checking MBEMM releases…" if manual else "",
            quiet=not manual,
            job_id="manager-check",
        )

    def manager_release(self, release):
        import desktop_update

        self.update_button.setEnabled(True)
        self.update_button.setText("Check updates")
        self.update_button.setToolTip("")
        self.update_asset = None
        tag = release["tag_name"]
        try:
            asset = desktop_update.from_release(release)
        except ValueError as ex:
            self.manager_desc.setText(f"{tag} • {ex}")
            return
        if not asset:
            self.manager_desc.setText("Up to date.")
            return
        self.update_asset = asset
        self.update_button.setText("Update")
        self.update_button.setToolTip("Download, install and restart MBEMM")
        self.manager_desc.setText(
            f"{tag} available   •   {asset.size / 1024**2:.1f} MiB   •   Restarts after updating"
        )
        self.note(f"MBEMM {tag} available • See Settings")

    def manager_action(self):
        asset = self.update_asset
        if asset is None:
            self.check_manager()
            return
        if self.install_blocked():
            return
        import desktop_update

        cancel = threading.Event()
        self.update_button.setEnabled(False)

        def progress(received, total):
            self.manager_progress.emit(min(999, received * 1000 // total))

        def ready(folder):
            if self.install_blocked():
                shutil.rmtree(folder, ignore_errors=True)
                return
            self.save_window()
            desktop_update.handoff(folder)
            self.close()

        def downloaded(path):
            if self.install_blocked():
                return
            self.update_button.setEnabled(False)
            self.task(
                lambda: desktop_update.prepare_install(self.base, asset),
                ready,
                "Verifying MBEMM before installation and restart…",
                job_id="manager-install",
            )

        dialog = self.task(
            lambda: desktop_update.download(self.base, asset, progress, cancel),
            downloaded,
            f"Downloading MBEMM {asset.tag}  •  {asset.size / 1024**2:.1f} MiB",
            job_id="manager-download",
        )
        dialog.setRange(0, 1000)
        dialog.setAutoClose(False)
        dialog.setCancelButton(QPushButton("Cancel"))
        dialog.canceled.connect(cancel.set)
        self.manager_progress.connect(dialog.setValue)

    def install_blocked(self):
        if (
            self.sessions
            or self.browser.pending
            or any(j[2] for j in self.jobs)
            or any(games.running(k) for k in GAMES)
        ):
            self.note("Close the game and finish downloads before installing.")
            return True
        return False

    def manager_release_reset(self):
        self.update_button.setEnabled(True)
        self.update_button.setText("Update" if self.update_asset else "Check updates")
        self.manager_desc.setText(
            f"{self.update_asset.tag} available • Restarts after updating"
            if self.update_asset
            else "Unable to check for updates. Try again."
        )

    def select(self, app, first=False):
        self.clear_selection()
        self.app = app
        self.prefs["last"] = app
        save(self.pref, self.prefs)
        self.search.clear()
        self.note("")
        if self.location_missing(self.v):
            self.locate_game()
            return
        setup = not self.v.p["root"]
        self.tab((0 if first else 3) if setup else self.stack.currentIndex())
        if setup and not self.detect(False):
            self.tab(3 if not first else 2)
            choice = QMessageBox(self)
            choice.setWindowTitle("Game not located")
            choice.setText("No Steam installation found. Choose a detection method.")
            manual = choice.addButton("Browse…", QMessageBox.AcceptRole)
            advanced = choice.addButton("Advanced detection", QMessageBox.ActionRole)
            choice.addButton(QMessageBox.Cancel)
            choice.exec()
            if choice.clickedButton() == manual:
                self.browse()
            elif choice.clickedButton() == advanced:
                self.advanced()
            if first and self.v.p["root"]:
                self.tab(0)

    def tab(self, i):
        self.stack.setCurrentIndex(i)
        if i == 0:
            QTimer.singleShot(0, self, self.filter)
        for index, b in enumerate(self.nav):
            b.setChecked(i == index)
        self.refresh()

    def refresh(self):
        p = self.v.p
        for k, tile in self.tiles.items():
            tile.setChecked(k == self.app)
        self.setWindowIcon(game_icon(self.app))
        sdk, dx = modes(p)
        self.play.setText("▶   Play " + ("modded" if p["enabled"] else "unmodded"))
        self.play.setEnabled(self.app not in self.sessions)
        self.once_button.setEnabled(self.play.isEnabled())
        version = p["sdk"] or "Not installed"
        self.loader_label.setText(
            "Mod Loader   "
            + version
            + ("   •   " + ("On" if sdk else "Off") if p["sdk"] else "")
        )
        installed = bool(p["sdk"])
        self.loader.setText(
            ("Loader on" if sdk else "Loader off") if installed else "Install loader"
        )
        self.loader.setObjectName("on" if sdk else "")
        self.loader.style().unpolish(self.loader)
        self.loader.style().polish(self.loader)
        self.loader.setToolTip(
            "Click to disable the loader" if sdk else "Install or restore the loader"
        )
        for control in (
            self.sdk_link,
            self.check_sdk,
            self.remove_sdk,
            self.reinstall_sdk,
        ):
            control.setVisible(installed)
        self.install_sdk.setVisible(not installed)
        missing = self.location_missing(self.v)
        status = "Not installed"
        if installed:
            state = "Enabled" if sdk else "Disabled"
            if missing:
                state = "Game folder unavailable"
            elif sdk and not all(
                Path(p["root"], f).is_file()
                for f in (
                    games.BIN + "ddraw.dll",
                    games.BIN + "Plugins/unrealsdk.dll",
                    "sdk_mods/__main__.py",
                )
            ):
                state = "Files missing"
            status = f"Willow2  {version}   •   {state}"
        self.sdk_desc.setText(status)
        location = p["root"] or "No installation selected"
        self.directory.setText("Unavailable • " + location if missing else location)
        self.scan_button.setToolTip(f"Scan sdk_mods and {self.v.available}")
        self.dx.setText("Disable" if dx else "Enable")
        self.dx_desc.setText(
            "DXVK  "
            + (p["dx"] or "•  Not installed")
            + "   /   "
            + ("On" if dx else "Off")
            + "   •   32-bit D3D9 and DXGI"
        )
        self.setup.setText(
            (p["detection"] + "   •   " + str(len(p["mods"])) + " downloaded mods")
            if p["root"]
            else "Choose a directory in Game Config to finish setup."
        )
        try:
            self.key.setText(games.console(self.app))
            self.ini_desc.setText("WillowGame / Config / WillowInput.ini")
        except (OSError, ValueError):
            self.key.clear()
            self.ini_desc.setText(
                "ConsoleKey unavailable. Run the game once to create WillowInput.ini."
            )
        self.ini_desc.setToolTip(str(games.ini(self.app)))
        self.fill()

    def mod_status(self, mod):
        key = (self.app, mod["module"].casefold(), mod["hash"])
        return self.status.get(
            key, "tracked" if mod["url"] or mod["repo"] else "manual"
        )

    def fill(self):
        for active, w in self.panels.items():
            chosen = {it.data(Qt.UserRole) for it in w.selectedItems()}
            scroll = w.verticalScrollBar().value()
            w.clear()
            for key, m in sorted(
                self.v.p["mods"].items(), key=lambda i: i[1]["name"].casefold()
            ):
                if bool(m["active"]) != active:
                    continue
                flag = self.mod_status(m)
                ver = "     " + m["version"] if m["version"] else ""
                item = QListWidgetItem(
                    self.badges[flag],
                    m["name"]
                    + ver
                    + ("    •    Update available" if flag == "update" else ""),
                )
                item.setData(Qt.UserRole, key)
                desc = {
                    "manual": "No update source",
                    "tracked": "Online source linked",
                    "current": "Up to date",
                    "unknown": "Check failed or ambiguous source",
                    "update": "Update available • open Properties",
                }[flag]
                item.setToolTip(desc + "\n" + m["file"])
                w.addItem(item)
                item.setSelected(key in chosen)
            w.verticalScrollBar().setValue(scroll)
        self.filter()
        self.selection()

    def application_state(self, state):
        if state == Qt.ApplicationInactive:
            self.clear_selection()

    def clear_selection(self, keep=None):
        for panel in self.panels.values():
            if panel is not keep:
                panel.selectionModel().clear()

    def eventFilter(self, obj, event):
        if (
            event.type()
            in (QEvent.MouseButtonPress, QEvent.NonClientAreaMouseButtonPress)
            and isinstance(obj, QWidget)
            and obj.window() is self
            and self.stack.currentIndex() == 0
        ):
            # Handle a row with Qt's normal range and drag selection.
            for panel in self.panels.values():
                if obj is panel.viewport() and (
                    item := panel.itemAt(event.position().toPoint())
                ):
                    if not (
                        event.modifiers() & Qt.ControlModifier
                        or event.button() == Qt.RightButton
                        and item.isSelected()
                    ):
                        self.clear_selection(keep=panel)
                    return False
            if obj not in self.arrows.values() or event.button() != Qt.LeftButton:
                self.clear_selection()
        return super().eventFilter(obj, event)

    def selection(self):
        for on, b in self.arrows.items():
            b.setEnabled(bool(self.panels[not on].selectedItems()))

    def filter(self):
        for active, w in self.panels.items():
            count = 0
            for i in range(w.count()):
                item = w.item(i)
                item.setHidden(
                    self.search.text().casefold() not in item.text().casefold()
                )
                if item.isHidden() and item.isSelected():
                    item.setSelected(False)
                count += not item.isHidden()
            self.counts[active].setText(str(count))
            self.hints[active].setVisible(w.count() == 0)
            self.hints[active].setGeometry(w.viewport().rect())

    def restore_window(self):
        saved = self.prefs.get("window")
        if not isinstance(saved, dict):
            return
        keys = ("x", "y", "width", "height", "border_width", "border_height")
        if any(type(saved.get(key)) is not int for key in keys):
            return
        x, y, width, height, bw, bh = (saved[key] for key in keys)
        if min(width, height) <= 0 or not (0 <= bw <= 200 and 0 <= bh <= 200):
            return
        screens = QApplication.screens()
        screen = next((s for s in screens if s.name() == saved.get("screen")), None)
        missing = screen is None
        screen = screen or QApplication.primaryScreen()
        if screen is None:
            return
        # Qt uses logical pixels. Coordinates are relative to the work area,
        # so taskbar changes and monitors left of the primary work as expected.
        area = screen.availableGeometry()
        self.setScreen(screen)
        self.resize(
            min(width, max(1, area.width() - bw)),
            min(height, max(1, area.height() - bh)),
        )
        max_x = max(0, area.width() - self.width() - bw)
        max_y = max(0, area.height() - self.height() - bh)
        if missing:
            x, y = max_x // 2, max_y // 2
        x, y = max(0, min(x, max_x)), max(0, min(y, max_y))
        self.move(area.x() + x, area.y() + y)
        self._normal_bounds = dict(
            saved,
            screen=screen.name(),
            x=x,
            y=y,
            width=self.width(),
            height=self.height(),
        )
        if saved.get("maximized") is True:
            self.setWindowState(Qt.WindowMaximized)

    def remember_normal_bounds(self):
        if (
            not self.isVisible()
            or self.isMaximized()
            or self.isMinimized()
            or self.isFullScreen()
        ):
            return
        screen = self.screen()
        if screen is None:
            return
        frame = self.frameGeometry()
        offset = frame.topLeft() - screen.availableGeometry().topLeft()
        self._normal_bounds = {
            "screen": screen.name(),
            "x": offset.x(),
            "y": offset.y(),
            "width": self.width(),
            "height": self.height(),
            "border_width": max(0, frame.width() - self.width()),
            "border_height": max(0, frame.height() - self.height()),
        }

    def save_window(self):
        self.remember_normal_bounds()
        if self._normal_bounds is None:
            return
        state = dict(self._normal_bounds, maximized=self.isMaximized())
        if self.isMaximized() and not self.isMinimized() and self.screen():
            state["screen"] = self.screen().name()
        self.prefs["window"] = state
        try:
            save(self.pref, self.prefs)
        except OSError:
            logger.exception("Could not save window position")

    def showEvent(self, e):
        super().showEvent(e)
        # Native frame margins settle after the first show event.
        QTimer.singleShot(0, self, self.remember_normal_bounds)

    def moveEvent(self, e):
        super().moveEvent(e)
        self.remember_normal_bounds()

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self.remember_normal_bounds()
        if hasattr(self, "hints"):
            QTimer.singleShot(0, self, self.filter)

    def dragEnterEvent(self, e):
        if (
            self.stack.currentIndex() == 0
            and e.mimeData().hasUrls()
            and all(u.isLocalFile() for u in e.mimeData().urls())
        ):
            e.acceptProposedAction()

    def dropEvent(self, e):
        if self.stack.currentIndex() == 0:
            self.import_paths(
                [Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()]
            )
            e.acceptProposedAction()

    def refresh_local(self):
        def scan():
            active, available, warnings = self.v.refresh_local()
            self.search.clear()
            for issue in warnings:
                logger.warning("Profile %s • %s", self.app, issue)
            summary = f"Refresh complete   •   Added {active} active and {available} available"
            if warnings:
                summary += f"   •   Skipped {len(warnings)} (see MBEMM Logs)"
            self.note(summary)

        self.action(scan)

    def move_mods(self, on, advance=True):
        src = self.panels[not on]
        row = src.currentRow()
        keys = [it.data(Qt.UserRole) for it in src.selectedItems() if not it.isHidden()]
        if not keys:
            return
        if self.action(lambda: self.v.activate(keys, on)):
            self.clear_notice()
            logger.info(
                "Profile %s • %s %s",
                self.app,
                "enabled" if on else "disabled",
                ", ".join(keys),
            )
            self.clear_selection()
            if advance and src.count():
                src.setCurrentRow(max(0, min(row, src.count() - 1)))
            src.setFocus()

    def delete_selected(self):
        keys = [
            item.data(Qt.UserRole)
            for panel in self.panels.values()
            for item in panel.selectedItems()
            if not item.isHidden()
        ]
        if not keys:
            return
        v = self.v
        selected = {key: v.p["mods"][key] for key in keys}
        count = len(keys)
        title = "Delete mod" if count == 1 else f"Delete {count} mods"
        names = [
            "• " + " ".join(m["name"].split())[:85] + "  (" + m["module"] + ")"
            for m in list(selected.values())[:8]
        ]
        if count > 8:
            names.append(f"… and {count - 8} more")
        if not confirm(
            self,
            title + "?",
            title
            + " and remove the managed files from this profile?\n\n"
            + "\n".join(names),
        ):
            return

        def delete(p):
            for key, old in selected.items():
                live = p["mods"].get(key)
                if (
                    not live
                    or live["hash"] != old["hash"]
                    or live["active"] != old["active"]
                ):
                    raise ValueError(
                        "The selection changed. Review the list and try again."
                    )
                del p["mods"][key]

        if self.action(
            lambda: v.change(delete),
            "Mod deleted." if count == 1 else f"{count} mods deleted.",
            v.app,
        ):
            for key, old in selected.items():
                self.status.pop((v.app, key, old["hash"]), None)
            logger.info("Profile %s • deleted %s", v.app, ", ".join(keys))

    def properties(self, key):
        v = self.v
        m = v.p["mods"][key]
        if self.mod_status(m) == "tracked":
            self.check_mods(v.app, quiet=True, only=key)
        result, fields = properties_dialog(self, m)
        if not result:
            return
        if (
            not fields["name"]
            or fields["repo"]
            and not pkg.repo(fields["repo"])
            or fields["url"]
            and not fields["url"].startswith("https://")
        ):
            self.error(
                ValueError(
                    "Enter a name, a GitHub repository URL or a valid HTTPS link."
                )
            )
            return
        status_key = (v.app, key, m["hash"])
        if result == 1:
            saved = self.action(
                lambda: v.change(lambda p: p["mods"][key].update(fields)), app=v.app
            )
            if not saved:
                return
            self.clear_notice()
            if any(fields[f] != m[f] for f in ("url", "repo", "version")):
                self.status.pop(status_key, None)
                self.fill()
            return

        updating = result == 3
        title = "Update Mod" if updating else "Redownload Mod"
        panel = "Active Mods" if m["active"] else "Available Mods"
        if not confirm(
            self,
            title,
            f"Replace this mod’s files and keep it in {panel}? Back up any local edits first.",
        ):
            return
        source = {**m, **fields}

        def finish(item):
            def install():
                original = v.p["mods"].get(key)
                if original is None or original["hash"] != m["hash"]:
                    raise ValueError(
                        "The original mod changed during the download. Open Properties again."
                    )
                v.add([item], replace=key)
                self.status.pop(status_key, None)
                installed = v.p["mods"][key]
                result_text = "updated" if updating else "redownloaded"
                location = "Active Mods" if installed["active"] else "Available Mods"
                self.note(f"{installed['name']} {result_text}   •   {location}")

            self.action(install, app=v.app)

        self.task(
            lambda: pkg.download(pkg.candidate(source)),
            finish,
            "Updating mod…" if updating else "Redownloading mod…",
        )

    def import_dialog(self):
        d = QDialog(self)
        d.setWindowTitle("Import mod")
        d.setMinimumWidth(495)
        col = QVBoxLayout(d)
        col.setContentsMargins(20, 20, 20, 20)
        col.setSpacing(14)
        col.addWidget(label("Import mods", "hero"))
        col.addWidget(
            label(
                "ZIP and RAR files are extracted automatically.",
                "muted",
            )
        )
        col.addWidget(button("Select files or folders…", lambda: d.done(1)))
        col.addWidget(label("Or paste a GitHub repository or download link.", "muted"))
        url = QLineEdit()
        url.setPlaceholderText("https://github.com/owner/repository")
        col.addWidget(url)
        b = button("Import from link", lambda: d.done(2), "main")
        b.setDefault(True)
        col.addWidget(b)
        choice = d.exec()
        if choice == 1:
            picker = ModPicker(self, self.last_import_dir)
            if picker.exec():
                self.last_import_dir = picker.paths[0].parent
                self.import_paths(picker.paths)
            picker.deleteLater()
        elif choice == 2 and url.text().strip():
            app = self.app

            def choose(items):
                item = items[0]
                if len(items) > 1:
                    names = [i[0] for i in items]
                    name, ok = QInputDialog.getItem(
                        self, "Choose package", "Release assets", names, 0, False
                    )
                    if not ok:
                        return
                    item = items[names.index(name)]
                self.task(
                    lambda: pkg.download(item),
                    lambda result: self.add(app, [result]),
                    "Downloading and checking mod…",
                )

            source = url.text().strip()
            self.task(lambda: pkg.options(source), choose, "Looking up package…")

    def import_paths(self, paths):
        if paths:
            app = self.app
            self.task(
                lambda: [pkg.local(path) for path in paths],
                lambda batch: self.add(app, batch),
                "Checking mod layout…",
            )

    def direct(self, url):
        app = self.app
        self.task(
            lambda: pkg.download(pkg.options(url)[0]),
            lambda item: self.add(app, [item]),
            "Downloading and checking mod…",
        )

    def receive(self, app, name, data, url):
        self.task(
            lambda: pkg.parse(name, data, url),
            lambda result: self.add(app, [result]),
            "Checking download…",
        )

    def add(self, app, batch):
        summary = batch[0][0]["name"] if len(batch) == 1 else str(len(batch)) + " mods"
        self.action(
            lambda: self.vaults[app].add(batch),
            f"{summary} added to Available Mods   •   Profile {app}",
            app,
        )

    def check_mods(self, app=None, quiet=False, only=None):
        app = app or self.app
        profile_mods = self.vaults[app].p["mods"]
        mods = (
            [(only, profile_mods[only])]
            if only is not None
            else list(profile_mods.items())
        )

        def work():
            found = {}
            for key, m in mods:
                if self.stopping:
                    break
                if m["url"] or m["repo"]:
                    try:
                        flag = pkg.probe(m)
                    except Exception as ex:  # noqa: BLE001 - report failures at the Qt callback boundary
                        logger.warning("Mod check %s: %s", key, ex)
                        flag = "unknown"
                    found[app, key, m["hash"]] = flag
            return found

        def done(found):
            # A previous check can finish after the mod was replaced or its
            # source edited. Never apply that result to a different package.
            current = self.vaults[app].p["mods"]
            for key, previous in mods:
                entry = current.get(key)
                if not entry or any(
                    entry[k] != previous[k] for k in ("hash", "repo", "url", "version")
                ):
                    found.pop((app, key, previous["hash"]), None)
            self.status.update(found)
            if app == self.app:
                self.fill()
                self.mod_status_changed.emit()
                if not quiet or "update" in found.values():
                    self.note(
                        f"Checked {len(found)} sources   •   {list(found.values()).count('update')} updates   •   {list(found.values()).count('unknown')} unavailable"
                    )

        if not quiet:
            self.note("Checking linked mods…")
        self.task(work, done, quiet=quiet)

    @staticmethod
    def location_missing(v):
        configured = (
            v.p["root"] or v.p["sdk"] or v.p["dx"] or v.p["temporary"] is not None
        )
        return bool(configured) and games.saved_root(v.app, v.p["root"]) is None

    def locate_game(self):
        self.tab(2)
        self.note(
            "Game folder unavailable. Use Detect or Browse to reconnect this profile."
        )

    def set_root(self, root, method, app=None):
        app = app or self.app
        v = self.vaults[app]
        try:
            root = games.game_root(app, root)
        except (ValueError, OSError) as ex:
            self.error(ex)
            return False
        if app in self.sessions:
            self.note("Wait for the game session to finish before changing folders.")
            return False
        old = v.p["root"]
        changed = not old or Path(old) != root
        if changed and self.location_missing(v):
            if not confirm(
                self,
                "Reconnect game folder?",
                f"Use {root} for this profile? MBEMM will keep your mod selections and restore missing managed files from the local cache. The old location will be left alone.",
            ):
                return False
        elif (
            changed
            and old
            and not confirm(
                self, "Move installation?", f"Move managed files from {old} to {root}?"
            )
        ):
            return False
        if not self.action(
            lambda: v.configure(root=str(root), detection=method),
            "Game directory saved • " + str(root),
            app,
        ):
            return False
        if not v.p["sdk"] and (not v.p.get("loader_removed") or changed):
            self.component(app, "sdk", True)
        return True

    def detect(self, warn=True):
        root = games.detect(self.app)
        if root:
            return self.set_root(root, "Steam")
        if warn:
            self.note("Steam installation not found. Try Browse or Advanced detection.")
        return False

    def browse(self):
        previous = games.saved_root(self.app, self.v.p["root"])
        root = QFileDialog.getExistingDirectory(
            self, "Choose the game root", str(previous) if previous else ""
        )
        if root:
            self.set_root(root, "Manual")

    def advanced(self):
        app = self.app
        if confirm(
            self,
            "Advanced detection • Beta",
            "Launch through Steam with -nolauncher, read the new game process location and terminate that new process? Steam may ask for confirmation.",
        ):
            self.task(
                lambda: games.advanced(app),
                lambda root: self.set_root(root, "Advanced Steam", app),
                "Waiting for Steam • up to 90 seconds…",
            )

    def set_key(self):
        key = self.key.text().strip()
        if self.v.p["root"]:
            self.action(
                lambda: self.v.change(lambda p: None, key=key),
                "Console key saved. Previous INI saved in the local profile folder.",
            )
        else:
            self.note("Choose a game directory first.")

    def remove_loader(self):
        v = self.v
        if v.p["sdk"] and confirm(
            self,
            "Remove Loader?",
            "Remove Willow2 from this game? Your mods, active selections and mod settings will be kept for the next installation.",
        ):
            self.action(v.remove_loader, "Loader removed.", v.app)

    def component(self, app, kind, manual=False, then=None, *, force=False):
        v = self.vaults[app]
        old = v.p[kind]
        directory = v.p["root"]
        if games.saved_root(app, directory) is None:
            if app == self.app:
                self.locate_game()
            return
        job_id = (app, kind, directory, force)
        if job_id in self.installing:
            return
        sdk = kind == "sdk"
        title = "Willow2" if sdk else "DXVK"

        def work():
            release = pkg.latest(pkg.SDK if sdk else pkg.DX)
            tag = release["tag_name"]
            if old and not force and not pkg.newer(tag, old):
                return None
            files = (
                pkg.loader(pkg.asset(release, r"willow2-sdk\.zip"))
                if sdk
                else pkg.patch(pkg.asset(release, r"dxvk-[\d.]+\.tar\.gz"))
            )
            return tag, files

        def done(result):
            if v.p[kind] != old or directory != v.p["root"]:
                return
            if result:
                tag, files = result
                on = (then is None) if not old else v.p["enabled" if sdk else "dx_on"]
                v.install(kind, tag, files, on)
                self.note(f"{title} {tag} installed for {app}")
                if self.app == app:
                    self.refresh()
            elif manual:
                self.note(title + " is up to date.")
            if then and self.app == app:
                then()

        self.installing.add(job_id)
        self.task(
            work,
            done,
            ("Reinstalling " if force else "Checking " if old else "Installing ")
            + title
            + "…"
            if manual
            else "",
            not manual,
            job_id,
        )

    def check_components(self, app, manual=False):
        v = self.vaults[app]
        if v.p.get("loader_removed"):
            if manual:
                self.note("Loader removed. Use Install Loader in Settings.")
        elif v.p["sdk"] or (
            v.p["root"] and Path(v.p["root"], games.BIN, GAMES[app][1]).is_file()
        ):
            self.component(app, "sdk", manual)
        elif manual:
            self.toggle_loader()
        if v.p["dx_on"]:
            self.component(app, "dx")

    def toggle_loader(self):
        if self.location_missing(self.v):
            self.locate_game()
            return
        p = self.v.p
        if not p["sdk"]:
            self.component(self.app, "sdk", True)
        else:
            self.action(
                lambda: self.v.configure(enabled=not p["enabled"]),
                "Loader state saved.",
            )

    def toggle_dx(self):
        if self.location_missing(self.v):
            self.locate_game()
            return
        p = self.v.p
        if not p["dx_on"]:
            if not confirm(
                self,
                "Enable DXVK?",
                "Set -nolauncher in Steam → Properties → Launch Options to help prevent launcher crashes. DXVK requires compatible Vulkan drivers. Continue?",
            ):
                return
            if not p["dx"]:
                self.component(self.app, "dx", True)
                return
        self.action(
            lambda: self.v.configure(dx_on=not p["dx_on"]), "DXVK preference saved."
        )

    def once(self):
        menu = QMenu(self)
        menu.addAction("Play modded once", lambda: self.launch(True))
        menu.addAction("Play unmodded once", lambda: self.launch(False))
        menu.exec(self.once_button.mapToGlobal(self.once_button.rect().bottomLeft()))

    def launch(self, modded):
        app = self.app
        v = self.v
        if games.saved_root(app, v.p["root"]) is None:
            self.locate_game()
            return
        if modded and not v.p["sdk"]:
            if confirm(
                self,
                "Install Willow2?",
                "Download and install the latest Willow2 release, then start the game?",
            ):
                self.component(app, "sdk", True, lambda: self.launch(True))
            return

        def run():
            games.game_root(app, v.p["root"])
            v.override(modded)
            try:
                games.start(app)
            except Exception:
                v.override(None)
                raise
            self.sessions[app] = (time.monotonic(), False)

        self.action(
            run, "Waiting for the game. Keep MBEMM open to restore files after exit."
        )

    def backup(self):
        name = f"MBEMM-{self.app}-{datetime.now():%Y-%m-%d_%H%M}.zip"
        dest = QFileDialog.getSaveFileName(
            self, "Mod Backup", str(self.backups / name), "ZIP backup (*.zip)"
        )[0]
        if dest:
            self.action(lambda: self.v.backup(Path(dest)), "Backup saved • " + dest)

    def restore(self):
        file = QFileDialog.getOpenFileName(
            self, "Restore Backup", str(self.backups), "ZIP backup (*.zip)"
        )[0]
        if not file:
            return

        def restore_profile():
            with zipfile.ZipFile(file) as z:
                if z.getinfo("profile.json").file_size > 16 * 1024**2:
                    raise ValueError("Invalid backup.")
                saved = json.loads(z.read("profile.json"))
            if saved["app"] != self.app:
                raise ValueError("Select the matching game profile first.")
            destination = saved["root"] or self.v.p["root"]
            try:
                games.game_root(self.app, destination)
            except ValueError:
                destination = QFileDialog.getExistingDirectory(
                    self, "Locate this game", self.v.p["root"]
                )
            if destination and confirm(
                self,
                "Replace this profile?",
                f"Restore mods and preferences to {destination}? This replaces the current profile. Only restore trusted backups.",
            ):
                self.v.restore(Path(file), destination)
                self.note("Backup restored.")

        self.action(restore_profile)

    def export(self, active):
        dest = QFileDialog.getSaveFileName(
            self,
            "Export Mod List",
            str(self.backups / f"{self.app}-mods.txt"),
            "Text (*.txt)",
        )[0]
        if dest:
            rows = [GAMES[self.app][0], "Name\tVersion\tState\tRepository\tDownload"]
            for m in sorted(
                self.v.p["mods"].values(), key=lambda m: m["name"].casefold()
            ):
                if not active or m["active"]:
                    rows.append(
                        "\t".join(
                            [
                                m["name"],
                                m["version"],
                                "Active" if m["active"] else "Available",
                                m["repo"] or "Local",
                                m["url"],
                            ]
                        )
                    )
            self.action(
                lambda: games.write(
                    Path(dest), ("\n".join(rows) + "\n").encode("utf-8-sig")
                ),
                "Mod list saved.",
            )

    def reset(self):
        if confirm(
            self,
            "Reset current profile?",
            "Permanently delete all downloaded mods, managed loader files, DXVK and preferences for this profile? Existing backup archives and game saves are kept.",
        ):
            self.action(
                self.v.reset,
                "Profile reset. Choose the game directory to set up again.",
            )

    def logs(self, manager=False):
        def show():
            if manager:
                file = self.base / "manager.log"
            else:
                root = games.game_root(self.app, self.v.p["root"])
                file = games.checked(root, games.LOG)
            d = QDialog(self)
            d.setWindowTitle(
                "MBEMM • manager.log" if manager else "Willow2 • unrealsdk.log"
            )
            d.resize(820, 520)
            col = QVBoxLayout(d)
            text = QPlainTextEdit()
            text.setReadOnly(True)
            text.setPlainText(
                file.read_text(encoding="utf-8-sig", errors="replace")
                if file.exists()
                else (
                    "No manager log yet."
                    if manager
                    else "No log yet. Launch with the loader enabled first."
                )
            )
            text.verticalScrollBar().setValue(text.verticalScrollBar().maximum())
            col.addWidget(text)
            row, buttons = box()

            def clear():
                if file.exists() and confirm(
                    d, "Clear Logs", f"Clear the contents of {file.name}?"
                ):
                    try:
                        if manager:
                            clear_manager_log(file)
                        else:
                            games.idle(self.app)
                            games.write(file, b"")
                        text.clear()
                    except Exception as ex:  # noqa: BLE001 - report failures at the Qt callback boundary
                        self.error(ex)

            buttons.addWidget(button("Clear Logs", clear, "danger"))
            buttons.addStretch()
            buttons.addWidget(
                button(
                    "Copy Logs",
                    lambda: QApplication.clipboard().setText(text.toPlainText()),
                )
            )
            buttons.addWidget(button("Close", d.accept))
            col.addWidget(row)
            d.exec()

        try:
            show()
        except (OSError, ValueError) as ex:
            self.error(ex)

    def closeEvent(self, event):
        if self.sessions or self.browser.pending or any(j[2] for j in self.jobs):
            self.note("Wait for launches and downloads to finish before closing.")
            event.ignore()
            return
        self.save_window()
        self.stopping = True
        QApplication.instance().applicationStateChanged.disconnect(
            self.application_state
        )
        self.tick.stop()
        self.pool.shutdown(wait=False, cancel_futures=True)
        self.browser.view.setPage(None)
        self.browser.page.deleteLater()
        super().closeEvent(event)


def clear_manager_log(file):
    # A live FileHandler keeps the file open on Windows. Truncate in place
    # while holding its writer lock, then continue logging to the same stream.
    for handler in logging.getLogger().handlers:
        if (
            isinstance(handler, logging.FileHandler)
            and Path(handler.baseFilename) == file.resolve()
        ):
            handler.acquire()
            try:
                handler.flush()
                handler.stream.seek(0)
                handler.stream.truncate(0)
            finally:
                handler.release()
            return
    with file.open("r+b") as stream:
        stream.truncate(0)


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("MBEMM")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    if (
        not getattr(sys, "frozen", False)
        and not Path(__file__).with_name("portable.py").is_file()
    ):
        QMessageBox.information(
            None,
            "MBEMM portable upgrade",
            "This update changes the launcher. Extract the complete portable ZIP into a writable folder, then run Run MBEMM.bat to move your existing profiles.",
        )
        return
    from portable import legacy_folder, prepare

    try:
        prepare(DATA, legacy_folder())
    except (OSError, RuntimeError) as exc:
        QMessageBox.critical(
            None,
            "Cannot open portable data",
            f"{exc}\nUse a writable folder and close the old manager.",
        )
        sys.exit(1)
    pkg.TEMP = DATA / "Temp"
    lock = QLockFile(str(DATA / "manager.lock"))
    lock.setStaleLockTime(0)
    if not lock.tryLock(100):
        QMessageBox.information(None, "MBEMM", "Another instance is running.")
        return
    logging.basicConfig(
        filename=DATA / "manager.log",
        encoding="utf-8",
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    def report(t, e, tb):
        logger.exception("Unhandled error", exc_info=(t, e, tb))
        QMessageBox.warning(None, "MBEMM", str(e))

    logger.info("Starting MBEMM v%s", pkg.VERSION)
    sys.excepthook = report
    window = Window()
    window.show()
    app.exec()
    lock.unlock()


if __name__ == "__main__":
    main()
