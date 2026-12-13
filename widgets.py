import re
import tempfile
from pathlib import Path

from PySide6.QtCore import (
    QDir,
    QEvent,
    QMimeData,
    QSize,
    QStandardPaths,
    Qt,
    QTimer,
    QUrl,
)
from PySide6.QtGui import (
    QColor,
    QDrag,
    QIcon,
    QKeySequence,
    QPainter,
    QPixmap,
    QShortcut,
)
from PySide6.QtWebEngineCore import (
    QWebEngineDownloadRequest,
    QWebEnginePage,
    QWebEngineProfile,
)
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileSystemModel,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QMenu,
    QPushButton,
    QTextEdit,
    QToolTip,
    QTreeView,
    QVBoxLayout,
    QWidget,
)

from games import GAMES
from packages import ARCHIVES, HOME, LIMIT, fetch

ROOT = Path(__file__).resolve().parent
STYLE = """
QWidget {background:#14181e;color:#ebeff5;font:14px 'Segoe UI','DejaVu Sans'}
QWidget#inner,QLabel {background:transparent}
QLabel#hero {font-size:24px;font-weight:700}
QLabel#title {font-size:16px;font-weight:650}
QLabel#muted {color:#a3afbd;font-size:13px}
QLabel#eyebrow {color:#ffc04b;font-weight:bold;font-size:12px;letter-spacing:1px}
QWidget#card,QWidget#bar {background:#1c222b;border:1px solid #2f3743;border-radius:8px}
QWidget#bar {border-radius:0;border:0}
QPushButton,QComboBox {background:#29323f;color:#eef2f7;border:1px solid #3b4553;border-radius:5px;padding:8px 13px;font-weight:600}
QPushButton:hover,QComboBox:hover {background:#364253;border-color:#63748b}
QPushButton:pressed {background:#10151b}
QPushButton#main {background:#ffbc40;color:#191b20;border-color:#ffbc40;font-weight:bold}
QPushButton#main:hover {background:#ffd17a}
QPushButton#nav,QPushButton#link {border:none;background:transparent;color:#b3c0d0}
QPushButton#nav {padding:12px 17px;border-radius:0;border-bottom:3px solid transparent}
QPushButton#nav:checked {color:#ffc04b;border-bottom:3px solid #ffc04b;background:#252a31}
QPushButton#link {color:#7fc7ff;padding:5px}
QPushButton#link:hover,QPushButton#nav:hover {color:white;background:#303947}
QPushButton#game {padding:4px;border:2px solid transparent;background:#10151b}
QPushButton#game:checked {border-color:#ffbc40}
QPushButton#game:hover {border-color:#f4f7ff}
QPushButton#danger {background:#402329;color:#ff939b;border-color:#733740}
QPushButton#danger:hover {background:#632e35}
QPushButton#on {background:#18372f;color:#7be4ba;border-color:#295749}
QPushButton#arrow {font-size:23px;padding:3px 10px}
QPushButton:disabled,QPushButton#main:disabled,QPushButton#arrow:disabled {color:#687382;background:#202630;border-color:#2d3642}
QListWidget,QLineEdit,QPlainTextEdit,QTextEdit {background:#11151b;color:#e9edf3;border:1px solid #323c49;border-radius:5px;padding:8px;selection-background-color:#405373}
QListWidget {border:0;padding:3px;outline:none}
QListWidget:focus,QLineEdit:focus {border:1px solid #ab8549}
QListWidget::item {padding:10px 7px;border-bottom:1px solid #272f39}
QListWidget::item:hover {background:#252e3b}
QListWidget::item:selected {background:#463821;color:#ffd37a}
QTreeView {background:#11151b;border:1px solid #323c49;border-radius:5px;outline:none}
QTreeView::item {height:30px;padding:0 4px}
QTreeView::item:hover {background:#252e3b}
QTreeView::item:selected {background:#463821;color:#ffd37a}
QHeaderView::section {background:#222b36;color:#becadd;border:0;padding:6px;font-weight:bold}
QToolTip,QMenu {background:#252e3b;color:white;border:1px solid #515b69;padding:5px}
QMenu::item {padding:7px 20px}
QMenu::item:selected {background:#48556b}
QScrollBar:vertical {background:#151b22;width:11px}
QScrollBar::handle:vertical {background:#414e60;min-height:25px;border-radius:4px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QComboBox QAbstractItemView {selection-background-color:#38465c}
"""


