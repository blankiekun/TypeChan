from pathlib import Path

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QSortFilterProxyModel, Qt, QTimer
from PySide6.QtGui import QAction, QIcon, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QMenu,
    QTableView,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from typechan import TypeChanError, userdict
from typechan.ui.common import MARGIN, UNIT, Empty, attempt, confirm, run
from typechan.userdict import Word


class DictionaryPage(QWidget):
    def __init__(self):
        super().__init__()
        self.search = QLineEdit()
        self.search.setPlaceholderText(self.tr("Search"))
        self.search.setAccessibleName(self.tr("Search"))
        self.search.setClearButtonEnabled(True)
        find = QAction(self)
        find.setShortcut(QKeySequence.StandardKey.Find)
        find.setShortcutContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        find.triggered.connect(self.search.setFocus)
        self.addAction(find)

        self.add_button = self._tool("list-add", self.tr("Add word"), self.add)
        self.remove_button = self._tool("list-remove", self.tr("Remove words"), self.remove)
        self.menu_button = self._tool("application-menu", self.tr("Import and export"), None)
        menu = QMenu(self)
        self.import_action = menu.addAction(self.tr("Import…"), self._import)
        self.export_action = menu.addAction(self.tr("Export…"), self._export)
        self.menu_button.setMenu(menu)
        self.menu_button.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)

        self.words = _Words(self)
        self.shown = QSortFilterProxyModel(self)
        self.shown.setSourceModel(self.words)
        self.shown.setFilterKeyColumn(-1)
        self.shown.setFilterCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)
        # A word edited so that it no longer matches would vanish under the cursor.
        self.shown.setDynamicSortFilter(False)
        self.search.textChanged.connect(self.shown.setFilterFixedString)

        self.table = QTableView()
        self.table.setModel(self.shown)
        self.table.setAccessibleName(self.tr("Words"))
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setShowGrid(False)
        self.table.setAlternatingRowColors(True)
        self.table.setWordWrap(False)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(self.fontMetrics().height() + UNIT)
        header = self.table.horizontalHeader()
        header.setHighlightSections(False)
        header.setDefaultAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
        header.setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        header.setStretchLastSection(True)
        for column, width in enumerate((144, 144, 80)):
            self.table.setColumnWidth(column, width)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_buttons())
        delete = QAction(self.table)
        delete.setShortcut(QKeySequence.StandardKey.Delete)
        delete.setShortcutContext(Qt.ShortcutContext.WidgetShortcut)
        delete.triggered.connect(self.remove)
        self.table.addAction(delete)

        self.empty = Empty(self.tr("No words yet"), self.tr("Add word"), self.add)
        bar = QHBoxLayout()
        bar.setSpacing(UNIT)
        bar.addWidget(self.search, 1)
        bar.addWidget(self.add_button)
        bar.addWidget(self.remove_button)
        bar.addWidget(self.menu_button)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(MARGIN, MARGIN, MARGIN, MARGIN)
        layout.setSpacing(UNIT)
        layout.addLayout(bar)
        layout.addWidget(self.table, 1)
        layout.addWidget(self.empty, 1)

    def _tool(self, icon: str, name: str, clicked) -> QToolButton:
        button = QToolButton()
        button.setIcon(QIcon.fromTheme(icon))
        button.setToolTip(name)
        button.setAccessibleName(name)
        button.setAutoRaise(True)
        button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        if clicked:
            button.clicked.connect(lambda: clicked())
        return button

    def refresh(self) -> None:
        try:
            self.words.show(userdict.load())
            usable = True
        except TypeChanError as e:
            self.words.show([])
            self.window().show_error(e)
            usable = False
        # A file that cannot be read is not the same as having no words.
        for widget in (self.add_button, self.menu_button, self.empty.button):
            widget.setEnabled(usable)
        self._update()
        self.empty.setVisible(usable and not self.words.rowCount())

    def _update(self) -> None:
        some = self.words.rowCount() > 0
        self.table.setVisible(some)
        self.empty.setVisible(not some)
        self.search.setEnabled(some)
        self.export_action.setEnabled(some)
        self._update_buttons()

    def _update_buttons(self) -> None:
        self.remove_button.setEnabled(self.table.selectionModel().hasSelection())

    def add(self) -> None:
        self.search.clear()
        row = self.words.start_new()
        self._update()
        self._edit(row, 0)

    def _edit(self, row: int, column: int) -> None:
        index = self.shown.mapFromSource(self.words.index(row, column))
        self.table.setFocus()
        self.table.setCurrentIndex(index)
        self.table.scrollTo(index)
        if self.table.state() != QAbstractItemView.State.EditingState:
            self.table.edit(index)

    def next_field(self, row: int, column: int) -> None:
        """Go on with a new word after Enter. Tab does it by itself."""
        QTimer.singleShot(0, self, lambda: self._edit(row, column))

    def changed(self) -> None:
        self.window().needs_restart()

    def remove(self) -> None:
        rows = {self.shown.mapToSource(i).row() for i in self.table.selectionModel().selectedRows()}
        words = [self.words.words[row] for row in rows]
        saved = [w for w in words if w.reading and w.word]
        if not words:
            return
        if saved:
            question = (
                self.tr("Remove {0}?").format(saved[0].word)
                if len(saved) == 1
                else self.tr("Remove {0} words?").format(len(saved))
            )
            consequence = self.tr("This cannot be undone.")
            if not confirm(self, question, consequence, self.tr("Remove"), self.tr("Cancel")):
                return
            if attempt(self, lambda: userdict.remove(w[:2] for w in saved)):
                self.changed()
        self._reload()

    def _reload(self) -> None:
        """refresh(), but an error on show stays there."""
        try:
            self.words.show(userdict.load())
        except TypeChanError as e:
            self.window().show_error(e)
        self._update()

    def _import(self) -> None:
        name, _ = QFileDialog.getOpenFileName(
            self,
            self.tr("Import words"),
            filter=self.tr("Dictionaries (*.txt *.tsv)") + ";;" + self.tr("All files (*)"),
        )
        if not name:
            return

        def done(result) -> None:
            added, _present, bad = result
            self._reload()
            if added:
                self.changed()
            if bad:
                line, reason = bad[0]
                self.window().show_error(
                    self.tr("{0} lines were skipped. Line {1}: {2}").format(len(bad), line, reason)
                )

        # The button has only an icon, so the text does not show. It is still disabled.
        run(self, lambda: userdict.import_file(Path(name)), done, button=self.menu_button)

    def _export(self) -> None:
        name, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Export words"),
            "typechan.txt",
            self.tr("Dictionaries (*.txt *.tsv)"),
        )
        if name:  # the file dialog has asked about overwriting
            attempt(self, lambda: userdict.export_file(Path(name), overwrite=True))


