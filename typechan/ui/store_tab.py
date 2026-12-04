import html
import threading
from itertools import pairwise

from PySide6.QtCore import QEvent, QPoint, Qt
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from typechan import TypeChanError, catalog, skins
from typechan.ui.common import MARGIN, UNIT, Empty, attempt, run, sentence
from typechan.ui.grid import Grid, Tile
from typechan.ui.preview import Picture


class StoreTab(QWidget):
    def __init__(self):
        super().__init__()
        self.refresh_button = QPushButton(self.tr("Refresh"))
        self.refresh_button.clicked.connect(self.load)
        self.sources_button = QPushButton(self.tr("Sources…"))
        self.sources_button.clicked.connect(self._edit_sources)

        # One pair of buttons, which moves to the selected or hovered skin.
        self.install_button = QPushButton()
        self.install_button.clicked.connect(self._install_or_use)
        self.details_button = QPushButton(self.tr("Details"))
        self.details_button.clicked.connect(self._show_details)
        self.buttons = QWidget()
        buttons = QHBoxLayout(self.buttons)
        buttons.setContentsMargins(0, 0, 0, 0)
        buttons.setSpacing(UNIT)
        buttons.addWidget(self.install_button)
        buttons.addWidget(self.details_button)

        self.grid = Grid(self.tr("Skins in the store"), footer=self.buttons.sizeHint().height())
        self.grid.used.connect(self._use_tile)
        self.grid.wanted.connect(self._load_preview)
        self.grid.itemEntered.connect(self._place_buttons)
        self.grid.itemSelectionChanged.connect(lambda: self._place_buttons())
        self.grid.verticalScrollBar().valueChanged.connect(lambda: self._place_buttons())
        self.grid.viewport().installEventFilter(self)
        self.buttons.setParent(self.grid.viewport())
        self.buttons.hide()

        self.empty = Empty(self.tr("No sources yet"), self.tr("Add source…"), self._edit_sources)
        self.nothing = Empty(self.tr("No skins here"), self.tr("Sources…"), self._edit_sources)
        self.bar = QWidget()
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(UNIT)
        bar.addWidget(self.refresh_button)
        bar.addStretch()
        bar.addWidget(self.sources_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, MARGIN, MARGIN, 0)
        layout.setSpacing(UNIT)
        layout.addWidget(self.bar)
        layout.addWidget(self.grid, 1)
        layout.addWidget(self.empty, 1)
        layout.addWidget(self.nothing, 1)
        order = (self.refresh_button, self.sources_button, self.grid, self.install_button, self.details_button)
        for before, after in pairwise(order):
            self.setTabOrder(before, after)

        self._found: list[tuple[str, dict]] = []
        self._loaded: list[str] | None = None  # the sources self._found came from
        self._loading = False
        self._previews: dict[str, Picture | None] = {}  # by address; None while loading
        self._slots = threading.Semaphore(4)
        self._hovered: Tile | None = None
        self._installing: Tile | None = None

    def refresh(self) -> None:
        """Show what is known, and load it if the sources changed."""
        urls = self._sources()
        if urls and urls != self._loaded:
            self.load()
        self._show()

    def load(self) -> None:
        if self._loading:
            return
        urls = self._sources()

        def work() -> tuple[list, list]:
            found, errors = [], []
            for url in urls:
                try:
                    result = catalog.fetch(url)
                except TypeChanError as e:
                    errors.append(e)
                    continue
                if result["offline"]:
                    errors.append(TypeChanError(f"Showing saved skins: {result['offline']}"))
                found += [(url, entry) for entry in result["skins"]]
            return found, errors

        def done(result: tuple[list, list]) -> None:
            self._loading = False
            self._found, errors = result
            if errors:
                self.window().show_error("; ".join(map(str, errors)))
            if self._sources() != urls:
                self.load()
            self._show()

        def failed(error: TypeChanError) -> None:
            self._loading = False
            self.window().show_error(error)

        self._loading, self._loaded = True, urls
        self._previews = {k: v for k, v in self._previews.items() if v}  # try again
        self.window().clear_error()
        run(self, work, done, failed, self.refresh_button, self.tr("Loading…"), read_only=True)

    def _sources(self) -> list[str]:
        try:
            return catalog.sources()
        except TypeChanError as e:
            self.window().show_error(e)
            return []

    def _show(self) -> None:
        try:
            # A theme id ends with the start of the file's hash.
            installed = {s.id.rsplit("-", 1)[-1]: s for s in skins.list_installed()}
        except TypeChanError as e:
            self.window().show_error(e)
            installed = {}
        self._installed = installed
        self._hovered = None
        self.grid.show_tiles(
            [
                Tile(
                    entry["name"],
                    (url, entry),
                    self._previews.get(entry["preview"]),
                    entry["author"],
                    (skin := installed.get(entry["sha256"][:8])) is not None and skin.active,
                )
                for url, entry in self._found
            ]
        )
        has_sources = bool(self._sources())
        self.bar.setVisible(has_sources)
        self.grid.setVisible(has_sources and (bool(self._found) or self._loading))
        self.nothing.setVisible(has_sources and not self._found and not self._loading)
        self.empty.setVisible(not has_sources)
        self._place_buttons()

    def _load_preview(self, tile: Tile) -> None:
        url, entry = tile.data
        address = entry["preview"]
        if address in self._previews:
            return
        self._previews[address] = None

        def show(png: bytes) -> None:
            picture = self._previews[address] = Picture(png)
            for i in range(self.grid.count()):
                tile = self.grid.tile(self.grid.item(i))
                if tile.data[1]["preview"] == address:
                    tile.preview = picture
            self.grid.viewport().update()

        def work() -> bytes:
            with self._slots:
                return catalog.fetch_preview(entry, url)

        run(
            self,
            work,
            show,
            lambda error: None,  # the skin can still be installed without its picture
            read_only=True,
        )

    def _target(self) -> Tile | None:
        return self._hovered or self.grid.selected()

    def _place_buttons(self, hovered=None) -> None:
        self._hovered = self.grid.tile(hovered) if hovered else None
        tile = self._target()
        self.buttons.setVisible(tile is not None)
        if tile is None:
            return
        skin = self._installed.get(tile.data[1]["sha256"][:8])
        if tile is self._installing:
            text = self.tr("Installing…")
        else:
            text = self.tr("Use") if skin else self.tr("Install")
        self.install_button.setText(text)
        self.install_button.setEnabled(not self._installing and not tile.active)
        self.install_button.setAccessibleName(f"{text} {tile.name}")
        self.details_button.setAccessibleName(self.tr("Details of {0}").format(tile.name))
        for i in range(self.grid.count()):
            item = self.grid.item(i)
            if self.grid.tile(item) is tile:
                rect = self.grid.visualItemRect(item)
                size = self.buttons.sizeHint()
                self.buttons.setGeometry(
                    rect.center().x() - size.width() // 2,
                    rect.bottom() - size.height() - UNIT,
                    size.width(),
                    size.height(),
                )

    def eventFilter(self, watched, event) -> bool:
        if event.type() in (QEvent.Type.Leave, QEvent.Type.Resize):
            self._place_buttons()
        return super().eventFilter(watched, event)

    def _install_or_use(self) -> None:
        self._use_tile(self._target())

    def _use_tile(self, tile: Tile | None) -> None:
        if not tile or self._installing or tile.active:
            return
        url, entry = tile.data
        skin = self._installed.get(entry["sha256"][:8])
        self._installing = tile
        self._place_buttons()

        def done(_) -> None:
            self._installing = None
            self._show()

        def failed(error: TypeChanError) -> None:
            done(None)
            self.window().show_error(error)

        def install(data: bytes) -> None:
            run(self, lambda: catalog.install(entry, data), done, failed)

        if skin:
            run(self, lambda: skins.activate(skin.id), done, failed)
        else:
            # Apart from the import, because other changes wait while one runs.
            self.window().clear_error()
            run(self, lambda: catalog.download(entry, url), install, failed, read_only=True)

    def _show_details(self) -> None:
        tile = self._target()
        if tile:
            popover = _Details(self, tile.data[1])
            below = self.details_button.mapToGlobal(QPoint(0, self.details_button.height()))
            popover.move(below)
            popover.show()

    def _edit_sources(self) -> None:
        SourcesDialog(self).exec()
        self.refresh()