def box(vertical=False, kind="", pad=0, gap=10):
    w = QWidget()
    w.setObjectName(kind or "inner")
    lay = (QVBoxLayout if vertical else QHBoxLayout)(w)
    lay.setContentsMargins(pad, pad, pad, pad)
    lay.setSpacing(gap)
    return w, lay


def label(text, kind=""):
    w = QLabel(str(text))
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(kind)
    return w


def button(text, fn, kind=""):
    w = QPushButton(text)
    w.setObjectName(kind)
    w.clicked.connect(lambda checked=False: fn())
    w.setCursor(Qt.PointingHandCursor)
    return w


def game_icon(app):
    return QIcon(str(ROOT / "icons" / (app + ".jpg")))


class Tile(QPushButton):
    def __init__(self, app, fn):
        super().__init__()
        self.setObjectName("game")
        self.setCheckable(True)
        self.setAccessibleName(GAMES[app][0])
        self.setIcon(game_icon(app))
        self.setIconSize(QSize(32, 32))
        self.setFixedSize(46, 46)
        self.clicked.connect(lambda: fn(app))
        self.timer = QTimer(self, interval=1050, singleShot=True)
        self.timer.timeout.connect(
            lambda: QToolTip.showText(
                self.mapToGlobal(self.rect().bottomLeft()), GAMES[app][0], self
            )
        )

    def enterEvent(self, e):
        self.timer.start()
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.timer.stop()
        QToolTip.hideText()
        super().leaveEvent(e)


class Panel(QListWidget):
    def __init__(self, host, active):
        super().__init__()
        self.host = host
        self.active = active
        self.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.setDragDropMode(QAbstractItemView.DragDrop)
        self.setAcceptDrops(True)
        self.setDragEnabled(True)
        self.setDefaultDropAction(Qt.CopyAction)
        self.itemDoubleClicked.connect(lambda *_: self.host.move_mods(not active))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self.menu)
        self.setAccessibleName("Active Mods" if active else "Available Mods")

    def menu(self, pos):
        it = self.itemAt(pos)
        if it:
            if not it.isSelected():
                self.host.clear_selection()
                self.setCurrentItem(it)
                it.setSelected(True)
            menu = QMenu(self)
            key = it.data(Qt.UserRole)
            menu.addAction("Properties", lambda: self.host.properties(key))
            menu.addAction(
                "Disable" if self.active else "Enable",
                lambda: self.host.move_mods(not self.active),
            )
            menu.addSeparator()
            menu.addAction("Delete", self.host.delete_selected)
            menu.exec(self.viewport().mapToGlobal(pos))

    def keyPressEvent(self, e):
        if (
            e.key() == Qt.Key_Right
            and not self.active
            or e.key() == Qt.Key_Left
            and self.active
        ):
            self.host.move_mods(not self.active)
        elif e.key() == Qt.Key_Delete:
            if not e.isAutoRepeat():
                self.host.delete_selected()
        elif (
            e.key() in (Qt.Key_Return, Qt.Key_Enter)
            and self.currentItem()
            and self.currentItem().isSelected()
        ):
            self.host.properties(self.currentItem().data(Qt.UserRole))
        else:
            super().keyPressEvent(e)

    def event(self, e):
        if e.type() == QEvent.KeyPress and e.key() in (Qt.Key_Tab, Qt.Key_Backtab):
            other = self.host.panels[not self.active]
            self.host.clear_selection(keep=other)
            other.setFocus()
            if not other.selectedItems() and other.count():
                for index in range(other.count()):
                    if not other.item(index).isHidden():
                        other.setCurrentRow(index)
                        other.item(index).setSelected(True)
                        break
            return True
        return super().event(e)

    def startDrag(self, actions):
        mime = QMimeData()
        mime.setData("application/x-mbemm", b"1")
        drag = QDrag(self)
        drag.setMimeData(mime)
        drag.exec(Qt.CopyAction)

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls() or e.source() is self.host.panels[not self.active]:
            e.acceptProposedAction()
        else:
            e.ignore()

    dragMoveEvent = dragEnterEvent

    def dropEvent(self, e):
        if e.mimeData().hasUrls():
            paths = [
                Path(u.toLocalFile()) for u in e.mimeData().urls() if u.isLocalFile()
            ]
            if paths:
                self.host.import_paths(paths)
        elif e.source() is self.host.panels[not self.active]:
            self.host.move_mods(self.active)
        e.acceptProposedAction()