class _Words(QAbstractTableModel):
    """The words in file order. A new one is saved once it has a reading and a word."""

    def __init__(self, page: DictionaryPage):
        super().__init__(page)
        self._page = page
        self.words: list[Word] = []

    def show(self, words: list[Word]) -> None:
        self.beginResetModel()
        self.words = words
        self.endResetModel()

    def start_new(self) -> int:
        """The row of an unfinished word, which is added if there is none."""
        row = len(self.words)
        if row and not (self.words[-1].reading and self.words[-1].word):
            return row - 1
        self.beginInsertRows(QModelIndex(), row, row)
        self.words.append(Word("", ""))
        self.endInsertRows()
        return row

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self.words)

    def columnCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(Word._fields)

    def headerData(self, section, orientation, role=Qt.ItemDataRole.DisplayRole):
        if role == Qt.ItemDataRole.DisplayRole and orientation == Qt.Orientation.Horizontal:
            names = self.tr("Reading"), self.tr("Word"), self.tr("Type"), self.tr("Comment")
            return names[section]
        return None

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if role in (Qt.ItemDataRole.DisplayRole, Qt.ItemDataRole.EditRole):
            return self.words[index.row()][index.column()]
        return None

    def flags(self, index):
        return super().flags(index) | Qt.ItemFlag.ItemIsEditable

    def setData(self, index, value, role=Qt.ItemDataRole.EditRole) -> bool:
        row, column = index.row(), index.column()
        old = self.words[row]
        new = old._replace(**{Word._fields[column]: value.strip()})
        if role != Qt.ItemDataRole.EditRole or new == old:
            return False
        is_new = not (old.reading and old.word)
        if is_new and not (new.reading and new.word):
            self.words[row] = new
            if column < 2:
                self._page.next_field(row, 1 if new.reading else 0)
        else:

            def save() -> None:
                nonlocal new
                if is_new:
                    new = userdict.add(*new)
                else:
                    new = userdict.edit(old.reading, old.word, new)

            if not attempt(self._page, save):
                return False
            self.words[row] = new
            self._page.changed()
        self.dataChanged.emit(self.index(row, 0), self.index(row, len(new) - 1))
        return True
