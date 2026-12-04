from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtGui import QAction, QKeySequence
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QPushButton, QTabWidget, QVBoxLayout, QWidget

from typechan import TypeChanError, paths, skins
from typechan.ui.common import MARGIN, UNIT, Empty, confirm, run
from typechan.ui.grid import Grid, Tile
from typechan.ui.preview import ThemePreview
from typechan.ui.store_tab import StoreTab


class SkinsPage(QTabWidget):
    def __init__(self):
        super().__init__()
        self.setDocumentMode(True)
        self.installed = InstalledTab()
        self.store = StoreTab()
        self.addTab(self.installed, self.tr("Installed"))
        self.addTab(self.store, self.tr("Store"))
        self.currentChanged.connect(lambda: self.refresh())

    def refresh(self) -> None:
        self.currentWidget().refresh()

    def import_files(self, files: list[Path]) -> None:
        self.setCurrentWidget(self.installed)
        self.installed.import_files(files)


class InstalledTab(QWidget):
    def __init__(self):
        super().__init__()
        self.import_button = QPushButton(self.tr("Import…"))
        self.import_button.clicked.connect(self._choose_files)
        self.layout_box = QComboBox()
        self.layout_box.addItem(self.tr("Vertical"), "vertical")
        self.layout_box.addItem(self.tr("Horizontal"), "horizontal")
        self.layout_box.setAccessibleName(self.tr("Candidate list"))
        self.layout_box.setToolTip(self.tr("Candidate list of the selected skin and the next import"))
        self.layout_box.activated.connect(self._set_layout)
        self._layouts: dict[str, str] = {}
        self.revert_button = QPushButton(self.tr("Revert"))
        self.revert_button.setToolTip(self.tr("Go back to the skin used before"))
        self.revert_button.clicked.connect(self._revert)

        self.grid = Grid(self.tr("Installed skins"))
        self.grid.used.connect(self._use)
        self.use_action = QAction(self.tr("Use"), self.grid)
        self.use_action.triggered.connect(lambda: self._use(self.grid.selected()))
        self.remove_action = QAction(self.tr("Remove…"), self.grid)
        self.remove_action.setShortcut(QKeySequence.StandardKey.Delete)
        self.remove_action.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        self.remove_action.triggered.connect(self._remove)
        self.grid.addActions([self.use_action, self.remove_action])
        self.grid.setContextMenuPolicy(Qt.ContextMenuPolicy.ActionsContextMenu)
        self.grid.itemSelectionChanged.connect(self._update_actions)
        self.grid.itemSelectionChanged.connect(self._show_layout)

        self.empty = Empty(self.tr("No skins yet"), self.tr("Import…"), self._choose_files)
        self.bar = QWidget()
        bar = QHBoxLayout(self.bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(UNIT)
        bar.addWidget(self.import_button)
        bar.addWidget(self.layout_box)
        bar.addStretch()
        bar.addWidget(self.revert_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, MARGIN, MARGIN, 0)
        layout.setSpacing(UNIT)
        layout.addWidget(self.bar)
        layout.addWidget(self.grid, 1)
        layout.addWidget(self.empty, 1)
        self._busy = False
        self._update_actions()

    def refresh(self, select: str | None = None) -> None:
        found: list[skins.Skin] = []
        try:
            found = skins.list_installed()
        except TypeChanError as e:
            self.window().show_error(e)
        self._layouts = {s.id: s.layout for s in found}
        self.grid.show_tiles(
            [
                Tile(
                    s.name,
                    s.id,
                    ThemePreview(paths.fcitx_themes_dir() / s.id, s.layout == "vertical"),
                    active=s.active,
                )
                for s in found
            ],
            select,
        )
        self._show_layout()
        self.bar.setVisible(bool(found))
        self.grid.setVisible(bool(found))
        self.empty.setVisible(not found)

    def import_files(self, files: list[Path]) -> None:
        if self._busy:
            return
        layout = self.layout_box.currentData()
        errors = []

        def work() -> str | None:
            last = None
            for file in files:
                try:
                    last = skins.install(file, layout)
                except TypeChanError as e:
                    errors.append(f"skipped {file.name}: {e}" if len(files) > 1 else str(e))
            return last

        def done(last: str | None) -> None:
            if errors:
                self.window().show_error("; ".join(errors))
            if last:
                self.refresh(last)
                self.grid.setFocus()

        # On an empty page, the only visible button is the one in the middle.
        button = self.import_button if self.bar.isVisible() else self.empty.button
        self._change(work, done, button, self.tr("Importing…"))

    def _choose_files(self) -> None:
        self.window().choose_skins(self.import_files)

    def _use(self, tile: Tile | None) -> None:
        if tile and not tile.active:
            self._change(lambda: skins.activate(tile.data), lambda _: self.refresh())

    def _show_layout(self) -> None:
        tile = self.grid.selected()
        if tile and tile.data in self._layouts:
            self.layout_box.setCurrentIndex(self.layout_box.findData(self._layouts[tile.data]))

    def _set_layout(self) -> None:
        tile, layout = self.grid.selected(), self.layout_box.currentData()
        if not tile or self._layouts.get(tile.data) == layout:
            return
        if skins.can_set_layout(tile.data):
            self._change(lambda: skins.set_layout(tile.data, layout), lambda _: self.refresh(tile.data))
        else:  # the box keeps the choice for that import
            self.window().show_error(self.tr("Import this skin again to change its direction."))

    def _revert(self) -> None:
        self._change(skins.revert, lambda _: self.refresh(), self.revert_button, self.tr("Reverting…"))

    def _remove(self) -> None:
        tile = self.grid.selected()
        if not tile or self._busy:
            return
        if confirm(
            self,
            self.tr("Remove {0}?").format(tile.name),
            self.tr("To get it back, you need its .ssf file."),
            self.tr("Remove"),
            self.tr("Cancel"),
        ):
            self._change(lambda: skins.remove(tile.data), lambda _: self.refresh())

    def _change(self, work, done, button=None, busy="") -> None:
        if self._busy:
            return

        def finished(result) -> None:
            self._set_busy(False)
            done(result)

        def failed(error: TypeChanError) -> None:
            self._set_busy(False)
            self.refresh()  # it may have worked in part
            self.window().show_error(error)

        run(self, work, finished, failed, button, busy)
        self._set_busy(True)

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        for widget in (self.import_button, self.revert_button, self.layout_box, self.empty.button):
            widget.setEnabled(not busy)
        self._update_actions()

    def _update_actions(self) -> None:
        tile = self.grid.selected()
        self.use_action.setEnabled(bool(tile) and not self._busy and not tile.active)
        self.remove_action.setEnabled(bool(tile) and not self._busy)