class ModPicker(QDialog):
    """Choose directories and archives together, with folders still navigable."""

    def __init__(self, parent, start=None):
        super().__init__(parent)
        self.setWindowTitle("Select mod files or folders")
        self.resize(750, 490)
        self.setMinimumSize(570, 380)
        self.paths = []
        self.directory = None
        self.current_mod = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 18)
        layout.setSpacing(12)
        nav, row = box()
        self.up = button("↑  Up", self.go_up)
        row.addWidget(self.up)
        self.address = QLineEdit()
        self.address.setAccessibleName("Folder or file path")
        self.address.returnPressed.connect(self.go_to_address)
        self.address.textEdited.connect(self.edit_path)
        row.addWidget(self.address, 1)
        layout.addWidget(nav)

        body, row = box()
        places, links = box(True, gap=6)
        links.addWidget(button("This PC", lambda: self.navigate(None)))
        downloads = Path.home()
        for title, location in (
            ("Home", QStandardPaths.HomeLocation),
            ("Desktop", QStandardPaths.DesktopLocation),
            ("Downloads", QStandardPaths.DownloadLocation),
            ("Documents", QStandardPaths.DocumentsLocation),
        ):
            value = QStandardPaths.writableLocation(location)
            if value and Path(value).is_dir():
                path = Path(value)
                if location == QStandardPaths.DownloadLocation:
                    downloads = path
                links.addWidget(button(title, lambda path=path: self.navigate(path)))
        links.addStretch()
        row.addWidget(places)

        self.model = QFileSystemModel(self)
        self.model.setReadOnly(True)
        self.model.setFilter(
            QDir.AllDirs | QDir.Files | QDir.Drives | QDir.NoDotAndDotDot
        )
        self.model.setNameFilters(["*" + ext for ext in ARCHIVES])
        self.model.setNameFilterDisables(False)
        self.view = QTreeView()
        self.view.setAccessibleName("Mod files and folders")
        self.view.setModel(self.model)
        self.view.setRootIsDecorated(False)
        self.view.setItemsExpandable(False)
        self.view.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.view.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.view.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.view.setSortingEnabled(True)
        self.view.sortByColumn(0, Qt.AscendingOrder)
        self.view.hideColumn(2)
        self.view.header().setStretchLastSection(False)
        self.view.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self.view.setColumnWidth(1, 90)
        self.view.setColumnWidth(3, 155)
        self.view.doubleClicked.connect(self.open_item)
        self.view.installEventFilter(self)
        self.view.selectionModel().selectionChanged.connect(self.update_selection)
        row.addWidget(self.view, 1)
        layout.addWidget(body, 1)

        bar, row = box()
        self.hint = label("", "muted")
        self.hint.setWordWrap(True)
        row.addWidget(self.hint, 1)
        row.addWidget(button("Cancel", self.reject))
        self.submit = button("Import selected", self.choose, "main")
        row.addWidget(self.submit)
        layout.addWidget(bar)
        for b in self.findChildren(QPushButton):
            b.setAutoDefault(False)
        self.navigate(start if start and start.is_dir() else downloads)

    def navigate(self, path):
        self.view.selectionModel().clear()
        self.directory = path
        self.current_mod = bool(path and (path / "__init__.py").is_file())
        self.up.setEnabled(path is not None)
        self.address.setText(str(path) if path else "")
        self.address.setPlaceholderText("This PC")
        self.view.setRootIndex(self.model.setRootPath(str(path) if path else ""))
        self.view.setFocus()
        self.update_selection()

    def go_up(self):
        here = self.directory
        self.navigate(here.parent if here and here != here.parent else None)

    def edit_path(self):
        self.view.clearSelection()
        self.submit.setEnabled(False)
        self.hint.setText("Press Enter to open the path.")

    def go_to_address(self):
        text = self.address.text().strip().strip('"')
        if not text:
            self.navigate(None)
            return
        try:
            path = Path(text).expanduser()
        except RuntimeError:
            self.hint.setText("That folder could not be found.")
            return
        if self.directory and not path.is_absolute():
            path = self.directory / path
        if path.is_dir():
            self.navigate(path.absolute())
        elif path.is_file() and path.suffix.lower() in ARCHIVES:
            self.paths = [path]
            self.accept()
        else:
            self.hint.setText("Choose an existing folder, ZIP, RAR or .sdkmod file.")

    def selected(self):
        return [
            Path(self.model.filePath(i))
            for i in self.view.selectionModel().selectedRows()
        ]

    def update_selection(self):
        paths = self.selected()
        if paths:
            self.address.setText(str(self.directory) if self.directory else "")
        current = self.current_mod and not paths
        self.submit.setText("Import this folder" if current else "Import selected")
        self.submit.setEnabled(current or bool(paths and self.directory))
        if not self.directory:
            self.hint.setText("Double-click a drive to open it.")
        elif len(paths) > 1:
            self.hint.setText(f"{len(paths)} selected")
        elif current:
            self.hint.setText("This folder contains a mod.")
        else:
            self.hint.setText("Click to select. Double-click a folder to open it.")

    def choose(self):
        if not self.submit.isEnabled():
            return
        self.paths = self.selected() or [self.directory]
        self.accept()

    def open_item(self, index):
        path = Path(self.model.filePath(index))
        if path.is_dir():
            self.navigate(path)
        else:
            self.choose()

    def eventFilter(self, obj, event):
        if obj is self.view and event.type() == QEvent.KeyPress:
            if event.key() == Qt.Key_Backspace:
                self.go_up()
                return True
            if event.key() in (Qt.Key_Return, Qt.Key_Enter):
                selected = self.view.selectionModel().selectedRows()
                if len(selected) == 1 and not event.modifiers():
                    self.open_item(selected[0])
                else:
                    self.choose()
                return True
        return super().eventFilter(obj, event)