class _Details(QFrame):
    def __init__(self, parent: QWidget, entry: dict):
        super().__init__(parent, Qt.WindowType.Popup)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setFrameStyle(QFrame.Shape.Box | QFrame.Shadow.Plain)
        self.setForegroundRole(QPalette.ColorRole.Mid)  # its border
        form = QFormLayout(self)
        form.setLabelAlignment(Qt.AlignmentFlag.AlignLeft)
        form.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        licence = QLabel(entry["license"])
        licence.setTextFormat(Qt.TextFormat.PlainText)
        form.addRow(self.tr("Licence"), licence)
        form.addRow(self.tr("Size"), QLabel(self.locale().formattedDataSize(entry["size"])))
        address = html.escape(entry["source"])
        source = QLabel(f'<a href="{address}">{address}</a>')
        source.setOpenExternalLinks(True)
        source.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        form.addRow(self.tr("Source"), source)
        source.setFocus()


class SourcesDialog(QDialog):
    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self._main = parent.window()
        self.setWindowTitle(self.tr("Sources"))
        self.resize(560, 320)
        self.list = QListWidget()
        self.list.setAccessibleName(self.tr("Sources"))
        self.remove_button = QPushButton(self.tr("Remove"))
        self.remove_button.setAutoDefault(False)
        self.remove_button.clicked.connect(self._remove)
        self.list.itemSelectionChanged.connect(self._update_buttons)
        self.address = QLineEdit()
        self.address.setPlaceholderText("https://")
        self.address.textChanged.connect(self._update_buttons)
        self.add_button = QPushButton(self.tr("Add"))
        self.add_button.setDefault(True)
        self.add_button.clicked.connect(self._add)
        label = QLabel(self.tr("Address"))
        label.setBuddy(self.address)
        warning = QLabel(self.tr("A source's owner chooses its skins and can see your IP address."))
        warning.setWordWrap(True)
        warning.setToolTip(catalog.THIRD_PARTY_WARNING)
        self.error = QLabel()
        self.error.setTextFormat(Qt.TextFormat.PlainText)
        self.error.setWordWrap(True)
        self.error.hide()
        close = QDialogButtonBox(QDialogButtonBox.StandardButton.Close)
        close.rejected.connect(self.reject)
        close.button(QDialogButtonBox.StandardButton.Close).setAutoDefault(False)

        add = QHBoxLayout()
        add.setSpacing(UNIT)
        add.addWidget(label)
        add.addWidget(self.address, 1)
        add.addWidget(self.add_button)
        bottom = QHBoxLayout()
        bottom.addWidget(self.remove_button)
        bottom.addStretch()
        bottom.addWidget(close)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        layout.setSpacing(UNIT)
        layout.addLayout(add)
        layout.addWidget(warning)
        layout.addWidget(self.error)
        layout.addWidget(self.list, 1)
        layout.addLayout(bottom)
        self.address.setFocus()
        self._fill()

    def clear_error(self) -> None:
        self.error.hide()

    def show_error(self, error: object) -> None:
        self.error.setText(sentence(error))
        self.error.show()

    def _fill(self) -> None:
        self.list.clear()
        try:
            self.list.addItems(catalog.sources())
        except TypeChanError as e:
            self.show_error(e)
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.add_button.setEnabled(bool(self.address.text().strip()))
        self.remove_button.setEnabled(bool(self.list.selectedItems()))

    def _add(self) -> None:
        if attempt(self, lambda: catalog.add_source(self.address.text().strip())):
            self.address.clear()
            self._fill()

    def _remove(self) -> None:
        url = self.list.currentItem().text()
        if attempt(self, lambda: catalog.remove_source(url)):
            self._fill()