def properties_dialog(host, m):
    d = QDialog(host)
    d.setWindowTitle("Mod properties")
    d.resize(590, 425)
    form = QFormLayout(d)
    fields = {}
    for k, title in [
        ("name", "Mod name"),
        ("file", "File name"),
        ("repo", "GitHub repository"),
        ("version", "Version"),
        ("url", "Download link"),
        ("description", "Description"),
    ]:
        w = QTextEdit() if k == "description" else QLineEdit()
        if k == "description":
            w.setPlainText(m[k])
            w.setAcceptRichText(False)
        else:
            w.setText(m[k])
        w.setReadOnly(k == "file")
        fields[k] = w
        form.addRow(title, w)
    h = label(m["hash"], "muted")
    h.setTextInteractionFlags(Qt.TextSelectableByMouse)
    form.addRow("SHA-256", h)
    buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
    buttons.accepted.connect(d.accept)
    buttons.rejected.connect(d.reject)
    download = buttons.addButton("Redownload Mod", QDialogButtonBox.ActionRole)

    def sync_action():
        same_source = all(
            fields[k].text().strip() == m[k] for k in ("url", "repo", "version")
        )
        updating = same_source and host.mod_status(m) == "update"
        download.setText("Update Mod" if updating else "Redownload Mod")
        download.setEnabled(
            bool(fields["url"].text().strip() or fields["repo"].text().strip())
        )
        download.setProperty("updating", updating)

    download.clicked.connect(lambda: d.done(3 if download.property("updating") else 2))
    for field in ("url", "repo", "version"):
        fields[field].textChanged.connect(sync_action)
    sync_action()
    form.addRow(buttons)
    host.mod_status_changed.connect(sync_action)
    try:
        result = d.exec()
    finally:
        host.mod_status_changed.disconnect(sync_action)
    return result, {
        k: (w.toPlainText() if k == "description" else w.text()).strip()
        for k, w in fields.items()
        if k != "file"
    }


def reader(url):
    """Use a script-free database view when Chromium cannot reach the catalog."""
    page = fetch(url, limit=1600000).decode("utf-8")
    page = re.sub(
        r"(?is)<(script|iframe|svg|style)\b[^>]*>.*?</\1>|<(link|img|base)\b[^>]*>",
        "",
        page,
    )
    css = """<style>
    body{background:#161d25;color:#e4edf7;font:16px/1.55 "Segoe UI",Arial,sans-serif;margin:24px}
    a{color:#86ceff;text-decoration:none}a:hover{text-decoration:underline}
    .side-bar{position:fixed;left:0;top:0;width:260px;height:100vh;overflow:auto;background:#202a36;padding:15px}
    .main{margin-left:305px;max-width:860px}ul{padding-left:16px}li{margin-bottom:5px}
    .mod-update-notification,.search,.nav-list-expander,.site-button,button,select,input,.skip-to-main,.site-footer{display:none}
    main a+a{margin-left:10px} #download{background:#ffbe46;padding:12px;color:#12161b;border-radius:4px;display:inline-block}
    code{white-space:pre-wrap}h1,h2{line-height:1.2} </style>"""
    return css + page


class Page(QWebEnginePage):
    internal = False
    last = ""

    def acceptNavigationRequest(self, url, kind, main):
        if url.scheme() == "data" and main and self.internal:
            return True
        if url.scheme() != "https":
            return False
        if main and kind == QWebEnginePage.NavigationTypeLinkClicked:
            self.last = url.toString()
            if (
                url.host() in ("github.com", "raw.githubusercontent.com")
                and url.path().lower().endswith(ARCHIVES)
                and "/tree/" not in url.path()
            ):
                self.skip_failure = True
                target = self.last
                QTimer.singleShot(0, lambda: self.direct(target))
                return False
        return True


def navigation_button(name, fn):
    icon = QPixmap(str(ROOT / "icons" / (name.lower() + ".webp")))
    # The original v0.1 updater stages Python modules but skips new icon files.
    if icon.isNull() and name in _embedded_icons:
        from base64 import b64decode

        icon.loadFromData(b64decode(_embedded_icons[name]), "WEBP")
    b = button("", fn)
    b.setToolTip(name)
    b.setAccessibleName(name)
    b.setFixedSize(43, 37)
    b.setStyleSheet("padding:3px")
    if icon.isNull():
        b.setText({"Back": "←", "Forward": "→", "Refresh": "↻"}[name])
    else:
        painter = QPainter(icon)
        painter.setCompositionMode(QPainter.CompositionMode_SourceIn)
        painter.fillRect(icon.rect(), QColor("#edf3fa"))
        painter.end()
        b.setIcon(QIcon(icon))
        b.setIconSize(QSize(20, 20) if name == "Refresh" else QSize(28, 21))
    return b


_embedded_icons = {'Back': 'UklGRnADAABXRUJQVlA4WAoAAAAQAAAAnwAAdwAAQUxQSP0CAAABkAVJsmlb69m2bdu2bdu2bdu2bdu2bRsH6/r2U0W8v4iA3LaRIMmWXhvAla8nAvMHG3peJIPWCMftwaBkiXrBWrsALLGvW+/2wkqi+9ZH3FWgkvKp9dWvWZCS8ZX1o8/iACXXe+tnL4TGSeHP1p9uCgiTst+tvx3HkhoOK7QZSZq4rJKlIOlgpc4LxJE+mpMDcDhSc5jBaICpmr04DLTQKnG35TDoGklXQw5DbJd0VOMwzAHJ72U4jHhS8nMhDqNflHyfk8M4NyVfZeAw8QPJJyk4TP1M8l5CDjO/lrwem8M8HyTPR+Ww6BfJ4xE4LP9Dcl9oDms5JLcE57CZS3JVEA47WanzA3HYn25DjNEcbjAacAbchgi8RNsQ7TgMtl7bEI04DLkTbkOEPQS3ISKdhtsQMS7DbYh4t+A2RNKHcBsizXO4DZH1LdyGyPcRbkOU+Aq3ISrRbYi6TrgN0cINtyG60m2IQXAbIsB4zU3pIWpMwNkWrSbQMguXCRYuWdx0mWfp8tD+7/YTXnbipTlegt+ii0n1ki4m+WO6mPh3tJzbDFHj1ZhXpDxKZkAa+YzEi3QkhDss8S47CaF2aX/TChoD97/ub6WNgXsr+FmNhIAz1NcCko4WX1tQ6Gel9kaho8ZIFJq4JKYFIKGGQ2JRYBLKfpdYG5SEwp8ldoQkIed7iUNhScjwSuJ0JBJSPJG4HIOEhHclbscnIdZVvFM+ylm8Uz78UYm32VBO+d3aKV8A5ZTfqJ3ypVBO+WXaKV8V5ZSfpZ3yDQ1Jx/Gd8gPFD8BQ6KwxAoVmLompAUio5ZBYGIiE8t8l1gQlocgXie0hScj9QeJgWBIyvZY4FYmEVE/xTvlE97RTPh4Jsa9rz65JSYh6Xjvl05IQ4TjeKR96r3bK5ych+CbtlC9JQpAV2udrBuWUnyPkSjgf4foK60UCQ9PB/v2e3fC0q98jqKohagu3nxOIqXWdvjLfULXiDx/ZHwQrpthXr9yIaMCa54N9ndigNfPTPOYfiAEAVlA4IEwAAAAwBwCdASqgAHgAPjEYi0QiIaEQNAAgAwS0t3C6oAAd0OqpNkxDqqTZMQ6qk2TEOqpNkxDqqTZMQ6qk2TEOqpNkwsAA/v/gtkAAAAAA', 'Forward': 'UklGRmoDAABXRUJQVlA4WAoAAAAQAAAAnwAAdwAAQUxQSPcCAAABkAVJsmlb695n27Zt27Zt27Zt27Zt27ZtnL2ubz9VxPuLCDdu2wiSLNfXxjv3AvMvJNfjjAYtCV/ad7nICH/NWvu5CBeB9lrvfCuPxVzrMz9rQ9HD+o7TDInKjvUrnYHI+sX6nYE4xHtm/ctYNxbCXLL+Z5Y7CpuskmWBSCj+RXJDUBLzfpDcHZLELK8lj4YjMfUzybORSUx8X/JqTBLj3JS8k4DEaBclH6cgMcIJyZcZSAy9X/JdThKDb5X8VIjEwKskv5YlMcB8yR81SHSbLOlqYkgyzErpyDKBNPuj2MaRHINifZfkDHeUGfldcklAEkt8kVwfhMR8HyR3hsA75Q+HJTHNM8nTkUhM8kDycgwS496UvB0f75R/lAzllD8p+SIdyil/QPJtdpRTfpvkx4Iop/xq7ZQvTWLABdopXw3llJ+infKNDEmGWyntUeyp2YfvlB+JYgOX5DR3Eqt8l1wUkMSSXyTXBiEx/wfJHSinfNY3kgfD4J3ypyLinfKXonuzESJnrJRbcb2waHmYlA77PAUd9kZQOmxTPLbj8cH+7+Y+HnPocDLRMc7AsSQAHDPdjUkLkQ0+4PoXlttErQNAHn3nau3M0UArtF9txtGgm6T+rM3RkHukfqvA0XBHpX4uxtHIZ6W+z8PRmFelvs7M0fh3pD5NxdFkj7RDMzFH073QhmwcjmZ/K/ViNI4W+Cj1ZASOlvoq9UBokK/dP7RvAMFJXgvgvnW3ceDeCnpYuLeWoVpHGbgN0ZduQ3SA2xCuJnAb4kcNug1RFm5DfCoMtyHe5YLbEC8zwm2IJynhNsS9hHAb4nosuA1xPirchjgeHm5D7AsFtyG2BuNofZfUVYE52tqROj8A3IaY7MbRIVqH022IXiAbYo7WdoaDxdqGaGRAaCJtiGoGJWP852tpw4L7Bv/4WNDQJOQ5v3mbw/Ak1hO/eJHeECXTZ988Tm6YUsnxyd0Ehio9fHA1puHKPC/ORTZgBN5vj4YzaIkwJ6T5cxgAVlA4IEwAAAAwBwCdASqgAHgAPjEYi0QiIaEQNAAgAwS0t3C6oAAd0OqpNkxDqqTZMQ6qk2TEOqpNkxDqqTZMQ6qk2TEOqpNkwsAA/v/gtkAAAAAA', 'Refresh': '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'}


class Browser(QWidget):
    def __init__(self, host):
        super().__init__()
        self.host = host
        self.pending = {}
        self.started = False
        col = QVBoxLayout(self)
        row, nav = box()
        col.addWidget(row)
        self.view = QWebEngineView()
        self.view.setContextMenuPolicy(Qt.NoContextMenu)
        self.profile = QWebEngineProfile(self)
        self.page = Page(self.profile, self.view)
        self.page.direct = host.direct
        self.page.skip_failure = False
        self.attempt = 0
        self.view.loadFinished.connect(self.loaded)
        self.page.newWindowRequested.connect(self.open_new)
        self.view.setPage(self.page)
        self.profile.downloadRequested.connect(self.receive)
        for name, fn in (
            ("Back", self.view.back),
            ("Forward", self.view.forward),
            ("Refresh", self.view.reload),
        ):
            nav.addWidget(navigation_button(name, fn))
        nav.addWidget(button("Home", lambda: self.view.setUrl(QUrl(HOME))))
        self.url = button(HOME, self.copy_url, "link")
        self.url.setMinimumWidth(100)
        self.url.setMaximumWidth(1800)
        self.url.setToolTip("Click to copy the page URL")
        nav.addWidget(self.url, 1)
        nav.addWidget(button("＋ Import mod", host.import_dialog, "main"))
        self.view.urlChanged.connect(lambda *_: self.elide())
        col.addWidget(self.view, 1)
        for key, fn in [
            ("F5", self.view.reload),
            ("Alt+Left", self.view.back),
            ("Alt+Right", self.view.forward),
            ("Alt+Home", lambda: self.view.setUrl(QUrl(HOME))),
        ]:
            sc = QShortcut(QKeySequence(key), self)
            sc.setContext(Qt.WidgetWithChildrenShortcut)
            sc.activated.connect(fn)
        self.view.installEventFilter(self)

    def open_new(self, req):
        url = req.requestedUrl()
        if url.scheme() != "https":
            return
        if url.host() in (
            "github.com",
            "raw.githubusercontent.com",
        ) and url.path().lower().endswith(ARCHIVES):
            self.host.direct(url.toString())
        else:
            self.view.setUrl(url)

    def loaded(self, ok):
        if self.view.focusProxy():
            self.view.focusProxy().installEventFilter(self)
        if self.page.skip_failure:
            self.page.skip_failure = False
            if not ok:
                return
        if self.page.internal:
            self.page.internal = False
            return
        self.attempt += 1
        number = self.attempt
        url = self.view.url().toString()
        if not ok and url.startswith(HOME):

            def ready(html):
                if number == self.attempt and self.view.url().toString() == url:
                    self.page.internal = True
                    self.host.note(
                        "Using simplified database view. The full website did not respond."
                    )
                    self.view.setHtml(html, QUrl(url))

            self.host.task(lambda: reader(url), ready, quiet=True)

    def showEvent(self, e):
        if not self.started:
            self.started = True
            self.view.setUrl(QUrl(HOME))

    def eventFilter(self, obj, e):
        if (
            e.type() in (QEvent.MouseButtonPress, QEvent.MouseButtonRelease)
            and self.isVisible()
            and isinstance(obj, QWidget)
            and (obj == self.view or self.view.isAncestorOf(obj))
        ) and e.button() in (Qt.BackButton, Qt.ForwardButton):
            if e.type() == QEvent.MouseButtonRelease:
                (self.view.back if e.button() == Qt.BackButton else self.view.forward)()
            return True
        return False

    def elide(self):
        text = self.view.url().toString() or HOME
        self.url.setText(
            self.url.fontMetrics()
            .elidedText(text, Qt.ElideMiddle, max(100, self.url.width() - 24))
            .replace("&", "&&")
        )

    def resizeEvent(self, e):
        QTimer.singleShot(0, self, self.elide)

    def copy_url(self):
        QApplication.clipboard().setText(self.view.url().toString())
        self.host.note("Page URL copied")

    def receive(self, req):
        name = Path(req.suggestedFileName()).name
        if (
            not name.lower().endswith(ARCHIVES)
            or req.totalBytes() > LIMIT
            or req.url().scheme() != "https"
        ):
            req.cancel()
            self.host.note("Choose a ZIP, RAR or .sdkmod file up to 512 MiB.")
            return
        app = self.host.app
        url = req.url().toString()
        if self.page.last and (
            self.page.last.split("?")[0].lower().endswith(ARCHIVES)
            and ("githubusercontent.com" in req.url().host() or self.page.last == url)
        ):
            from urllib.parse import unquote

            if unquote(self.page.last.split("?")[0]).endswith("/" + name):
                url = self.page.last
        staging = self.host.base / "Temp"
        staging.mkdir(exist_ok=True)
        tmp = tempfile.TemporaryDirectory(dir=staging)
        self.pending[req.id()] = (req, tmp)
        req.setDownloadDirectory(tmp.name)
        req.setDownloadFileName("package.bin")
        req.receivedBytesChanged.connect(
            lambda: req.cancel() if req.receivedBytes() > LIMIT else None
        )

        def finish():
            if not req.isFinished() or req.id() not in self.pending:
                return
            self.pending.pop(req.id())
            try:
                if req.state() != QWebEngineDownloadRequest.DownloadCompleted:
                    raise ValueError("Download cancelled or interrupted.")
                data = (Path(tmp.name) / "package.bin").read_bytes()
                self.host.receive(app, name, data, url)
            except Exception as ex:  # noqa: BLE001 - surface download errors in the UI
                self.host.error(ex)
            finally:
                tmp.cleanup()

        req.isFinishedChanged.connect(finish)
        timeout = QTimer(req, interval=120000, singleShot=True)
        timeout.timeout.connect(lambda: req.cancel() if not req.isFinished() else None)
        timeout.start()
        req.accept()
        self.host.note("Downloading " + name + "…")
